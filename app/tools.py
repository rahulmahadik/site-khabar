"""What the phone agent calls during a call. It shares its rules with the browser."""

import logging
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, BeforeValidator, Field, model_validator
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import alerting, identity, pins, records, rules
from app.conversation import Conversation, greet, open_call
from app.deps import Db, Now, follow_up, require_secret
from app.languages import DEFAULT, NAMES, say
from app.models import Call, EmergencyCall, Site, Turn, Worker, utc_now
from app.spoken_numbers import digit_runs
from app.topics import SHAPES, DayWord, IdentityShape, PartOfDay

log = logging.getLogger(__name__)

CODES = {name.lower(): code for code, name in NAMES.items()}


class AlwaysAnswers(APIRoute):
    """If the app itself fails, the agent still gets a line to say, and it never claims anything was saved."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def answered(request: Request):
            try:
                return await handle(request)
            except (HTTPException, RequestValidationError):
                raise
            except Exception:
                log.exception("%s failed", request.url.path)
                spoken = str((await request.json()).get("language_name", "")).lower()
                line = say(CODES.get(spoken, DEFAULT), "try_again")
                return JSONResponse(answer("failed", line) | {"greeting": line})

        return answered


router = APIRouter(prefix="/tools", dependencies=[Depends(require_secret)], route_class=AlwaysAnswers)


def id_as_text(given: Any) -> str:
    """An agent may send 1001, 1001.0 or "1001", and 8 for eight o'clock."""
    return str(int(given)) if isinstance(given, float) else str(given)


def pin_as_text(given: Any) -> str:
    """A number loses its first zeros on the way."""
    return f"{int(given):0{pins.LENGTH}d}" if isinstance(given, int | float) else str(given)


SpokenId = Annotated[str, BeforeValidator(id_as_text)]
SpokenTime = Annotated[str, BeforeValidator(id_as_text)]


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
    name_en: str = ""
    site: str = ""
    employee_id: SpokenId = ""


class TopicBody(CallBody):
    # Filled only when the caller is speaking for another worker.
    for_employee_id: SpokenId = ""
    for_another_worker: bool = False


class PinBody(CallBody):
    pin: Annotated[str, BeforeValidator(pin_as_text)] = ""


class NoteBody(TopicBody):
    summary: str = Field(default="", max_length=600)
    summary_en: str = Field(default="", max_length=600)


class SafetyBody(NoteBody):
    # Treated as danger unless the agent clearly says it is not.
    danger: bool = True


class AttendanceBody(TopicBody):
    day: Literal["today", "yesterday", "earlier_day"] = "today"
    part: Literal["full", "half", "not_said"] = "not_said"
    overtime_said: bool = False
    overtime_hours: int = 0
    overtime_minutes: int = 0


class TimesBody(TopicBody):
    day: Literal["today", "yesterday", "earlier_day"] = "today"
    came: SpokenTime = ""
    came_part: PartOfDay = "not_said"
    left: SpokenTime = ""
    left_part: PartOfDay = "not_said"


class TransportBody(TopicBody):
    way: Literal["not_said", "to_site", "from_site"] = "not_said"
    status: Literal["not_said", "picked_up", "waiting", "missed", "late", "dropped"] = "not_said"
    at: SpokenTime = ""
    at_part: PartOfDay = "not_said"


class EquipmentBody(NoteBody):
    item: str = Field(default="", max_length=80)
    count: int = 0


class MaterialBody(NoteBody):
    material: str = Field(default="", max_length=60)
    quantity: float = 0
    unit: str = Field(default="", max_length=20)


class WorkUpdateBody(NoteBody):
    # Kept as an open issue unless the agent clearly says the work is going on.
    blocked: bool = True
    # True only when the caller says the task they were given today is finished.
    finished_task: bool = False


class CancelBody(CallBody):
    what: Literal[
        "not_said", "attendance", "times", "transport", "advance", "leave", "material", "equipment", "work_update",
        "safety", "wages",
    ] = "not_said"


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


def find_call(session: Session, body: CallBody, now: datetime) -> Call:
    """The same interaction always gets the same call, however often it is sent."""
    call = session.get(Call, body.interaction_id)
    if call:
        return call
    phone = rules.normal_phone(body.phone) or f"hidden:{body.interaction_id}"
    language = CODES.get(body.language_name.lower(), DEFAULT)
    call = open_call(session, phone, language, id=body.interaction_id, source="phone", created_at=now)
    session.add(call)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        call = session.get(Call, body.interaction_id)
    return call


@router.post("/caller")
def caller(body: CallBody, session: Db, now: Now) -> dict:
    call = find_call(session, body, now)
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    if worker is None:
        return {
            "known": False,
            "verified": False,
            "employee_id": "",
            "name": "",
            "site": "",
            "language": call.language,
            "language_name": NAMES[call.language],
            "attendance_today": False,
            "draft_id": "",
            "greeting": greet(session, call, None, now),
        }
    site = session.get(Site, worker.site_id) if worker.site_id else None
    greeting = greet(session, call, worker, now)
    day = talk(session, call, now).shift_day
    session.commit()
    return {
        "known": True,
        "verified": worker.verified,
        "employee_id": str(worker.number or ""),
        "name": worker.name,
        "site": site.name if site else worker.stated_site,
        "language": call.language,
        "language_name": NAMES[call.language],
        "attendance_today": rules.find_attendance(session, worker.id, day) is not None,
        "draft_id": waiting_for_yes(call),
        "greeting": greeting,
    }


def waiting_for_yes(call: Call) -> str:
    return call.draft["id"] if call.draft and call.state == "confirming" else ""


def answer(status: str, say: str, draft_id: str = "", next_draft_id: str = "") -> dict:
    """The next draft is one from an earlier call, read back in the same breath."""
    return {"status": status, "say": say, "draft_id": draft_id, "next_draft_id": next_draft_id}


def after_yes(call: Call) -> str:
    """A caller who has just been named may still have to give their PIN."""
    return "pin" if call.state == "pin" else "saved"


def draft_id_for(call: Call, topic: str, fields: dict) -> str:
    """The same request in the same call always gets the same id."""
    return str(uuid5(NAMESPACE_URL, repr((call.id, topic, sorted(fields.items())))))


def cancelled_in(session: Session, call: Call) -> int:
    turns = session.exec(select(Turn).where(Turn.call_id == call.id, Turn.done))
    return sum(turn.record is not None and turn.record["topic"] == "cancel" for turn in turns)


def talk(session: Session, call: Call, now: datetime) -> Conversation:
    return Conversation(session, None, call, Turn(id="", call_id=call.id), now)


def who_is_it(session: Session, call: Call, conversation: Conversation) -> dict:
    """Asks an unknown caller who they are, or for a message once that has failed."""
    if call.state == "message":
        return answer("message", conversation.say("ask_message"))
    return answer("ask", greet(session, call, None, conversation.now))


def prepare(session: Session, now: datetime, topic: str, body: CallBody, danger: bool = False) -> dict:
    """Reads a request back. Nothing is saved until /tools/confirm."""
    call = find_call(session, body, now)
    conversation = talk(session, call, now)
    if call.worker_id is None:
        return who_is_it(session, call, conversation)
    about = None
    if isinstance(body, TopicBody) and (body.for_another_worker or body.for_employee_id):
        other = identity.coworker(session, conversation.worker, body.for_employee_id)
        if other is None:
            return answer("ask", conversation.say("ask_other_id"))
        about = other.id if other.id != call.worker_id else None

    details = body.model_dump(exclude=set(TopicBody.model_fields)) | {"about": about}
    if topic in ("attendance", "times", "transport", "cancel") and about is None:
        details["replaces"] = conversation.version(topic)
    taken_back = cancelled_in(session, call)
    if taken_back:
        # Said again after a cancel, the same words are a new report and not the one saved before.
        details["after"] = taken_back
    draft_id = draft_id_for(call, topic, details)
    earlier = conversation.earlier_today(topic) if about is None else None
    if earlier and earlier.draft_id != draft_id:
        # The same words mean something new once an earlier request has been changed.
        draft_id = draft_id_for(call, topic, details | {"replaces": earlier.draft_id})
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
    say = conversation.fill_shape(topic, shape, [said], draft_id, danger, about)
    session.add(call)
    session.commit()
    if call.state == "confirming":
        return answer("confirm", say, draft_id)
    if conversation.refused == "already_saved":
        return answer("saved", say)
    return answer("ask" if call.state == "clarifying" else "not_saved", say)


@router.post("/identity")
def settle_identity(body: IdentityBody, session: Db, now: Now) -> dict:
    """Reads back a name and employee ID, or asks for what would settle who is calling."""
    call = find_call(session, body, now)
    conversation = talk(session, call, now)
    if call.worker_id:
        return answer("saved", conversation.say("anything_else"))
    if call.state == "ended":
        return answer("not_saved", conversation.say("dropped"))
    if call.state == "message":
        return who_is_it(session, call, conversation)
    shape = IdentityShape(
        name=body.name, name_en=body.name_en, site=body.site, employee_id=body.employee_id
    )
    say = conversation.identify(shape, [body.name or body.employee_id])
    session.add(call)
    session.commit()
    if call.state == "confirming":
        return answer("confirm", say, call.draft["id"])
    return answer("message" if call.state == "message" else "ask", say)


@router.post("/pin")
def check_pin(body: PinBody, session: Db, now: Now) -> dict:
    """Checks the PIN of a caller on another phone. It never settles pay."""
    call = find_call(session, body, now)
    conversation = talk(session, call, now)
    if call.state != "pin":
        return answer("done", conversation.say("anything_else"))
    given = "".join(digit_runs(body.pin))
    say = conversation.check_pin(given) if len(given) == pins.LENGTH else conversation.say("ask_pin")
    session.add(call)
    session.commit()
    return answer("pin" if call.state == "pin" else "done", say, next_draft_id=waiting_for_yes(call))


@router.post("/message")
def message(body: NoteBody, session: Db, now: Now) -> dict:
    """Keeps the words of a caller nobody could place, for a supervisor to assign."""
    call = find_call(session, body, now)
    conversation = talk(session, call, now)
    draft_id = draft_id_for(call, "message", {"summary": body.summary or body.summary_en})
    saved = session.get(Turn, draft_id)
    if saved:
        return answer("saved", saved.reply, draft_id)
    if call.worker_id or call.state not in ("message", "confirming"):
        return answer("not_saved", conversation.say("dropped"))
    if not (body.summary or body.summary_en):
        return answer("message", conversation.say("ask_message"))
    note = SHAPES["safety"](summary=body.summary or body.summary_en, summary_en=body.summary_en)
    say = conversation.fill_shape("message", note, [body.summary or body.summary_en], draft_id, False)
    session.add(call)
    session.commit()
    return answer("confirm", say, draft_id)


@router.post("/attendance")
def attendance(body: AttendanceBody, session: Db, now: Now) -> dict:
    if body.overtime_hours or body.overtime_minutes:
        body.overtime_said = True
    return prepare(session, now, "attendance", body)


@router.post("/times")
def times(body: TimesBody, session: Db, now: Now) -> dict:
    """When the worker came and left, as they say it. Code works out the rest."""
    return prepare(session, now, "times", body)


@router.post("/transport")
def transport(body: TransportBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "transport", body)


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
    call = find_call(session, body, now)
    unknown = call.worker_id is None
    if body.danger or unknown:
        said = body.summary or body.summary_en or "Danger, no details given"
        alert_id = draft_id_for(call, "danger", {"said": said})
        records.raise_alert(session, alert_id, call.phone, talk(session, call, now).phone_owner_id, said)
    result = prepare(session, now, "safety", body, body.danger)
    if body.danger or unknown:
        result["say"] = f"{talk(session, call, now).say('danger')} {result['say']}"
    return result


@router.post("/equipment")
def equipment(body: EquipmentBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "tools", body)


@router.post("/material")
def material(body: MaterialBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "material", body)


@router.post("/work-update")
def work_update(body: WorkUpdateBody, session: Db, now: Now) -> dict:
    return prepare(session, now, "work_update", body)


@router.post("/cancel")
def cancel(body: CancelBody, session: Db, now: Now) -> dict:
    """Takes back something the caller reported today. What is settled already goes to a supervisor."""
    if body.what == "equipment":
        body.what = "tools"
    return prepare(session, now, "cancel", body)


@router.post("/todays-work")
def todays_work(body: CallBody, session: Db, now: Now) -> dict:
    call = find_call(session, body, now)
    conversation = talk(session, call, now)
    if conversation.worker is None:
        return who_is_it(session, call, conversation)
    return answer("done", conversation.todays_work())


@router.post("/confirm", dependencies=[Depends(follow_up)])
def confirm(body: ConfirmBody, session: Db, now: Now) -> dict:
    """Saves the read-back draft after a yes. Sending it again repeats the first answer."""
    call = find_call(session, body, now)
    conversation = talk(session, call, now)
    saved = session.get(Turn, body.draft_id)
    if saved and saved.call_id == call.id:
        return answer(after_yes(call), saved.reply, body.draft_id, waiting_for_yes(call))
    if call.draft is None or call.draft["id"] != body.draft_id or call.state != "confirming":
        return answer("not_saved", conversation.say("dropped"))
    if body.answer == "no":
        say = conversation.drop()
        session.add(call)
        session.commit()
        return answer("not_saved", say)
    record = {"topic": call.draft["topic"], "shown": call.draft.get("shown", {})}
    say = conversation.save()
    session.exec(
        insert(Turn)
        .values(
            id=body.draft_id,
            call_id=call.id,
            said="",
            reply=say,
            record=record,
            alerted=False,
            done=True,
            started_at=utc_now(),
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    session.add(call)
    session.commit()
    return answer(after_yes(call), say, body.draft_id, waiting_for_yes(call))


@router.post("/alert-answer")
def alert_answer(body: AlertAnswerBody, session: Db) -> dict:
    call = session.get(EmergencyCall, body.emergency_call_id)
    if call is None:
        raise HTTPException(404, "No such emergency call")
    alerting.record_answer(session, call, body.answer)
    return answer("saved", say(call.language, f"alert_{call.answer}"))
