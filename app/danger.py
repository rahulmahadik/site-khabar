"""Rings the manager as soon as a danger report comes in."""

from contextlib import suppress
from datetime import datetime, timedelta
from itertools import chain

from sqlalchemy.exc import OperationalError
from sqlmodel import Session, func, or_, select, update

from app.alarms import open_dangers
from app.config import Settings
from app.languages import ENGLISH, NAMES, language_of, say, supported
from app.models import Alert, Translation, Worker
from app.outbound import CallsNotSent, Outbound
from app.phones import is_full, typed_phone
from app.reading import translate_missing
from app.sarvam import Sarvam, SarvamUnavailable

# A call about something older would only confuse. It is still on the console.
RING_WITHIN = timedelta(hours=1)


def call_manager(
    engine, sarvam: Sarvam, outbound: Outbound, settings: Settings, now: datetime
) -> None:
    """Each report rings once. A call that was not sent is tried again a few minutes later, also after a restart."""
    if not outbound.ready or not is_full(settings.manager_phone):
        return
    phone = typed_phone(settings.manager_phone)
    with Session(engine) as session:
        waiting = session.exec(
            select(Alert).where(
                Alert.state == "live", Alert.called_at.is_(None), Alert.handled_at.is_(None),
                func.coalesce(Alert.live_at, Alert.created_at) >= now - RING_WITHIN,
            )
        ).all()
        for alert in waiting:
            if has_rung_for(session, alert):
                continue
            # Worded first, so that almost nothing can go wrong between the mark and the call.
            language, message = supported(settings.manager_language), message_for(session, sarvam, settings, alert)
            claimed = session.exec(
                update(Alert)
                .where(Alert.id == alert.id, Alert.called_at.is_(None))
                .values(called_at=now)
            )
            session.commit()
            if not claimed.rowcount:
                continue
            try:
                outbound.call(phone, NAMES[language], message, {"emergency_call_id": ""})
            except CallsNotSent:
                alert.called_at = None
                session.add(alert)
                session.commit()


def put_in_english(engine, sarvam: Sarvam, tried: dict) -> None:
    """The words of an open danger are ready in English by the time somebody looks at the screen."""
    missing = {}
    with Session(engine) as session:
        for alert in chain(*open_dangers(session)):
            teller = session.get(Worker, alert.worker_id or alert.claimed_by) if alert.worker_id or alert.claimed_by else None
            language = language_of(alert.said, teller.language if teller else "")
            if language != ENGLISH and session.get(Translation, (alert.said, ENGLISH)) is None:
                missing[alert.said] = language
    if missing:
        # Without it the worker's own words are shown, and the next look at the page asks again.
        with suppress(OperationalError):
            translate_missing(engine, sarvam, tried, missing, ENGLISH)


def has_rung_for(session: Session, alert: Alert) -> bool:
    """Whether the manager was already called about the same danger, told by another worker."""
    same = or_(Alert.same_as == alert.id, Alert.id == alert.same_as)
    return session.exec(select(Alert.id).where(same, Alert.called_at.is_not(None))).first() is not None


def message_for(session: Session, sarvam: Sarvam, settings: Settings, alert: Alert) -> str:
    language = supported(settings.manager_language)
    told_by = alert.worker_id or alert.claimed_by
    worker = session.get(Worker, told_by) if told_by else None
    said = alert.said
    # Words in Latin letters count as English, also when they are Hindi.
    if worker is None or worker.language != language or language_of(said, worker.language) != language:
        try:
            said = sarvam.retell(said, "auto", language)
        except SarvamUnavailable:
            pass
    return say(language, "danger_call", said=said.strip(" .।"))
