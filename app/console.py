import tomllib
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session, select

from app import alarms, hours, trends
from app.auth import signed_in
from app.callers import given_by, is_approved, to_confirm
from app.deps import Db, Now
from app.models import DailyReport, Emergency, Report, Worker
from app.morning import on_day
from app.sites import this_site
from app.templating import templates
from app.waiting import to_call_back, waiting

router = APIRouter(dependencies=[Depends(signed_in)])
BEGINS = tomllib.loads((Path(__file__).parent / "words" / "film.toml").read_text("utf-8"))["begins"]


def board(request: Request, session: Session, now: datetime) -> dict:
    today, site = now.date(), this_site(session)
    days = trends.since(trends.first_day(session), trends.last_days(today, trends.CHART_DAYS))
    workers = {worker.id: worker for worker in session.exec(select(Worker))}
    here = sum(is_approved(worker) for worker in workers.values())
    saved_today = session.exec(
        select(DailyReport).where(DailyReport.day == today, DailyReport.saved_at.is_not(None))
    ).all()
    counts = waiting(session)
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
        "to_check": counts["/review"] - len(to_confirm(session)),
        "new_workers": counts["/workers"],
        "call_backs": to_call_back(session),
        "to_confirm": len(to_confirm(session)),
        "given_by": given_by,
        "emergency": session.exec(select(Emergency).where(Emergency.state == "calling")).first(),
        "dangers": alarms.open_dangers(session),
        "taken_back": alarms.taken_back(session, now),
        "handled": alarms.repair_still_open(session),
        "reports": session.exec(
            select(Report)
            .where(Report.status == "open", Report.same_as.is_(None))
            .order_by(Report.danger.desc(), Report.id.desc())
        ).all(),
    }


@router.get("/")
def console(request: Request, session: Db, now: Now):
    if request.app.state.demo:
        # Without a role the page has no menu.
        del request.state.role
        return templates.TemplateResponse(request, "welcome.html")
    return templates.TemplateResponse(request, "console.html", board(request, session, now))


@router.get("/watch")
def watch_the_demo(request: Request, at: str = ""):
    if not request.app.state.demo:
        raise HTTPException(404, "This is not the demo")
    del request.state.role
    return templates.TemplateResponse(request, "watch.html", {"begins": BEGINS.get(at)})


@router.get("/board")
def board_panel(request: Request, session: Db, now: Now):
    return templates.TemplateResponse(request, "_board.html", board(request, session, now))
