"""Tells a worker what the manager answered or asked, in a call that a person started with a button.

The person is checked before a word about the request. What a call could not tell is told once, when the worker calls next.
"""

import re
import secrets
from datetime import datetime, time, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import event
from sqlmodel import Session, delete, or_, select, update

from app import alerting, own_records, pins, records, round_words, rules
from app.callers import is_approved
from app.config import SITE_TIMEZONE
from app.danger_talk import DANGER_QUESTIONS, is_danger, keep_heard, sounds_hurt
from app.identity import with_phone
from app.languages import NAMES, language_of, names_a_danger, say
from app.models import Alert, Answer, Call, Emergency, EmergencyCall, Report, Review, Site, TaskCall, Turn, Worker
from app.outbound import CallsNotSent, Outbound, TooManyCalls
from app.passwords import is_password
from app.sarvam import Sarvam, SarvamUnavailable
from app.site_words import is_me, only_a_filler, starts_with_no
from app.spoken_numbers import digit_runs
from app.topics import NEED_ANSWER

APPROVED, REFUSED, QUESTION = "approved", "refused", "question"
# Reports that change something already written down. The others become a request first, and that one gets the answer.
CHECKED = ("attendance", "times", "transport", "cancel")
STANDS_AS = {APPROVED: ("approved",), REFUSED: ("refused",), QUESTION: ("open",)}
TOOLS_STAND_AS = {APPROVED: ("in_progress",), REFUSED: ("closed",), QUESTION: ("open", "in_progress")}

# About these a clear yes is enough, as about the work. Money, leave and a wish are told only after the ID.
FOR_A_YES = ("material", "tools")

FIRST_HOUR, LAST_HOUR = 7, 21
MOST_TRIES = 2
CALL_AGAIN_AFTER = timedelta(minutes=10)
NO_RESULT_AFTER = alerting.NO_RESULT_AFTER
# Something pressed long ago would only confuse. It is still told at the next call.
WAITS_AT_MOST = timedelta(days=1)
# After this a talk without a result does not keep the phone line any more.
LONGEST_TALK = timedelta(minutes=10)
RINGING = ("sending", "calling")
# Until it is clear who is on the line.
PROVING = ("name", "who", "pin")
NOBODY_RANG = ("", "not_sent", "over_limit", "too_old", "no_consent", "no_calls", "sample", "not_on_test_list")
# Everything that rings a worker by itself shares one line and one limit for the day.
CALLS = (Answer, TaskCall)
# How it stands with the call, and its colour.
STATUS = {
    "": ("Not called", "off"), "waiting": ("Will be called", "wait"), "sending": ("Calling", "wait"), "calling": ("Calling", "wait"),
    "told": ("Heard the answer", "good"), "asked": ("Heard the question, no answer yet", "wait"), "answered": ("Answered", "good"),
    "heard": ("Heard it on their own call", "good"), "hung_up": ("Hung up before hearing it", "bad"), "busy": ("Busy", "bad"),
    "no_answer": ("No answer", "bad"), "failed": ("Call failed", "bad"), "other_person": ("Someone else picked up", "bad"),
    "not_proven": ("Not clear who picked up", "bad"), "changed": ("The answer changed during the call", "off"),
    "stopped": ("Not called, the answer changed", "off"), "not_sent": ("Call not sent", "bad"),
    "over_limit": ("Not called, the limit for today is reached", "bad"), "too_old": ("Not called, it waited too long", "off"),
    "no_consent": ("Not called, has not agreed to calls", "off"), "no_calls": ("Asked for no more calls", "bad"), "sample": ("Not called, sample number", "off"),
    "not_on_test_list": ("Not called, this is a test. Would be called in real use", "off"),
}
RESULTS = {"busy": "busy", "no_answer": "no_answer"}
MOST_WORDS, LONGEST_ANSWER = 200, 1000
SURE, LIKELY = 0.8, 0.5
# "This is his wife" comes close to a name.
A_NAME = 0.95
BY_CALL_BACK = "call back"
BY_AGENT = "Voice agent"

OTHER_PERSON = {
    "type": "noul",
    "instructions": "A building site called a worker and asked for them by name. Does the person who picked up say that they are "
    "somebody else, that it is the wrong number, or that the worker is not there? It is false if they only give a number or a "
    "name, say yes, greet, or ask who is calling.",
}
IS_THEM = {
    "type": "noul",
    "instructions": "A building site called a worker and asked: am I speaking with this worker? Does the person who picked up clearly say "
    "that they are this worker themselves? True for a yes, for it is me, for speaking, and if they give this name as their own. It is "
    "false if they only greet, ask who is calling or what it is about, give another name, or speak of the worker as somebody else.",
}
WHO_SAYS = {
    "is_them": IS_THEM, "other_person": OTHER_PERSON,
    "other_name": {"type": "noul", "instructions": "A building site called a worker by name. Does the person who picked up give another name as their own?"},
}
AGAIN = {
    "type": "noul",
    "instructions": "The phone line has just told the worker something from the manager. Does the worker only ask to hear it "
    "again, or say that they did not hear or understand it?",
}

NO_MORE_CALLS = {
    "type": "noul",
    "instructions": "An automated call from a building site reached somebody. Do they ask not to be called again by it? It is "
    "false if they only have no time now, or say that it is the wrong number or that somebody else should be called.",
}


@event.listens_for(Report, "before_delete")
@event.listens_for(Review, "before_delete")
def forget_answers(_mapper, connection, record) -> None:
    """The next record can get the same number, and must not find an answer that was meant for another one."""
    connection.execute(delete(Answer).where(of(record)))


# What it is about


def about(session: Session, answer: Answer) -> Report | Review:
    return session.get(Report, answer.report_id) if answer.report_id else session.get(Review, answer.review_id)


def can_be_answered(session: Session, record: Report | Review | None) -> Worker | None:
    """The worker who can be told, if this is something that the manager answers."""
    if record is None or record.worker_id is None:
        return None
    fits = record.topic in ((*NEED_ANSWER, "tools") if isinstance(record, Report) else CHECKED)
    worker = session.get(Worker, record.worker_id)
    return worker if fits and is_approved(worker) else None


def of(record: Report | Review):
    return Answer.report_id == record.id if isinstance(record, Report) else Answer.review_id == record.id


def newest(session: Session, record: Report | Review) -> Answer | None:
    return session.exec(select(Answer).where(of(record)).order_by(Answer.id.desc())).first()


def still_stands(session: Session, answer: Answer) -> bool:
    """Not after another answer, an undo, or when the worker took the request back."""
    record = about(session, answer)
    if record is None or newest(session, record).id != answer.id:
        return False
    if isinstance(record, Review):
        return record.status == ("waiting" if answer.kind == QUESTION else answer.kind)
    return record.status in (TOOLS_STAND_AS if record.topic == "tools" else STANDS_AS)[answer.kind]


def was_heard(session: Session, answer: Answer) -> bool:
    """Also if the worker heard the bare decision in a call of their own, before anything was added to it."""
    record = about(session, answer)
    told = isinstance(record, Report) and record.topic in NEED_ANSWER and answer.kind != QUESTION and record.told_in_call
    return bool(answer.told_in_call or told)


# The answer itself


def with_the_same_numbers(spoken: str, words: str) -> str:
    """Nothing if the translation names a number that is not in the manager's words, such as another hour or sum.
    One of them can write it as a word and the other in digits."""
    # The daily report belongs to the pages, which ask this module for news, so it cannot be loaded first.
    from app.morning import numbers
    from app.report_lines import FLOORS, named, numbers_said

    known = numbers_said(words) | set(map(float, named(words, FLOORS)))
    # Half past nine is one word in Hindi, and 9:30 in digits.
    known |= {float(part) for time in re.findall(r"\b(\d{1,2}):(\d\d)\b", spoken) if int(time[0]) + int(time[1]) / 60 in known for part in time}
    return spoken if set(map(float, numbers(spoken))) <= known else ""


def for_the_worker(sarvam: Sarvam, words: str, reads: str, language: str) -> str:
    """The manager's words in the language of the worker, or nothing if they could not be translated. `reads` is the
    language of the console, which tells Marathi and Hindi apart."""
    source = language_of(words, reads)
    if not words or source == language:
        return words
    try:
        return with_the_same_numbers(sarvam.translate(words, source, language).strip(), words)
    except SarvamUnavailable:
        return ""


def write(session: Session, record: Report | Review, kind: str, words: str, spoken: str, who: str, now: datetime) -> Answer:
    """`spoken` is what the worker will hear of the words. Nobody is called yet, and a call for an earlier answer is stopped."""
    worker = session.get(Worker, record.worker_id)
    answer = Answer(
        worker_id=worker.id, kind=kind, words=words, spoken=spoken, language=worker.language, who=who, created_at=now,
        report_id=record.id if isinstance(record, Report) else None,
        review_id=record.id if isinstance(record, Review) else None,
    )
    stop_waiting(session, record)
    session.add(answer)
    session.flush()
    return answer


def stop_waiting(session: Session, record: Report | Review) -> None:
    session.exec(update(Answer).where(of(record), Answer.status == "waiting").values(status="stopped", not_before=None))


def talk_for(session: Session, answer: Answer, now: datetime):
    # The conversation asks this module for news, so it cannot be loaded first.
    from app.conversation import Conversation

    worker = session.get(Worker, answer.worker_id)
    call = Call(phone=worker.phone, worker_id=worker.id, language=answer.language)
    return Conversation(session, None, call, Turn(id="", call_id=""), now)


def message(session: Session, answer: Answer, now: datetime, language: str = "") -> str:
    """One or two sentences for the worker. Said only after the person was checked."""
    talk, record = talk_for(session, answer, now), about(session, answer)
    if language:
        talk.call.language = language
    words = (answer.spoken or answer.words).strip()
    if isinstance(record, Review):
        thing = records.target(session, talk.worker, "cancel", record.draft["fields"]) if record.topic == "cancel" else None
        named = talk.aloud(thing) if thing else record.draft["fields"].get("old", "")
        named = talk.say("about_cancel", old=named) if record.topic == "cancel" else talk.aloud(own_records.as_record(record.draft))
    else:
        named = talk.aloud(record)
    if answer.kind == QUESTION:
        return talk.say("back_question", about=named, words=words)
    if isinstance(record, Review):
        text = talk.say(f"checked_{answer.kind}", about=named)
    elif record.topic == "tools":
        text = talk.say(f"tools_{answer.kind}", item=named)
    else:
        text = own_records.decision(talk.call.language, record, answer.kind)
    return f"{text} {talk.say('back_reason', words=words.rstrip(' .।'))}" if words else text


def mark_told(session: Session, answer: Answer, call_id: str) -> None:
    answer.told_in_call = call_id
    session.add(answer)
    if answer.report_id and answer.kind != QUESTION:
        report = session.get(Report, answer.report_id)
        report.told_in_call = f"{BY_CALL_BACK} {answer.id}"
        session.add(report)


# The call


def why_not(session: Session, worker: Worker, outbound: Outbound) -> str:
    if worker.no_calls:
        return "no_calls"
    if not is_approved(worker):
        return "no_consent"
    allowed = alerting.first_status(worker, outbound)
    return "" if allowed == "waiting" else allowed


def is_night(now: datetime) -> bool:
    return not FIRST_HOUR <= now.astimezone(SITE_TIMEZONE).hour < LAST_HOUR


def is_over(now: datetime) -> bool:
    """No call goes out any more on this day."""
    return now.astimezone(SITE_TIMEZONE).hour >= LAST_HOUR


def can_be_pressed(session: Session, answer: Answer) -> bool:
    return answer.status in NOBODY_RANG and not was_heard(session, answer) and still_stands(session, answer)


def press(session: Session, answer: Answer, now: datetime, who: str, mode: str) -> bool:
    """Only a person does this, and only the first tap counts."""
    if not can_be_pressed(session, answer):
        return False
    pressed = session.exec(
        update(Answer).where(Answer.id == answer.id, Answer.status == answer.status, Answer.told_in_call == "")
        .values(status="waiting", asked_by=who, asked_at=now, not_before=None, mode=mode)
    )
    if pressed.rowcount:
        worker = session.get(Worker, answer.worker_id)
        note(session, answer, who, f"Asked the {'demo ' if mode == 'demo' else ''}voice agent to call {worker.label} back")
    session.commit()
    session.refresh(answer)
    return bool(pressed.rowcount)


def note(session: Session, answer: Answer, who: str, what: str) -> None:
    records.write_down(session, session.get(Worker, answer.worker_id), who, f"{what}: {described(about(session, answer))}")


def described(record: Report | Review) -> str:
    """For the change log, in English like the rest of it."""
    if isinstance(record, Report):
        return records.describe(record)
    from app.review import describe

    return describe(record)


def tries_today(session: Session, now: datetime) -> int:
    midnight = datetime.combine(rules.site_day(now), time.min, SITE_TIMEZONE)
    rung = [tries for kind in CALLS for tries in session.exec(select(kind.tries).where(kind.sent_at >= midnight, kind.mode != "demo"))]
    return sum(datetime.fromisoformat(one["at"]) >= midnight for tries in rung for one in tries)


def place_calls(engine, outbound: Outbound, now: datetime) -> None:
    """One call at a time, and none while an emergency alert needs the phone line. Runs after a press, a result and every half minute."""
    if not outbound.calls_back:
        return
    with alerting.one_at_a_time, Session(engine) as session:
        settle_lost(session, now)
        if is_night(now) or is_line_busy(session, outbound, now):
            return
        ready = select(Answer).where(Answer.status == "waiting", Answer.mode != "demo", or_(Answer.not_before.is_(None), Answer.not_before <= now))
        for answer in session.exec(ready.order_by(Answer.asked_at, Answer.id)).all():
            if place(session, answer, outbound, now):
                return


def is_line_busy(session: Session, outbound: Outbound, now: datetime) -> bool:
    if session.exec(select(Emergency.id).where(Emergency.state == "calling")).first():
        return True
    if session.exec(select(EmergencyCall.id).where(alerting.is_ringing(now))).first():
        return True
    if any(session.exec(select(kind.id).where(kind.status.in_(RINGING), kind.mode != "demo")).first() for kind in CALLS):
        return True
    if session.exec(select(TaskCall.id).where(TaskCall.step.not_in(("", "over")), TaskCall.mode != "demo")).first():
        # This talk goes on after the task was told.
        return True
    still_talks = (Answer.step.not_in(("", "over")), Answer.sent_at > now - LONGEST_TALK, Answer.mode != "demo")
    if session.exec(select(Answer.id).where(*still_talks)).first():
        return True
    since = now - timedelta(minutes=1)
    lately = [one for kind in CALLS for one in session.exec(select(kind.id).where(kind.sent_at > since, kind.mode != "demo"))]
    return len(lately) >= outbound.a_minute


def stopped_by(session: Session, answer: Answer, worker: Worker, outbound: Outbound, now: datetime) -> str:
    """Looked at again right before the phone rings, because all of this can change while a call waits."""
    if was_heard(session, answer):
        return "heard"
    if not still_stands(session, answer):
        return "stopped"
    if now - answer.asked_at > WAITS_AT_MOST:
        return "too_old"
    if tries_today(session, now) >= outbound.most_a_day:
        return "over_limit"
    return why_not(session, worker, outbound)


def place(session: Session, answer: Answer, outbound: Outbound, now: datetime) -> bool:
    """True if the phone line is used now, or cannot be."""
    worker = session.get(Worker, answer.worker_id)
    if reason := stopped_by(session, answer, worker, outbound, now):
        answer.status, answer.not_before = reason, None
        session.add(answer)
        session.commit()
        return False
    ring_up(session, answer, answer.id, outbound, now)
    if answer.status in ("calling", "not_sent"):
        did = "Called" if answer.status == "calling" else "Could not call"
        note(session, answer, BY_AGENT, f"{did} {worker.label} back")
        session.commit()
    return answer.status != "not_sent"


def ring_up(session: Session, call: Answer | TaskCall, name: int | str, outbound: Outbound, now: datetime) -> None:
    """The phone rings now, unless the line is full or refuses. `name` tells the calls apart when the phone agent asks."""
    before = call.sent_at, call.tries
    start(session, call, now)
    # Kept before the call goes out, so a crash in between never calls twice.
    session.commit()
    try:
        outbound.call(
            session.get(Worker, call.worker_id).phone, NAMES[call.language], greeting(session, call),
            {"emergency_call_id": "", "call_back_id": str(name)},
            {"call_back_id": name, "proof": call.proof}, results="call-back",
        )
        call.status = "calling"
    except TooManyCalls:
        call.sent_at, call.tries = before
        call.status, call.step = "waiting", ""
    except CallsNotSent:
        call.sent_at, call.tries = before
        call.status, call.step = "not_sent", ""
    session.add(call)
    session.commit()


def start(session: Session, answer: Answer | TaskCall, now: datetime) -> None:
    answer.status, answer.step, answer.misses, answer.not_before = "sending", "name" if enough_with_a_yes(session, answer) else "who", 0, None
    answer.sent_at, answer.proof = now, secrets.token_urlsafe(24)
    answer.tries = [*answer.tries, {"at": now.isoformat(), "result": ""}]
    session.add(answer)


def enough_with_a_yes(session: Session, call: Answer | TaskCall) -> bool:
    """On a phone that belongs to this one worker the work is told after a clear yes. Otherwise the ID is asked for."""
    if isinstance(call, Answer) and not (call.report_id and about(session, call).topic in FOR_A_YES):
        return False
    worker = session.get(Worker, call.worker_id)
    return [one.id for one in with_phone(session, worker.phone) if one.left_on is None] == [worker.id]


def greeting(session: Session, answer: Answer | TaskCall) -> str:
    """Who is calling and for whom. Nothing yet about what it is."""
    worker = session.get(Worker, answer.worker_id)
    return say(answer.language, "back_name" if answer.step == "name" else "back_hello", site=session.get(Site, worker.site_id).name, name=worker.name)


def end_try(call: Answer | TaskCall, result: str | None) -> str:
    """How a try ended, or nothing if that is known already. What the talk has settled is not changed by it."""
    if not call.tries or call.tries[-1]["result"]:
        return ""
    if call.status in RINGING:
        call.status = "hung_up" if result == "connected" else RESULTS.get(result, "failed")
    call.tries = [*call.tries[:-1], call.tries[-1] | {"result": call.status}]
    call.step = "over"
    return call.status


def record_result(session: Session, answer: Answer, result: str | None, now: datetime) -> None:
    """The same result sent again changes nothing."""
    ringing = answer.status in RINGING
    ended = end_try(answer, result)
    if not ended:
        return
    if ringing:
        # Whoever hung up is not rung again. Nobody was reached by the others, so there is one more try.
        again = ended != "hung_up" and len(answer.tries) < MOST_TRIES
        answer.status, answer.not_before = ("waiting", now + CALL_AGAIN_AFTER) if again else (ended, None)
    session.add(answer)
    worker = session.get(Worker, answer.worker_id)
    note(session, answer, BY_AGENT, f"The call to {worker.label} ended, {LOGGED[ended]}")
    session.commit()


LOGGED = {
    "told": "they heard the answer", "asked": "they heard the question and gave no answer", "answered": "they answered",
    "hung_up": "they hung up", "busy": "the line was busy", "no_answer": "nobody picked up", "failed": "it failed",
    "other_person": "someone else picked up", "not_proven": "it was not clear who picked up", "changed": "the answer had changed",
    "heard": "they had heard it in their own call", "no_calls": "they asked for no more calls",
}


def settle_lost(session: Session, now: datetime) -> None:
    lost = select(Answer).where(Answer.status.in_(RINGING), Answer.sent_at < now - NO_RESULT_AFTER, Answer.mode != "demo")
    for answer in session.exec(lost).all():
        record_result(session, answer, None, now)


# The talk


def hear(session: Session, sarvam: Sarvam, answer: Answer, said: str, now: datetime) -> tuple[str, str]:
    """What to say next, and whether to listen again ("ask") or to end the call ("done")."""
    worker = session.get(Worker, answer.worker_id)
    said = said.strip()[:LONGEST_ANSWER]
    if names_a_danger(said):
        warn(session, answer, worker, said)
        if answer.step == "told":
            keep(session, answer, said)
        return "done", say(answer.language, "danger_to_check")
    if answer.step in PROVING:
        if reply := hear_first(session, sarvam, answer, worker, said):
            return "done", reply
        return check_person(session, sarvam, answer, worker, said, now) or tell(session, answer, now)
    if wants_no_calls(sarvam, said):
        return "done", end_all_calls(session, answer, worker)
    if answer.step == "told":
        return hear_answer(session, sarvam, answer, worker, said, now)
    return "done", say(answer.language, "back_other", name=worker.name)


def hear_first(session: Session, sarvam: Sarvam, call: Answer | TaskCall, worker: Worker, said: str) -> str:
    """Whoever picked up can tell of a danger or want no more calls. Nothing if it is neither, and then the person is checked."""
    if round_words.is_no_calls(said):
        return end_all_calls(session, call, worker)
    if len(said.split()) < 2 or only_digits(said) or is_me(said):
        return end_all_calls(session, call, worker) if says_no_calls(said) else ""
    try:
        heard = sarvam.decide({"worker_said": said}, {**DANGER_QUESTIONS, "no_calls": NO_MORE_CALLS})
    except SarvamUnavailable:
        return end_all_calls(session, call, worker) if says_no_calls(said) else ""
    if is_danger(heard):
        hurt = sounds_hurt(heard, said)
        turn_id = str(uuid5(NAMESPACE_URL, f"{type(call).__name__} {call.id} {len(call.tries)} {said}"))
        keep_heard(session, turn_id, "", worker.phone, worker.id, without_pin(worker, said), hurt)
        return say(call.language, "hurt_to_check" if hurt else "danger_to_check")
    return end_all_calls(session, call, worker) if heard["no_calls"] >= SURE else ""


def says_no_calls(said: str) -> bool:
    # The words for material need the pages of the reports, and those need this module.
    from app import missing

    return missing.says_no_calls(said)


def wants_no_calls(sarvam: Sarvam, said: str) -> bool:
    """If that is the whole answer, it always counts. Beside other words the model decides, and plain code while it cannot be reached."""
    if round_words.is_no_calls(said):
        return True
    if len(said.split()) < 2 or only_digits(said):
        return says_no_calls(said)
    try:
        return sarvam.decide({"worker_said": said}, {"no_calls": NO_MORE_CALLS})["no_calls"] >= SURE
    except SarvamUnavailable:
        return says_no_calls(said)


def no_more_calls(session: Session, worker: Worker) -> None:
    """Whoever does not want calls gets none from now on, also not what waits already. Safety alerts still ring."""
    if worker.no_calls:
        return
    worker.no_calls = True
    session.add(worker)
    for kind in CALLS:
        session.exec(update(kind).where(kind.worker_id == worker.id, kind.status == "waiting").values(status="no_calls", not_before=None))
    records.write_down(session, worker, BY_AGENT, f"{worker.label} asked for no more calls")
    session.commit()


def end_all_calls(session: Session, call: Answer | TaskCall, worker: Worker) -> str:
    """The wish is kept, and this talk ends."""
    no_more_calls(session, worker)
    call.step = "over"
    if call.status in RINGING:
        call.status = "no_calls"
    session.add(call)
    session.commit()
    return f"{round_words.line(call.language, 'no_calls')} {round_words.line(call.language, 'bye')}"


def warn(session: Session, answer: Answer, worker: Worker, said: str) -> None:
    """Whoever picked up, a danger is never lost. A person at the site looks at it."""
    turn_id = f"call back {answer.id} {len(answer.tries)} {len(answer.said)}"
    if session.exec(select(Alert.id).where(Alert.turn_id == turn_id)).first() is None:
        keep_heard(session, turn_id, "", worker.phone, worker.id, without_pin(worker, said))


def finish(session: Session, answer: Answer | TaskCall, status: str, step: str = "over") -> None:
    answer.status, answer.step = status, step
    session.add(answer)
    session.commit()


def is_someone_else(sarvam: Sarvam, said: str) -> bool:
    try:
        return sarvam.decide({"worker_said": said}, {"other_person": OTHER_PERSON})["other_person"] >= LIKELY
    except SarvamUnavailable:
        return False


def only_digits(said: str) -> bool:
    return said != "" and all(letter.isdecimal() or not letter.isalnum() for letter in said)


def check_person(
    session: Session, sarvam: Sarvam, call: Answer | TaskCall, worker: Worker, said: str, now: datetime
) -> tuple[str, str] | None:
    """What to say until it is clear who is on the line, and nothing once it is the worker."""
    if call.step == "name":
        return hear_name(session, sarvam, call, worker, said)
    return hear_pin(session, call, worker, said, now) if call.step == "pin" else hear_who(session, sarvam, call, worker, said, now)


def hear_name(session: Session, sarvam: Sarvam, call: Answer | TaskCall, worker: Worker, said: str) -> tuple[str, str] | None:
    """Their own phone and a clear yes. What is neither a yes nor a no is asked once more."""
    if is_me(said):
        return None
    says = dict.fromkeys(WHO_SAYS, 0.0) if not said or only_digits(said) or only_a_filler(said) else who_says(sarvam, worker, said)
    gives_the_id = bool(worker.number) and str(worker.number) in digit_runs(said)
    is_them, is_other, says_no = says["is_them"] >= SURE or gives_the_id, says["other_person"] >= LIKELY, starts_with_no(said)
    if is_them and not is_other and not says_no:
        return None
    if is_other and (is_them or says["other_name"] >= A_NAME) and not says_no:
        # It can be another worker, or a name that was heard wrong.
        call.step, call.misses = "who", 0
        session.add(call)
        session.commit()
        return "ask", say(call.language, "back_who", name=worker.name)
    if is_other or (says_no and says["is_them"] < SURE):
        finish(session, call, "other_person")
        return "done", until_later(session, call, worker)
    return ask_again(session, call, worker, "back_name_again")


def who_says(sarvam: Sarvam, worker: Worker, said: str) -> dict[str, float]:
    try:
        return sarvam.decide({"worker": worker.name, "worker_said": said}, WHO_SAYS)
    except SarvamUnavailable:
        return dict.fromkeys(WHO_SAYS, 0.0)


def until_later(session: Session, call: Answer | TaskCall, worker: Worker) -> str:
    """Nothing about what it was. It promises another call only for a task, before the night and to somebody who is not away."""
    from app.attendance import on_leave

    again = isinstance(call, TaskCall) and len(call.tries) < MOST_TRIES and not is_night(call.sent_at + CALL_AGAIN_AFTER) and worker.id not in on_leave(session, call.day)
    return say(call.language, "back_later" if again else "back_other", name=worker.name)


def hear_who(session: Session, sarvam: Sarvam, answer: Answer | TaskCall, worker: Worker, said: str, now: datetime) -> tuple[str, str] | None:
    """The name was said by the agent. The employee ID has to come from them."""
    if said and not only_digits(said) and is_someone_else(sarvam, said):
        finish(session, answer, "other_person")
        return "done", until_later(session, answer, worker)
    if worker.number and str(worker.number) in digit_runs(said):
        if not pins.in_use(session, worker):
            return None
        if pins.is_locked(worker, now):
            return not_proven(session, answer, worker)
        answer.step, answer.misses = "pin", 0
        session.add(answer)
        session.commit()
        return "ask", say(answer.language, "ask_pin")
    return ask_again(session, answer, worker, "back_who")


def hear_pin(session: Session, answer: Answer | TaskCall, worker: Worker, said: str, now: datetime) -> tuple[str, str] | None:
    given = "".join(digit_runs(said))
    if len(given) != pins.LENGTH:
        return ask_again(session, answer, worker, "ask_pin")
    if pins.is_right(session, worker, given, now):
        return None
    return not_proven(session, answer, worker) if pins.is_locked(worker, now) else ask_again(session, answer, worker, "pin_wrong")


def ask_again(session: Session, answer: Answer | TaskCall, worker: Worker, line: str) -> tuple[str, str]:
    """Once more. After that nothing is told in this call."""
    answer.misses += 1
    if answer.misses > 1:
        return not_proven(session, answer, worker)
    session.add(answer)
    session.commit()
    return "ask", say(answer.language, line, name=worker.name)


def not_proven(session: Session, answer: Answer | TaskCall, worker: Worker) -> tuple[str, str]:
    finish(session, answer, "not_proven")
    return "done", until_later(session, answer, worker)


def tell(session: Session, answer: Answer, now: datetime) -> tuple[str, str]:
    if was_heard(session, answer):
        finish(session, answer, "heard")
        return "done", say(answer.language, "goodbye", who="")
    if not still_stands(session, answer):
        # It changed while the phone was ringing.
        finish(session, answer, "changed")
        return "done", say(answer.language, "back_changed")
    mark_told(session, answer, BY_CALL_BACK)
    answer.misses = 0
    finish(session, answer, "asked" if answer.kind == QUESTION else "told", "told")
    return "ask" if answer.kind == QUESTION else "done", message(session, answer, now)


def is_the_proof(worker: Worker, said: str) -> bool:
    """Their ID or their PIN and nothing else."""
    given = "".join(digit_runs(said))
    return only_digits(said) and (given == str(worker.number) or (len(given) == pins.LENGTH and is_password(given, worker.pin_hash)))


def without_pin(worker: Worker, said: str) -> str:
    """Their words are shown to others, and their PIN is not."""
    return pins.left_out(said, pins.told_with(said, worker), worker.number) if worker.pin_hash else said


def hear_answer(session: Session, sarvam: Sarvam, answer: Answer, worker: Worker, said: str, now: datetime) -> tuple[str, str]:
    if is_the_proof(worker, said):
        # It was sent once more, because the line that came back got lost.
        return "ask" if answer.kind == QUESTION else "done", message(session, answer, now)
    said = without_pin(worker, said)
    if (not said or only_a_filler(said) or wants_it_again(sarvam, said)) and not answer.misses:
        answer.misses = 1
        session.add(answer)
        session.commit()
        return "ask", message(session, answer, now)
    if said:
        keep(session, answer, said)
    return "done", say(answer.language, "back_noted" if said else "goodbye", who="")


def wants_it_again(sarvam: Sarvam, said: str) -> bool:
    try:
        return sarvam.decide({"worker_said": said}, {"again": AGAIN})["again"] >= SURE
    except SarvamUnavailable:
        return False


def keep(session: Session, answer: Answer, said: str) -> None:
    """In their own words, and nothing is decided from it."""
    if said not in answer.said:
        answer.said = f"{answer.said} / {said}".removeprefix(" / ")[:LONGEST_ANSWER]
    if answer.kind == QUESTION:
        answer.status = "answered"
    session.add(answer)
    session.commit()


# When the worker calls by themselves


def untold(session: Session, call: Call) -> list[Answer]:
    """What this worker has not heard yet. The same call always gets the same list."""
    waiting = select(Answer).where(Answer.worker_id == call.worker_id, Answer.told_in_call.in_(("", call.id)))
    return [
        answer for answer in session.exec(waiting.order_by(Answer.id)).all()
        if still_stands(session, answer) and (answer.told_in_call == call.id or not was_heard(session, answer))
    ]


def news(session: Session, call: Call, now: datetime) -> list[str]:
    """Told once. A call that still waits is then not needed any more."""
    decided = [answer for answer in untold(session, call) if answer.kind != QUESTION]
    for answer in decided:
        now_heard(session, answer, call)
    return [message(session, answer, now, call.language) for answer in decided]


def question_for(session: Session, call: Call, now: datetime) -> str:
    """One in each call. The next one waits for the next call."""
    question = next((answer for answer in untold(session, call) if answer.kind == QUESTION), None)
    if question is None:
        return ""
    now_heard(session, question, call)
    call.asked_by_manager = question.id
    session.add(call)
    return message(session, question, now, call.language)


def now_heard(session: Session, answer: Answer, call: Call) -> None:
    mark_told(session, answer, call.id)
    if answer.status not in RINGING:
        answer.status, answer.not_before = "asked" if answer.kind == QUESTION else "heard", None


def answered_in(session: Session, call: Call, said: str) -> None:
    keep(session, session.get(Answer, call.asked_by_manager), said)
    call.asked_by_manager = None
    session.add(call)


def ask_next_time(session: Session, call: Call) -> None:
    """Something else came first, so the question is still new to them."""
    if call.asked_by_manager and (answer := session.get(Answer, call.asked_by_manager)):
        answer.told_in_call, answer.status = "", ""
        session.add(answer)
    call.asked_by_manager = None
    session.add(call)
