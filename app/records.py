"""What a confirmed report turns into: saved, changed, cancelled, or held for a check."""

from dataclasses import dataclass
from datetime import date, datetime, time

from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, select, update

from app import rules
from app.config import SITE_TIMEZONE
from app.models import Alert, Attendance, Change, Payment, PlanLine, Report, Review, Worker, utc_now
from app.topics import NEED_ANSWER, ROUTES

BY_VOICE = "By voice"
# Still worth changing or cancelling. The rest is refused, closed or cancelled already.
LIVE = ("open", "in_progress", "noted", "approved")


def raise_alert(session: Session, turn_id: str, phone: str, worker_id: int | None, said: str):
    """Goes on the console before the worker confirms anything."""
    session.exec(
        insert(Alert)
        .values(
            turn_id=turn_id,
            phone=phone,
            worker_id=worker_id,
            said=said,
            routed_to="manager",
            created_at=utc_now(),
        )
        .on_conflict_do_nothing(index_elements=["turn_id"])
    )
    session.commit()


@dataclass
class Origin:
    """Where a report came from, and who gave it if that was not the worker."""

    source: str
    call_id: str | None
    phone: str
    reporter_id: int | None = None
    gave_pin: bool = False


def write_down(session: Session, worker: Worker, who: str, what: str) -> None:
    """In the change log of the worker's own site, since a call does not belong to one."""
    session.add(Change(site_id=worker.site_id, who=who, what=what))


def save_attendance(
    session: Session, worker: Worker, fields: dict, origin: Origin, now: datetime, who: str
) -> None:
    values = {
        "half_days": fields["half_days"],
        "overtime_minutes": fields["overtime_minutes"],
        "earned_paise": rules.day_pay(worker, fields["half_days"], fields["overtime_minutes"]),
        "source": origin.source,
        "call_id": origin.call_id,
        "reported_by": origin.reporter_id,
        "edited_by": "",
        "updated_at": now,
    }
    day = date.fromisoformat(fields["day"])
    old = rules.find_attendance(session, worker.id, day)
    before, after = describe(old) if old else "", describe(Attendance(**values))
    session.exec(
        insert(Attendance)
        .values(worker_id=worker.id, day=day, **values)
        .on_conflict_do_update(index_elements=["worker_id", "day"], set_=values)
    )
    if before not in ("", after):
        write_down(session, worker, who, f"Changed {worker.label} on {day:%d %b}: {before}. Now: {after}")


def save_record(
    session: Session, worker: Worker, draft: dict, origin: Origin, now: datetime, who: str = BY_VOICE
) -> None:
    """Saves a confirmed draft once. From here on it counts."""
    topic, fields = draft["topic"], draft["fields"]
    if topic == "attendance":
        save_attendance(session, worker, fields, origin, now, who)
        return
    old = target(session, worker, topic, fields)
    if topic == "cancel":
        cancel(session, worker, old, now, who)
        return

    routed_to = "manager" if draft["danger"] else ROUTES[topic]
    only_progress = topic == "work_update" and not fields["blocked"]
    amount = fields.get("amount_rupees")
    leave_from, leave_to = fields.get("leave_from"), fields.get("leave_to")
    said = {
        "draft_id": draft["id"],
        "said": " / ".join(draft["said"]),
        "summary": fields.get("summary", ""),
        "summary_en": fields.get("summary_en", ""),
        "item": fields.get("item", ""),
        "item_count": fields.get("item_count", 0),
        "quantity": fields.get("quantity", ""),
        "amount_paise": amount * 100 if amount else None,
        "leave_from": date.fromisoformat(leave_from) if leave_from else None,
        "leave_to": date.fromisoformat(leave_to) if leave_to else None,
        "call_id": origin.call_id,
        "told_in_call": "",
        "compared": False,
    }
    if old and old.status in LIVE:
        before = describe(old)
        old.sqlmodel_update(said)
        session.add(old)
        write_down(session, worker, who, f"Changed for {worker.label}: {before}. Now: {describe(old)}")
        return
    session.exec(
        insert(Report)
        .values(
            **said,
            worker_id=worker.id,
            topic=topic,
            routed_to=routed_to,
            status="noted" if only_progress else "open",
            danger=draft["danger"],
            source=origin.source,
            reported_by=origin.reporter_id,
            unproven_phone="" if origin.gave_pin or origin.phone == worker.phone else origin.phone,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["draft_id"])
    )
    if fields.get("finished_plan_id"):
        session.exec(
            update(PlanLine)
            .where(PlanLine.id == fields["finished_plan_id"], PlanLine.done_at.is_(None))
            .values(done_at=now, done_in_call=origin.call_id)
        )


def hold_for_review(
    session: Session, worker: Worker | None, draft: dict, origin: Origin, now: datetime
) -> None:
    """Keeps a report apart from the records until a supervisor has checked it."""
    session.exec(
        insert(Review)
        .values(
            draft_id=draft["id"],
            topic=draft["topic"],
            draft=draft,
            worker_id=worker.id if worker else None,
            reporter_id=origin.reporter_id,
            phone=origin.phone,
            source=origin.source,
            call_id=origin.call_id,
            status="waiting",
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["draft_id"])
    )


def describe(record: Attendance | Report) -> str:
    if isinstance(record, Attendance):
        overtime = rules.hours_text(record.overtime_minutes).lower()
        return f"{rules.day_text(record.half_days).lower()}, overtime {overtime}"
    if record.topic in NEED_ANSWER:
        return rules.describe_request(record)
    if record.item:
        return rules.with_quantity(record.item, str(record.item_count or ""))
    return record.summary_en or record.summary


def told_today(session: Session, worker: Worker, today: date) -> list[Attendance | Report]:
    """What this worker has reported for themselves today and could still change, newest first."""
    since = datetime.combine(today, time(), SITE_TIMEZONE)
    reports = session.exec(
        select(Report)
        .where(
            Report.worker_id == worker.id,
            Report.reported_by.is_(None),
            Report.status.in_(LIVE),
            Report.created_at >= since,
        )
        .order_by(Report.id.desc())
    ).all()
    row = rules.find_attendance(session, worker.id, today)
    return [*([row] if row else []), *reports]


def topic_of(record: Attendance | Report) -> str:
    return "attendance" if isinstance(record, Attendance) else record.topic


def target(session: Session, worker: Worker, topic: str, fields: dict) -> Attendance | Report | None:
    """The saved record this draft would change or cancel."""
    if "attendance" in (topic, fields.get("what")):
        return rules.find_attendance(session, worker.id, date.fromisoformat(fields["day"]))
    return session.get(Report, fields["replaces"]) if fields.get("replaces") else None


def already_settled(session: Session, record: Attendance | Report | None) -> str:
    """Why a person has to look before this record changes, or nothing if the worker may change it."""
    if record is None:
        return ""
    if isinstance(record, Report):
        if record.topic == "safety":
            return "A safety report"
        if record.paid_at:
            return "Already paid"
        return {"approved": "Already approved", "in_progress": "Someone is working on it"}.get(record.status, "")
    if record.edited_by:
        return "Set in the console"
    approved = select(Review).where(
        Review.worker_id == record.worker_id, Review.topic == "attendance", Review.status == "approved"
    )
    if any(review.draft["fields"]["day"] == record.day.isoformat() for review in session.exec(approved)):
        return "Already approved"
    paid = select(Payment.id).where(Payment.worker_id == record.worker_id, Payment.day >= record.day)
    return "Paid since then" if session.exec(paid).first() else ""


def cancel(session: Session, worker: Worker, old: Attendance | Report | None, now: datetime, who: str) -> None:
    if isinstance(old, Attendance):
        write_down(session, worker, who, f"Cancelled {worker.label} on {old.day:%d %b}: {describe(old)}")
        session.delete(old)
    elif old and old.status in LIVE:
        write_down(session, worker, who, f"Cancelled for {worker.label}: {describe(old)}")
        old.status, old.decided_at = "cancelled", now
        session.add(old)
        keep_the_others_open(session, old.id)
        if old.topic == "work_update":
            finished = update(PlanLine).where(PlanLine.worker_id == worker.id, PlanLine.done_in_call == old.call_id)
            session.exec(finished.values(done_at=None, done_in_call=None))


def keep_the_others_open(session: Session, report_id: int) -> None:
    """One worker has their gear. The next one who asked now carries the issue."""
    others = session.exec(select(Report).where(Report.same_as == report_id).order_by(Report.id)).all()
    for other in others:
        other.same_as = None if other is others[0] else others[0].id
        session.add(other)
