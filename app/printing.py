"""Pages made to be printed or saved as PDF: the week on site, and one incident."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session, func, select

from app import rules
from app.attendance import week_of, week_register
from app.auth import signed_in
from app.deps import Db, Now
from app.models import Alert, DailyReport, Payment, Report, Site, Turn, Worker
from app.morning import without_repeats, work_lines
from app.stock import levels
from app.templating import templates
from app.topics import LABELS, NEED_ANSWER

router = APIRouter(prefix="/print", dependencies=[Depends(signed_in)])


def chosen_day(now: Now, day: date | None = None) -> date:
    return min(day or now.date(), now.date())


def week_facts(session: Session, day: date, today: date) -> dict:
    """Everything on the weekly page, counted from records between Monday and Sunday."""
    week = week_of(day)

    def in_week(moment) -> bool:
        return moment is not None and week[0] <= rules.site_day(moment) <= week[-1]

    people = week_register(session, week, today)
    daily = session.exec(
        select(DailyReport)
        .where(DailyReport.day >= week[0], DailyReport.day <= week[-1], DailyReport.saved_at.is_not(None))
        .order_by(DailyReport.day)
    ).all()
    reports = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .where(Report.same_as.is_(None))
        .order_by(Report.created_at)
    ).all()
    issues = [
        pair for pair in reports if pair[0].topic not in NEED_ANSWER and pair[0].status != "noted"
    ]
    progress = [
        report.summary_en or report.summary
        for report, _ in reports
        if report.status == "noted" and in_week(report.created_at)
    ]
    paid = session.exec(
        select(func.coalesce(func.sum(Payment.amount_paise), 0)).where(
            Payment.day >= week[0], Payment.day <= week[-1]
        )
    ).one()
    rows = [cell["row"] for person in people for cell in person["cells"] if cell["row"]]
    return {
        "week": week,
        "came": [sum(bool(person["cells"][number]["row"]) for person in people) for number in range(7)],
        "workers": len(people),
        "worker_days": sum(row.half_days for row in rows),
        "overtime": sum(row.overtime_minutes for row in rows),
        "earned": sum(row.earned_paise for row in rows),
        "paid": paid,
        "work": without_repeats([line for report in daily for line in work_lines(report.record)] + progress),
        "stuck": without_repeats([line for report in daily for line in report.record["blocked_by_en"]]),
        "opened": [pair for pair in issues if in_week(pair[0].created_at)],
        "closed": sum(report.status == "closed" and in_week(report.decided_at) for report, _ in issues),
        "still_open": sum(report.status in ("open", "in_progress") for report, _ in issues),
        "low": [level for level in levels(session) if level["low"]],
    }


@router.get("/week")
def week_page(request: Request, session: Db, now: Now, day: Annotated[date, Depends(chosen_day)]):
    page = week_facts(session, day, now.date())
    page |= {
        "today": now.date(),
        "before": day - timedelta(days=7),
        "after": min(day + timedelta(days=7), now.date()),
        "site": session.exec(select(Site)).first(),
        "labels": LABELS,
    }
    return templates.TemplateResponse(request, "print_week.html", page)


@router.get("/incident/{report_id}")
def incident_page(request: Request, session: Db, now: Now, report_id: int):
    report = session.get(Report, report_id)
    if report is None or report.topic != "safety":
        raise HTTPException(404, "No such incident")
    also = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .where(Report.same_as == report.id)
        .order_by(Report.id)
    ).all()
    turns = select(Turn.id).where(Turn.call_id == report.call_id)
    alert = session.exec(select(Alert).where(Alert.turn_id.in_(turns))).first() if report.call_id else None
    page = {
        "report": report,
        "worker": session.get(Worker, report.worker_id),
        "told_by": session.get(Worker, report.reported_by) if report.reported_by else None,
        "also": also,
        "alert": alert,
        "today": now.date(),
        "site": session.exec(select(Site)).first(),
    }
    return templates.TemplateResponse(request, "print_incident.html", page)
