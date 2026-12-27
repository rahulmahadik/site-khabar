"""A worker's own PIN, for calling from a phone that is not theirs. Off unless the site turns it on."""

import re
from collections.abc import Iterable
from datetime import datetime, timedelta
from threading import Lock

from sqlmodel import Session, update

from app.models import Site, Worker
from app.passwords import hash_password, is_password
from app.records import BY_VOICE, write_down
from app.spoken_numbers import digit_runs, without_number

LENGTH = 4
MAX_TRIES = 3
LOCKED_FOR = timedelta(minutes=30)
# Checking takes a moment. Many tries at once would all begin before the first wrong one is counted.
one_at_a_time = Lock()


def in_use(session: Session, worker: Worker) -> bool:
    site = session.get(Site, worker.site_id) if worker.site_id else None
    return bool(site and site.worker_pins and worker.pin_hash and worker.verified and worker.left_on is None)


def is_locked(worker: Worker, now: datetime) -> bool:
    return worker.pin_locked_until is not None and worker.pin_locked_until > now


def worth_trying(run: str, numbers: Iterable[int | None]) -> str:
    """The digits that can hold a PIN. A phone number is left out, unless it begins with an ID, since each try takes time."""
    is_phone = len(run) == 10 or (len(run) == 12 and run.startswith("91"))
    return "" if is_phone and not run.startswith(tuple(map(str, numbers))) else run[: 4 * LENGTH]


def told_with(words: str, worker: Worker) -> str:
    """The worker's PIN, if the words hold it, also right behind the ID."""
    runs = [worth_trying(run, [worker.number]) for run in digit_runs(words)]
    fours = dict.fromkeys(run[at : at + LENGTH] for run in runs for at in range(len(run) - LENGTH + 1))
    return next((four for four in fours if four != str(worker.number) and is_password(four, worker.pin_hash)), "")


def left_out(words: str, pin: str, *numbers: int | None) -> str:
    """The words without this PIN, also where it was written in one piece with the ID."""
    for run in [*(f"{number}{pin}" for number in numbers if pin), pin]:
        words = without_number(words, run)
    return words


def not_repeated(words: str, worker: Worker) -> str:
    """The words without anything that could be a PIN, right or wrong, so that nobody can find out with it which one is right."""
    for run in digit_runs(words):
        if len(run.removeprefix(str(worker.number))) == LENGTH:
            words = without_number(words, run)
    return words


def is_right(session: Session, worker: Worker, given: str, now: datetime) -> bool:
    """Wrong tries add up over every call, and are saved at once so hanging up does not hide them."""
    with one_at_a_time:
        session.refresh(worker, ["pin_failures", "pin_locked_until"])
        return check(session, worker, given, now)


def check(session: Session, worker: Worker, given: str, now: datetime) -> bool:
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
