"""A worker's own PIN, for calling from a phone that is not theirs. Off unless the site turns it on."""

import re
from datetime import datetime, timedelta

from sqlmodel import Session, update

from app.models import Site, Worker
from app.passwords import hash_password, is_password
from app.records import BY_VOICE, write_down

LENGTH = 4
MAX_TRIES = 3
LOCKED_FOR = timedelta(minutes=30)


def in_use(session: Session, worker: Worker) -> bool:
    site = session.get(Site, worker.site_id) if worker.site_id else None
    return bool(site and site.worker_pins and worker.pin_hash and worker.verified and worker.left_on is None)


def is_locked(worker: Worker, now: datetime) -> bool:
    return worker.pin_locked_until is not None and worker.pin_locked_until > now


def is_right(session: Session, worker: Worker, given: str, now: datetime) -> bool:
    """Wrong tries add up over every call, and are saved at once so hanging up does not hide them."""
    if is_locked(worker, now):
        return False
    if is_password(given, worker.pin_hash):
        worker.pin_failures = 0
        session.add(worker)
        return True
    count = update(Worker).where(Worker.id == worker.id).values(pin_failures=Worker.pin_failures + 1)
    session.exec(count)
    session.refresh(worker)
    if worker.pin_failures >= MAX_TRIES:
        worker.pin_failures, worker.pin_locked_until = 0, now + LOCKED_FOR
        write_down(session, worker, BY_VOICE, f"Locked the PIN of {worker.label} after {MAX_TRIES} wrong tries")
    session.add(worker)
    session.commit()
    return False


def why_not(pin: str, number: int | None) -> str:
    """What is wrong with a PIN the manager typed, or nothing."""
    if not re.fullmatch(rf"[0-9]{{{LENGTH}}}", pin):
        return "Enter 4 digits."
    if pin == str(number) or len(set(pin)) == 1 or pin in ("1234", "4321"):
        return "This is too easy to guess."
    return ""


def set_pin(worker: Worker, pin: str) -> None:
    worker.pin_hash = hash_password(pin) if pin else ""
    worker.pin_failures, worker.pin_locked_until = 0, None
