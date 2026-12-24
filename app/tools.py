"""What the phone agent calls during a call. It shares its rules with the browser."""

from datetime import datetime
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import alerting, rules
from app.conversation import Conversation, greet
from app.deps import Db, Now, follow_up, require_secret
from app.languages import DEFAULT, NAMES, say, supported
from app.models import Call, EmergencyCall, Site, Turn, Worker, utc_now
from app.topics import SHAPES, DayWord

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


class IdentityBody(CallBody):
    name: str = ""
    site: str = ""


class NoteBody(CallBody):
    summary: str = Field(default="", max_length=600)
    summary_en: str = Field(default="", max_length=600)


class SafetyBody(NoteBody):
    # Treated as danger unless the agent clearly says it is not.
    danger: bool = True


class AttendanceBody(CallBody):
    day: Literal["today", "earlier_day"] = "today"
    part: Literal["full", "half", "not_said"] = "not_said"
    overtime_said: bool = False
    overtime_hours: int = 0
    overtime_minutes: int = 0


class EquipmentBody(NoteBody):
    item: str = Field(default="", max_length=80)
    count: int = 0


class WorkUpdateBody(NoteBody):
    # Kept as an open issue unless the agent clearly says the work is going on.
    blocked: bool = True


class AdvanceBody(NoteBody):
    amount_rupees: int = 0


class LeaveBody(NoteBody):
    first_day: DayWord = "not_said"
    first_date: int = 0
    first_month: int = 0
    last_day: DayWord = "not_said"
    last_date: int = 0
    last_month: int = 0
    number_of_days: int = 0


class ConfirmBody(CallBody):
    draft_id: str = Field(min_length=1)
    answer: Literal["yes", "no"]


class AlertAnswerBody(BaseModel):
    emergency_call_id: str
    answer: Literal["safe", "needs_help"]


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
        source="phone",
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
            "greeting": greet(session, call, None),
        }
    site = session.get(Site, worker.site_id) if worker.site_id else None
    greeting = greet(session, call, worker)
    session.commit()
    return {
        "known": True,
        "verified": worker.verified,
        "name": worker.name,
        "site": site.name if site else worker.stated_site,
        "language": call.language,
        "language_name": NAMES[call.language],
        "attendance_today": rules.find_attendance(session, worker.id, now.date()) is not None,
        "greeting": greeting,
    }


def answer(status: str, say: str, draft_id: str = "") -> dict:
    return {"status": status, "say": say, "draft_id": draft_id}


def draft_id_for(call: Call, topic: str, fields: dict) -> str:
    """The same request in the same call always gets the same id."""
    return str(uuid5(NAMESPACE_URL, repr((call.id, topic, sorted(fields.items())))))


def talk(session: Session, call: Call, now: datetime) -> Conversation:
    return Conversation(session, None, call, Turn(id="", call_id=call.id), now)


def prepare(session: Session, now: datetime, topic: str, body: CallBody, danger: bool = False) -> dict:
    """Reads a request back. Nothing is saved until /tools/confirm."""
    call = find_call(session, body)
    conversation = talk(session, call, now)
    if call.worker_id is None:
        return answer("ask", conversation.say("ask_identity"))

    details = body.model_dump(exclude=set(CallBody.model_fields))
    if topic == "attendance":
        existing = rules.find_attendance(session, call.worker_id, now.date())
        details["replaces"] = str(existing.updated_at) if existing else ""
    draft_id = draft_id_for(call, topic, details)
    saved = session.get(Turn, draft_id)
    if saved:
        return answer("saved", saved.reply, draft_id)
    if call.state == "ended":
        return answer("not_saved", conversation.say("dropped"))

    said = details.get("summary") or details.get("summary_en") or topic
    shape = None
    if topic in SHAPES:
        shape = SHAPES[topic](**{key: details[key] for key in SHAPES[topic].model_fields})
    if call.draft and call.draft["topic"] != topic:
        call.misses = 0
    say = conversation.fill_shape(topic, shape, [said], draft_id, danger)
    session.add(call)
    session.commit()
    if call.state == "confirming":
        return answer("confirm", say, draft_id)
    return answer("ask" if call.state == "clarifying" else "not_saved", say)


@router.post("/identity")
def identity(body: IdentityBody, session: Db, now: Now) -> dict:
    call = find_call(session, body)
    conversation = talk(session, call, now)
    if call.worker_id:
        return answer("saved", conversation.say("anything_else"))
    if call.state == "ended":
        return answer("not_saved", conversation.say("dropped"))
    name, site = body.name.strip()[:80], body.site.strip()[:80]
    if not name or not site:
        return answer("ask", conversation.say("ask_identity"))
    say = conversation.read_identity_back([name, site], name, site)
    session.add(call)
    session.commit()
    return answer("confirm", say, call.draft["id"])


@router.post("/attendance")
def attendance(body: AttendanceBody, session: Db, now: Now) -> dict:
    if body.overtime_hours or body.overtime_minutes:
        body.overtime_said = True
    return prepare(session, now, "attendance", body)


@router.post("/wages")
def wages(body: NoteBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "wages", body)


@router.post("/advance")
def advance(body: AdvanceBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "advance", body)


@router.post("/leave")
def leave(body: LeaveBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "leave", body)


@router.post("/safety", dependencies=[Depends(follow_up)])
def safety(body: SafetyBody, session: Db, now: Now) -> dict:
    call = find_call(session, body)
    if body.danger:
        said = body.summary or body.summary_en or "Danger, no details given"
        alert_id = draft_id_for(call, "danger", {"said": said})
        rules.raise_alert(session, alert_id, call.phone, call.worker_id, said)
    result = prepare(session, now, "safety", body, body.danger)
    if body.danger:
        result["say"] = f"{talk(session, call, now).say('danger')} {result['say']}"
    return result


@router.post("/equipment")
def equipment(body: EquipmentBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "tools", body)


@router.post("/work-update")
def work_update(body: WorkUpdateBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "work_update", body)


@router.post("/todays-work")
def todays_work(body: CallBody, session: Db, now: Now) -> dict:
    call = find_call(session, body)
    conversation = talk(session, call, now)
    if conversation.worker is None:
        return answer("ask", conversation.say("ask_identity"))
    return answer("done", conversation.todays_work())


@router.post("/confirm", dependencies=[Depends(follow_up)])
def confirm(body: ConfirmBody, session: Db, now: Now) -> dict:
    """Saves the read-back draft after a yes. Sending it again repeats the first answer."""
    call = find_call(session, body)
    conversation = talk(session, call, now)
    saved = session.get(Turn, body.draft_id)
    if saved and saved.call_id == call.id:
        return answer("saved", saved.reply, body.draft_id)
    if call.draft is None or call.draft["id"] != body.draft_id or call.state != "confirming":
        return answer("not_saved", conversation.say("dropped"))
    if body.answer == "no":
        say = conversation.drop()
        session.add(call)
        session.commit()
        return answer("not_saved", say)
    say = conversation.save()
    session.exec(
        insert(Turn)
        .values(
            id=body.draft_id,
            call_id=call.id,
            said="",
            reply=say,
            alerted=False,
            done=True,
            started_at=utc_now(),
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    session.add(call)
    session.commit()
    return answer("saved", say, body.draft_id)


@router.post("/alert-answer")
def alert_answer(body: AlertAnswerBody, session: Db) -> dict:
    """What a worker says during an emergency call."""
    call = session.get(EmergencyCall, body.emergency_call_id)
    if call is None:
        raise HTTPException(404, "No such emergency call")
    alerting.record_answer(session, call, body.answer)
    return answer("saved", say(call.language, f"alert_{call.answer}"))
