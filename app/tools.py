"""What the phone agent calls during a call. It shares its rules with the browser."""

import logging
import re
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BeforeValidator, model_validator
from sqlalchemy import text as sql
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import alerting, identity, pins, records, rules
from app.agent_input import (
    AgentBody,
    Choice,
    Danger,
    Number,
    Text,
    WholeNumber,
    YesNo,
    fields_of,
    sent,
    short,
    text,
)
from app.callers import held_back
from app.conversation import Conversation, ask_who, greet, open_call
from app.deps import Db, Now, Voice, follow_up, require_secret, site_now
from app.health import ONE_CALL, PHONE
from app.languages import DEFAULT, NAMES, hello, say
from app.models import Call, EmergencyCall, Site, Turn, Worker, new_id
from app.own_words import hear
from app.phones import caller_phone
from app.sarvam import Sarvam, SarvamUnavailable, within
from app.spoken_numbers import digit_runs
from app.topics import SHAPES, WHO, DayWord, IdentityShape, PartOfDay

log = logging.getLogger(__name__)

CODES = {name.lower(): code for code, name in NAMES.items()}
# The longest a call can be set to last.
LONGEST_CALL = timedelta(hours=1)
# The agent waits ten seconds, and the answer still has to travel.
ANSWER_WITHIN = 8.5
# A danger goes on the console first and is compared later, so this is short.
COMPARE_WITHIN = 3
# How each field is asked for again. The others use one general line.
QUESTIONS = {
    "for_employee_id": "ask_other_id",
    "for_another_worker": "ask_other_id",
    "day": "ask_day",
    "part": "ask_part",
    "overtime_said": "bad_overtime",
    "overtime_hours": "bad_overtime",
    "overtime_minutes": "bad_overtime",
    "came_part": "ask_part_of_day",
    "left_part": "ask_part_of_day",
    "at_part": "ask_part_of_day",
    "way": "ask_way",
    "status": "ask_ride",
    "what": "ask_cancel",
    "amount_rupees": "ask_amount",
    "first_day": "ask_leave_start",
    "first_date": "ask_leave_start",
    "first_month": "ask_leave_start",
    "last_day": "ask_leave_length",
    "last_date": "ask_leave_length",
    "last_month": "ask_leave_length",
    "number_of_days": "ask_leave_length",
}


def language_after_failure(request: Request, fields: dict) -> str:
    """The language of the call if it can still be read, or else what the agent sent."""
    try:
        with Session(request.app.state.engine) as session:
            return session.get(Call, str(fields.get("interaction_id"))).language
    except Exception:
        return language_code(fields.get("language_name"))


def after_failure(request: Request, fields: dict, again: bool) -> dict:
    """Asks once more. If that fails too, the caller is told to call later and not to say it all again."""
    language = language_after_failure(request, fields)
    line = "danger_unsure" if request.url.path.endswith("/safety") else "app_down" if again else "try_again"
    greeting = f"{hello(language, site_now())} {say(language, 'ask_identity')}"
    start = {"known": False, "first_language": NAMES[language], "greeting": greeting}
    return answer("failed", say(language, line)) | start


class AlwaysAnswers(APIRoute):
    """If the app itself fails, the agent still gets a line to say, and it never claims anything was saved."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def answered(request: Request):
            health = request.app.state.health
            this_call = f"{ONE_CALL}{(await fields_of(request)).get('interaction_id')}"
            try:
                response = await handle(request)
            except HTTPException:
                raise
            except HeldBack as held:
                return JSONResponse(answer("done", str(held)))
            except SarvamUnavailable:
                # The app itself is fine, so the phone tools are not counted as broken.
                return JSONResponse(after_failure(request, await fields_of(request), health.failed(this_call) > 1))
            except Exception:
                log.exception("%s failed", request.url.path)
                health.failed(PHONE)
                return JSONResponse(after_failure(request, await fields_of(request), health.failed(this_call) > 1))
            health.worked(PHONE)
            health.worked(this_call)
            return response

        return answered


router = APIRouter(prefix="/tools", dependencies=[Depends(require_secret)], route_class=AlwaysAnswers)


def pin_as_text(given: Any) -> str:
    """A number loses its first zeros on the way."""
    return text(given).zfill(pins.LENGTH) if re.fullmatch(r"\d+\.0+", str(given)) or isinstance(given, int) else text(given)


class CallBody(AgentBody):
    # Sarvam leaves out what it does not know, even these three.
    interaction_id: Text = ""
    phone: Text = ""
    language_name: Text = ""

    def question(self) -> str:
        """What to ask again, if a field was not clear."""
        return next((QUESTIONS.get(name, "say_again") for name in type(self).model_fields if name in self.unclear), "")


class RequestBody(CallBody):
    # Complete, as the caller said them, in their own language.
    words: short(1500) = ""


class IdentityBody(CallBody):
    name: Text = ""
    name_en: Text = ""
    site: Text = ""
    employee_id: Text = ""


class TopicBody(CallBody):
    # Filled only when the caller is speaking for another worker.
    for_employee_id: Text = ""
    for_another_worker: YesNo = False


class PinBody(CallBody):
    pin: Annotated[str, BeforeValidator(pin_as_text)] = ""


class NoteBody(TopicBody):
    summary: short(600) = ""
    summary_en: short(600) = ""


class SafetyBody(NoteBody):
    # Treated as danger unless the agent clearly says it is not.
    danger: Danger = True


class DayBody(TopicBody):
    day: Annotated[Literal["not_said", "today", "yesterday", "earlier_day"], Choice] = "not_said"

    def question(self) -> str:
        return super().question() or ("ask_day" if self.day == "not_said" else "")


class AttendanceBody(DayBody):
    part: Annotated[Literal["full", "half", "not_said"], Choice] = "not_said"
    overtime_said: YesNo = False
    overtime_hours: Number = 0
    overtime_minutes: WholeNumber = 0

    @model_validator(mode="after")
    def settle_overtime(self):
        """2.5 hours is 2 hours and 30 minutes. Overtime without a number is asked about, not taken as none."""
        told = {"overtime_hours", "overtime_minutes"} & self.model_fields_set
        rest = round(self.overtime_hours % 1 * 60)
        if (self.overtime_said and not told) or (rest and self.overtime_minutes):
            self.unclear.add("overtime_hours")
        self.overtime_said = self.overtime_said or bool(self.overtime_hours or self.overtime_minutes)
        self.overtime_hours, self.overtime_minutes = int(self.overtime_hours), rest or self.overtime_minutes
        return self


class TimesBody(DayBody):
    came: Text = ""
    came_part: Annotated[PartOfDay, Choice] = "not_said"
    left: Text = ""
    left_part: Annotated[PartOfDay, Choice] = "not_said"


class TransportBody(TopicBody):
    way: Annotated[Literal["not_said", "to_site", "from_site"], Choice] = "not_said"
    status: Annotated[
        Literal["not_said", "picked_up", "waiting", "missed", "late", "dropped"], Choice
    ] = "not_said"
    at: Text = ""
    at_part: Annotated[PartOfDay, Choice] = "not_said"


class EquipmentBody(NoteBody):
    item: short(80) = ""
    name_said: short(80) = ""
    count: WholeNumber = 0


class MaterialBody(NoteBody):
    material: short(60) = ""
    name_said: short(80) = ""
    quantity: Number = 0
    unit: short(20) = ""
    unit_said: short(20) = ""


class WorkUpdateBody(NoteBody):
    # Kept as an open issue unless the agent clearly says the work is going on.
    blocked: YesNo = True
    # True only when the caller says the task they were given today is finished.
    finished_task: YesNo = False


class CancelBody(CallBody):
    what: Annotated[
        Literal[
            "not_said", "attendance", "times", "transport", "advance", "leave", "material", "equipment",
            "work_update", "safety", "wages",
        ],
        Choice,
    ] = "not_said"


class AdvanceBody(NoteBody):
    amount_rupees: WholeNumber = 0


class LeaveBody(NoteBody):
    first_day: Annotated[DayWord, Choice] = "not_said"
    first_date: WholeNumber = 0
    first_month: WholeNumber = 0
    last_day: Annotated[DayWord, Choice] = "not_said"
    last_date: WholeNumber = 0
    last_month: WholeNumber = 0
    number_of_days: WholeNumber = 0


class ConfirmBody(CallBody):
    draft_id: Text = ""
    # Empty when the answer was not a clear yes or no.
    answer: Annotated[Literal["", "yes", "no"], Choice] = ""


class AlertAnswerBody(AgentBody):
    emergency_call_id: Text = ""
    language_name: Text = ""
    answer: Annotated[Literal["", "safe", "needs_help"], Choice] = ""


def language_code(name: Any) -> str:
    return CODES.get(str(name).strip().lower(), DEFAULT)


def call_going_on(session: Session, body: CallBody, now: datetime) -> Call | None:
    """For a request without an interaction ID: the call that made this draft, or the newest from this phone."""
    phone = caller_phone(session, body.phone)
    since = select(Call).where(Call.source == "phone", Call.created_at > now - LONGEST_CALL)
    newest_first = session.exec(since.order_by(Call.created_at.desc(), sql("rowid DESC")))
    recent = [call for call in newest_first if phone in ("", call.phone)]
    if isinstance(body, ConfirmBody) and body.draft_id:
        saved = session.get(Turn, body.draft_id)
        made_by = saved.call_id if saved else ""
        for call in recent:
            if call.id == made_by or (call.draft or {}).get("id") == body.draft_id:
                return call
    return next((call for call in recent if phone and call.state != "ended"), None)


def follow_language(call: Call, name: str) -> bool:
    """The agent's language is a default until it changes. Then the caller has switched, and the replies follow."""
    spoken = CODES.get(name.lower())
    if spoken in (None, call.agent_language):
        return False
    call.agent_language = call.language = spoken
    call.switched_language = True
    return True


class HeldBack(Exception):
    """A blocked number, or one that calls too often. Holds what the line says to it."""


def find_call(session: Session, body: CallBody, now: datetime) -> Call:
    """The call, unless nothing may be taken from this caller."""
    call = any_call(session, body, now)
    held = held_back(session, call)
    if held:
        raise HeldBack(say(call.language, held))
    return call


def any_call(session: Session, body: CallBody, now: datetime, starts: bool = False) -> Call:
    """The same interaction always gets the same call, however often it is sent."""
    if body.interaction_id:
        call = session.get(Call, body.interaction_id)
    else:
        # The start of a call never joins an earlier one, which may have been someone else.
        call = None if starts else call_going_on(session, body, now)
    if call:
        if follow_language(call, body.language_name):
            session.add(call)
            session.commit()
        return call
    call_id = body.interaction_id or new_id()
    phone = caller_phone(session, body.phone) or f"hidden:{call_id}"
    sent = language_code(body.language_name)
    call = open_call(session, phone, sent, id=call_id, source="phone", created_at=now)
    if starts:
        call.agent_language = sent
    else:
        follow_language(call, body.language_name)
    session.add(call)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        call = session.get(Call, call_id)
    return call


@router.post("/caller")
def caller(body: Annotated[CallBody, sent(CallBody)], session: Db, now: Now) -> dict:
    call = any_call(session, body, now, starts=True)
    worker = session.get(Worker, call.worker_id) if call.worker_id and not held_back(session, call) else None
    if worker is None:
        return {
            "known": False,
            "verified": False,
            "employee_id": "",
            "name": "",
            "site": "",
            "language": call.language,
            "language_name": NAMES[call.language],
            "first_language": NAMES[call.language],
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
        "first_language": NAMES[call.language],
        "attendance_today": rules.find_attendance(session, worker.id, day) is not None,
        "draft_id": waiting_for_yes(call),
        "greeting": greeting,
    }


def waiting_for_yes(call: Call) -> str:
    return call.draft["id"] if call.draft and call.state == "confirming" else ""


def answer(status: str, say: str, draft_id: str = "", next_draft_id: str = "") -> dict:
    """The next draft is one from an earlier call, read back in the same breath."""
    return {"status": status, "say": say, "draft_id": draft_id, "next_draft_id": next_draft_id}


def after_yes(call: Call, topic: str) -> str:
    """A caller who has just been named may still have to give their PIN. Then the agent goes on with the report."""
    if call.state == "pin":
        return "pin"
    return "identified" if topic in WHO else "saved"


def draft_id_for(call: Call, topic: str, fields: dict) -> str:
    """The same request in the same call always gets the same id."""
    return str(uuid5(NAMESPACE_URL, repr((call.id, topic, sorted(fields.items())))))


def cancelled_in(session: Session, call: Call) -> int:
    turns = session.exec(select(Turn).where(Turn.call_id == call.id, Turn.done))
    return sum(turn.record is not None and turn.record["topic"] == "cancel" for turn in turns)


def talk(session: Session, call: Call, now: datetime, sarvam: Sarvam | None = None) -> Conversation:
    return Conversation(session, sarvam, call, Turn(id="", call_id=call.id), now)


def who_is_it(session: Session, call: Call, conversation: Conversation) -> dict:
    """Asks an unknown caller who they are, or for a message once that has failed."""
    if call.state == "message":
        return answer("message", conversation.say("ask_message"))
    return answer("ask", ask_who(session, call))


def prepare(
    session: Session, sarvam: Sarvam, now: datetime, topic: str, body: CallBody, danger: bool = False
) -> dict:
    """Reads a request back. Nothing is saved until /tools/confirm."""
    call = find_call(session, body, now)
    # A model is only needed for words that other_request has left in line.
    conversation = talk(session, call, now, sarvam if call.waiting else None)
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
    question = body.question()
    if question:
        details["unclear"] = sorted(body.unclear)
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
    if topic in SHAPES and not question:
        shape = SHAPES[topic](**{key: details[key] for key in SHAPES[topic].model_fields})
    if call.draft and call.draft["topic"] != topic:
        call.misses = 0
    heard = call.draft if call.state == "confirming" and call.draft.get("heard") else None
    if heard and heard["topic"] != topic:
        conversation.put_back(heard)
        heard = None
    with within(ANSWER_WITHIN):
        say = conversation.fill_shape(topic, shape, [said], draft_id, danger, about, question)
    if heard and conversation.is_the_same(heard):
        call.draft = heard
    session.add(call)
    session.commit()
    if call.state == "confirming":
        return answer("confirm", say, call.draft["id"])
    if conversation.refused == "already_saved":
        return answer("saved", say)
    return answer("ask" if call.state == "clarifying" else "not_saved", say)


@router.post("/identity")
def settle_identity(body: Annotated[IdentityBody, sent(IdentityBody)], session: Db, now: Now) -> dict:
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
def check_pin(body: Annotated[PinBody, sent(PinBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Checks the PIN of a caller on another phone. It never settles pay."""
    call = find_call(session, body, now)
    conversation = talk(session, call, now, sarvam)
    if call.state != "pin":
        return answer("done", conversation.say("anything_else"))
    given = "".join(digit_runs(body.pin))
    with within(ANSWER_WITHIN):
        say = conversation.check_pin(given) if len(given) == pins.LENGTH else conversation.say("ask_pin")
    session.add(call)
    session.commit()
    return answer("pin" if call.state == "pin" else "identified", say, next_draft_id=waiting_for_yes(call))


@router.post("/message")
def message(body: Annotated[NoteBody, sent(NoteBody)], session: Db, now: Now) -> dict:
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
def attendance(body: Annotated[AttendanceBody, sent(AttendanceBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "attendance", body)


@router.post("/times")
def times(body: Annotated[TimesBody, sent(TimesBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """When the worker came and left, as they say it. Code works out the rest."""
    return prepare(session, sarvam, now, "times", body)


@router.post("/transport")
def transport(body: Annotated[TransportBody, sent(TransportBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "transport", body)


@router.post("/wages")
def wages(body: Annotated[NoteBody, sent(NoteBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "wages", body)


@router.post("/advance")
def advance(body: Annotated[AdvanceBody, sent(AdvanceBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "advance", body)


@router.post("/leave")
def leave(body: Annotated[LeaveBody, sent(LeaveBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "leave", body)


def heard_by_request(session: Session, call: Call) -> bool:
    return session.exec(select(Turn.id).where(Turn.call_id == call.id, Turn.alerted, Turn.status != "")).first() is not None


@router.post("/safety", dependencies=[Depends(follow_up)])
def safety(body: Annotated[SafetyBody, sent(SafetyBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    call = any_call(session, body, now) if body.danger else find_call(session, body, now)
    held = held_back(session, call)
    unknown = call.worker_id is None
    if body.danger or unknown:
        said = body.summary or body.summary_en or "Danger, no details given"
        alert_id = draft_id_for(call, "danger", {"said": said})
        conversation = Conversation(session, sarvam, call, Turn(id=alert_id, call_id=call.id), now)
        with within(COMPARE_WITHIN):
            told = heard_by_request(session, call) and conversation.told_before(said)
        if told:
            session.commit()
            if call.state == "confirming" and call.draft["topic"] == "safety":
                return answer("confirm", f"{conversation.danger_heard()} {call.draft['read_back']}", call.draft["id"])
            if conversation.has_safety_report():
                return answer("saved", f"{conversation.danger_heard()} {conversation.say('already_saved')}")
        else:
            records.raise_alert(session, alert_id, call.id, call.phone, conversation.phone_owner_id, said)
        if held:
            return answer("done", conversation.danger_heard())
    try:
        result = prepare(session, sarvam, now, "safety", body, body.danger)
    except Exception:
        if not (body.danger or unknown):
            raise
        # The danger itself is on the console by now, and that is what counts.
        log.exception("The report after a danger failed")
        session.rollback()
        return answer("done", talk(session, call, now).danger_heard())
    if body.danger or unknown:
        result["say"] = f"{talk(session, call, now).danger_heard()} {result['say']}"
    return result


@router.post("/equipment")
def equipment(body: Annotated[EquipmentBody, sent(EquipmentBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "tools", body)


@router.post("/material")
def material(body: Annotated[MaterialBody, sent(MaterialBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "material", body)


@router.post("/work-update")
def work_update(body: Annotated[WorkUpdateBody, sent(WorkUpdateBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "work_update", body)


@router.post("/cancel")
def cancel(body: Annotated[CancelBody, sent(CancelBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Takes back something the caller reported today. What is settled already goes to a supervisor."""
    if body.what == "equipment":
        body.what = "tools"
    return prepare(session, sarvam, now, "cancel", body)


@router.post("/todays-work")
def todays_work(body: Annotated[CallBody, sent(CallBody)], session: Db, now: Now) -> dict:
    call = find_call(session, body, now)
    conversation = talk(session, call, now)
    if conversation.worker is None:
        return who_is_it(session, call, conversation)
    return answer("done", conversation.todays_work())


@router.post("/request", dependencies=[Depends(follow_up)])
def request(body: Annotated[RequestBody, sent(RequestBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Takes anything a caller says in their own words and sorts it like the browser line does."""
    call = any_call(session, body, now)
    if not body.words:
        return answer("ask", say(call.language, "say_again"), waiting_for_yes(call))
    with within(ANSWER_WITHIN):
        turn = hear(session, sarvam, call, body.words, now)
    return answer(turn.status, turn.reply, waiting_for_yes(call))


@router.post("/confirm", dependencies=[Depends(follow_up)])
def confirm(body: Annotated[ConfirmBody, sent(ConfirmBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Saves the read-back draft after a yes. Sending it again repeats the first answer."""
    call = find_call(session, body, now)
    saved = session.get(Turn, body.draft_id)
    if saved and saved.call_id == call.id:
        return answer(after_yes(call, saved.record["topic"]), saved.reply, body.draft_id, waiting_for_yes(call))
    turn = Turn(id=body.draft_id, call_id=call.id, done=True)
    conversation = Conversation(session, sarvam, call, turn, now)
    waiting = waiting_for_yes(call)
    if waiting and (not body.draft_id or (body.draft_id == waiting and not body.answer)):
        # Without a clear answer to a known question, the question is asked again.
        same = call.draft.get("language", call.language) == call.language
        return answer("confirm", call.draft["read_back"] if same else conversation.say("yes_or_no"), waiting)
    if not waiting or body.draft_id != waiting:
        return answer("not_saved", conversation.say("dropped"))
    if body.answer == "no":
        with within(ANSWER_WITHIN):
            reply = conversation.drop_on_the_phone()
        session.add(call)
        session.commit()
        return answer("not_saved", reply, next_draft_id=waiting_for_yes(call))
    record = {"topic": call.draft["topic"], "shown": call.draft.get("shown", {})}
    turn.record = record
    session.add(turn)
    try:
        session.flush()
    except IntegrityError:
        # The same yes came twice at once, and the other one has saved it.
        session.rollback()
        saved = session.get(Turn, body.draft_id)
        return answer(after_yes(call, saved.record["topic"]), saved.reply, body.draft_id, waiting_for_yes(call))
    with within(ANSWER_WITHIN), session.no_autoflush:
        reply = conversation.save()
    turn.reply, turn.record = reply, record
    session.add_all([call, turn])
    session.commit()
    return answer(after_yes(call, record["topic"]), reply, body.draft_id, waiting_for_yes(call))


@router.post("/alert-answer")
def alert_answer(body: Annotated[AlertAnswerBody, sent(AlertAnswerBody)], session: Db) -> dict:
    if not body.emergency_call_id:
        return answer("failed", say(language_code(body.language_name), "try_again"))
    call = session.get(EmergencyCall, body.emergency_call_id)
    if call is None:
        raise HTTPException(404, "No such emergency call")
    if not body.answer:
        return answer("ask", say(call.language, "say_again"))
    alerting.record_answer(session, call, body.answer)
    return answer("saved", say(call.language, f"alert_{call.answer}"))
