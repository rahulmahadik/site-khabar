"""How much a caller is trusted. Only an approved worker can start an alarm. Anyone else is checked first."""

from dataclasses import dataclass
from datetime import datetime, time

from sqlmodel import Session, func, select, update

from app.config import SITE_TIMEZONE
from app.identity import with_phone
from app.models import Alert, Blocked, Call, Report, Review, Site, Visit, Worker, utc_now
from app.rules import site_day

UNKNOWN = "Unknown caller"


@dataclass
class Outsider:
    """Stands where a page expects the worker who reported something, when it was nobody on the list."""

    name: str
    id: None = None
    number: None = None
    phone: str = ""
    language: str = ""

    @property
    def label(self) -> str:
        return self.name


def is_approved(worker: Worker | None) -> bool:
    return worker is not None and worker.verified and worker.left_on is None


def waits_for_approval(worker: Worker | None) -> bool:
    return worker is not None and not worker.verified and worker.left_on is None


def is_blocked(session: Session, phone: str) -> bool:
    return session.exec(select(Blocked.id).where(Blocked.phone == phone)).first() is not None


def held_back(session: Session, call: Call) -> str:
    """The sentence for a caller nothing but a danger is taken from, or nothing for everyone else."""
    if is_blocked(session, call.phone):
        return "blocked"
    if call.source != "phone" or any(is_approved(owner) for owner in with_phone(session, call.phone)):
        return ""
    # Nobody knows yet which site they mean, so the highest limit counts.
    most = session.exec(select(func.max(Site.unknown_calls))).one() or Site().unknown_calls
    midnight = datetime.combine(site_day(call.created_at), time.min, SITE_TIMEZONE)
    calls = select(func.count()).select_from(Call).where(
        Call.phone == call.phone, Call.source == "phone", Call.created_at >= midnight, Call.created_at <= call.created_at
    )
    reports = select(func.count()).select_from(Review).where(Review.phone == call.phone, Review.created_at >= midnight)
    visits = select(func.count()).select_from(Visit).where(Visit.phone == call.phone, Visit.created_at >= midnight)
    told = session.exec(reports).one() + session.exec(visits).one()
    too_many = session.exec(calls).one() > most or told >= most
    return "too_many_calls" if too_many else ""


def is_trusted(session: Session, phone: str, worker_id: int | None) -> bool:
    """An approved worker's own phone, or someone who gave an approved worker's ID on another phone."""
    if is_blocked(session, phone):
        return False
    if any(is_approved(owner) for owner in with_phone(session, phone)):
        return True
    return is_approved(session.get(Worker, worker_id) if worker_id else None)


def given_by(report: Report, worker: Worker | None) -> Worker | Outsider:
    return worker or Outsider(report.from_outside or UNKNOWN)


def names_of(reporter: Worker | None, worker: Worker | Outsider) -> str:
    """Who told it, and for whom if that was someone else. Every page says it the same way."""
    return f"{reporter.label}, for {worker.label}" if reporter and reporter.id != worker.id else worker.label


def with_giver(rows) -> list[tuple[Report, Worker | Outsider]]:
    return [(report, given_by(report, worker)) for report, worker in rows]


def to_confirm(session: Session) -> list[list[Alert]]:
    """Dangers told by anyone else, newest first. What one number said is one item."""
    waiting = select(Alert).where(Alert.state == "to_confirm").order_by(Alert.id.desc())
    groups: dict[str, list[Alert]] = {}
    for alert in session.exec(waiting):
        groups.setdefault(alert.phone or alert.turn_id, []).append(alert)
    return list(groups.values())


def now_known(session: Session, call: Call) -> Alert | None:
    """The caller has given their ID. The newest danger they told before it can now be asked about."""
    if not is_trusted(session, call.phone, call.worker_id):
        return None
    waiting = (Alert.call_id == call.id, Alert.state == "to_confirm")
    session.exec(update(Alert).where(*waiting).values(state="asking", moved_at=utc_now(), claimed_by=call.worker_id))
    asked = select(Alert).where(Alert.call_id == call.id, Alert.state == "asking").order_by(Alert.id.desc())
    return session.exec(asked.execution_options(populate_existing=True)).first()
