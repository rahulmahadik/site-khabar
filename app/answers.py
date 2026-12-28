"""The manager's answer to one request: yes, no or a question, with words of their own, and the button that calls the worker."""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, or_, update

from app import call_back, requests, review, undo
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.callers import is_approved
from app.deps import Db, Now, Phones, Voice
from app.languages import ENGLISH
from app.models import Answer, Report, Review, TaskCall, Worker
from app.outbound import Outbound
from app.pins import in_use
from app.samples import SAYINGS
from app.sarvam import Sarvam
from app.spoken_numbers import one_by_one
from app.templating import templates
from app.voice import speak_on_the_line

router = APIRouter(prefix="/answers", dependencies=[Depends(signed_in), Depends(manager_only)])

Kind = Literal["report", "review"]
Decision = Literal["approved", "refused", "question"]
Words = Annotated[str, Form(max_length=call_back.MOST_WORDS)]
KINDS = {"approved": ("Approved", "good"), "refused": ("Refused", "off"), "question": ("Question", "wait")}
# Then nobody is called again, and the worker hears it when they call.
UNHEARD = ("hung_up", "busy", "no_answer", "failed", "other_person", "not_proven", "over_limit", "too_old", "no_consent", "no_calls", "not_on_test_list")
REASONS = {
    "no_consent": "This worker has not agreed to calls. Tick it on their page once they agree.",
    "no_calls": "This worker asked for no more calls. Only the manager can switch them on again, on the worker's page, after asking them.",
    "sample": "This is a sample number, so it is never called.",
    "not_on_test_list": "Test mode: this number is not on the test list, so it is not called.",
    "not_set_up": "Calling back is not set up.",
}


def find(session: Session, kind: Kind, number: int) -> Report | Review:
    record = session.get(Report if kind == "report" else Review, number)
    if call_back.can_be_answered(session, record) is None:
        raise HTTPException(404, "There is nothing to answer here")
    return record


def address(record: Report | Review) -> str:
    return f"/answers/{'report' if isinstance(record, Report) else 'review'}/{record.id}"


def is_open(record: Report | Review) -> bool:
    return record.status in ("open", "waiting") or (record.topic == "tools" and record.status == "in_progress")


def may_change(session: Session, record: Report | Review) -> bool:
    """An answer that the worker has heard stays, and so does an advance that is paid."""
    if is_open(record):
        return True
    if isinstance(record, Review) or record.paid_at or record.status not in ("approved", "refused", "closed"):
        return False
    given = call_back.newest(session, record)
    return not record.told_in_call and not (given and given.told_in_call)


def what_can_be_called(session: Session, record: Report | Review) -> Answer | None:
    """The answer as it stands. One that was given with a single tap on the list has no words and gets its row here."""
    given = call_back.newest(session, record)
    if given and call_back.still_stands(session, given):
        return given
    if isinstance(record, Report) and record.status in ("approved", "refused"):
        worker = session.get(Worker, record.worker_id)
        return Answer(worker_id=worker.id, report_id=record.id, kind=record.status, language=worker.language, who=record.decided_by)
    return None


def cannot_call(request: Request, session: Session, worker: Worker, outbound: Outbound) -> str:
    if request.app.state.demo:
        return ""
    return call_back.why_not(session, worker, outbound) if outbound.calls_back else "not_set_up"


def standing(request: Request, session: Session, outbound: Outbound, now, record: Report | Review) -> dict:
    """Everything that a page or the app shows about the answer to one request."""
    given, worker = what_can_be_called(session, record), session.get(Worker, record.worker_id)
    if given is None:
        return {"answer": None, "can_call": False, "why_not": ""}
    is_new = given.id is None
    heard = call_back.was_heard(session, given)
    free = not heard and given.status in call_back.NOBODY_RANG
    reason = cannot_call(request, session, worker, outbound) if free else ""
    label, colour = call_back.STATUS["heard" if heard and not given.status else given.status]
    if given.status == "waiting" and call_back.is_night(now):
        label = "Will be called after 7 in the morning"
    elif given.status == "waiting" and given.tries:
        label = "Will be called once more"
    return {
        "answer": given, "kind": KINDS[given.kind], "can_call": free and not reason, "why_not": REASONS.get(reason, ""),
        "status": (label, colour), "tries": len(given.tries), "next_call": given.status in UNHEARD and not heard,
        "is_new": is_new, "night": free and not reason and call_back.is_night(now) and not request.app.state.demo,
        "line": call_back.message(session, given, now), "needs_id": not call_back.enough_with_a_yes(session, given),
        "words": request.state.reader.read(given.said, spoken=given.language) if given.said else None,
        "not_translated": bool(given.words and not given.spoken),
    }


@router.get("/{kind}/{number:int}")
def answer_page(request: Request, session: Db, outbound: Phones, now: Now, kind: Kind, number: int):
    record = find(session, kind, number)
    worker = session.get(Worker, record.worker_id)
    if kind == "report":
        what, words = call_back.described(record), request.state.reader.report(record, worker) if record.summary or record.summary_en else None
        back = "/issues" if record.topic == "tools" else f"/requests?show={record.status}"
    else:
        what, words, back = review.describe(record), review.words(request, record, worker), "/review"
    page = {
        "worker": worker, "record": record, "what": what, "said": words, "back": back, "here": address(record),
        "is_open": is_open(record), "may_change": may_change(session, record), "demo": request.app.state.demo,
        "test_numbers": None if request.app.state.demo else outbound.test_numbers, "most": call_back.MOST_WORDS,
        "waits": outbound.calls_back or request.app.state.demo,
    }
    return templates.TemplateResponse(request, "answer.html", page | standing(request, session, outbound, now, record))


def give(
    request: Request, session: Session, sarvam: Sarvam, now, who: str, record: Report | Review, decision: Decision, words: str, shown: str = ""
) -> RedirectResponse:
    """The same for the page and for the app. It calls nobody."""
    words = " ".join(words.split())
    if decision == "question" and not words:
        raise HTTPException(422, "Write the question first")
    if not may_change(session, record):
        raise HTTPException(409, "The worker has heard the answer already, or it was settled")
    if decision == "question" and not is_open(record):
        raise HTTPException(409, "This has been answered already")
    shown = shown or record.draft_id
    if shown != record.draft_id:
        raise HTTPException(409, requests.CHANGED)
    worker = session.get(Worker, record.worker_id)
    # Before anything is written, because the model takes a moment and every other call would have to wait.
    spoken = call_back.for_the_worker(sarvam, words, request.state.reader.language, worker.language)
    written = {"kind": decision, "words": words, "spoken": spoken, "who": who, "now": now}
    if isinstance(record, Review) and decision != "question":
        call_back.write(session, record, **written)
        response = review.decide(request, session, now, who, record.id, decision)
        response.headers["location"] = address(record)
        return response
    step = undo.Step(session)
    step.watch((Answer, call_back.of(record)))
    if decision != "question":
        step.watch((Report, or_(Report.id == record.id, Report.same_as == record.id)))
        settle(session, record, decision, now, who, shown)
    call_back.write(session, record, **written)
    done = {"approved": "Approved", "refused": "Refused", "question": "Asked"}[decision]
    what = f"{done} {worker.label}: {call_back.described(record)}"
    note(session, who, f"{what}. {words}" if words else what)
    session.commit()
    return undo.offer(request, step, what, address(record))


def settle(session: Session, record: Report, decision: str, now, who: str, shown: str) -> None:
    """Only if nobody else was faster, and the worker has not said something new."""
    before = record.status
    status = call_back.TOOLS_STAND_AS[decision][0] if record.topic == "tools" else decision
    changed = update(Report).where(Report.id == record.id, Report.status == before, Report.paid_at.is_(None), Report.draft_id == shown)
    if not session.exec(changed.values(status=status, decided_at=now, decided_by=who)).rowcount:
        raise HTTPException(409, "Somebody else has just changed this")
    if record.topic == "tools":
        session.exec(update(Report).where(Report.same_as == record.id).values(status=status, decided_at=now, decided_by=who))


@router.post("/{kind}/{number:int}")
def answer(
    request: Request, session: Db, sarvam: Voice, now: Now, who: Who, kind: Kind, number: int,
    decision: Annotated[Decision, Form()], words: Words = "", shown: requests.Shown = "",
):
    return give(request, session, sarvam, now, who, find(session, kind, number), decision, words, shown)


def ring(request: Request, session: Session, outbound: Outbound, now, who: str, record, background: BackgroundTasks) -> Answer:
    """Pressed by a person, for this one worker. The call goes out right after the reply, or in the morning."""
    given, worker = what_can_be_called(session, record), session.get(Worker, record.worker_id)
    if given is None:
        raise HTTPException(409, "Answer the request first")
    if reason := cannot_call(request, session, worker, outbound):
        raise HTTPException(409, REASONS[reason].rstrip("."))
    if given.id is None:
        session.add(given)
        session.flush()
    demo = request.app.state.demo
    pressed = call_back.press(session, given, now, who, "demo" if demo else "test" if outbound.test_numbers is not None else "")
    if pressed and not demo:
        background.add_task(call_back.place_calls, request.app.state.engine, outbound, now)
    return given


@router.post("/{kind}/{number:int}/call")
def call_the_worker(
    request: Request, session: Db, outbound: Phones, now: Now, who: Who, kind: Kind, number: int, background: BackgroundTasks
):
    record = find(session, kind, number)
    given = ring(request, session, outbound, now, who, record, background)
    return RedirectResponse(f"/answers/{given.id}/play" if request.app.state.demo else address(record), 303)


# The pretended call of the demo


def played(request: Request, session: Db, answer_id: int) -> Answer:
    given = session.get(Answer, answer_id)
    if not request.app.state.demo or given is None or given.mode != "demo" or not is_approved(session.get(Worker, given.worker_id)):
        raise HTTPException(404, "There is no such call")
    return given


def who_i_am(call: TaskCall | Answer, worker: Worker) -> list[tuple[str, str]]:
    """A yes on their own phone, or the ID, and somebody else who picks up."""
    me, other = SAYINGS["it_is_me"], SAYINGS["other_person"]
    first = (me["label"], me["words"][call.language]) if call.step == "name" else ("My employee ID", one_by_one(worker.number or ""))
    return [first, (other["label"], other["words"][call.language])]


@router.get("/{answer_id}/play")
def play_page(request: Request, session: Db, sarvam: Voice, answer_id: int):
    given = played(request, session, answer_id)
    worker = session.get(Worker, given.worker_id)
    lines = [line for line in given.talk if line["who"] == "line"]
    talking = given.status in call_back.RINGING or given.step == "told"
    ready = who_i_am(given, worker) if given.step in ("name", "who") else []
    if given.step == "told":
        keys = ["yes", "no"] if given.kind == "question" else ["thanks"]
        ready = [(SAYINGS[key]["label"], SAYINGS[key]["words"][given.language]) for key in keys]
    page = {
        "answer": given, "worker": worker, "ringing": given.status == "waiting", "talking": talking, "second": len(given.tries) == 1,
        "ready": ready if talking else [], "asks_pin": given.step == "pin", "back": address(call_back.about(session, given)),
        "status": call_back.STATUS[given.status], "has_pin": in_use(session, worker), "english": given.language == ENGLISH,
        "clips": speak_on_the_line(session, sarvam, lines[-1]["text"], given.language) if talking and lines and sarvam.ready else [],
    }
    return templates.TemplateResponse(request, "play.html", page)


@router.post("/{answer_id}/play")
def play(
    request: Request, session: Db, sarvam: Voice, now: Now, answer_id: int,
    act: Annotated[Literal["pick_up", "no_answer", "busy", "hang_up", "say"], Form()] = "say",
    words: Annotated[str, Form(max_length=300)] = "",
):
    """The visitor plays the worker. It takes the same way as a real call, only the phone is missing."""
    given = played(request, session, answer_id)
    if act in ("pick_up", "no_answer", "busy") and given.status == "waiting":
        call_back.start(session, given, now)
        given.status = "calling"
        given.talk = [{"who": "line", "text": call_back.greeting(session, given)}] if act == "pick_up" else []
        session.commit()
        if act != "pick_up":
            call_back.record_result(session, given, act, now)
    elif act == "hang_up" and given.step not in ("", "over"):
        call_back.record_result(session, given, "connected", now)
    elif act == "say" and given.step not in ("", "over"):
        said, was_pin = " ".join(words.split()), given.step == "pin"
        status, line = call_back.hear(session, sarvam, given, said, now)
        heard = {"who": "worker", "text": "••••" if was_pin else said or "…"}
        given.talk = [*given.talk, heard, {"who": "line", "text": line}]
        session.add(given)
        session.commit()
        if status == "done" and given.step != "told":
            call_back.record_result(session, given, "connected", now)
    return RedirectResponse(f"/answers/{given.id}/play", 303)


def latest_for(session: Session, records: list) -> dict[int, Answer]:
    """The newest answer for each request on a list."""
    return {record.id: given for record in records if (given := call_back.newest(session, record))}

