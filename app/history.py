"""Everything on record about one worker, newest first."""

from datetime import UTC, date, datetime, time, timedelta

from sqlmodel import Session, select

from app import rules
from app.config import SITE_TIMEZONE
from app.models import Attendance, Payment, Report, Worker
from app.topics import LABELS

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
    }[report.status]


def report_status(report: Report) -> tuple[str, str]:
    if report.status == "closed":
        return "Closed", "good"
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


def money_items(session: Session, worker: Worker) -> list[dict]:
    rows = session.exec(select(Payment).where(Payment.worker_id == worker.id))
    return [
        {"at": noon(row.day), "icon": "wallet", "title": "Paid", "side": rules.money(row.amount_paise)}
        for row in rows
    ]


def report_items(session: Session, worker: Worker, asked: bool) -> list[dict]:
    is_request = Report.topic.in_(("advance", "leave"))
    rows = session.exec(
        select(Report).where(Report.worker_id == worker.id, is_request if asked else ~is_request)
    )
    items = []
    for report in rows:
        title = LABELS[report.topic]
        if report.amount_paise:
            title = f"{rules.money(report.amount_paise)} advance"
        elif report.leave_from:
            title = f"Leave, {report.leave_from:%d %b} to {report.leave_to:%d %b}"
        items.append(
            {
                "at": report.created_at,
                "icon": "inbox" if asked else "triangle-alert" if report.danger else "file-text",
                "title": title,
                "text": report.summary_en or report.summary,
                "status": request_status(report) if asked else report_status(report),
                "call_id": report.call_id,
                "told_by": report.reported_by,
                "unproven": bool(report.unproven_phone),
            }
        )
    return items


def history(session: Session, worker: Worker, kind: str) -> list[dict]:
    groups = {
        "attendance": lambda: attendance_items(session, worker),
        "money": lambda: money_items(session, worker),
        "requests": lambda: report_items(session, worker, asked=True),
        "reports": lambda: report_items(session, worker, asked=False),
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
