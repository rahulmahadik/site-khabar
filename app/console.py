from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlmodel import Session, select

from app import hours, trends
from app.auth import signed_in
from app.deps import Db, Now
from app.models import Alert, DailyReport, Emergency, Report, Worker
from app.morning import on_day
from app.review import waiting_count
from app.sites import this_site
from app.templating import templates

router = APIRouter(dependencies=[Depends(signed_in)])


def board(request: Request, session: Session, now: datetime) -> dict:
    today, site = now.date(), this_site(session)
    workers = {worker.id: worker for worker in session.exec(select(Worker))}
    here = sum(worker.left_on is None for worker in workers.values())
    saved_today = session.exec(
        select(DailyReport).where(DailyReport.day == today, DailyReport.saved_at.is_not(None))
    ).all()
    return {
        "now": now,
        "today": today,
        "workers": workers,
        "here": here,
        "metrics": trends.metrics(session, today, here),
        "chart": trends.attendance_by_day(session, trends.last_days(today, trends.CHART_DAYS)),
        "feed": trends.feed(session, link_calls=request.state.can_edit),
        "ago": trends.how_long_ago,
        "summary": on_day(session, today),
        "urgent": [report.record["urgent_en"] for report in saved_today if report.record["urgent_en"]],
        "rides": hours.rides_to_look_at(session, site, hours.shift_day(site, now)),
        "to_check": waiting_count(session),
        "emergency": session.exec(select(Emergency).where(Emergency.state == "calling")).first(),
        "alerts": session.exec(
            select(Alert).where(Alert.handled_at.is_(None)).order_by(Alert.id.desc())
        ).all(),
        "reports": session.exec(
            select(Report)
            .where(Report.status == "open", Report.same_as.is_(None))
            .order_by(Report.danger.desc(), Report.id.desc())
        ).all(),
    }


@router.get("/")
def console(request: Request, session: Db, now: Now):
    return templates.TemplateResponse(request, "console.html", board(request, session, now))


@router.get("/board")
def board_panel(request: Request, session: Db, now: Now):
    return templates.TemplateResponse(request, "_board.html", board(request, session, now))
