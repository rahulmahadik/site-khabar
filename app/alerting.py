"""The rules of an emergency alert: who is called and in which order, who is called again, and what each result means.

A person starts it. The app then places one call after another, so that stopping it stops everyone still waiting.
"""

import secrets
from datetime import datetime, timedelta
from threading import Lock

from sqlalchemy import and_, or_, update
from sqlmodel import Session, func, select

from app import rules
from app.languages import NAMES, say
from app.models import (
    Attendance,
    Change,
    DayTimes,
    Emergency,
    EmergencyAttempt,
    EmergencyCall,
    Worker,
)
from app.outbound import CallsNotSent, Outbound, TooManyCalls
from app.sarvam import Sarvam, SarvamUnavailable

NO_RESULT_AFTER = timedelta(minutes=5)
CALL_AGAIN_AFTER = timedelta(minutes=1)
# The first call and one more.
MOST_CALLS_EACH = 2
NEVER_CALLED = ("sample", "no_consent", "not_on_test_list")
RESULTS = {"connected": "answered", "busy": "busy", "no_answer": "no_answer"}
# What the demo shows instead of calling anyone.
MADE_UP = ["safe", "safe", "no_answer", "safe", "needs_help", "safe", "answered", "safe"]
# Two taps, or a result and the clock, can arrive in the same moment.
one_at_a_time = Lock()


def latest(session: Session) -> Emergency | None:
    """The alert being written or called right now."""
    return session.exec(
        select(Emergency)
        .where(Emergency.state.in_(("draft", "calling")))
        .order_by(Emergency.created_at.desc())
    ).first()


def calls_of(session: Session, emergency: Emergency) -> list[tuple[EmergencyCall, Worker]]:
    return session.exec(
        select(EmergencyCall, Worker)
        .join(Worker, Worker.id == EmergencyCall.worker_id)
        .where(EmergencyCall.emergency_id == emergency.id)
        .order_by(EmergencyCall.here.desc(), Worker.name)
    ).all()


def first_status(worker: Worker, outbound: Outbound) -> str:
    if not worker.phone.startswith("+") or worker.phone.startswith("+910"):
        return "sample"
    if not worker.agreed_to_calls:
        return "no_consent"
    return "waiting" if outbound.may_call(worker.phone) else "not_on_test_list"


def who_is_here(session: Session, now: datetime) -> set[int]:
    """Marked present today, or said that they came and not that they left."""
    today = rules.site_day(now)
    present = session.exec(select(Attendance.worker_id).where(Attendance.day == today))
    came = select(DayTimes.worker_id).where(DayTimes.day == today, DayTimes.came.is_not(None), DayTimes.left.is_(None))
    return {*present, *session.exec(came)}


def write_draft(
    session: Session, sarvam: Sarvam, outbound: Outbound, text: str, language: str, now: datetime
) -> Emergency:
    """Puts the alert into every worker's language. Nobody is called yet."""
    workers = session.exec(rules.working()).all()
    here = who_is_here(session, now)
    texts, untranslated = {}, []
    for target in sorted({worker.language for worker in workers}):
        try:
            texts[target] = text if target == language else sarvam.translate(text, language, target)
        except SarvamUnavailable:
            texts[target] = text
            untranslated.append(target)
    with one_at_a_time:
        if already := latest(session):
            return already
        emergency = Emergency(text=text, texts=texts, untranslated=untranslated)
        session.add(emergency)
        session.flush()
        for worker in workers:
            session.add(
                EmergencyCall(
                    emergency_id=emergency.id,
                    worker_id=worker.id,
                    language=worker.language,
                    status=first_status(worker, outbound),
                    here=worker.id in here,
                    proof=secrets.token_urlsafe(24),
                )
            )
        session.commit()
    return emergency


def is_ringing(now: datetime):
    return and_(EmergencyCall.status.in_(("sending", "calling")), EmergencyCall.sent_at >= now - NO_RESULT_AFTER)


def can_be_called(now: datetime):
    """Everyone still waiting for the first call, or for the second one because they have not said that they are safe."""
    second = and_(
        EmergencyCall.answer == "",
        EmergencyCall.sent_at < now - CALL_AGAIN_AFTER,
        EmergencyCall.status.in_(("busy", "no_answer", "failed", "answered", "sending", "calling")),
    )
    first = and_(EmergencyCall.status == "waiting", EmergencyCall.answer == "")
    return EmergencyCall.sends < MOST_CALLS_EACH, or_(first, second), ~is_ringing(now)


def placed(session: Session, emergency: Emergency) -> int:
    return session.exec(select(func.coalesce(func.sum(EmergencyCall.sends), 0)).where(EmergencyCall.emergency_id == emergency.id)).one()


def next_call(session: Session, outbound: Outbound, now: datetime) -> EmergencyCall | None:
    """The next person to call, if the plan and the limits leave room for a call now."""
    # A call that got no result yet may still be going on, whichever alert it belongs to.
    ringing = session.exec(select(func.count()).select_from(EmergencyCall).where(EmergencyCall.sent_at.is_not(None), is_ringing(now))).one()
    lately = session.exec(select(func.count()).select_from(EmergencyCall).where(EmergencyCall.sent_at > now - timedelta(minutes=1))).one()
    if ringing >= outbound.at_once or lately >= outbound.a_minute:
        return None
    for emergency in session.exec(select(Emergency).where(Emergency.state == "calling").order_by(Emergency.started_at)).all():
        if placed(session, emergency) >= outbound.most_for_an_alert:
            continue
        # Nobody is called twice before everyone was called once.
        order = (EmergencyCall.sends, EmergencyCall.here.desc(), EmergencyCall.sent_at, EmergencyCall.worker_id)
        found = select(EmergencyCall).where(EmergencyCall.emergency_id == emergency.id, *can_be_called(now)).order_by(*order)
        if call := session.exec(found).first():
            return call
    return None


def place_calls(engine, outbound: Outbound, now: datetime) -> None:
    """Runs when an alert starts, when a call ends and every half minute, so a restart loses nothing."""
    if not outbound.ready:
        return
    with one_at_a_time, Session(engine) as session:
        while call := next_call(session, outbound, now):
            worker, emergency = session.get(Worker, call.worker_id), session.get(Emergency, call.emergency_id)
            allowed = first_status(worker, outbound) if worker.verified and worker.left_on is None else "no_consent"
            if allowed != "waiting":
                call.status = allowed
                session.add(call)
                session.commit()
                continue
            before = call.status, call.sent_at
            # Kept before the call goes out, so a crash in between never calls twice.
            call.status, call.sends, call.sent_at = "sending", call.sends + 1, now
            session.add(call)
            session.commit()
            try:
                outbound.call(
                    worker.phone, NAMES[call.language], spoken_alert(emergency, call.language),
                    {"emergency_call_id": call.id}, {"emergency_call_id": call.id, "proof": call.proof},
                )
                call.status = "calling"
            except TooManyCalls:
                call.status, call.sent_at = before
                call.sends -= 1
                session.add(call)
                session.commit()
                return
            except CallsNotSent:
                call.status, call.sends = "not_sent", call.sends - 1
            session.add(call)
            session.commit()


def spoken_alert(emergency: Emergency, language: str) -> str:
    return say(language, "alert_call", alert=emergency.texts[language].strip(" .।"))


def start(session: Session, emergency: Emergency, now: datetime, who: str, mode: str) -> bool:
    """Only the first tap starts it."""
    started = session.exec(
        update(Emergency)
        .where(Emergency.id == emergency.id, Emergency.state == "draft")
        .values(state="calling", started_at=now, mode=mode)
    )
    if started.rowcount:
        session.add(Change(who=who, what=f"Started the emergency alert: {emergency.text}"))
    session.commit()
    return bool(started.rowcount)


def make_up_results(session: Session, emergency: Emergency, now: datetime) -> None:
    """For the demo, which never calls anyone."""
    for number, (call, _worker) in enumerate(calls_of(session, emergency)):
        result = MADE_UP[number % len(MADE_UP)]
        call.sent_at, call.sends = now, 2 if result == "no_answer" else 1
        call.status = "answered" if result in ("safe", "needs_help") else result
        call.answer = result if result in ("safe", "needs_help") else ""
        session.add(call)
    session.commit()


def send_again(session: Session, emergency: Emergency) -> int:
    """Those whose phone never rang go back in the queue."""
    again = update(EmergencyCall).where(EmergencyCall.emergency_id == emergency.id, EmergencyCall.status == "not_sent")
    found = session.exec(again.values(status="waiting", sent_at=None))
    session.commit()
    return found.rowcount


def close(session: Session, emergency: Emergency, now: datetime, who: str) -> None:
    if emergency.state not in ("draft", "calling"):
        return
    emergency.state = "cancelled" if emergency.state == "draft" else "ended"
    emergency.ended_at = now
    session.add(emergency)
    session.add(Change(who=who, what=f"{emergency.state.capitalize()} the emergency alert: {emergency.text}"))
    session.commit()


def record_attempt(session: Session, attempt_id: str, call: EmergencyCall, result: str | None) -> None:
    """Counts each attempt once. A late "no answer" never hides an answered call."""
    if session.get(EmergencyAttempt, attempt_id):
        return
    session.add(EmergencyAttempt(id=attempt_id, call_id=call.id))
    if call.status != "answered":
        call.status = RESULTS.get(result, "failed")
    session.add(call)
    session.commit()


def record_answer(session: Session, call: EmergencyCall, answer: str) -> None:
    """A call for help stays until the alert ends, even if "safe" arrives later."""
    if call.answer != "needs_help":
        call.answer = answer
    session.add(call)
    session.commit()


def summary(calls: list[tuple[EmergencyCall, Worker]]) -> dict[str, int]:
    count = {"safe": 0, "needs_help": 0, "not_confirmed": 0, "not_called": 0}
    for call, _worker in calls:
        if call.answer:
            count[call.answer] += 1
        else:
            count["not_called" if call.status in NEVER_CALLED else "not_confirmed"] += 1
    return count
