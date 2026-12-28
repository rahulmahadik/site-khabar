"""The work round: who has which task today, how far it is in their own words, and one box to give work by speaking."""

from collections.abc import Callable, Collection
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlmodel import Session, select

from app import call_back, giving_work, rules, task_call
from app.answers import REASONS, who_i_am
from app.attendance import on_leave
from app.audit import Who
from app.auth import not_for_guests, signed_in, staff_only
from app.budget import LimitReached
from app.callers import is_approved
from app.config import SITE_TIMEZONE
from app.db import write_alone
from app.deps import Db, Now, Phones, Voice, follow_up
from app.forms import read_parts
from app.giving_work import MAX_WORK, Task
from app.hours import clock
from app.languages import ENGLISH, HINDI, language_of, supported
from app.missing import needed_for
from app.models import PlanLine, Report, TaskCall, Worker
from app.outbound import Outbound
from app.pins import in_use
from app.plan import in_their_language, lines_for, note_change, write_line
from app.round_words import CEMENT, english_of, hindi_of, line, ready
from app.same_line import in_other_words
from app.samples import SAYINGS
from app.sarvam import Heard, Sarvam, SarvamUnavailable, hear_parts
from app.site_words import plain_no, plain_yes
from app.task_call import DONE, HALF, NOT_STARTED, STUCK, TO_CHECK, material_word
from app.templating import templates
from app.topics import in_order
from app.voice import speak, speak_on_the_line

router = APIRouter(prefix="/work-round", dependencies=[Depends(signed_in), Depends(not_for_guests)])

NO_ANSWER, TICKED, OPEN = "no_answer", "ticked", "open"
# In the order of the list: what needs a person comes first.
STATES = {
    STUCK: ("Stuck", "bad"), TO_CHECK: ("To check", "wait"), NO_ANSWER: ("No answer", "bad"), NOT_STARTED: ("Not started", "wait"),
    HALF: ("Half done", "wait"), OPEN: ("Not asked yet", "off"), TICKED: ("Ticked by the supervisor", "off"), DONE: ("Done", "good"),
}
COUNTED = (DONE, HALF, STUCK, NOT_STARTED, NO_ANSWER)
# The answers that the demo offers, with their labels.
ANSWERS = [("Done", DONE), ("Half done, cement ran out", HALF), ("Stuck", STUCK), ("A danger", "danger"), ("Do not call me", "no_calls")]
LABEL_IS_ENOUGH = ("My employee ID", "Yes, it is me", "Yes", "No", "Thanks")
NOT_SET_UP = "Calls for the work round are switched off."


class Pending(BaseModel):
    """A task that was read back and waits for the yes."""

    worker: int
    said: str = Field(min_length=1, max_length=MAX_WORK)
    english: str = Field(min_length=1, max_length=MAX_WORK)
    # What the plan said when it was read back.
    old: str = Field(default="", max_length=MAX_WORK)


PENDING = TypeAdapter(Annotated[list[Pending], Field(max_length=60)])


# The list


def state_of(task: PlanLine, call: TaskCall | None) -> str:
    """Done only by the worker's own words, in one of these calls or in a call of their own."""
    if task.done_at:
        # A tick has another moment than the words, also if they had said it before.
        return DONE if task.done_in_call or (call and call.state == DONE and call.said_at == task.done_at) else TICKED
    if call and call.state:
        # Somebody opened it again after a look.
        return TO_CHECK if call.state == DONE else call.state
    if call and call.kind != task_call.TELL and task_call.has_spoken(call):
        # They were asked and said something, and the talk is not over yet.
        return TO_CHECK
    return NO_ANSWER if call and len(call.tries) >= call_back.MOST_TRIES and not task_call.is_on_the_line(call) else OPEN


def own_words(session: Session, task: PlanLine, call: TaskCall | None) -> tuple[str, str, datetime | None]:
    """What they said about it, its English if there is one, and when."""
    if task.done_in_call:
        same = (Report.worker_id == task.worker_id, Report.call_id == task.done_in_call, Report.topic == "work_update")
        if report := session.exec(select(Report).where(*same).order_by(Report.id.desc())).first():
            return report.summary, report.summary_en, task.done_at
    return (call.said, english_of(call.said), call.said_at) if call and call.said else ("", "", task.done_at)


def reason_against(request: Request, session: Session, worker: Worker, outbound: Outbound) -> str:
    """Why this worker is not called, or nothing."""
    if request.app.state.demo:
        # No phone rings here, but whoever does not want calls gets none.
        return "no_calls" if worker.no_calls else "" if is_approved(worker) else "no_consent"
    return call_back.why_not(session, worker, outbound)


OVER = "Not called any more today. The calls end at 9 in the evening."


def next_call(task: PlanLine, call: TaskCall | None, reason: str, outbound: Outbound, now: datetime, is_away: bool, is_full: bool) -> str:
    """What happens next with a task of today, in one sentence."""
    if task.done_at or (call and task_call.is_on_the_line(call)) or not (task_call.may_ring(task, call) or call.status == "waiting"):
        return ""
    if reason:
        return REASONS[reason]
    is_pressed = call is not None and call.status == "waiting"
    if not outbound.goes_round or (is_away and not is_pressed):
        return "On leave, so not called." if is_away and outbound.goes_round else ""
    if is_full:
        return "Not called, the limit for today is reached."
    if is_pressed and call_back.is_over(now):
        return OVER
    if is_pressed:
        return "Will be called after 7 in the morning." if call_back.is_night(now) else "Will be called."
    return "Will be asked in the afternoon." if not call_back.is_night(now) or not task_call.is_late(now, outbound.asks_at) else ""


def can_be_called(request: Request, task: PlanLine, call: TaskCall | None, reason: str, outbound: Outbound, now: datetime) -> bool:
    """Whether the button for a call stands beside this task."""
    if reason or task.day != rules.site_day(now) or not task_call.may_ring(task, call):
        return False
    return request.app.state.demo or (outbound.goes_round and not call_back.is_over(now) and (not task_call.rests(call, now) or call.status == "not_sent"))


def is_playing(call: TaskCall | None) -> bool:
    """A call of the demo that the visitor has left. It can be gone on with."""
    return call is not None and call.mode == "demo" and (call.status == "waiting" or call.step not in ("", "over"))


def the_round(request: Request, session: Session, outbound: Outbound, now: datetime, day: date, given: Collection[int] = ()) -> dict:
    """`given` are the workers who were just given work. They come first."""
    tasks, calls, today = lines_for(session, day), task_call.calls_on(session, day), rules.site_day(now)
    away, demo, rows = on_leave(session, day), request.app.state.demo, []
    is_full = outbound.goes_round and call_back.tries_today(session, now) >= outbound.most_a_day
    for worker in session.exec(rules.working().order_by(Worker.name)).all():
        if (task := tasks.get(worker.id)) is None:
            continue
        call = calls.get((worker.id, task.text))
        said, english, when = own_words(session, task, call)
        reason = reason_against(request, session, worker, outbound)
        rows.append({
            "worker": worker, "task": task, "call": call, "state": state_of(task, call), "when": when or (call and call.sent_at),
            "words": request.state.reader.read(said, english, spoken=worker.language, known=hindi_of) if said else None, "away": worker.id in away,
            "can_call": can_be_called(request, task, call, reason, outbound, now), "playing": demo and day == today and is_playing(call),
            "next": next_call(task, call, reason, outbound, now, worker.id in away, is_full) if day == today else "",
        })
    order = list(STATES)
    rows.sort(key=lambda row: (row["worker"].id not in given, order.index(row["state"])))
    counts = {state: sum(row["state"] == state for row in rows) for state in STATES}
    return {
        "rows": rows, "states": STATES, "totals": [(STATES[state][0], counts[state]) for state in COUNTED],
        "ticked": counts[TICKED], "others": counts[TO_CHECK] + counts[OPEN], "is_today": day == today, "ended": task_call.STATUS, "day": day, "demo": demo,
        "day_zone": SITE_TIMEZONE, "days": [(today - timedelta(days=1), "Yesterday"), (today, "Today"), (today + timedelta(days=1), "Tomorrow")],
        "over": OVER if call_back.is_over(now) else "", "can_give": request.state.can_edit and day >= today, "is_on": demo or outbound.goes_round,
        "asks_at": clock(outbound.asks_at) if outbound.goes_round else "", "test_numbers": None if demo else outbound.test_numbers,
    }


@router.get("")
def round_page(request: Request, session: Db, sarvam: Voice, outbound: Phones, now: Now, day: date | None = None, saved: Annotated[list[str], Query()] = ()):
    page = the_round(request, session, outbound, now, day or rules.site_day(now), {int(one) for one in saved if one.isdecimal()})
    return templates.TemplateResponse(request, "work_round.html", page | {"was_saved": bool(saved), "ready": sarvam.ready or request.app.state.demo, "example": giving_work.EXAMPLES})


# Giving work


def read_pending(given: str) -> list[Pending]:
    if not given:
        return []
    try:
        pending = PENDING.validate_json(given)
    except ValidationError:
        pending = []
    if not pending or len({one.worker for one in pending}) < len(pending):
        raise HTTPException(422, "Something in the form is not right")
    return pending


def not_past(now: Now, day: Annotated[date | None, Form()] = None) -> date:
    today = rules.site_day(now)
    if day and day < today:
        raise HTTPException(409, "This day is over")
    return day or today


Day = Annotated[date, Depends(not_past)]


def save_tasks(session: Session, sarvam: Sarvam, who: str, day: date, pending: list[Pending]) -> None:
    """Exactly what was read back. If the plan has changed since then, nothing is saved."""

    def as_read_back() -> tuple[dict, dict]:
        lines, here = lines_for(session, day), {worker.id: worker for worker in session.exec(rules.working()).all()}
        for one in pending:
            # A second press finds what the first one has saved.
            if one.worker not in here or (lines[one.worker].text if one.worker in lines else "") not in (one.old, one.english):
                raise HTTPException(409, "The plan has changed since then. Say it once more")
        return lines, here

    here = as_read_back()[1]
    spoken = {one.worker: in_their_language(sarvam, one.english, here[one.worker].language) for one in pending}
    write_alone(session)
    lines, here = as_read_back()
    for one in pending:
        write_line(session, here[one.worker], day, one.english, spoken[one.worker], lines.get(one.worker))
    note_change(session, who, day, len(pending))
    session.commit()


@router.post("", dependencies=[Depends(staff_only)])
def save(session: Db, sarvam: Voice, who: Who, day: Day, pending: Annotated[str, Form(max_length=60_000)] = ""):
    """The yes with a tap."""
    if tasks := read_pending(pending):
        save_tasks(session, sarvam, who, day, tasks)
        return RedirectResponse(f"/work-round?{urlencode({'day': day, 'saved': [one.worker for one in tasks]}, doseq=True)}#saved", 303)
    return RedirectResponse(f"/work-round?day={day}", 303)


@router.post("/turns", dependencies=[Depends(staff_only)])
def hear(
    request: Request, session: Db, sarvam: Voice, outbound: Phones, now: Now, who: Who, day: Day,
    turn_id: Annotated[UUID, Form()],
    words: Annotated[str, Form(max_length=300)] = "",
    audio: Annotated[list[UploadFile], File()] = (),
    said: Annotated[list[str], Form()] = (),
    pending: Annotated[str, Form(max_length=60_000)] = "",
    language: Annotated[str, Form(max_length=10)] = "",
):
    """One turn of the supervisor. Nothing is saved before the yes to what was read back."""
    typed, before, waiting = " ".join(words.split()), [one[:2000] for one in said][-6:], read_pending(pending)
    page = {"before": before, "pending": waiting, "language": supported(language or ENGLISH), "day": day, "clips": [], "spoken": "", "saved": False}
    try:
        heard = Heard(typed, language_of(typed)) if typed else hear_parts(sarvam.dictate, read_parts(audio))
        if not heard.text:
            return show(request, session, page | {"silent": True})
        answer = yes_or_no(sarvam, heard.text) if waiting else ""
        if not answer:
            page["language"] = supported(heard.language)
            page["before"] = [*before, heard.text]
            page |= understood(session, sarvam, lines_for(session, day), page["before"], page["language"])
        elif answer == "no":
            page |= {"before": [], "pending": [], "spoken": line(page["language"], "give_nothing")}
        else:
            save_tasks(session, sarvam, who, day, waiting)
            page |= {"before": [], "pending": [], "saved": True, "was_saved": True, "spoken": line(page["language"], "give_saved")}
            page |= the_round(request, session, outbound, now, day, [one.worker for one in waiting])
    except LimitReached:
        raise
    except SarvamUnavailable:
        return show(request, session, page | {"failed": True})
    page["clips"] = speak(sarvam, page["spoken"], page["language"])
    return show(request, session, page)


def show(request: Request, session: Session, page: dict):
    tasks = [{"worker": session.get(Worker, one.worker), "english": one.english, "old": one.old} for one in page["pending"]]
    return templates.TemplateResponse(request, "_work_given.html", page | {"tasks": tasks, "kept": PENDING.dump_json(page["pending"]).decode()})


def understood(session: Session, sarvam: Sarvam, lines: dict[int, PlanLine], said: list[str], language: str) -> dict:
    words = in_order(said)
    given = giving_work.understand(session, giving_work.read(sarvam, words, language), words, language, lines)
    if given.question:
        return {"pending": [], "spoken": given.question}
    return {"pending": [as_pending(task, lines) for task in given.tasks], "spoken": giving_work.read_back(session, given, language)}


def as_pending(task: Task, lines: dict[int, PlanLine]) -> Pending:
    old = lines.get(task.worker.id)
    return Pending(worker=task.worker.id, said=task.said, english=task.english, old=old.text if old else "")


def yes_or_no(sarvam: Sarvam, said: str) -> Literal["yes", "no", ""]:
    """Whatever is neither is a change, and is read with the words before it."""
    if plain_yes(said) or plain_no(said):
        return "yes" if plain_yes(said) else "no"
    answers = sarvam.decide({"supervisor_said": said}, {"answer": giving_work.RIGHT_QUESTION})["answer"]
    return next((answer for answer in ("yes", "no") if answers[answer] >= call_back.SURE), "")


# A call that a person asks for


def find(session: Session, line_id: int) -> PlanLine:
    task = session.get(PlanLine, line_id)
    worker = session.get(Worker, task.worker_id) if task else None
    if worker is None or worker.left_on:
        raise HTTPException(404, "No such task")
    return task


@router.post("/{line_id:int}/call", dependencies=[Depends(staff_only)])
def call_now(request: Request, session: Db, outbound: Phones, now: Now, who: Who, line_id: int, background: BackgroundTasks):
    task, demo = find(session, line_id), request.app.state.demo
    if task.day != rules.site_day(now):
        raise HTTPException(409, "Only tasks of today are called about")
    if reason := reason_against(request, session, session.get(Worker, task.worker_id), outbound):
        raise HTTPException(409, REASONS[reason].rstrip("."))
    if not demo and not outbound.goes_round:
        raise HTTPException(409, NOT_SET_UP.rstrip("."))
    if not demo and call_back.is_over(now):
        raise HTTPException(409, OVER.rstrip("."))
    task_call.press(session, task, now, who, "demo" if demo else "test" if outbound.test_numbers is not None else "")
    if demo:
        return RedirectResponse(f"/work-round/{task.id}/play", 303)
    background.add_task(task_call.place_calls, request.app.state.engine, outbound, now)
    return RedirectResponse(f"/work-round?day={task.day}", 303)


# The played worker of the demo


def played(request: Request, session: Db, line_id: int) -> TaskCall:
    call = task_call.call_about(session, find(session, line_id))
    if not request.app.state.demo or call is None or call.mode != "demo":
        raise HTTPException(404, "There is no such call")
    return call


Played = Annotated[TaskCall, Depends(played)]


def about_the_work(call: TaskCall, *kinds: str) -> list[tuple[str, str]]:
    """What is missing in them fits the task."""
    goods = needed_for(call.text)
    return [
        (label if goods == CEMENT or kind != HALF else STATES[HALF][0], ready(call.language, kind, goods)["says"]) for label, kind in ANSWERS if kind in kinds
    ]


def ready_answers(call: TaskCall, worker: Worker) -> list[tuple[str, str]]:
    if call.step in ("name", "who"):
        return who_i_am(call, worker)
    if call.danger or call.step == "material":
        return [(SAYINGS[key]["label"], SAYINGS[key]["words"][call.language]) for key in ("yes", "no")]
    if call.step == "why":
        return about_the_work(call, STUCK)
    if call.step == "told":
        return [("Thanks", SAYINGS["thanks"]["words"][call.language]), *about_the_work(call, DONE, STUCK, "danger", "no_calls")]
    return about_the_work(call, *(kind for _, kind in ANSWERS)) if call.step == "asked" else []


def meaning_of(said: str, wanted: str) -> str:
    """What a ready answer or a plain yes or no means, in English or Hindi."""
    if written := english_of(said) if wanted == ENGLISH else hindi_of(said):
        return written
    saying = next((one for one in SAYINGS.values() if said in one["words"].values()), None) or SAYINGS.get("yes" if plain_yes(said) else "no" if plain_no(said) else "")
    return (saying["english"] if wanted == ENGLISH else saying["words"][HINDI]) if saying else ""


def in_the_language_of_the_visitor(request: Request, call: TaskCall) -> dict[str, str]:
    """What the agent and the ready answers say in this call, for somebody who does not read the language of the worker."""
    wanted, reader = request.state.reader.language, request.state.reader
    if call.language == wanted:
        return {}

    def known(value: str) -> str:
        if value == call.spoken.strip(" .।"):
            return reader.read(call.spoken, call.text, call.language).first
        return reader.line(material_word(value)[0] or value).first if value else ""

    lines = {one["text"]: in_other_words(one["text"], call.language, wanted, known) for one in call.talk if one["who"] == "line"}
    own = {one["text"]: meaning_of(one["text"], wanted) for one in call.talk if one["who"] == "worker"}
    return lines | own


def says_more(request: Request, call: TaskCall) -> Callable[[str, str], str]:
    """The meaning of a ready answer, if its label does not say it already."""
    wanted = request.state.reader.language
    return lambda label, text: "" if call.language == wanted or label in LABEL_IS_ENOUGH else meaning_of(text, wanted)


def the_call(request: Request, session: Session, sarvam: Sarvam, line_id: int, call: TaskCall) -> dict:
    worker = session.get(Worker, call.worker_id)
    lines, talking = [one["text"] for one in call.talk if one["who"] == "line"], call.step not in ("", "over")
    return {
        "call": call, "worker": worker, "meaning": in_the_language_of_the_visitor(request, call), "ringing": call.status == "waiting", "talking": talking, "second": len(call.tries) == 1,
        "ready": ready_answers(call, worker) if talking else [], "says_more": says_more(request, call), "asks_pin": call.step == "pin", "has_pin": in_use(session, worker),
        "status": task_call.STATUS[call.status], "back": f"/work-round?day={call.day}", "line_id": line_id,
        "again": task_call.may_ring(session.get(PlanLine, line_id), call) and not worker.no_calls and not talking,
        "is_on": is_playing(call), "clips": speak_on_the_line(session, sarvam, lines[-1], call.language) if lines and sarvam.ready and call.status not in ("waiting", "hung_up") else [],
    }


@router.get("/{line_id:int}/play")
def play_page(request: Request, session: Db, sarvam: Voice, line_id: int, call: Played):
    return templates.TemplateResponse(request, "task_play.html", the_call(request, session, sarvam, line_id, call))


@router.post("/{line_id:int}/play", dependencies=[Depends(staff_only), Depends(follow_up)])
def play(
    session: Db, sarvam: Voice, now: Now, line_id: int, call: Played,
    act: Annotated[Literal["pick_up", "no_answer", "busy", "hang_up", "say"], Form()] = "say",
    words: Annotated[str, Form(max_length=300)] = "",
):
    act_in_the_call(session, sarvam, now, call, act, words)
    return RedirectResponse(f"/work-round/{line_id}/play", 303)


def act_in_the_call(session: Session, sarvam: Sarvam, now: datetime, call: TaskCall, act: str, words: str, late: bool = False) -> None:
    """The visitor plays the worker. It takes the same way as a real call, only the phone is missing."""
    if act in ("pick_up", "no_answer", "busy") and call.status == "waiting":
        task_call.prepare(session, call, late)
        call_back.start(session, call, now)
        call.status = "calling"
        call.talk = [{"who": "line", "text": call_back.greeting(session, call)}] if act == "pick_up" else []
        session.commit()
        if act != "pick_up":
            task_call.record_result(session, call, act, now)
    elif act == "hang_up" and call.step not in ("", "over"):
        task_call.record_result(session, call, "connected", now)
    elif act == "say" and call.step not in ("", "over"):
        said, was_pin = " ".join(words.split()), call.step == "pin"
        _, reply = task_call.hear(session, sarvam, call, said, now)
        call.talk = [*call.talk, {"who": "worker", "text": "••••" if was_pin else said or "…"}, {"who": "line", "text": reply}]
        session.add(call)
        session.commit()
        if call.step == "over":
            task_call.record_result(session, call, "connected", now)
