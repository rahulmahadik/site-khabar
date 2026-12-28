"""The agent in the browser."""

import secrets
from collections import Counter
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlmodel import Session, or_, select

from app.auth import signed_in, staff_only
from app.calls import saved_records
from app.conversation import CallEnded, TurnInProgress, start_call, take_turn
from app.deps import Db, Now, Voice, follow_up
from app.forms import Typed, read_parts
from app.languages import DEFAULT, LANGUAGES
from app.meaning import meaning_in
from app.models import Call, Review, Turn, Worker
from app.own_voice import speak_with_own_voice
from app.reading import Words
from app.records import waits_to_be_confirmed
from app.review import describe, told, words
from app.samples import in_time_for
from app.sarvam import BACKUP, STORED, Sarvam, SarvamUnavailable, noticed, within
from app.sites import any_site, this_site
from app.templating import templates
from app.topics import LABELS

router = APIRouter(prefix="/voice", dependencies=[Depends(signed_in)])


def unused_phone(session: Session) -> str:
    while True:
        phone = f"+9100001{secrets.randbelow(100_000):05d}"
        if not session.exec(select(Worker).where(Worker.phone == phone)).first():
            return phone


def speak(sarvam: Sarvam, text: str, language: str) -> list[str]:
    try:
        return sarvam.speak(text, language)
    except SarvamUnavailable:
        return []


def notes(call: Call) -> list[tuple[str, dict]]:
    """What waits for the yes, as the page shows it."""
    return [(note["topic"], note.get("shown", {})) for note in call.noted if call.state != "ended"]


def to_check(request: Request, session: Session, call: Call) -> list[tuple[str, str, Words | None]]:
    """What this call told that a person still has to check, shown like what is saved."""
    held = select(Review).where(Review.call_id == call.id, Review.status == "waiting").order_by(Review.id)
    return [
        (
            LABELS.get(review.topic, "Message"),
            "" if describe(review) in told(review) else describe(review),
            words(request, review, session.get(Worker, review.worker_id) if review.worker_id else None),
        )
        for review in session.exec(held)
    ]


# Seconds until an answer in the demo stays without a voice.
FOR_THE_VOICE = 8
THINKS = [("decisions", "Prism"), ("chat", "Sarvam 105B"), (BACKUP, "Token Factory"), ("translate", "Mayura")]


def who_did_what(answered: set[str]) -> list[str]:
    """In the demo a line under the answer says which Sarvam product did what in this very turn, and nothing if none did."""
    if STORED in answered:
        return []
    minds = ", ".join(name for key, name in THINKS if key in answered)
    did = {"Heard by Saaras": "speech to text" in answered, f"Understood by {minds}": minds, "Spoken by Bulbul": "text to speech" in answered}
    return [words for words, is_true in did.items() if is_true]


def speak_on_the_line(session: Session, sarvam: Sarvam, text: str, language: str) -> list[str]:
    try:
        return speak_with_own_voice(session, sarvam, text, language)
    except SarvamUnavailable:
        return []


@router.get("")
def voice_page(request: Request, session: Db, sarvam: Voice):
    workers = session.exec(select(Worker).where(Worker.left_on.is_(None)).order_by(Worker.id)).all()
    phones = Counter(worker.phone for worker in workers)
    shared = {phone for phone, owners in phones.items() if owners > 1}
    return templates.TemplateResponse(
        request, "voice.html", {
            "workers": workers, "shared": shared, "ready": sarvam.ready,
            "number": "" if request.app.state.demo else this_site(session).line_number,
            "languages": {DEFAULT: LANGUAGES[DEFAULT]["name"]} | {code: words["name"] for code, words in LANGUAGES.items()},
        }
    )


def like_a_phone(request: Request, session: Db) -> None:
    """The agent does not know the site of a caller before they say who they are. The phone app has nobody of the console."""
    person = getattr(request.state, "person", None)
    any_site(session, person.site_id if person else None)


def stay_on_their_sites(request: Request, session: Session, phone: str, worker_id: int | None = None) -> None:
    """A supervisor kept to one site cannot call as someone who works on another."""
    allowed = {None, *(site.id for site in request.state.sites)}
    if not set(session.exec(select(Worker.site_id).where(or_(Worker.phone == phone, Worker.id == worker_id)))) <= allowed:
        raise HTTPException(404, "No such worker")


@router.post("/calls", dependencies=[Depends(staff_only), Depends(like_a_phone)])
def begin_call(
    request: Request, session: Db, sarvam: Voice, now: Now, caller: Annotated[str, Form()], language: Annotated[str, Form()] = DEFAULT
):
    if caller == "unknown":
        phone = unused_phone(session)
    else:
        worker = session.get(Worker, int(caller)) if caller.isdecimal() and len(caller) < 10 else None
        if worker is None:
            raise HTTPException(404, "No such worker")
        phone = worker.phone
        stay_on_their_sites(request, session, phone)
    call, greeting = start_call(session, phone, now, language)
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    return templates.TemplateResponse(
        request,
        "_call.html",
        {
            "call": call,
            "worker": worker,
            "greeting": greeting,
            "meaning": meaning_in(request, session, call),
            "clips": speak_on_the_line(session, sarvam, greeting, call.language),
        },
    )


@router.post("/calls/{call_id}/turns", dependencies=[Depends(staff_only), Depends(like_a_phone), Depends(follow_up)])
def add_turn(
    request: Request,
    session: Db,
    sarvam: Voice,
    now: Now,
    call_id: UUID,
    turn_id: Annotated[UUID, Form()],
    typed: Typed,
    audio: Annotated[list[UploadFile], File()] = (),
):
    call = session.get(Call, str(call_id))
    # A call of the phone line or of the app goes on only where it began.
    if call is None or call.source != "browser":
        raise HTTPException(404, "No such call")
    stay_on_their_sites(request, session, call.phone, call.worker_id)
    recording = [] if typed else read_parts(audio)
    try:
        with noticed() as answered, in_time_for(typed):
            turn: Turn = take_turn(session, sarvam, call, str(turn_id), recording, now, typed, request.app.state.demo)
    except TurnInProgress:
        raise HTTPException(409, "This recording is already being handled") from None
    except CallEnded:
        raise HTTPException(409, "This call has ended") from None
    # In the demo the words are on the screen first, and the page asks for the voice after them.
    demo = request.app.state.demo
    clips = [] if demo else speak_on_the_line(session, sarvam, turn.reply, call.language)
    return templates.TemplateResponse(
        request,
        "_turn.html",
        {
            "did": who_did_what(answered) if demo else None,
            "voice_at": f"/voice/calls/{call.id}/turns/{turn.id}/voice" if demo else "",
            "stored": STORED in answered,
            "call": call,
            "turn": turn,
            "meaning": meaning_in(request, session, call),
            "to_confirm": waits_to_be_confirmed(session, call.id),
            "clips": clips,
            "notes": notes(call),
            "saved": saved_records(session, request.state.reader, call.id, call.language),
            "to_check": to_check(request, session, call),
        },
    )


@router.post("/calls/{call_id}/turns/{turn_id}/voice", dependencies=[Depends(staff_only), Depends(like_a_phone)])
def say_the_answer(request: Request, session: Db, sarvam: Voice, call_id: UUID, turn_id: UUID, stored: Annotated[bool, Form()] = False):
    """The voice for an answer that is already on the screen. Only the demo asks for it by itself."""
    turn = session.get(Turn, str(turn_id))
    if not request.app.state.demo or turn is None or turn.call_id != str(call_id) or not turn.done:
        raise HTTPException(404, "No such answer")
    call = session.get(Call, turn.call_id)
    with noticed() as answered, within(FOR_THE_VOICE):
        clips = speak_on_the_line(session, sarvam, turn.reply, call.language)
    return templates.TemplateResponse(request, "_voice.html", {"clips": clips, "did": [] if stored else who_did_what(answered)})
