"""The guided day of the start page, a stage of its own: the supervisor gives out work, one worker answers, and the evening brings the news.

Everything it does is what the work round does. Only the visitor of the demo sees it, in their own copy of the sample site.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError, InvalidRequestError
from sqlalchemy.orm.exc import StaleDataError
from sqlmodel import Session, delete, select

from app import giving_work, inside, requests, rules, task_call
from app.answers import REASONS
from app.audit import Who
from app.auth import manager_only, not_for_guests, signed_in, staff_only
from app.deps import Db, Now, Phones, Voice, follow_up
from app.front import only_in_the_demo
from app.khabar import news_page
from app.languages import ENGLISH, HINDI
from app.models import PlanLine, Report, TaskCall, Worker
from app.plan import lines_for
from app.round_words import line, ready
from app.samples import WORK
from app.task_call import DONE, HALF, STUCK
from app.templating import templates
from app.work_round import (
    ANSWERS,
    NO_ANSWER,
    PENDING,
    STATES,
    Played,
    act_in_the_call,
    find,
    read_pending,
    save_tasks,
    the_call,
    the_round,
    understood,
)

ADDRESS, OLD_ADDRESS = "/work-round/day", "/work-round/story"
# The sentence of the supervisor in Hindi, made once with Sarvam's voice.
SOUND = "start/voice/supervisor.mp3"
router = APIRouter(prefix=ADDRESS, dependencies=[Depends(signed_in), Depends(not_for_guests), Depends(only_in_the_demo)])
moved = APIRouter(prefix=OLD_ADDRESS, dependencies=[Depends(signed_in)])

STEPS = ("Morning", "Day", "Evening")
# The visitor taps one of these. They are ready answers of the work round.
HOW_IT_WENT = [label for label, kind in ANSWERS if kind in (DONE, HALF, STUCK)]


def show(request: Request, step: int, page: dict, lines: list[dict]):
    """One step of the stage. `lines` are what works behind it."""
    is_saved = step < len(STEPS) and any(one["who"] != inside.OWN for one in lines)
    behind = {"lines": lines, "saved_on": inside.DAY if is_saved else ""}
    return templates.TemplateResponse(request, "day.html", page | {"step": step, "steps": STEPS, "address": ADDRESS, "behind": behind})


def sentence(language: str) -> str:
    return giving_work.EXAMPLES[language]


def spoken_in(language: str) -> str:
    """On the English page the supervisor speaks Hindi, and what it means stands below."""
    return HINDI if language == ENGLISH else language


def what_is_said(language: str) -> dict:
    spoken = spoken_in(language)
    return {"said": sentence(spoken), "language": spoken, "means": sentence(ENGLISH) if spoken != language else "", "sound": SOUND if spoken == HINDI else ""}


def the_two(session: Session) -> set[int]:
    names = [task["names"][ENGLISH]["worker_en"] for task in WORK["task"]]
    return {worker.id for worker in session.exec(rules.working()) if worker.name.split()[0] in names}


def clear_the_morning(session: Session, now: Now) -> None:
    """The story begins before the two have any work, also when it is played a second time."""
    for table in (TaskCall, PlanLine):
        session.exec(delete(table).where(table.worker_id.in_(the_two(session)), table.day == rules.site_day(now)))
    session.commit()


def answer_of_the_others(session: Session, now: Now, tasks: list[PlanLine]) -> None:
    """The visitor plays one worker. The others of this morning get a sample answer, so that nobody is left out of the news."""
    for task in tasks:
        worker = session.get(Worker, task.worker_id)
        if not worker.no_calls:
            session.add(TaskCall(
                worker_id=worker.id, day=task.day, text=task.text, spoken=task.spoken, language=worker.language, mode="demo", step="over", kind=task_call.BOTH,
                told=True, status="answered", state=DONE, said=ready(worker.language, DONE)["says"], said_at=now, sent_at=now, tries=[{"at": now.isoformat(), "result": "answered"}],
            ))
            task.done_at = now
            session.add(task)


@router.get("")
def morning(request: Request, session: Db, sarvam: Voice, now: Now, said: bool = False):
    language = request.state.reader.language
    if said:
        return read_back(request, session, sarvam, now, language)
    return show(request, 1, what_is_said(language), [])


def read_back(request: Request, session: Session, sarvam: Voice, now: Now, language: str):
    """The sentence of the supervisor. As always, nothing is saved before the yes."""
    two, spoken = the_two(session), spoken_in(language)
    others = {worker: line for worker, line in lines_for(session, rules.site_day(now)).items() if worker not in two}
    given = understood(session, sarvam, others, [sentence(spoken)], spoken)
    if not given["pending"]:
        raise HTTPException(409, "This needs the workers of the sample site. Go back and choose Start fresh")
    own = {task["words"][ENGLISH]: task["words"] for task in WORK["task"]}
    tasks = [{"worker": (worker := session.get(Worker, one.worker)), "task": one, "work": one.english if spoken != language else one.said, "own": own.get(one.english, {}).get(worker.language, "")} for one in given["pending"]]
    page = what_is_said(language) | {"asked": line(language, "give_confirm"), "tasks": tasks, "kept": PENDING.dump_json(given["pending"]).decode()}
    return show(request, 1, page, inside.morning(tasks[-1]["worker"].name))


@router.post("/yes", dependencies=[Depends(staff_only)])
def save(session: Db, sarvam: Voice, who: Who, now: Now, pending: Annotated[str, Form(max_length=60_000)]):
    """The yes. Then the first of the workers is called, and the visitor plays them."""
    tasks, day = read_pending(pending), rules.site_day(now)
    if not tasks:
        raise HTTPException(422, "Something in the form is not right")
    if (worker := session.get(Worker, tasks[0].worker)) and worker.no_calls:
        raise HTTPException(409, REASONS["no_calls"].rstrip("."))
    clear_the_morning(session, now)
    save_tasks(session, sarvam, who, day, tasks)
    lines = lines_for(session, day)
    task = lines[tasks[0].worker]
    address = f"{ADDRESS}/{task.id}"
    try:
        answer_of_the_others(session, now, [lines[one.worker] for one in tasks[1:]])
        task_call.press(session, task, now, who, "demo")
    except (IntegrityError, InvalidRequestError, StaleDataError):
        # A second yes at the same moment began the story again. That one counts.
        session.rollback()
        newest = lines_for(session, day).get(tasks[0].worker)
        address = f"{ADDRESS}/{newest.id}" if newest else ADDRESS
    return RedirectResponse(address, 303)


@router.get("/{line_id:int}")
def day(request: Request, session: Db, sarvam: Voice, line_id: int, call: Played):
    page = the_call(request, session, sarvam, line_id, call)
    if call.step in ("name", "who"):
        # The other ready answer is of somebody else who picks up, and ends the call.
        page["ready"] = page["ready"][:1]
        page["says_it_twice"] = call.language == request.state.reader.language
    elif call.step == "asked" and not call.danger:
        page["ready"] = [(label, words) for label, words in page["ready"] if label in HOW_IT_WENT]
    return show(request, 2, page | {"line_id": line_id, "now": the_last_words(call)}, behind_the_call(session, call, page["ringing"]))


def the_last_words(call: TaskCall) -> list[dict]:
    """The last answer of the worker and what the agent said to it. One thing at a time stands on the stage."""
    since = max((at for at, one in enumerate(call.talk or []) if one["who"] == "worker"), default=0)
    return (call.talk or [])[since:]


def behind_the_call(session: Session, call: TaskCall, is_ringing: bool) -> list[dict]:
    if is_ringing:
        others = the_two(session) - {call.worker_id}
        return inside.ringing(session.get(Worker, min(others)).name if others else "")
    return inside.answered(call.state) if call.state else inside.asking() if call.step == "asked" else [inside.step(inside.OWN, "checks who is speaking before the task is told.")]


@router.post("/{line_id:int}", dependencies=[Depends(staff_only), Depends(follow_up)])
def answer(session: Db, sarvam: Voice, now: Now, line_id: int, call: Played, act: Annotated[Literal["pick_up", "say"], Form()] = "say", words: Annotated[str, Form(max_length=300)] = ""):
    # One call tells the task and asks how far it is, as in a real round when the first one was not picked up.
    act_in_the_call(session, sarvam, now, call, act, words, late=True)
    return RedirectResponse(f"{ADDRESS}/{line_id}", 303)


@router.get("/{line_id:int}/evening")
def evening(request: Request, session: Db, outbound: Phones, now: Now, line_id: int):
    """The news of today. The answer of the visitor comes first."""
    task = find(session, line_id)
    page = news_page(request, session, outbound, now, task.day)
    if page["first_played"] is None:
        # Nothing has been answered yet.
        return RedirectResponse(f"{ADDRESS}/{line_id}", 303)
    news, yours = page["news"], page["your_request"]
    if yours:
        page["to_approve"] = session.get(Report, yours.report)
    elif is_approved(session, task):
        page["approved_for"] = session.get(Worker, task.worker_id).name.split()[0]
    return show(request, 3, page | {"line_id": line_id, "people": four_people(the_round(request, session, outbound, now, task.day)["rows"], line_id), "states": STATES}, inside.evening(len(news.spoken), not page["silent"]))


def is_approved(session: Session, task: PlanLine) -> bool:
    """The visitor has said yes to what this worker needs, after the call about this task."""
    since = session.exec(select(TaskCall.said_at).where(TaskCall.worker_id == task.worker_id, TaskCall.day == task.day)).first()
    approved = select(Report.id).where(Report.worker_id == task.worker_id, Report.status == "approved", Report.decided_at >= since)
    return since is not None and session.exec(approved).first() is not None


@router.post("/{line_id:int}/approve", dependencies=[Depends(manager_only)])
def approve(request: Request, session: Db, now: Now, who: Who, line_id: int, report: Annotated[int, Form()], shown: requests.Shown = ""):
    """The yes of the manager, the same one as under Requests."""
    asked = session.get(Report, report)
    if asked is None or asked.worker_id != find(session, line_id).worker_id:
        raise HTTPException(404, "No such request")
    requests.decide(request, session, now, who, report, "approved", shown)
    return RedirectResponse(f"{ADDRESS}/{line_id}/evening", 303)


def four_people(rows: list[dict], line_id: int) -> list[dict]:
    """The visitor, the other one of this morning, and then one who is stuck and one who did not pick up."""
    rows = sorted(rows, key=lambda row: (row["task"].id != line_id, row["state"] != DONE))
    first, others = rows[:2], rows[2:]
    picked = [next((row for row in others if row["state"] == state), None) for state in (STUCK, NO_ANSWER)]
    found = [row for row in picked if row]
    return [*first, *found, *(row for row in others if row not in found)][:4]


@router.get("/{line_id:int}/list")
def the_list(line_id: int):
    """Where the list of this step was before."""
    return RedirectResponse(f"{ADDRESS}/{line_id}/evening", 303)


@moved.get("")
@moved.get("/{rest:path}")
def the_old_address(rest: str = ""):
    return RedirectResponse(ADDRESS, 303)
