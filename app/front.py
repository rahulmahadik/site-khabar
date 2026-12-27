"""The first steps of the demo: the worker's side and the manager's screen, each one tap away and without a sign in."""

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from app import alerting, roll_call, rules, samples
from app.auth import begin_session, login_of, signed_in
from app.calls import saved_records
from app.console import board
from app.conversation import CallEnded, start_call, take_turn
from app.deps import Db, Now, Voice, follow_up
from app.languages import DEFAULT, NAMES
from app.meaning import meaning_in
from app.models import Call, Report, Turn, Worker
from app.records import waits_to_be_confirmed
from app.sarvam import noticed
from app.templating import templates
from app.voice import like_a_phone, notes, to_check, who_did_what

# The three cards on the start page. Pressing one opens a call and says its ready sentence.
ON_THE_CARDS = ("attendance", "advance", "danger")


def only_in_the_demo(request: Request) -> None:
    if not request.app.state.demo:
        raise HTTPException(404, "This is not the demo")


router = APIRouter(dependencies=[Depends(signed_in), Depends(only_in_the_demo)])


def show(request: Request, session: Db, now: Now, page: str, more: dict):
    response = templates.TemplateResponse(request, page, more)
    if login_of(request, session, now) is None:
        begin_session(request, session, now, response, "manager")
    return response


@router.get("/today")
def today(request: Request, session: Db, now: Now):
    return show(request, session, now, "console.html", board(request, session, now))


@router.get("/ask-suppliers")
def ask_for_cement(session: Db):
    """The start page and the walkthrough lead to the sample worker's request for cement."""
    asked = select(Report.id).where(Report.topic == "material", Report.status == "open", Report.item == "Cement").order_by(Report.id.desc())
    found = session.exec(asked).first()
    return RedirectResponse(f"/suppliers/ask/{found}" if found else "/requests", 303)


def show_call(request: Request, session: Db, now: Now, sarvam: Voice, call: Call, greeting: str = "", did: list[str] | None = None, **more):
    turns = session.exec(select(Turn).where(Turn.call_id == call.id).order_by(Turn.started_at)).all()
    more |= {
        "call": call, "worker": session.get(Worker, call.worker_id), "greeting": greeting, "meaning": meaning_in(request, session, call), "turns": turns, "ready": sarvam.ready,
        "to_confirm": waits_to_be_confirmed(session, call.id), "said_so_far": turns[-1] if turns else None,
        "alert": alerting.latest(session),
        "spoken": sorted(first_speakers(session), key=NAMES.get),
        "notes": notes(call), "did": did,
        "saved": saved_records(session, request.state.reader, call.id, call.language),
        "to_check": to_check(request, session, call),
    }
    return show(request, session, now, "try.html", more)


def first_speakers(session: Session) -> dict[str, Worker]:
    return roll_call.one_for_each_language(session.exec(rules.working()))


def who_talked_last(session: Session, everyone: dict[str, Worker]) -> Worker | None:
    """Their next call tells them what the manager answered. The sample calls came by phone or have no last line."""
    by_id = {worker.id: worker for worker in everyone.values()}
    talks = select(Call.worker_id).where(Call.worker_id.in_(by_id), Call.source == "browser", Call.last_line != "")
    return by_id.get(session.exec(talks.order_by(Call.created_at.desc())).first())


@router.get("/try", dependencies=[Depends(like_a_phone)])
def speak_as_a_worker(request: Request, session: Db, now: Now, sarvam: Voice, language: str = "", say: str = "", now_said: bool = False):
    everyone = first_speakers(session)
    if not everyone:
        raise HTTPException(404, "There is no worker to speak as")
    # The words on the cards of the start page are those of the first worker.
    worker = everyone.get(language) or (None if say or language else who_talked_last(session, everyone)) or next(iter(everyone.values()))
    call, greeting = start_call(session, worker.phone, now)
    words = samples.SAYINGS[say]["words"] if say in (*ON_THE_CARDS, "leave") and call.state == "listening" else {}
    words = words.get(call.language, words.get(DEFAULT, ""))
    if words and now_said:
        return show_call(request, session, now, sarvam, call, greeting, say_typed(request, session, sarvam, call, now, words))
    # The page opens at once and its script says the words. Without a script the page asks for itself again.
    return show_call(request, session, now, sarvam, call, greeting, say_first=words, without_script=f"/try?say={say}&language={call.language}&now_said=1")


def say_typed(request: Request, session: Session, sarvam: Voice, call: Call, now: Now, words: str) -> list[str]:
    with noticed() as answered, samples.in_time_for(words):
        take_turn(session, sarvam, call, str(uuid4()), [], now, words, request.app.state.demo)
    return who_did_what(answered)


@router.post("/try", dependencies=[Depends(like_a_phone), Depends(follow_up)])
def answer_without_a_script(
    request: Request, session: Db, now: Now, sarvam: Voice, call_id: Annotated[UUID, Form()],
    words: Annotated[str, Form(max_length=300)] = "",
):
    """For a browser without JavaScript: the whole page comes back with the answer."""
    call = session.get(Call, str(call_id))
    if call is None:
        raise HTTPException(404, "No such call")
    did = None
    if words.strip():
        try:
            did = say_typed(request, session, sarvam, call, now, " ".join(words.split()))
        except CallEnded:
            raise HTTPException(409, "This call has ended") from None
    return show_call(request, session, now, sarvam, call, did=did)
