"""When a worker leaves the site, and when they ask for their details to be removed."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import RedirectResponse
from sqlmodel import Session, delete, func, or_, select, update

from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.deps import Db, Now
from app.models import Alert, Call, CallEnd, Change, PlanLine, Report, Review, Turn, Worker
from app.workers import Found

router = APIRouter(prefix="/workers", dependencies=[Depends(signed_in)])

REMOVED = "Removed worker"


@router.post("/{worker_id}/left", dependencies=[Depends(manager_only)])
def left(session: Db, now: Now, who: Who, worker: Found, back: Annotated[bool, Form()] = False):
    """Someone who left keeps their history and what they are owed, and is never called or planned for."""
    today = now.date()
    worker.left_on = None if back else today
    session.add(worker)
    if not back:
        ahead = (PlanLine.worker_id == worker.id, PlanLine.day >= today, PlanLine.done_at.is_(None))
        session.exec(delete(PlanLine).where(*ahead))
    note(session, who, f"{worker.label} {'came back to' if back else 'left'} the site")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


@router.post("/{worker_id}/erase", dependencies=[Depends(manager_only)])
def erase(session: Db, who: Who, worker: Found):
    """Removes who they are and what they said. Days, wages and payments stay, without a name."""
    if worker.left_on is None:
        raise HTTPException(409, "Mark the worker as left first")
    remove_words(session, worker)
    known_as, name = worker.label, worker.name
    worker.name, worker.phone = REMOVED, f"removed:{worker.id}"
    worker.home_state = worker.stated_site = ""
    worker.verified = worker.agreed_to_calls = False
    session.add(worker)
    for old, new in ((known_as, worker.label), (name, REMOVED)):
        changes = update(Change).where(Change.what.contains(old, autoescape=True))
        if old == name and has_namesake(session, worker, name):
            continue
        session.exec(changes.values(what=func.replace(Change.what, old, new)))
    note(session, who, f"Removed the details of worker ID {worker.number}")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


def has_namesake(session: Session, worker: Worker, name: str) -> bool:
    return bool(session.exec(select(Worker.id).where(Worker.name == name, Worker.id != worker.id)).first())


def remove_words(session: Session, worker: Worker) -> None:
    calls = select(Call.id).where(Call.worker_id == worker.id)
    session.exec(update(Turn).where(Turn.call_id.in_(calls)).values(said="", reply="", record=None))
    session.exec(update(CallEnd).where(CallEnd.call_id.in_(calls)).values(transcript=[]))
    session.exec(
        update(Report)
        .where(Report.worker_id == worker.id)
        .values(said="", summary=REMOVED, summary_en=REMOVED, unproven_phone="")
    )
    session.exec(update(Alert).where(Alert.worker_id == worker.id).values(said=REMOVED, phone=""))
    session.exec(delete(Review).where(or_(Review.worker_id == worker.id, Review.reporter_id == worker.id)))
    session.exec(update(Call).where(Call.worker_id == worker.id).values(phone="", draft=None, waiting=[]))
