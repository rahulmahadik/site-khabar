"""The rules of an emergency alert: who is called, who is called again, and what each result means."""

from datetime import datetime, timedelta

from sqlalchemy import or_, update
from sqlmodel import Session, func, select

from app import rules
from app.languages import NAMES, say
from app.models import Change, Emergency, EmergencyAttempt, EmergencyCall, Worker, new_id
from app.outbound import CallsNotSent, Outbound
from app.sarvam import Sarvam, SarvamUnavailable

NO_RESULT_AFTER = timedelta(minutes=5)
NEVER_CALLED = ("sample", "no_consent")
RESULTS = {"connected": "answered", "busy": "busy", "no_answer": "no_answer"}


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
        .order_by(Worker.name)
    ).all()


def first_status(worker: Worker) -> str:
    if not worker.phone.startswith("+") or worker.phone.startswith("+910"):
        return "sample"
    return "waiting" if worker.agreed_to_calls else "no_consent"


def write_draft(session: Session, sarvam: Sarvam, text: str, language: str) -> Emergency:
    """Puts the alert into every worker's language. Nobody is called yet."""
    workers = session.exec(rules.working()).all()
    texts, untranslated = {}, []
    for target in sorted({worker.language for worker in workers}):
        try:
            texts[target] = text if target == language else sarvam.translate(text, language, target)
        except SarvamUnavailable:
            texts[target] = text
            untranslated.append(target)
    emergency = Emergency(text=text, texts=texts, untranslated=untranslated)
    session.add(emergency)
    session.flush()
    for worker in workers:
        session.add(
            EmergencyCall(
                emergency_id=emergency.id,
                worker_id=worker.id,
                language=worker.language,
                status=first_status(worker),
            )
        )
    session.commit()
    return emergency


def can_be_called(now: datetime):
    """Everyone not known to be safe, except calls that may still be ringing."""
    return (
        EmergencyCall.answer == "",
        EmergencyCall.status.not_in(NEVER_CALLED),
        or_(
            EmergencyCall.status.not_in(("sending", "calling")),
            EmergencyCall.sent_at < now - NO_RESULT_AFTER,
        ),
    )


def how_many_left(session: Session, emergency: Emergency, now: datetime) -> int:
    return session.exec(
        select(func.count())
        .select_from(EmergencyCall)
        .where(EmergencyCall.emergency_id == emergency.id, *can_be_called(now))
    ).one()


def call_everyone_left(
    session: Session, outbound: Outbound, emergency: Emergency, now: datetime
) -> None:
    """Claims each call before sending, so a double tap never calls twice."""
    batch = new_id()
    session.exec(
        update(EmergencyCall)
        .where(EmergencyCall.emergency_id == emergency.id, *can_be_called(now))
        .values(status="sending", batch=batch, sent_at=now)
    )
    session.commit()
    calls = session.exec(
        select(EmergencyCall, Worker)
        .join(Worker, Worker.id == EmergencyCall.worker_id)
        .where(EmergencyCall.batch == batch)
    ).all()
    if not calls:
        return
    people = [
        {
            "user_phone_number": worker.phone,
            "user_identifier": call.id,
            "app_variables": {"emergency_call_id": call.id},
            "app_overrides": {
                "initial_language_name": NAMES[call.language],
                "initial_bot_message": spoken_alert(emergency, call.language),
            },
        }
        for call, worker in calls
    ]
    try:
        outbound.call(f"Alert {batch[:8]}", people)
        status = "calling"
    except CallsNotSent:
        status = "not_sent"
    session.exec(
        update(EmergencyCall)
        .where(EmergencyCall.batch == batch, EmergencyCall.status == "sending")
        .values(status=status)
    )
    session.commit()


def spoken_alert(emergency: Emergency, language: str) -> str:
    return say(language, "alert_call", alert=emergency.texts[language].strip(" .।"))


def start(session: Session, outbound: Outbound, emergency: Emergency, now: datetime, who: str) -> None:
    started = session.exec(
        update(Emergency)
        .where(Emergency.id == emergency.id, Emergency.state == "draft")
        .values(state="calling", started_at=now)
    )
    if started.rowcount:
        session.add(Change(who=who, what=f"Started the emergency alert: {emergency.text}"))
    session.commit()
    if started.rowcount:
        call_everyone_left(session, outbound, emergency, now)


def close(session: Session, emergency: Emergency, now: datetime, who: str) -> None:
    if emergency.state not in ("draft", "calling"):
        return
    emergency.state = "cancelled" if emergency.state == "draft" else "ended"
    emergency.ended_at = now
    session.add(emergency)
    session.add(Change(who=who, what=f"{emergency.state.capitalize()} the emergency alert: {emergency.text}"))
    session.commit()


def record_attempt(session: Session, attempt_id: str, call_id: str, connectivity: str | None) -> None:
    """Counts each attempt once. A late "no answer" never hides an answered call."""
    call = session.get(EmergencyCall, call_id)
    if call is None or session.get(EmergencyAttempt, attempt_id):
        return
    session.add(EmergencyAttempt(id=attempt_id, call_id=call.id))
    if call.status != "answered":
        call.status = RESULTS.get(connectivity, "failed")
    session.add(call)
    session.commit()


def record_answer(session: Session, call: EmergencyCall, answer: str) -> None:
    """A call for help stays until the alert ends, even if "safe" arrives later."""
    if call.answer != "needs_help":
        call.answer = answer
    call.status = "answered"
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
