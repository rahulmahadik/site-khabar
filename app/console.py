from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlmodel import Session, select

from app import hours, trends
from app.auth import is_outside, signed_in
from app.callers import given_by, is_approved, to_confirm
from app.deps import Db, Now
from app.models import Alert, DailyReport, Emergency, Report, Worker
from app.morning import on_day
from app.sites import this_site
from app.templating import templates
from app.waiting import waiting

router = APIRouter(dependencies=[Depends(signed_in)])


def board(request: Request, session: Session, now: datetime) -> dict:
    today, site = now.date(), this_site(session)
    days = trends.since(trends.first_day(session), trends.last_days(today, trends.CHART_DAYS))
    workers = {worker.id: worker for worker in session.exec(select(Worker))}
    here = sum(is_approved(worker) for worker in workers.values())
    saved_today = session.exec(
        select(DailyReport).where(DailyReport.day == today, DailyReport.saved_at.is_not(None))
    ).all()
    return {
        "now": now,
        "today": today,
        "workers": workers,
        "here": here,
        "metrics": trends.metrics(session, today, here),
        "chart": trends.attendance_by_day(session, days) if days else [],
        "feed": trends.feed(session, request.state.reader, link_calls=request.state.can_edit),
        "ago": trends.how_long_ago,
        "summary": on_day(session, today),
        "urgent": [report.record["urgent_en"] for report in saved_today if report.record["urgent_en"]],
        "rides": hours.rides_to_look_at(session, site, hours.shift_day(site, now)),
        "to_check": waiting(session)["/review"] - len(to_confirm(session)),
        "to_confirm": len(to_confirm(session)),
        "given_by": given_by,
        "emergency": session.exec(select(Emergency).where(Emergency.state == "calling")).first(),
        "alerts": session.exec(
            select(Alert).where(Alert.state == "live", Alert.handled_at.is_(None)).order_by(Alert.id.desc())
        ).all(),
        "reports": session.exec(
            select(Report)
            .where(Report.status == "open", Report.same_as.is_(None))
            .order_by(Report.danger.desc(), Report.id.desc())
        ).all(),
    }


@router.get("/")
def console(request: Request, session: Db, now: Now):
    if is_outside(request, session, now):
        # Without a role the page has no menu.
        del request.state.role
        return templates.TemplateResponse(request, "welcome.html")
    return templates.TemplateResponse(request, "console.html", board(request, session, now))


@router.get("/board")
def board_panel(request: Request, session: Db, now: Now):
    return templates.TemplateResponse(request, "_board.html", board(request, session, now))
