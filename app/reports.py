"""The supervisor's daily report: spoken, turned into a record, checked, then saved."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlmodel import func, select

from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now, Voice
from app.export import csv_file
from app.forms import Typed, read_parts
from app.languages import NAMES, language_of, say, supported
from app.models import Attendance, DailyReport, Report, Worker
from app.report_lines import read
from app.rules import site_day
from app.sarvam import Heard, hear_parts
from app.templating import templates
from app.topics import DailyReportShape, instructions
from app.voice import speak

router = APIRouter(prefix="/reports", dependencies=[Depends(signed_in)])

LIST_LENGTH = 30


def find(session: Db, report_id: UUID) -> DailyReport:
    report = session.get(DailyReport, str(report_id))
    if report is None:
        raise HTTPException(404, "No such report")
    return report


Found = Annotated[DailyReport, Depends(find)]


@router.get("")
def reports_page(request: Request, session: Db, day: date | None = None):
    query = select(DailyReport).where(DailyReport.saved_at.is_not(None))
    if day:
        query = query.where(DailyReport.day == day)
    reports = session.exec(query.order_by(DailyReport.saved_at.desc()).limit(LIST_LENGTH)).all()
    present = dict(
        session.exec(select(Attendance.day, func.count()).group_by(Attendance.day)).all()
    )
    noted = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .where(Report.status == "noted")
        .order_by(Report.id.desc())
    )
    progress = [pair for pair in noted if day in (None, site_day(pair[0].created_at))][:LIST_LENGTH]
    page = {"reports": reports, "present": present, "progress": progress, "day": day}
    return templates.TemplateResponse(request, "reports.html", page)


@router.get("/new", dependencies=[Depends(staff_only)])
def new_report(request: Request, sarvam: Voice):
    return templates.TemplateResponse(request, "report_new.html", {"ready": sarvam.ready})


@router.post("/drafts", dependencies=[Depends(staff_only)])
def hear(
    request: Request,
    session: Db,
    sarvam: Voice,
    now: Now,
    typed: Typed,
    turn_id: Annotated[UUID, Form()],
    audio: Annotated[list[UploadFile], File()] = (),
    draft_id: Annotated[UUID | None, Form()] = None,
):
    """Speaking again adds to the same draft, so a correction needs no typing. Only the new words are read again."""
    draft = session.get(DailyReport, str(draft_id or turn_id))
    if draft is None or draft.saved_at:
        draft = DailyReport(id=str(turn_id), day=now.date())
    if str(turn_id) not in draft.turns:
        heard = Heard(typed, language_of(typed)) if typed else hear_parts(sarvam.dictate, read_parts(audio))
        if not heard.text:
            page = {"draft": draft if draft.said else None, "clips": [], "silent": True}
            return templates.TemplateResponse(request, "_report_draft.html", page)
        language = supported(heard.language)
        said = [*draft.said, heard.text]
        asked = instructions("daily_report", NAMES[language])
        record = read(lambda words: sarvam.extract(asked, words, DailyReportShape, seconds=30), said, draft.record)
        draft.said, draft.language, draft.record = said, language, record
        draft.turns = [*draft.turns, str(turn_id)]
        session.add(draft)
        session.commit()
    spoken = say(draft.language, "confirm_report", summary=draft.record["told"][:1500].rstrip(" .।"))
    page = {"draft": draft, "spoken": spoken, "clips": speak(sarvam, spoken, draft.language)}
    return templates.TemplateResponse(request, "_report_draft.html", page)


@router.post("/{report_id}", dependencies=[Depends(staff_only)])
def save(session: Db, now: Now, who: Who, report: Found):
    if report.saved_at is None:
        report.saved_at = now
        session.add(report)
        note(session, who, f"Saved the daily report for {report.day:%d %b}")
        session.commit()
    return RedirectResponse("/reports", 303)


@router.get("/export.csv")
def export(session: Db):
    reports = session.exec(
        select(DailyReport)
        .where(DailyReport.saved_at.is_not(None))
        .order_by(DailyReport.day, DailyReport.saved_at)
    ).all()
    titles = ["Date", "Work", "Place", "Quantity", "Unit", "People", "Blocked by"]
    rows = (
        [
            report.day.isoformat(),
            line["work_en"],
            line["place_en"],
            f"{line['quantity']:.10g}" if line["quantity"] else "",
            line["unit_en"],
            report.people,
            "; ".join(report.record["blocked_by_en"]),
        ]
        for report in reports
        for line in report.record["work"] or [dict.fromkeys(("work_en", "place_en", "quantity", "unit_en"), "")]
    )
    return csv_file("daily-reports", titles, rows)
