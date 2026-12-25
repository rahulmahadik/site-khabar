"""Day by day counts for the front page, all taken from saved records."""

from datetime import date, datetime, timedelta

from sqlmodel import Session, func, select

from app import rules
from app.models import Attendance, Change, Report, Worker
from app.topics import LABELS, NEED_ANSWER

TREND_DAYS = 7
CHART_DAYS = 14
FEED_LENGTH = 10


def last_days(today: date, count: int) -> list[date]:
    return [today - timedelta(days=ago) for ago in range(count - 1, -1, -1)]


def attendance_by_day(session: Session, days: list[date]) -> list[dict]:
    counts = {day: {"day": day, "full": 0, "half": 0, "overtime": 0} for day in days}
    rows = session.exec(
        select(
            Attendance.day,
            Attendance.half_days,
            func.count(),
            func.sum(Attendance.overtime_minutes),
        )
        .where(Attendance.day >= days[0], Attendance.day <= days[-1])
        .group_by(Attendance.day, Attendance.half_days)
    )
    for day, half_days, people, minutes in rows:
        counts[day]["full" if half_days == 2 else "half"] = people
        counts[day]["overtime"] += minutes
    return list(counts.values())


def open_at_the_end_of(day: date, reports: list[Report], done: tuple[str, ...]) -> int:
    return sum(
        rules.site_day(report.created_at) <= day
        and (report.status not in done or rules.site_day(report.decided_at) > day)
        for report in reports
    )


def metric(label: str, icon: str, path: str, values: list[int], shown: str, more_is_good: bool | None):
    change = values[-1] - values[-2]
    tone = "off" if not change or more_is_good is None else "good" if (change > 0) == more_is_good else "bad"
    return {
        "label": label, "icon": icon, "path": path, "values": values, "shown": shown,
        "change": change, "tone": tone, "line": spark_line(values),
    }


def spark_line(values: list[int], width: int = 96, height: int = 32) -> list[tuple[float, float]]:
    """Points for a small line, with room left for its end dot."""
    low, spread = min(values), (max(values) - min(values)) or 1
    step = (width - 10) / (len(values) - 1)
    return [
        (round(5 + number * step, 1), round(height - 5 - (value - low) / spread * (height - 10), 1))
        for number, value in enumerate(values)
    ]


def metrics(session: Session, today: date, workers: int) -> list[dict]:
    days = last_days(today, TREND_DAYS)
    came = attendance_by_day(session, days)
    reports = session.exec(select(Report).where(Report.status != "noted", Report.same_as.is_(None))).all()
    asked = [report for report in reports if report.topic in NEED_ANSWER]
    issues = [report for report in reports if report.topic not in NEED_ANSWER]
    present = [day["full"] + day["half"] for day in came]
    overtime = [day["overtime"] for day in came]
    open_issues = [open_at_the_end_of(day, issues, ("closed", "cancelled")) for day in days]
    waiting = [open_at_the_end_of(day, asked, ("approved", "refused", "cancelled")) for day in days]
    return [
        metric("Present today", "users", "/attendance", present, f"{present[-1]} of {workers}", True),
        metric("Open issues", "triangle-alert", "/issues", open_issues, str(open_issues[-1]), False),
        metric("Waiting for an answer", "inbox", "/requests", waiting, str(waiting[-1]), False),
        metric("Overtime today", "clock", "/attendance", overtime, rules.hours_text(overtime[-1]), None),
    ]


def feed(session: Session, link_calls: bool) -> list[dict]:
    """The newest things that happened, from calls and from the console."""
    items = []
    reported = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .order_by(Report.created_at.desc())
        .limit(FEED_LENGTH)
    )
    for report, worker in reported:
        items.append(
            {
                "at": report.created_at,
                "icon": "triangle-alert" if report.danger else "phone",
                "tone": "bad" if report.danger else "wait" if report.topic in NEED_ANSWER else "off",
                "title": f"{worker.label}: {LABELS[report.topic].lower()}",
                "text": report.summary_en or report.summary,
                "path": f"/calls/{report.call_id}" if report.call_id and link_calls else None,
            }
        )
    marked = session.exec(
        select(Attendance, Worker)
        .join(Worker, Worker.id == Attendance.worker_id)
        .where(Attendance.source != "console")
        .order_by(Attendance.updated_at.desc())
        .limit(FEED_LENGTH)
    )
    for row, worker in marked:
        overtime = f" and {rules.hours_text(row.overtime_minutes)} overtime" if row.overtime_minutes else ""
        items.append(
            {
                "at": row.updated_at,
                "icon": "check",
                "tone": "good",
                "title": f"{worker.label}: attendance",
                "text": f"{rules.day_text(row.half_days)}{overtime}",
                "path": f"/calls/{row.call_id}" if row.call_id and link_calls else None,
            }
        )
    for change in session.exec(select(Change).order_by(Change.id.desc()).limit(FEED_LENGTH)):
        item = {"icon": "pencil", "tone": "off", "title": change.who, "text": change.what, "path": "/changes"}
        items.append(item | {"at": change.at})
    return sorted(items, key=lambda item: item["at"], reverse=True)[:FEED_LENGTH]


def how_long_ago(then: datetime, now: datetime) -> str:
    minutes = int((now - then).total_seconds() // 60)
    if minutes < 1:
        return "Just now"
    if minutes < 60:
        return f"{minutes} min ago"
    days = (rules.site_day(now) - rules.site_day(then)).days
    if not days:
        return f"{minutes // 60} h ago"
    return "Yesterday" if days == 1 else f"{days} days ago"
