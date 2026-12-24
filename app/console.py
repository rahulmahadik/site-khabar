from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request
from sqlmodel import Session, select

from app.attendance import on_leave
from app.auth import signed_in
from app.deps import Db, Now
from app.models import (
    Alert,
    Attendance,
    Call,
    CallEnd,
    DailyReport,
    Emergency,
    MorningSummary,
    Report,
    Worker,
)
from app.stock import levels
from app.templating import templates

router = APIRouter(dependencies=[Depends(signed_in)])


def board(session: Session, now: datetime) -> dict:
    workers = {worker.id: worker for worker in session.exec(select(Worker))}
    attendance = session.exec(
        select(Attendance).where(Attendance.day == now.date()).order_by(Attendance.updated_at.desc())
    ).all()
    alerts = session.exec(
        select(Alert).where(Alert.handled_at.is_(None)).order_by(Alert.id.desc())
    ).all()
    reports = session.exec(
        select(Report).where(Report.status == "open").order_by(Report.id.desc())
    ).all()
    calls = session.exec(
        select(Call, CallEnd)
        .join(CallEnd, CallEnd.call_id == Call.id)
        .order_by(CallEnd.ended_at.desc())
        .limit(10)
    ).all()
    emergency = session.exec(select(Emergency).where(Emergency.state == "calling")).first()
    away = on_leave(session, now.date() + timedelta(days=1))
    waiting = [report for report in reports if report.topic in ("advance", "leave")]
    today = session.exec(
        select(DailyReport).where(DailyReport.day == now.date(), DailyReport.saved_at.is_not(None))
    ).all()
    return {
        "summary": session.get(MorningSummary, now.date()),
        "urgent": [report.record["urgent_en"] for report in today if report.record["urgent_en"]],
        "tiles": [
            ("Present today", f"{len(attendance)} of {len(workers)}", "/attendance"),
            ("On leave tomorrow", len(away), "/requests?show=approved"),
            ("Waiting for an answer", len(waiting), "/requests"),
            ("Open issues", len(reports) - len(waiting), "/issues"),
            ("Low on stock", sum(level["low"] for level in levels(session)), "/stock"),
            ("Daily report", "Saved" if today else "Not yet", "/reports"),
        ],
        "emergency": emergency,
        "calls": calls,
        "workers": workers,
        "attendance": attendance,
        "alerts": alerts,
        "reports": reports,
        "today": now.date(),
    }


@router.get("/")
def console(request: Request, session: Db, now: Now):
    return templates.TemplateResponse(request, "console.html", board(session, now))


@router.get("/board")
def board_panel(request: Request, session: Db, now: Now):
    return templates.TemplateResponse(request, "_board.html", board(session, now))
