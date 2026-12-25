"""Phone numbers the manager has blocked. A number is picked from a record, so it is never typed or shown."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.callers import is_approved, is_blocked
from app.deps import Db
from app.identity import with_phone
from app.models import Alert, Blocked, Call, Review, Visit
from app.rules import mask_phone
from app.templating import templates

router = APIRouter(prefix="/blocked", dependencies=[Depends(signed_in), Depends(manager_only)])

SEEN_IN = {"call": Call, "report": Review, "danger": Alert, "visit": Visit}
SeenIn = Literal["call", "report", "danger", "visit"]


def phone_in(session: Session, seen_in: str, record_id: str) -> str:
    """The number a record came from. Callers who hide theirs have none, and cannot be blocked together."""
    table = SEEN_IN[seen_in]
    if table is not Call and not record_id.isdecimal():
        raise HTTPException(404, "No such record")
    record = session.get(table, record_id if table is Call else int(record_id))
    if record is None:
        raise HTTPException(404, "No such record")
    if not record.phone.startswith("+"):
        raise HTTPException(409, "This caller hides their number, so it cannot be blocked")
    return record.phone


@router.get("/new")
def ask_first(request: Request, session: Db, seen_in: SeenIn, record: str):
    phone = phone_in(session, seen_in, record)
    page = {
        "phone": phone,
        "seen_in": seen_in,
        "record": record,
        "owners": [worker for worker in with_phone(session, phone) if is_approved(worker)],
        "already": is_blocked(session, phone),
    }
    return templates.TemplateResponse(request, "block.html", page)


@router.post("")
def block(
    session: Db,
    who: Who,
    seen_in: Annotated[SeenIn, Form()],
    record: Annotated[str, Form()],
    is_a_worker: Annotated[bool, Form()] = False,
):
    phone = phone_in(session, seen_in, record)
    if any(is_approved(worker) for worker in with_phone(session, phone)) and not is_a_worker:
        raise HTTPException(422, "This is a worker's own number. Tick the box if you still want to block it")
    if not is_blocked(session, phone):
        session.add(Blocked(phone=phone, blocked_by=who))
        note(session, who, f"Blocked the number {mask_phone(phone)}")
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
    return RedirectResponse("/settings#blocked", 303)


@router.post("/{blocked_id}/remove")
def unblock(session: Db, who: Who, blocked_id: int):
    blocked = session.get(Blocked, blocked_id)
    if blocked:
        note(session, who, f"Unblocked the number {mask_phone(blocked.phone)}")
        session.delete(blocked)
        session.commit()
    return RedirectResponse("/settings#blocked", 303)


def everyone_blocked(session: Session) -> list[Blocked]:
    return list(session.exec(select(Blocked).order_by(Blocked.id.desc())))
