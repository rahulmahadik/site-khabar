"""Who does what, and where. Workers hear their line when they ask for today's work."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from app import rules
from app.attendance import on_leave
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.call_back import with_the_same_numbers
from app.db import write_alone
from app.deps import Db, Now, Voice
from app.forms import Given
from app.models import PlanLine, Worker
from app.sarvam import Sarvam, SarvamUnavailable
from app.templating import templates

router = APIRouter(prefix="/plan", dependencies=[Depends(signed_in)])

MAX_WORK = 200


def lines_for(session: Session, day: date) -> dict[int, PlanLine]:
    return {line.worker_id: line for line in session.exec(select(PlanLine).where(PlanLine.day == day))}


def in_their_language(sarvam: Sarvam, text: str, language: str) -> str:
    try:
        return with_the_same_numbers(sarvam.translate(text, "en-IN", language), text)
    except SarvamUnavailable:
        return ""


def write_line(session: Session, worker: Worker, day: date, text: str, spoken: str, line: PlanLine | None) -> None:
    """A new text is a new task, so it is open again."""
    if line is None or line.text != text:
        line = line or PlanLine(worker_id=worker.id, day=day, text=text)
        line.text, line.done_at, line.done_in_call = text, None, None
    line.spoken = spoken
    session.add(line)


def note_change(session: Session, who: str, day: date, changed: int) -> None:
    note(session, who, f"Changed the plan for {day:%d %b}, {changed} {'line' if changed == 1 else 'lines'}")


@router.get("")
def plan_page(request: Request, session: Db, now: Now, day: date | None = None):
    today = now.date()
    day = day or today
    lines = lines_for(session, day)
    page = {
        "workers": session.exec(rules.working().order_by(Worker.name)).all(),
        "lines": lines,
        "done": sum(line.done_at is not None for line in lines.values()),
        "earlier": lines_for(session, day - timedelta(days=1)),
        "away": on_leave(session, day),
        "day": day,
        "days": [(today, "Today"), (today + timedelta(days=1), "Tomorrow")],
    }
    return templates.TemplateResponse(request, "plan.html", page)


@router.post("", dependencies=[Depends(staff_only)])
def save(session: Db, sarvam: Voice, now: Now, who: Who, given: Given, day: date | None = None):
    """Only lines that changed are translated again."""
    day = day or now.date()
    lines, texts = lines_for(session, day), {}
    for worker in session.exec(rules.working()).all():
        field = f"work-{worker.id}"
        # A page opened before this worker was added says nothing about them.
        if field not in given:
            continue
        text = str(given[field]).strip()[:MAX_WORK]
        line = lines.get(worker.id)
        if text == (line.text if line else "") and not (line and not line.spoken):
            continue
        texts[worker.id] = text, in_their_language(sarvam, text, worker.language) if text else ""
    # The translation takes a moment, so the plan is read again before it is written.
    write_alone(session)
    lines = lines_for(session, day)
    for number, (text, spoken) in texts.items():
        if text:
            write_line(session, session.get(Worker, number), day, text, spoken, lines.get(number))
        elif number in lines:
            session.delete(lines[number])
    if texts:
        note_change(session, who, day, len(texts))
    session.commit()
    return RedirectResponse(f"/plan?day={day}", 303)


@router.post("/{line_id}/done", dependencies=[Depends(staff_only)])
def set_done(session: Db, now: Now, who: Who, line_id: int, done: Annotated[bool, Form()]):
    """The supervisor can also tick a task off, or open it again after a look."""
    line = session.get(PlanLine, line_id)
    if line is None:
        raise HTTPException(404, "No such task")
    if done != (line.done_at is not None):
        line.done_at, line.done_in_call = (now, None) if done else (None, None)
        session.add(line)
        worker = session.get(Worker, line.worker_id)
        note(session, who, f"{'Finished' if done else 'Opened again'}: {line.text}, for {worker.label}")
        session.commit()
    return RedirectResponse(f"/plan?day={line.day}", 303)
