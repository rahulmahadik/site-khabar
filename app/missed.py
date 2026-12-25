"""Calls that came while this app was not answering. Their words wait under To check and never count by themselves."""

from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlmodel import Session, select, update

from app import danger_talk, identity, records
from app.health import Health
from app.languages import names_a_danger
from app.models import Alive, Outage, Turn

ALIVE_EVERY = timedelta(seconds=30)
# A gap longer than this means that the app was off.
SILENT_FOR = timedelta(seconds=90)
LONGEST_WORDS = 2000


def note_alive(session: Session, health: Health, now: datetime) -> None:
    """Leaves a mark that the app is running, and writes down the times when it was not or when its tools failed."""
    mark = session.get(Alive, 1) or Alive(id=1, at=now)
    if now - mark.at > SILENT_FOR:
        session.add(Outage(began_at=mark.at, ended_at=now))
    mark.at = now
    session.add(mark)
    trouble = health.phone_trouble
    if trouble:
        session.add(Outage(began_at=trouble[0], ended_at=trouble[1]))
    session.commit()
    if health.phone_trouble == trouble:
        health.phone_trouble = None


def free_unfinished_turns(session: Session) -> None:
    """A recording that was being handled in a crash can be sent again at once."""
    long_ago = datetime.fromisoformat("2000-01-01T00:00:00+00:00")
    session.exec(update(Turn).where(Turn.done.is_(False)).values(started_at=long_ago))
    session.commit()


def was_out(session: Session, health: Health, began: datetime, ended: datetime) -> bool:
    trouble = health.phone_trouble
    if trouble and trouble[0] <= ended and trouble[1] >= began:
        return True
    overlap = select(Outage.id).where(Outage.began_at <= ended, Outage.ended_at >= began)
    return session.exec(overlap).first() is not None


def keep_words(
    session: Session, call_id: str, phone: str, said: str, english: str, at: datetime, only_danger: bool = False
) -> None:
    """Once for each call, however often its transcript arrives. A danger in it also goes on the console."""
    if not (said or english):
        return
    owners = identity.with_phone(session, phone)
    worker = owners[0] if len(owners) == 1 else None
    said, english = (text[:LONGEST_WORDS] for text in (said or english, english))
    draft = {
        "id": str(uuid5(NAMESPACE_URL, f"missed {call_id}")), "topic": "message", "said": [said], "danger": False,
        "about": None, "fields": {"summary": said, "summary_en": english, "missed": True},
    }
    if names_a_danger(f"{said} {english}"):
        danger_talk.keep_heard(session, draft["id"], call_id, phone, worker.id if worker else None, said)
    if not only_danger:
        records.hold_for_review(session, worker, draft, records.Origin("phone", call_id, phone), at)
