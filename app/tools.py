"""What the phone agent calls during a call. It shares its rules with the browser."""

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import rules
from app.deps import Db, Now, require_secret
from app.languages import DEFAULT, NAMES, supported
from app.models import Call, Site, Worker

router = APIRouter(prefix="/tools", dependencies=[Depends(require_secret)])

CODES = {name.lower(): code for code, name in NAMES.items()}


class CallBody(BaseModel):
    interaction_id: str = Field(min_length=1, max_length=200)
    phone: str = ""
    language_name: str = ""

    @model_validator(mode="before")
    @classmethod
    def empty_means_not_said(cls, body: Any) -> Any:
        if not isinstance(body, dict):
            return body
        return {key: value for key, value in body.items() if value not in ("", None)}


def find_call(session: Session, body: CallBody) -> Call:
    """The same interaction always gets the same call, however often it is sent."""
    call = session.get(Call, body.interaction_id)
    if call:
        return call
    phone = rules.normal_phone(body.phone) or f"hidden:{body.interaction_id}"
    worker = session.exec(select(Worker).where(Worker.phone == phone)).first()
    language = worker.language if worker else CODES.get(body.language_name.lower(), DEFAULT)
    call = Call(
        id=body.interaction_id,
        phone=phone,
        worker_id=worker.id if worker else None,
        language=supported(language),
        state="listening" if worker else "identity",
    )
    session.add(call)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        call = session.get(Call, body.interaction_id)
    return call


@router.post("/caller")
def caller(body: CallBody, session: Db, now: Now) -> dict:
    call = find_call(session, body)
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    if worker is None:
        return {
            "known": False,
            "verified": False,
            "name": "",
            "site": "",
            "language": call.language,
            "language_name": NAMES[call.language],
            "attendance_today": False,
        }
    site = session.get(Site, worker.site_id) if worker.site_id else None
    return {
        "known": True,
        "verified": worker.verified,
        "name": worker.name,
        "site": site.name if site else worker.stated_site,
        "language": call.language,
        "language_name": NAMES[call.language],
        "attendance_today": rules.find_attendance(session, worker.id, now.date()) is not None,
    }
