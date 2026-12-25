"""How much a caller is trusted. Only an approved worker can start an alarm. Anyone else is checked first."""

from dataclasses import dataclass

from sqlmodel import Session, select, update

from app.identity import with_phone
from app.models import Alert, Call, Report, Worker, utc_now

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


def is_trusted(session: Session, phone: str, worker_id: int | None) -> bool:
    """An approved worker's own phone, or someone who gave an approved worker's ID on another phone."""
    if any(is_approved(owner) for owner in with_phone(session, phone)):
        return True
    return is_approved(session.get(Worker, worker_id) if worker_id else None)


def given_by(report: Report, worker: Worker | None) -> Worker | Outsider:
    return worker or Outsider(report.from_outside or UNKNOWN)


def with_giver(rows) -> list[tuple[Report, Worker | Outsider]]:
    return [(report, given_by(report, worker)) for report, worker in rows]


def to_confirm(session: Session) -> list[list[Alert]]:
    """Dangers told by anyone else, newest first. What one number said is one item."""
    waiting = select(Alert).where(Alert.state == "to_confirm").order_by(Alert.id.desc())
    groups: dict[str, list[Alert]] = {}
    for alert in session.exec(waiting):
        groups.setdefault(alert.phone or alert.turn_id, []).append(alert)
    return list(groups.values())


def now_known(session: Session, call: Call) -> None:
    """The caller has given their ID, so a danger they told before it no longer waits."""
    if is_trusted(session, call.phone, call.worker_id):
        waiting = update(Alert).where(Alert.call_id == call.id, Alert.state == "to_confirm")
        session.exec(waiting.values(state="live", live_at=utc_now(), claimed_by=call.worker_id))
