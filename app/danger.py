"""Rings the manager as soon as a danger report comes in."""

from datetime import datetime, timedelta

from sqlmodel import Session, func, select, update

from app.config import Settings
from app.languages import NAMES, say, supported
from app.models import Alert, Worker
from app.outbound import CallsNotSent, Outbound
from app.phones import is_full, typed_phone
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
            # Worded first, so that almost nothing can go wrong between the mark and the call.
            who = person(session, sarvam, settings, phone, alert)
            claimed = session.exec(
                update(Alert)
                .where(Alert.id == alert.id, Alert.called_at.is_(None))
                .values(called_at=now)
            )
            session.commit()
            if not claimed.rowcount:
                continue
            try:
                outbound.call(f"Danger {alert.id}", [who])
            except CallsNotSent:
                alert.called_at = None
                session.add(alert)
                session.commit()


def person(session: Session, sarvam: Sarvam, settings: Settings, phone: str, alert: Alert) -> dict:
    language = supported(settings.manager_language)
    told_by = alert.worker_id or alert.claimed_by
    worker = session.get(Worker, told_by) if told_by else None
    said = alert.said
    if worker is None or worker.language != language:
        try:
            said = sarvam.retell(said, "auto", language)
        except SarvamUnavailable:
            pass
    return {
        "user_phone_number": phone,
        "user_identifier": f"danger-{alert.id}",
        "app_variables": {"emergency_call_id": ""},
        "app_overrides": {
            "initial_language_name": NAMES[language],
            "initial_bot_message": say(language, "danger_call", said=said.strip(" .।")),
        },
    }
