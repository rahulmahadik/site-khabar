"""Day by day counts for the front page, all taken from saved records."""

from datetime import date, datetime, timedelta

from sqlmodel import Session, func, select

from app import rules
from app.callers import names_of, with_giver
from app.models import Attendance, Change, Report, Worker
from app.reading import Reader
from app.topics import LABELS, NEED_ANSWER

TREND_DAYS = 7
CHART_DAYS = 14
FEED_LENGTH = 10


def last_days(today: date, count: int) -> list[date]:
    return [today - timedelta(days=ago) for ago in range(count - 1, -1, -1)]


def first_day(session: Session) -> date | None:
    """The first day with any record. Before it there is nothing to compare with or to draw."""
    marked = session.exec(select(func.min(Attendance.day))).one()
    reported = session.exec(select(func.min(Report.created_at))).one()
    return min(filter(None, [marked, reported and rules.site_day(reported)]), default=None)


def since(first: date | None, days: list[date]) -> list[date]:
    return [day for day in days if first and day >= first]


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


def metric(label: str, icon: str, path: str, values: list[int], shown: str, note: str, tone: str = "off"):
    return {
        "label": label, "icon": icon, "path": path, "values": values, "shown": shown,
        "note": note, "tone": tone, "line": spark_line(values) if len(values) > 1 else [],
    }


def so_far(yesterday: str | None) -> str:
    """Today is not over, so it is never called more or less than a whole day."""
    return "So far today" if yesterday is None else f"So far. Yesterday: {yesterday}"


def compared(values: list[int]) -> dict:
    """What is open now and what was open last night can be compared at any hour. Fewer is better."""
    if len(values) < 2:
        return {"note": "The first day on record"}
    change = values[-1] - values[-2]
    if not change:
        return {"note": "Same as yesterday"}
    return {
        "note": f"{abs(change)} {'more' if change > 0 else 'fewer'} than yesterday",
        "tone": "bad" if change > 0 else "good",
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
    days = since(first_day(session), last_days(today, TREND_DAYS)) or [today]
    came = attendance_by_day(session, days)
    reports = session.exec(select(Report).where(Report.status != "noted", Report.same_as.is_(None))).all()
    asked = [report for report in reports if report.topic in NEED_ANSWER]
    issues = [report for report in reports if report.topic not in NEED_ANSWER]
    present = [day["full"] + day["half"] for day in came]
    overtime = [day["overtime"] for day in came]
    open_issues = [open_at_the_end_of(day, issues, ("closed", "cancelled")) for day in days]
    waiting = [open_at_the_end_of(day, asked, ("approved", "refused", "cancelled")) for day in days]
    return [
        metric(
            "Present today", "users", "/attendance", present, f"{present[-1]} of {workers}",
            so_far(str(present[-2]) if len(days) > 1 else None),
        ),
        metric("Issues not closed", "triangle-alert", "/issues", open_issues, str(open_issues[-1]), **compared(open_issues)),
        metric("Waiting for an answer", "inbox", "/requests", waiting, str(waiting[-1]), **compared(waiting)),
        metric(
            "Overtime today", "clock", "/attendance", overtime, rules.hours_text(overtime[-1]),
            so_far(rules.hours_text(overtime[-2]) if len(days) > 1 else None),
        ),
    ]


def feed(session: Session, reader: Reader, link_calls: bool) -> list[dict]:
    """The newest things that happened, from calls and from the console."""
    items = []
    everyone = {worker.id: worker for worker in session.exec(select(Worker))}
    reported = session.exec(
        select(Report, Worker)
        .outerjoin(Worker, Worker.id == Report.worker_id)
        .order_by(Report.created_at.desc())
        .limit(FEED_LENGTH)
    )
    for report, worker in with_giver(reported):
        items.append(
            {
                "at": report.created_at,
                "icon": "triangle-alert" if report.danger else "phone",
                "tone": "bad" if report.danger else "wait" if report.topic in NEED_ANSWER else "off",
                "title": f"{names_of(everyone.get(report.reported_by), worker)}: {LABELS[report.topic].lower()}",
                "words": reader.report(report, everyone.get(report.reported_by, worker)),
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
                "title": f"{names_of(everyone.get(row.reported_by), worker)}: attendance",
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
