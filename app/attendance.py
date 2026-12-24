import csv
import io
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import Field
from sqlmodel import Session, select

from app import rules
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.deps import Db, Now
from app.forms import ConsoleForm, Given, check
from app.models import Attendance, Report, Worker
from app.templating import templates

router = APIRouter(prefix="/attendance", dependencies=[Depends(signed_in)])

Show = Literal["all", "present", "not_marked"]
MAX_EXPORT_DAYS = 366


class MarkForm(ConsoleForm):
    half_days: Literal["0", "1", "2"]
    overtime_minutes: int = Field(ge=0, le=rules.MAX_OVERTIME_MINUTES)


def chosen_day(now: Now, day: date | None = None) -> date:
    today = now.date()
    return min(day or today, today)


Day = Annotated[date, Depends(chosen_day)]


def on_leave(session: Session, day: date) -> set[int]:
    return set(
        session.exec(
            select(Report.worker_id).where(
                Report.topic == "leave",
                Report.status == "approved",
                Report.leave_from <= day,
                Report.leave_to >= day,
            )
        )
    )


def register(session: Session, day: date) -> list[dict]:
    marked = {
        row.worker_id: row for row in session.exec(select(Attendance).where(Attendance.day == day))
    }
    away = on_leave(session, day)
    return [
        {"worker": worker, "row": marked.get(worker.id), "on_leave": worker.id in away}
        for worker in session.exec(select(Worker).order_by(Worker.name))
    ]


@router.get("")
def attendance_page(request: Request, session: Db, now: Now, day: Day, show: Show = "all"):
    people = register(session, day)
    present = [person for person in people if person["row"]]
    not_marked = [person for person in people if not person["row"]]
    page = {
        "people": {"all": people, "present": present, "not_marked": not_marked}[show],
        "chips": [
            ("all", "All", len(people)),
            ("present", "Present", len(present)),
            ("not_marked", "Not marked", len(not_marked)),
        ],
        "show": show,
        "day": day,
        "today": now.date(),
        "month_start": day.replace(day=1),
        "before": day - timedelta(days=1),
        "after": day + timedelta(days=1),
    }
    return templates.TemplateResponse(request, "attendance.html", page)


@router.post("/{worker_id}", dependencies=[Depends(manager_only)])
def mark(
    session: Db,
    now: Now,
    who: Who,
    day: Day,
    worker_id: int,
    given: Given,
    show: Show = "all",
):
    worker = session.get(Worker, worker_id)
    form, problems = check(MarkForm, given)
    if worker is None or problems:
        raise HTTPException(422, "Check the day and the overtime")
    row = rules.find_attendance(session, worker_id, day)
    half_days = int(form.half_days)
    if half_days:
        row = row or Attendance(worker_id=worker_id, day=day, half_days=half_days)
        row.half_days, row.overtime_minutes = half_days, form.overtime_minutes
        row.source, row.updated_at = "console", now
        session.add(row)
        overtime = rules.hours_text(row.overtime_minutes).lower()
        what = f"{rules.day_text(half_days).lower()}, overtime {overtime}"
    else:
        if row:
            session.delete(row)
        what = "not marked"
    note(session, who, f"Set {worker.name} on {day:%d %b} to {what}")
    session.commit()
    return RedirectResponse(f"/attendance?day={day}&show={show}#worker-{worker_id}", 303)


def safe_cell(text: str) -> str:
    """Stops a spreadsheet from running a name as a formula."""
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@router.get("/export.csv")
def export(session: Db, start: date, end: date) -> Response:
    if not timedelta(0) <= end - start <= timedelta(days=MAX_EXPORT_DAYS):
        raise HTTPException(422, "Pick a start and end no more than a year apart")
    rows = session.exec(
        select(Attendance, Worker)
        .join(Worker, Worker.id == Attendance.worker_id)
        .where(Attendance.day >= start, Attendance.day <= end)
        .order_by(Attendance.day, Worker.name)
    )
    sheet = io.StringIO()
    writer = csv.writer(sheet)
    writer.writerow(["Date", "Worker", "Trade", "Days", "Overtime hours", "Reported by"])
    for row, worker in rows:
        writer.writerow(
            [
                row.day.isoformat(),
                safe_cell(worker.name),
                safe_cell(worker.trade),
                row.half_days / 2,
                round(row.overtime_minutes / 60, 2),
                rules.SOURCES[row.source],
            ]
        )
    name = f"attendance-{start}-to-{end}.csv"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    # The mark at the start makes Excel read Indian scripts correctly.
    body = "\ufeff" + sheet.getvalue()
    return Response(body, media_type="text/csv; charset=utf-8", headers=headers)
