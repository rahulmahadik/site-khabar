"""What a confirmed report turns into: saved, changed, cancelled, or held for a check."""

from dataclasses import dataclass
from datetime import date, datetime, time

from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, and_, or_, select, update

from app import alarms, hours, rules
from app.callers import is_trusted
from app.config import SITE_TIMEZONE
from app.models import (
    Alert,
    Attendance,
    Call,
    Change,
    DayTimes,
    Payment,
    PlanLine,
    Report,
    Review,
    Ride,
    Worker,
    utc_now,
)
from app.topics import NEED_ANSWER, ROUTES

BY_VOICE = "By voice"
TOPIC_OF = {Attendance: "attendance", DayTimes: "times", Ride: "transport"}
Record = Attendance | DayTimes | Ride | Report
# Still worth changing or cancelling. The rest is refused, closed or cancelled already.
LIVE = ("open", "in_progress", "noted", "approved")


def raise_alert(
    session: Session, turn_id: str, call_id: str, phone: str, worker_id: int | None, said: str, about_id: int | None = None,
    hurt: bool = False,
) -> Alert:
    """Shows on the console as being checked, while an approved worker is asked. From anyone else it waits until a person
    has confirmed it."""
    call = session.get(Call, call_id)
    claimed_by = call.worker_id if call and not worker_id else None
    trusted = is_trusted(session, phone, worker_id or claimed_by)
    now = utc_now()
    session.exec(
        insert(Alert)
        .values(
            turn_id=turn_id,
            call_id=call_id,
            phone=phone,
            worker_id=worker_id,
            claimed_by=claimed_by,
            about_id=about_id,
            said=said,
            state=alarms.ASKING if trusted else alarms.TO_CONFIRM,
            hurt=hurt,
            moved_at=now if trusted else None,
            compared=False,
            reason="",
            decided_by="",
            routed_to="manager",
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["turn_id"])
    )
    session.commit()
    return session.exec(select(Alert).where(Alert.turn_id == turn_id)).one()


def waits_to_be_confirmed(session: Session, call_id: str) -> bool:
    waiting = select(Alert.id).where(Alert.call_id == call_id, Alert.state == "to_confirm")
    return session.exec(waiting).first() is not None


@dataclass
class Origin:
    """Where a report came from, and who gave it if that was not the worker."""

    source: str
    call_id: str | None
    phone: str
    reporter_id: int | None = None
    gave_pin: bool = False
    # When it was said, if a person approved it later.
    told_at: datetime | None = None


def write_down(session: Session, worker: Worker, who: str, what: str) -> None:
    """In the change log of the worker's own site, since a call does not belong to one."""
    session.add(Change(site_id=worker.site_id, who=who, what=what))


def save_attendance(
    session: Session, worker: Worker, fields: dict, origin: Origin, now: datetime, who: str
) -> None:
    values = {
        "half_days": fields["half_days"],
        "overtime_minutes": fields["overtime_minutes"],
        **rules.priced(worker, fields["half_days"], fields["overtime_minutes"]),
        "source": origin.source,
        "call_id": origin.call_id,
        "reported_by": origin.reporter_id,
        "edited_by": "",
        "updated_at": now,
    }
    day = date.fromisoformat(fields["day"])
    old = rules.find_attendance(session, worker.id, day)
    before, after = describe(old) if old else "", describe(Attendance(**values))
    if before == after:
        values |= {"earned_paise": old.earned_paise, "overtime_alone_paise": old.overtime_alone_paise}
    session.exec(
        insert(Attendance)
        .values(worker_id=worker.id, day=day, **values)
        .on_conflict_do_update(index_elements=["worker_id", "day"], set_=values)
    )
    if before not in ("", after):
        write_down(session, worker, who, f"Changed {worker.label} on {day:%d %b}: {before}. Now: {after}")


def save_times(session: Session, worker: Worker, fields: dict, origin: Origin, now: datetime, who: str) -> None:
    """Coming and leaving are often told in two calls, so only what was said is written."""
    day, told_at = date.fromisoformat(fields["day"]), origin.told_at or now
    values = {"source": origin.source, "reported_by": origin.reporter_id, "edited_by": "", "updated_at": now}
    said = {key: fields[key] for key in ("came", "left") if fields[key] is not None}
    for key, minutes in said.items():
        values |= {key: minutes, f"{key}_told_at": told_at, f"{key}_call_id": origin.call_id}
    old = hours.find_times(session, worker.id, day)
    before = hours.describe_times(old) if old else ""
    changed = old and any(getattr(old, key) not in (None, minutes) for key, minutes in said.items())
    session.exec(
        insert(DayTimes)
        .values(worker_id=worker.id, day=day, **values)
        .on_conflict_do_update(index_elements=["worker_id", "day"], set_=values)
    )
    if changed:
        session.refresh(old)
        after = hours.describe_times(old)
        write_down(session, worker, who, f"Changed the times of {worker.label} on {day:%d %b}: {before}. Now: {after}")


def save_ride(session: Session, worker: Worker, draft: dict, origin: Origin, now: datetime) -> None:
    fields = draft["fields"]
    session.exec(
        insert(Ride)
        .values(
            draft_id=draft["id"],
            worker_id=worker.id,
            day=date.fromisoformat(fields["day"]),
            way=fields["way"],
            status=fields["status"],
            said_at=fields["said_at"],
            source=origin.source,
            call_id=origin.call_id,
            reported_by=origin.reporter_id,
            created_at=origin.told_at or now,
        )
        .on_conflict_do_nothing(index_elements=["draft_id"])
    )


def save_record(
    session: Session, worker: Worker, draft: dict, origin: Origin, now: datetime, who: str = BY_VOICE
) -> None:
    """Saves a confirmed draft once. From here on it counts."""
    topic, fields = draft["topic"], draft["fields"]
    if topic == "attendance":
        save_attendance(session, worker, fields, origin, now, who)
        return
    if topic == "times":
        save_times(session, worker, fields, origin, now, who)
        return
    if topic == "transport":
        save_ride(session, worker, draft, origin, now)
        return
    old = target(session, worker, topic, fields)
    if topic == "cancel":
        cancel(session, worker, old, now, who)
    elif old and old.status in LIVE:
        change_report(session, worker, old, topic, what_was_said(draft, origin), who)
    else:
        save_report(session, worker, draft, origin, now)


def what_was_said(draft: dict, origin: Origin) -> dict:
    """The part of a report that new words can change."""
    fields = draft["fields"]
    amount, needed_on = fields.get("amount_rupees"), fields.get("needed_on")
    leave_from, leave_to = fields.get("leave_from"), fields.get("leave_to")
    return {
        "draft_id": draft["id"],
        "said": " / ".join(draft["said"]),
        "summary": fields.get("summary", ""),
        "summary_en": fields.get("summary_en", ""),
        "item": fields.get("item", ""),
        "spoken": fields.get("spoken", ""),
        "item_count": fields.get("item_count", 0),
        "quantity": fields.get("quantity", ""),
        "amount_paise": amount * 100 if amount else None,
        "leave_from": date.fromisoformat(leave_from) if leave_from else None,
        "leave_to": date.fromisoformat(leave_to) if leave_to else None,
        "needed_on": date.fromisoformat(needed_on) if needed_on else None,
        "call_id": origin.call_id,
        "told_in_call": "",
        "compared": False,
    }


def change_report(session: Session, worker: Worker, old: Report, topic: str, said: dict, who: str) -> None:
    before = describe(old)
    # New words about a problem do not say anything about the rest of it.
    kept = ("said", "summary", "summary_en", "told_in_call", "compared") if topic == "correction" else said
    old.sqlmodel_update({key: said[key] for key in kept})
    session.add(old)
    write_down(session, worker, who, f"Changed for {worker.label}: {before}. Now: {describe(old)}")


def save_report(session: Session, worker: Worker, draft: dict, origin: Origin, now: datetime) -> None:
    topic, fields = draft["topic"], draft["fields"]
    kind = fields.get("what", topic)
    only_progress = topic == "work_update" and not fields["blocked"]
    session.exec(
        insert(Report)
        .values(
            **what_was_said(draft, origin),
            worker_id=worker.id,
            topic=kind,
            routed_to="manager" if draft["danger"] else ROUTES[kind],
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


def touched(worker: Worker, draft: dict) -> list:
    """Everything that saving this draft can change, as pairs of a table and a condition."""
    fields, draft_id = draft["fields"], draft["id"]
    kind, old = fields.get("what", draft["topic"]), fields.get("replaces") or 0
    if kind in ("attendance", "times"):
        table = Attendance if kind == "attendance" else DayTimes
        return [(table, and_(table.worker_id == worker.id, table.day == date.fromisoformat(fields["day"])))]
    if kind == "transport":
        return [(Ride, or_(Ride.draft_id == draft_id, Ride.id == old))]
    return [
        (Report, or_(Report.draft_id == draft_id, Report.id == old, Report.same_as == old)),
        (PlanLine, PlanLine.worker_id == worker.id),
    ]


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


def describe(record: Record) -> str:
    if isinstance(record, DayTimes):
        return hours.describe_times(record)
    if isinstance(record, Ride):
        return hours.describe_ride(record)
    if isinstance(record, Attendance):
        overtime = rules.hours_text(record.overtime_minutes).lower()
        return f"{rules.day_text(record.half_days).lower()}, overtime {overtime}"
    if record.topic in NEED_ANSWER:
        return rules.describe_request(record)
    if record.item:
        return rules.with_quantity(record.item, str(record.item_count or ""))
    return record.summary_en or record.summary


def told_today(session: Session, worker: Worker, today: date) -> list[Record]:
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
    days = [rules.find_attendance(session, worker.id, today), hours.find_times(session, worker.id, today)]
    mine = Ride.worker_id == worker.id, Ride.day == today, Ride.reported_by.is_(None)
    rides = session.exec(select(Ride).where(*mine).order_by(Ride.id.desc())).all()
    return [*filter(None, days), *rides, *reports]


def topic_of(record: Record) -> str:
    return record.topic if isinstance(record, Report) else TOPIC_OF[type(record)]


def target(session: Session, worker: Worker, topic: str, fields: dict) -> Record | None:
    """The saved record this draft would change or cancel."""
    kind = fields.get("what", topic)
    if kind in ("attendance", "times"):
        find = rules.find_attendance if kind == "attendance" else hours.find_times
        return find(session, worker.id, date.fromisoformat(fields["day"]))
    table = Ride if kind == "transport" else Report
    return session.get(table, fields["replaces"]) if fields.get("replaces") else None


def already_settled(session: Session, record: Record | None) -> str:
    """Why a person has to look before this record changes, or nothing if the worker may change it."""
    if record is None or isinstance(record, Ride):
        return ""
    if isinstance(record, Report):
        if record.topic == "safety":
            return "A safety report"
        if record.paid_at:
            return "Already paid"
        return {"approved": "Already approved", "in_progress": "Someone is working on it"}.get(record.status, "")
    if record.edited_by:
        return "Set by hand"
    if isinstance(record, DayTimes):
        return ""
    approved = select(Review).where(
        Review.worker_id == record.worker_id, Review.topic == "attendance", Review.status == "approved"
    )
    if any(review.draft["fields"]["day"] == record.day.isoformat() for review in session.exec(approved)):
        return "Already approved"
    paid = select(Payment.id).where(Payment.worker_id == record.worker_id, Payment.day >= record.day)
    return "Paid since then" if session.exec(paid).first() else ""


def changes_overtime(record: Record | None, fields: dict) -> bool:
    """Overtime that is told after the day is marked changes the pay, so the manager looks at it first."""
    return isinstance(record, Attendance) and "overtime_minutes" in fields and record.overtime_minutes != fields["overtime_minutes"]


def cancel(session: Session, worker: Worker, old: Record | None, now: datetime, who: str) -> None:
    if isinstance(old, Attendance):
        write_down(session, worker, who, f"Cancelled {worker.label} on {old.day:%d %b}: {describe(old)}")
        session.delete(old)
    elif isinstance(old, DayTimes | Ride):
        write_down(session, worker, who, f"Cancelled for {worker.label}: {describe(old)}")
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
