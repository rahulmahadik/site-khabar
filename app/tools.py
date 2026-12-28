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
from starlette.concurrency import run_in_threadpool

from app import about_line, alarms, call_back, identity, noting, pins, roll_call, rules, sales_partner, sales_talk, task_call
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
from app.callers import held_back, is_blocked
from app.conversation import Conversation, greet, one_by_one, open_call
from app.deps import Db, Now, Voice, follow_up, require_secret, site_now
from app.from_outside import ask_who, joined
from app.health import ONE_CALL, PHONE
from app.languages import DEFAULT, ENGLISH, NAMES, hello, names_a_danger, say
from app.models import Alert, Call, EmergencyCall, Partner, SalesProject, SalesTalk, Site, TaskCall, Turn, Worker, new_id, utc_now
from app.own_words import IN_ONE_BREATH, hear
from app.phones import caller_phone, readings
from app.sales import next_line
from app.sarvam import Sarvam, SarvamUnavailable, within
from app.site_words import A_SENTENCE, is_only_a_number, language_in, nothing_more, plain_no, wants_to_try
from app.spoken_numbers import digit_runs
from app.topics import LISTS, SHAPES, SITE_WORDS, DayWord, IdentityShape, PartOfDay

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


async def sorry(request: Request, again: bool) -> JSONResponse:
    # Reads the database, so it must not hold up everyone else.
    return JSONResponse(await run_in_threadpool(after_failure, request, await fields_of(request), again))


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
                return JSONResponse(held.args[0])
            except SarvamUnavailable:
                # The app itself is fine, so the phone tools are not counted as broken.
                return await sorry(request, health.failed(this_call) > 1)
            except Exception:
                log.exception("%s failed", request.url.path)
                health.failed(PHONE)
                return await sorry(request, health.failed(this_call) > 1)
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
    # The caller says that this was all, or stays silent after one reminder.
    finished: YesNo = False


class IdentityBody(CallBody):
    # Complete, as the caller said them. A driver or a client is told apart from a new worker by them.
    words: short(1500) = ""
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
    # Someone is hurt or trapped now, or there is a fire.
    hurt: YesNo = False


class DayBody(TopicBody):
    words: short(1500) = ""
    day: Annotated[Literal["not_said", "today", "yesterday", "earlier_day"], Choice] = "not_said"

    def question(self) -> str:
        return super().question() or ("ask_day" if self.day == "not_said" else "")


class AttendanceBody(DayBody):
    part: Annotated[Literal["full", "half", "absent", "not_said"], Choice] = "not_said"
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
    words: short(1500) = ""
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
    needed_day: Annotated[DayWord, Choice] = "not_said"
    needed_date: WholeNumber = 0
    needed_month: WholeNumber = 0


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
    wants_money_now: YesNo = True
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
    # Complete, as the worker said them. The app then judges them itself.
    words: short(600) = ""


class CallBackBody(AgentBody):
    call_back_id: Text = ""
    language_name: Text = ""
    # Complete, as they said them. The app checks who it is and judges the words itself.
    words: short(call_back.LONGEST_ANSWER) = ""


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
            if call.id == made_by or waiting_for_yes(call) == body.draft_id:
                return call
    return next((call for call in recent if phone and call.state != "ended"), None)


def follow_language(call: Call, body: CallBody) -> bool:
    """The replies are in the language of the caller's last full sentence. Without one, the agent's language counts, but
    only once it changes, because it is a default until then."""
    before = call.language, call.agent_language
    said = getattr(body, "words", "") or getattr(body, "summary", "")
    spoken = CODES.get(body.language_name.lower())
    told = f"{said} {getattr(body, 'name', '')} {getattr(body, 'site', '')}"
    says_nothing = isinstance(body, ConfirmBody | PinBody | IdentityBody) or getattr(body, "finished", False)
    is_short = len(told.split()) < A_SENTENCE if told.strip() else says_nothing
    if spoken == ENGLISH and is_short and not names_a_danger(told):
        # A word or two of English, such as ok, or a number, is heard in every language.
        spoken = None
    if spoken not in (None, call.agent_language):
        call.agent_language = call.language = spoken
        call.switched_language = True
    heard = language_in(said, call.language)
    if heard != call.language:
        call.language, call.switched_language = heard, True
    return (call.language, call.agent_language) != before


class HeldBack(Exception):
    """A blocked number, or one that calls too often. Holds the answer to it."""


def words_of_a_danger(body: CallBody) -> str:
    """What the caller said, if it names a danger."""
    english = getattr(body, "summary_en", "")
    words = getattr(body, "words", "") or getattr(body, "summary", "") or english
    return words if names_a_danger(f"{words} {english}") else ""


def find_call(session: Session, body: CallBody, now: datetime, sarvam: Sarvam | None = None) -> Call:
    """The call, unless nothing but a danger may be taken from this caller."""
    call = any_call(session, body, now)
    held = held_back(session, call)
    if held and sarvam and (words := words_of_a_danger(body)):
        with within(ANSWER_WITHIN):
            turn = hear(session, sarvam, call, words, now)
        raise HeldBack(answer(turn.status, turn.reply, waiting_for_yes(call)))
    if held:
        raise HeldBack(answer("done", say(call.language, held)))
    if call.state == "ended" and not isinstance(body, ConfirmBody):
        noting.go_on(session, call)
    return call


def any_call(session: Session, body: CallBody, now: datetime, starts: bool = False) -> Call:
    """The same interaction always gets the same call, however often it is sent."""
    if body.interaction_id:
        call = session.get(Call, body.interaction_id)
    else:
        # The start of a call never joins an earlier one, which may have been someone else.
        call = None if starts else call_going_on(session, body, now)
    if call:
        if follow_language(call, body):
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
        follow_language(call, body)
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
        greeting = greet(session, call, None, now)
        session.add(call)
        session.commit()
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
            "greeting": greeting,
        }
    site = session.get(Site, worker.site_id) if worker.site_id else None
    greeting = call.last_line = greet(session, call, worker, now)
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
    """A danger is asked about first, whatever else is open."""
    if call.danger:
        return call.danger["id"]
    return call.draft["id"] if call.draft and call.state == "confirming" else ""


def open_question(call: Call) -> str:
    return call.danger["question"] if call.danger else call.draft["read_back"]


def answer(status: str, say: str, draft_id: str = "", next_draft_id: str = "") -> dict:
    """The next draft is a question that is asked in the same breath."""
    return {"status": status, "say": say, "draft_id": draft_id, "next_draft_id": next_draft_id}


def draft_id_for(call: Call, topic: str, fields: dict) -> str:
    """The same request in the same call always gets the same id."""
    return str(uuid5(NAMESPACE_URL, repr((call.id, topic, sorted(fields.items())))))


def talk(session: Session, call: Call, now: datetime, sarvam: Sarvam | None = None) -> Conversation:
    # An alert keeps the id of its turn, and only one can have the same.
    return Conversation(session, sarvam, call, Turn(id=new_id(), call_id=call.id), now)


def who_is_it(session: Session, call: Call, conversation: Conversation, words: str = "") -> dict:
    """Asks an unknown caller who they are, or for a message once that has failed. What they told is kept."""
    if words:
        conversation.remember(said=joined(conversation.guest["said"], words))
    say = conversation.say("ask_message") if call.state == "message" else conversation.for_workers_only()
    session.add(call)
    session.commit()
    return answer("message" if call.state == "message" else "ask", say)


def on_tour(session: Session, sarvam: Sarvam, call: Call, now: datetime, topic: str, body: CallBody, words: str) -> dict:
    """Whoever only wants to try the agent gets a practice from every tool, and nothing of it is noted."""
    with within(ANSWER_WITHIN):
        if words:
            turn = hear(session, sarvam, call, words, now)
            return answer(turn.status, turn.reply, waiting_for_yes(call))
        conversation = talk(session, call, now, sarvam)
        kind = SHAPES.get(topic) if topic not in LISTS and not body.question() else None
        shape = kind(**{key: getattr(body, key) for key in kind.model_fields if hasattr(body, key)}) if topic in about_line.READ and kind else None
        say = conversation.practise_shape(topic, shape)
    session.add(call)
    session.commit()
    return answer(conversation.outcome, say, waiting_for_yes(call))


def who_after(session: Session, call: Call, say: str) -> dict:
    """The advice about a danger, and then the question who is calling."""
    asked = ask_who(session, call)
    session.add(call)
    session.commit()
    return answer("message" if call.state == "message" else "ask", f"{say} {asked}")


def danger_in(session: Session, sarvam: Sarvam, call: Call, body: CallBody, now: datetime) -> str:
    """Words can tell of a danger whichever tool they come with. It goes on the console first. Returns what is said about it."""
    words = words_of_a_danger(body)
    if not words:
        return ""
    turn = Turn(id=draft_id_for(call, "danger", {"said": words}), call_id=call.id, said=words)
    conversation = Conversation(session, sarvam, call, turn, now)
    heard = getattr(body, "words", "") or getattr(body, "summary", "")
    only_in_english = names_a_danger(getattr(body, "summary_en", "")) and not names_a_danger(heard)
    if conversation.practises and call.worker_id is None and not getattr(body, "employee_id", "") and heard and not only_in_english:
        # These words are heard as part of the practice, and it asks about a danger itself.
        return ""
    with within(COMPARE_WITHIN):
        if conversation.was_told(turn.id) or conversation.told_before(words):
            session.commit()
            return ""
        if call.danger:
            conversation.add_to_danger(words, hurt=True)
        elif conversation.sort({"safety": about_line.SAFETY_QUESTION}) is None:
            conversation.hear_danger()
    if not (call.danger or turn.alerted):
        return ""
    if call.worker_id is None:
        conversation.stop_tour()
    say = conversation.danger_heard()
    session.add(call)
    session.commit()
    return say


def danger_first(call: Call, danger: str, reply: dict) -> dict:
    """While a worker is asked about a danger, everything else waits. A stranger hears the advice and goes on."""
    if danger and call.danger:
        return answer("confirm", danger, waiting_for_yes(call))
    return reply | {"say": f"{danger} {reply['say']}"} if danger else reply


def prepare(session: Session, sarvam: Sarvam, now: datetime, topic: str, body: CallBody) -> dict:
    call = find_call(session, body, now, sarvam)
    danger = "" if getattr(body, "danger", False) else danger_in(session, sarvam, call, body, now)
    with within(ANSWER_WITHIN), one_by_one(session, call):
        return danger_first(call, danger, note(session, sarvam, call, now, topic, body))


def note(
    session: Session, sarvam: Sarvam, call: Call, now: datetime, topic: str, body: CallBody, danger: bool = False
) -> dict:
    """Notes a request and goes on. Nothing is saved until the one yes at the end."""
    conversation = talk(session, call, now, sarvam if call.waiting else None)
    if call.worker_id is None:
        words = getattr(body, "words", "") or getattr(body, "summary", "")
        if conversation.guest["tour"] and (words or conversation.practises):
            return on_tour(session, sarvam, call, now, topic, body, words)
        return who_is_it(session, call, conversation, words)
    call_back.ask_next_time(session, call)
    about = None
    conversation.words_beside, conversation.checks_with = getattr(body, "words", ""), sarvam
    if isinstance(body, TopicBody) and (body.for_another_worker or body.for_employee_id):
        other = identity.coworker(session, conversation.worker, body.for_employee_id)
        if other is None:
            return answer("ask", conversation.say("ask_other_id"))
        about = other.id if other.id != call.worker_id else None
    elif isinstance(body, TopicBody):
        whose = conversation.whose(f"{getattr(body, 'words', '')} {getattr(body, 'summary', '')}")
        # The phone agent says itself when it is for the other one, so nothing is asked here.
        about = call.speaks_for if whose == "ask" else whose

    details = body.model_dump(exclude={*TopicBody.model_fields, "words"}) | {"about": about}
    question = body.question()
    said = details.get("summary") or details.get("summary_en") or topic
    if details.get("part") == "absent":
        # The manager decides about it like about a leave, so the reason has to stay.
        said = getattr(body, "words", "") or said
    shape = None
    if topic in SHAPES and not question:
        one = LISTS.get(topic, SHAPES[topic])
        shape = one(**{key: details[key] for key in one.model_fields if key in details})
        shape = SHAPES[topic](items=[shape]) if topic in LISTS else shape
    # How often this was sent does not matter: the same thing takes its own place in the notes.
    draft_id = draft_id_for(call, topic, details | {"saved": (conversation.version(topic), conversation.times_saved)})
    if (call.draft or {}).get("topic") != topic:
        call.misses = 0
    with within(ANSWER_WITHIN):
        asked = conversation.fill_shape(topic, shape, [said], draft_id, danger, about, question)
        say = conversation.tell(asked) if asked else conversation.go_through()
    if call.danger:
        # The agent can send several things at once. All are noted, and the danger is still what is asked about.
        say = open_question(call)
    call.last_line, call.last_at = say, utc_now()
    session.add(call)
    session.commit()
    return answer(conversation.outcome, say, waiting_for_yes(call))


@router.post("/identity")
def settle_identity(body: Annotated[IdentityBody, sent(IdentityBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Takes an employee ID or a name, or asks for what would settle who is calling."""
    call = find_call(session, body, now, sarvam)
    conversation = talk(session, call, now, sarvam)
    if call.state == "ended":
        return answer("not_saved", conversation.say("dropped"))
    if call.worker_id:
        if call.state == "pin":
            body.words = pins.not_repeated(body.words, conversation.worker)
        danger = danger_in(session, sarvam, call, body, now)
        return danger_first(call, danger, known_already(session, call, conversation, body.employee_id))
    if body.name and wants_to_try(body.name)[0]:
        body.words, body.name, body.name_en = body.words or body.name, "", ""
    if body.name:
        conversation.remember(name=body.name[:80], name_en=body.name_en[:80])
    words = body.words or (body.name if conversation.guest["is"] == "visitor" else "")
    words = words or (body.name if conversation.guest["tour"] else "")
    if words and not body.employee_id:
        with within(ANSWER_WITHIN):
            turn = hear(session, sarvam, call, words, now)
        return answer(turn.status, turn.reply, waiting_for_yes(call))
    if call.state == "message" and not body.employee_id:
        return who_is_it(session, call, conversation)
    shape = IdentityShape(
        name=body.name, name_en=body.name_en, site=body.site, employee_id=body.employee_id
    )
    if body.words and not is_only_a_number(body.words):
        conversation.remember(said=joined(conversation.guest["said"], body.words), why=True)
    with within(ANSWER_WITHIN):
        say = conversation.identify(shape, [body.name or body.employee_id])
    if call.danger:
        say = conversation.danger_heard()
    elif call.worker_id and conversation.turn.alerted:
        say = f"{conversation.danger_heard()} {say}"
    session.add(call)
    session.commit()
    if conversation.told_pin:
        body.words = pins.left_out(body.words, conversation.told_pin, conversation.worker.number)
    # Somebody who is known now has been heard already. The words of everyone else only wait.
    danger = danger_in(session, sarvam, call, body, now) if call.worker_id is None or call.state == "pin" else ""
    if call.danger or call.worker_id:
        return danger_first(call, danger, answer(conversation.outcome, say, waiting_for_yes(call)))
    return danger_first(call, danger, answer("message" if call.state == "message" else "ask", say))


def known_already(session: Session, call: Call, conversation: Conversation, given: str) -> dict:
    """The phone has told who is calling. Another ID can only mean that they report for someone else."""
    if waiting_for_yes(call):
        return answer("confirm", open_question(call), waiting_for_yes(call))
    if call.state == "pin":
        return answer("pin", conversation.say("ask_pin"))
    other = identity.coworker(session, conversation.worker, given)
    if other is None or other.id == call.worker_id:
        return answer("identified", conversation.say("ask_topic"))
    question = conversation.ask_if_other(other)
    session.add(call)
    session.commit()
    return answer("confirm", question, call.draft["id"])


@router.post("/pin")
def check_pin(body: Annotated[PinBody, sent(PinBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Checks the PIN of a caller on another phone. It never settles pay."""
    call = find_call(session, body, now)
    conversation = talk(session, call, now, sarvam)
    if call.state != "pin":
        return answer("done", conversation.say("more"))
    given = "".join(digit_runs(body.pin))
    with within(ANSWER_WITHIN):
        say = conversation.check_pin(given) if len(given) == pins.LENGTH else conversation.say("ask_pin")
    session.add(call)
    session.commit()
    return answer("pin" if call.state == "pin" else "identified", say, next_draft_id=waiting_for_yes(call))


@router.post("/message")
def message(body: Annotated[NoteBody, sent(NoteBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Keeps the words of a caller nobody could place, for a supervisor to assign."""
    call = find_call(session, body, now, sarvam)
    danger = danger_in(session, sarvam, call, body, now)
    return danger_first(call, danger, take_message(session, sarvam, call, body, now))


def take_message(session: Session, sarvam: Sarvam, call: Call, body: NoteBody, now: datetime) -> dict:
    conversation = talk(session, call, now)
    if call.worker_id:
        return answer("not_saved", conversation.say("dropped"))
    said = body.summary or body.summary_en
    if said and (conversation.guest["tour"] or wants_to_try(said)[0]):
        return on_tour(session, sarvam, call, now, "message", body, said)
    if nothing_more(said) or plain_no(said) or (not said and conversation.guest["saved"]):
        return sum_up(session, call, now)
    if not said:
        return who_is_it(session, call, conversation)
    say = conversation.keep_message(joined(conversation.guest["said"], said), body.summary_en)
    session.add(call)
    session.commit()
    return answer("saved", say)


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
    """The agent also takes this tool when somebody wants a raise, so the words are sorted first if there are any."""
    call = find_call(session, body, now, sarvam)
    is_own = not (body.for_another_worker or body.for_employee_id or words_of_a_danger(body))
    if body.summary and call.worker_id and call.state == "listening" and is_own:
        with within(ANSWER_WITHIN):
            if talk(session, call, now, sarvam).is_a_wish(body.summary):
                turn = hear(session, sarvam, call, body.summary, now)
                return answer(turn.status, turn.reply, waiting_for_yes(call))
    return prepare(session, sarvam, now, "wages", body)


@router.post("/advance")
def advance(body: Annotated[AdvanceBody, sent(AdvanceBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "advance", body)


@router.post("/leave")
def leave(body: Annotated[LeaveBody, sent(LeaveBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    return prepare(session, sarvam, now, "leave", body)


def spoken_for(session: Session, call: Call, body: TopicBody) -> int | None:
    """The other worker whose report this is, if it is clear who that is."""
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    other = identity.coworker(session, worker, body.for_employee_id) if worker and body.for_employee_id else None
    return other.id if other and other.id != call.worker_id else call.speaks_for


@router.post("/safety", dependencies=[Depends(follow_up)])
def safety(body: Annotated[SafetyBody, sent(SafetyBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """An approved worker is asked at once whether to send the alert. From anyone else a person at the site confirms it."""
    if not body.danger:
        call = find_call(session, body, now)
        if call.worker_id:
            return prepare(session, sarvam, now, "safety", body)
    call = any_call(session, body, now)
    said = body.summary or body.summary_en or "Danger, no details given"
    if call.roll_call:
        roll_call.keep(session, session.get(EmergencyCall, call.roll_call), said, roll_call.NEEDS_HELP, rang_back=call.id)
        call.roll_call = None
    turn = Turn(id=draft_id_for(call, "danger", {"said": said}), call_id=call.id, said=said)
    conversation = Conversation(session, sarvam, call, turn, now)
    # Only this danger is told for them. What comes after it is the caller's own again.
    before, call.speaks_for = call.speaks_for, spoken_for(session, call, body)
    with within(COMPARE_WITHIN):
        told = conversation.told_before(said) or conversation.was_told(turn.id)
    hurt = body.hurt or names_a_danger(f"{body.summary} {body.summary_en}")
    if call.danger and not told:
        conversation.add_to_danger(said, hurt)
    elif not told:
        conversation.alert(hurt=hurt)
    call.speaks_for = before
    say = open_question(call) if told and call.danger else conversation.danger_heard()
    call.last_line, call.last_at = say, utc_now()
    session.add(call)
    session.commit()
    if call.danger:
        return answer("confirm", say, waiting_for_yes(call))
    if told and call.worker_id:
        return answer("saved", conversation.say("already_saved"))
    if call.worker_id is None and not held_back(session, call):
        if conversation.practises:
            say = f"{say} {conversation.ask_if_real()}"
            session.add(call)
            session.commit()
            return answer("confirm", say, waiting_for_yes(call))
        conversation.stop_tour()
        return who_after(session, call, say)
    return answer("done", say)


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
    call.last_line = conversation.todays_work()
    session.add(call)
    session.commit()
    return answer("done", call.last_line)


@router.post("/request", dependencies=[Depends(follow_up)])
def request(body: Annotated[RequestBody, sent(RequestBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Takes anything a caller says in their own words and sorts it like the browser line does."""
    call = any_call(session, body, now)
    if call.roll_call and not body.words and not body.finished:
        return answer("ask", say(call.language, "alert_again"))
    if not body.words and body.finished:
        with within(ANSWER_WITHIN), one_by_one(session, call):
            return sum_up(session, call, now)
    if not body.words:
        return answer("ask", say(call.language, "say_again"), waiting_for_yes(call))
    if call.state == "ended":
        noting.go_on(session, call)
    with within(ANSWER_WITHIN):
        turn = hear(session, sarvam, call, body.words, now)
        if body.finished:
            with one_by_one(session, call):
                if not waiting_for_yes(call) and call.state == "listening" and call.noted:
                    # The caller said their last thing and that it was all in one breath.
                    conversation = talk(session, call, now)
                    turn.reply = call.last_line = conversation.sum_up()
                    turn.status = conversation.outcome
                    session.add_all([call, turn])
                    session.commit()
        if body.finished and call.worker_id is None and turn.status in ("ask", "message") and not (call.guest or {}).get("tour"):
            # Nothing more is asked of someone who has said that this was all.
            return sum_up(session, call, now)
    return answer(turn.status, turn.reply, waiting_for_yes(call))


def sum_up(session: Session, call: Call, now: datetime) -> dict:
    """The agent says that the caller is done, or silent. A question that is still open counts as one without an answer."""
    conversation = talk(session, call, now)
    if call.state == "ended":
        return answer("done", conversation.say("goodbye", who=""))
    if call.worker_id is None and not call.danger:
        help_first = conversation.help_who_is_silent()
        say = help_first or conversation.finish()
        session.add(call)
        session.commit()
        return answer(conversation.outcome if help_first else "done", say, waiting_for_yes(call))
    if call.danger:
        reply = conversation.no_clear_answer()
    elif waiting_for_yes(call):
        reply = conversation.not_right_yet(is_no=False) if call.draft["topic"] == "all" else conversation.leave_to_a_person()
    else:
        if call.state == "clarifying":
            if call.draft["topic"] not in ("message", "leave_out") and not noting.is_about_a_note(call):
                conversation.note_words(call.draft["said"], call.draft.get("about"))
            conversation.clear()
        reply = conversation.sum_up()
    call.last_line, call.last_at = reply, utc_now()
    session.add(call)
    session.commit()
    return answer(conversation.outcome, reply, waiting_for_yes(call))


@router.post("/confirm", dependencies=[Depends(follow_up)])
def confirm(body: Annotated[ConfirmBody, sent(ConfirmBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Takes the yes or no to the question that is open. Sending it again repeats the first answer."""
    call = find_call(session, body, now)
    with within(ANSWER_WITHIN), one_by_one(session, call):
        return settle(session, sarvam, call, body, now)


def settle(session: Session, sarvam: Sarvam, call: Call, body: ConfirmBody, now: datetime) -> dict:
    saved = session.get(Turn, body.draft_id)
    if saved and saved.call_id == call.id:
        return answer(saved.status, saved.reply, body.draft_id, waiting_for_yes(call))
    turn = Turn(id=body.draft_id, call_id=call.id, done=True)
    conversation = Conversation(session, sarvam, call, turn, now)
    waiting = waiting_for_yes(call)
    if not call.danger and (call.draft or {}).get("topic") == "leave_out":
        # Neither a yes nor a no says which one, and nothing is left out yet.
        return answer("ask", call.draft["read_back"])
    if body.answer and not call.danger and (call.draft or {}).get("offers"):
        turn.said = SITE_WORDS[body.answer][call.language][0]
        call.last_line, call.last_at = conversation.hear_missing_detail(), utc_now()
        session.add(call)
        session.commit()
        return answer(conversation.outcome, call.last_line, waiting_for_yes(call))
    if body.draft_id != waiting and (late := late_answer(session, call, conversation, body, now)):
        return late
    if not waiting:
        return no_question_open(session, call, conversation, body.answer, now)
    if body.draft_id and body.draft_id != waiting:
        if call.worker_id is None:
            # They said more after this question, so the yes may not be about what is noted now.
            return answer("confirm", open_question(call), waiting)
        return answer("not_saved", conversation.say("dropped"))
    if not body.answer or not body.draft_id:
        # Without a clear answer to a known question, the question is asked again.
        return unclear_answer(session, call, conversation)
    return take_no(session, call, conversation) if body.answer == "no" else take_yes(session, call, conversation, turn)


def late_answer(session: Session, call: Call, conversation: Conversation, body: ConfirmBody, now: datetime) -> dict | None:
    """A yes to a danger that was already left to the manager still sends the alert. Any other answer leaves it there."""
    told = session.exec(select(Alert).where(Alert.call_id == call.id, Alert.state.in_((alarms.UNCONFIRMED, alarms.LIVE)), Alert.handled_at.is_(None)))
    alert = next((alert for alert in told if alarms.report_id_of(alert) == body.draft_id), None)
    if alert is None:
        return None
    if body.answer == "yes" and alert.state == alarms.UNCONFIRMED:
        alarms.confirm(session, alert, now)
        session.commit()
    status, line = ("saved", "danger") if alert.state == alarms.LIVE else ("done", "danger_not_confirmed")
    return answer(status, conversation.say(line), next_draft_id=waiting_for_yes(call))


def no_question_open(session: Session, call: Call, conversation: Conversation, given: str, now: datetime) -> dict:
    """A yes or no without a question of its own. It can still be meant for something else."""
    if call.roll_call:
        return answer("ask", conversation.say("alert_again"))
    if call.asked_by_manager and given:
        # The agent took the answer to the manager's question for a yes or no of its own.
        call_back.answered_in(session, call, SITE_WORDS[given][call.language][0])
        session.commit()
        return answer("done", f"{conversation.say('back_noted')} {conversation.say('ask_topic')}")
    if call.worker_id is not None:
        return answer("not_saved", conversation.say("dropped"))
    if given and conversation.guest["tour"]:
        practises = conversation.practises
        reply = conversation.answer_in_practice(given) if practises else conversation.say_yes_on_tour() if given == "yes" else conversation.say_no_on_tour()
        session.add(call)
        session.commit()
        return answer(conversation.outcome, reply)
    # There is nothing to say yes to, so this answers "anything else?" or comes after the end.
    return answer("ask", conversation.say("ask_topic")) if given == "yes" else sum_up(session, call, now)


def take_no(session: Session, call: Call, conversation: Conversation) -> dict:
    with within(ANSWER_WITHIN):
        reply = say_no(conversation)
    call.last_line, call.last_at = reply, utc_now()
    session.add(call)
    session.commit()
    return answer("confirm" if waiting_for_yes(call) else conversation.settled or "not_saved", reply, waiting_for_yes(call))


def say_no(conversation: Conversation) -> str:
    call = conversation.call
    if call.danger:
        return conversation.take_alert_back()
    return conversation.not_right_yet(is_no=True) if call.draft["topic"] == "all" else conversation.drop()


def take_yes(session: Session, call: Call, conversation: Conversation, turn: Turn) -> dict:
    if not call.danger and call.draft["topic"] == "all" and conversation.asks_what_is_wrong:
        call.last_line, call.last_at = conversation.whole_list_again(), utc_now()
        session.add(call)
        session.commit()
        return answer("confirm", call.last_line, waiting_for_yes(call))
    draft_id, whose = turn.id, not call.danger and call.draft["topic"] == "other"
    turn.status = "identified" if whose else "saved"
    session.add(turn)
    try:
        session.flush()
    except IntegrityError:
        # The same yes came twice at once, and the other one has saved it.
        session.rollback()
        saved = session.get(Turn, draft_id)
        return answer(saved.status, saved.reply, draft_id, waiting_for_yes(call))
    with within(ANSWER_WITHIN), session.no_autoflush:
        if call.danger:
            turn.reply = conversation.send_alert()
        elif call.draft["topic"] == "all":
            turn.record = {"topic": "all", "shown": {}}
            turn.reply = f"{conversation.save_all()} {conversation.say_goodbye()}"
        else:
            practises = conversation.practises
            turn.reply = conversation.save()
            turn.status = "ask" if practises else turn.status
    call.last_line, call.last_at = turn.reply, utc_now()
    session.add_all([call, turn])
    session.commit()
    return answer(turn.status, turn.reply, draft_id, waiting_for_yes(call))


def unclear_answer(session: Session, call: Call, conversation: Conversation) -> dict:
    if call.danger:
        reply = conversation.no_clear_answer()
    elif call.draft["topic"] == "all":
        reply = conversation.not_right_yet(is_no=False)
    else:
        reply = conversation.say("yes_or_no")
    call.last_line, call.last_at = reply, utc_now()
    session.add(call)
    session.commit()
    return answer(conversation.outcome, reply, waiting_for_yes(call))


@router.post("/alert-answer")
def alert_answer(body: Annotated[AlertAnswerBody, sent(AlertAnswerBody)], session: Db, sarvam: Voice) -> dict:
    """One question, are you safe? Nobody counts as safe without a clear yes."""
    if not body.emergency_call_id:
        return answer("failed", say(language_code(body.language_name), "try_again"))
    call = session.get(EmergencyCall, body.emergency_call_id)
    if call is None:
        raise HTTPException(404, "No such emergency call")
    if body.words:
        language = language_in(body.words, call.language)
        with within(ANSWER_WITHIN):
            line = roll_call.hear(session, sarvam, call, body.words, body.answer)
        return answer("ask" if line == "alert_again" else "saved", say(language, line))
    if not body.answer:
        return answer("ask", say(call.language, "alert_again"))
    roll_call.keep(session, call, "", body.answer)
    return answer("saved", say(call.language, f"alert_{call.answer}"))


@router.post("/call-back-answer", dependencies=[Depends(follow_up)])
def call_back_answer(body: Annotated[CallBackBody, sent(CallBackBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """Everything the person says in a call about the manager's answer or about their task. The first words have to prove who they are."""
    if not body.call_back_id:
        return answer("failed", say(language_code(body.language_name), "try_again"))
    given = task_call.by_name(session, body.call_back_id)
    if given is None or not given.step:
        raise HTTPException(404, "No such call back")
    rules_of = task_call if isinstance(given, TaskCall) else call_back
    with within(ANSWER_WITHIN):
        status, line = rules_of.hear(session, sarvam, given, body.words, now)
    return answer(status, line)


class SalesBody(CallBody):
    project: Text = ""
    words: Text = ""


def came_again(talk: SalesTalk, words: str) -> bool:
    """The agent sends the same words again when an answer got lost. Later the same "no" is a new answer."""
    at, _, before = talk.last_turn.partition(" ")
    return before == str(uuid5(NAMESPACE_URL, words)) and utc_now() - datetime.fromisoformat(at) < IN_ONE_BREATH


@router.post("/sales")
def sales(body: Annotated[SalesBody, sent(SalesBody)], session: Db, sarvam: Voice, now: Now) -> dict:
    """The sales line, an agent of its own. Everything a buyer says comes here, and what comes back is said word for word."""
    language = language_code(body.language_name)
    projects = session.exec(select(SalesProject)).all()
    found = [one for one in projects if one.name.lower() == body.project.lower()] or (projects if len(projects) == 1 else [])
    phone = readings(body.phone)
    if not found or not phone or not body.interaction_id:
        return answer("failed", say(language, "try_again"))
    if is_blocked(session, phone[0]):
        return answer("done", say(language, "blocked"))
    talk_id = str(uuid5(NAMESPACE_URL, f"sales {body.interaction_id}"))
    talk = session.get(SalesTalk, talk_id)
    if talk is None:
        partner = session.exec(select(Partner).where(Partner.phone == phone[0], Partner.site_id == found[0].site_id)).first()
        if partner:
            talk = sales_partner.begin(session, found[0], partner, now, by="phone")
        else:
            talk = sales_talk.begin(session, found[0], language, phone[0], now, by="phone")
        talk.id = talk_id
        session.commit()
        if not body.words:
            return answer("ask", talk.talk[0]["text"])
    if talk.step == sales_talk.OVER or not body.words or came_again(talk, body.words):
        return answer("done" if talk.step == sales_talk.OVER else "ask", talk.talk[-1]["text"])
    with within(ANSWER_WITHIN):
        line = next_line(session, sarvam, session.exec(select(SalesProject).where(SalesProject.site_id == talk.site_id)).one(), talk, body.words, now, demo=False)
    talk.last_turn = f"{utc_now().isoformat()} {uuid5(NAMESPACE_URL, body.words)}"
    session.commit()
    return answer("done" if talk.step == sales_talk.OVER else "ask", line)
