"""Everything on record about one worker, newest first."""

from datetime import UTC, date, datetime, time, timedelta

from sqlmodel import Session, select

from app import hours, rules
from app.config import SITE_TIMEZONE
from app.models import Attendance, DayTimes, Payment, Report, Ride, Worker
from app.reading import Reader
from app.sites import this_site
from app.topics import LABELS, NEED_ANSWER

PAGE_SIZE = 25
SHOWN_DAYS = 28
KINDS = {"all": "Everything", "attendance": "Attendance", "money": "Money", "requests": "Requests", "reports": "Reports"}


def noon(day: date) -> datetime:
    return datetime.combine(day, time(12), SITE_TIMEZONE).astimezone(UTC)


def request_status(report: Report) -> tuple[str, str]:
    if report.paid_at:
        return "Paid", "good"
    return {
        "open": ("Waiting", "wait"),
        "approved": ("Approved", "good"),
        "refused": ("Refused", "off"),
        "cancelled": ("Cancelled", "off"),
    }[report.status]


def report_status(report: Report) -> tuple[str, str]:
    if report.status == "closed":
        return "Closed", "good"
    if report.status == "cancelled":
        return "Cancelled", "off"
    if report.status == "noted":
        return "Progress", "off"
    return ("Danger", "bad") if report.danger else ("Open", "wait")


def attendance_items(session: Session, worker: Worker) -> list[dict]:
    rows = session.exec(select(Attendance).where(Attendance.worker_id == worker.id))
    return [
        {
            "at": noon(row.day),
            "icon": "calendar-check",
            "title": rules.day_text(row.half_days),
            "text": f"{rules.hours_text(row.overtime_minutes)} overtime" if row.overtime_minutes else "",
            "side": rules.money(row.earned_paise),
            "call_id": row.call_id,
            "told_by": row.reported_by,
        }
        for row in rows
    ]


def time_items(session: Session, worker: Worker) -> list[dict]:
    site, items = this_site(session), []
    for row in session.exec(select(DayTimes).where(DayTimes.worker_id == worker.id)):
        found = hours.compare(site, row)
        words = [("late", "late"), ("early", "early"), ("on_site", "on site")]
        items.append(
            {
                "at": noon(row.day),
                "icon": "clock",
                "title": hours.describe_times(row).capitalize(),
                "text": ", ".join(f"{rules.hours_text(found[key])} {word}" for key, word in words if key in found),
                "call_id": row.left_call_id or row.came_call_id,
                "told_by": row.reported_by,
            }
        )
    for ride in session.exec(select(Ride).where(Ride.worker_id == worker.id)):
        about = {"title": hours.describe_ride(ride), "call_id": ride.call_id, "told_by": ride.reported_by}
        items.append({"at": ride.created_at, "icon": "clock", **about})
    return items


def money_items(session: Session, worker: Worker) -> list[dict]:
    rows = session.exec(select(Payment).where(Payment.worker_id == worker.id))
    return [
        {"at": noon(row.day), "icon": "wallet", "title": "Paid", "side": rules.money(row.amount_paise)}
        for row in rows
    ]


def report_items(session: Session, reader: Reader, worker: Worker, asked: bool) -> list[dict]:
    is_request = Report.topic.in_(NEED_ANSWER)
    rows = session.exec(
        select(Report).where(Report.worker_id == worker.id, is_request if asked else ~is_request)
    )
    items = []
    for report in rows:
        title = rules.describe_request(report) if asked else LABELS[report.topic]
        items.append(
            {
                "at": report.created_at,
                "icon": "inbox" if asked else "triangle-alert" if report.danger else "file-text",
                "title": title,
                "words": reader.report(report, worker) if report.summary or report.summary_en else None,
                "status": request_status(report) if asked else report_status(report),
                "call_id": report.call_id,
                "told_by": report.reported_by,
                "unproven": bool(report.unproven_phone),
            }
        )
    return items


def history(session: Session, reader: Reader, worker: Worker, kind: str) -> list[dict]:
    groups = {
        "attendance": lambda: attendance_items(session, worker) + time_items(session, worker),
        "money": lambda: money_items(session, worker),
        "requests": lambda: report_items(session, reader, worker, asked=True),
        "reports": lambda: report_items(session, reader, worker, asked=False),
    }
    wanted = groups if kind == "all" else {kind: groups[kind]}
    items = [item for make in wanted.values() for item in make()]
    labels = {other.id: other.label for other in session.exec(select(Worker))}
    for item in items:
        item["told_by"] = labels.get(item.get("told_by"))
    return sorted(items, key=lambda item: item["at"], reverse=True)


def recent_days(session: Session, worker: Worker, today: date) -> list[dict]:
    first = today - timedelta(days=SHOWN_DAYS - 1)
    marked = {
        row.day: row
        for row in session.exec(
            select(Attendance).where(Attendance.worker_id == worker.id, Attendance.day >= first)
        )
    }
    days = [first + timedelta(days=number) for number in range(SHOWN_DAYS)]
    return [{"day": day, "row": marked.get(day)} for day in days]
