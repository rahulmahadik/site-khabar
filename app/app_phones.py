"""The phones with the app on them. A phone is added with a code that works once, and the manager can switch it off."""

import secrets
from datetime import datetime, timedelta

from sqlmodel import Session, delete, select

from app.auth import digest
from app.models import AppPhone, Worker

CODE_LASTS = timedelta(minutes=10)


def new_code(session: Session, worker: Worker, now: datetime, who: str) -> str:
    """Only the newest code of a worker works."""
    session.exec(delete(AppPhone).where(AppPhone.worker_id == worker.id, AppPhone.token_hash.is_(None)))
    code = secrets.token_urlsafe(24)
    until = (now + CODE_LASTS).timestamp()
    session.add(AppPhone(worker_id=worker.id, code_hash=digest(code), code_until=until, added_by=who, created_at=now))
    return code


def phones_of(session: Session, worker: Worker) -> list[AppPhone]:
    added = select(AppPhone).where(AppPhone.worker_id == worker.id, AppPhone.token_hash.is_not(None))
    return list(session.exec(added.order_by(AppPhone.id.desc())))


def forget_phones(session: Session, worker: Worker) -> None:
    session.exec(delete(AppPhone).where(AppPhone.worker_id == worker.id))
