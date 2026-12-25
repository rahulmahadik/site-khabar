from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlmodel import Session, or_, select

from app import rules
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now
from app.export import csv_file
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


def leave_days(session: Session, days: list[date]) -> set[tuple[int, date]]:
    approved = session.exec(
        select(Report).where(
            Report.topic == "leave",
            Report.status == "approved",
            Report.leave_from <= days[-1],
            Report.leave_to >= days[0],
        )
    )
    return {
        (report.worker_id, day)
        for report in approved
        for day in days
        if report.leave_from <= day <= report.leave_to
    }


def on_leave(session: Session, day: date) -> set[int]:
    return {worker_id for worker_id, _day in leave_days(session, [day])}


def week_of(day: date) -> list[date]:
    monday = day - timedelta(days=day.weekday())
    return [monday + timedelta(days=number) for number in range(7)]


def week_register(session: Session, week: list[date], today: date) -> list[dict]:
    """One row for each worker, one cell for each day of the week."""
    marked = {
        (row.worker_id, row.day): row
        for row in session.exec(select(Attendance).where(Attendance.day.in_(week)))
    }
    away = leave_days(session, week)
    here = or_(Worker.left_on.is_(None), Worker.left_on >= week[0])
    people = []
    for worker in session.exec(select(Worker).where(here).order_by(Worker.name)):
        cells = []
        for day in week:
            row = marked.get((worker.id, day))
            kind = "full" if row and row.half_days == 2 else "half" if row else ""
            if not row:
                kind = "leave" if (worker.id, day) in away else "future" if day > today else "none"
            cells.append({"day": day, "kind": kind, "row": row})
        rows = [cell["row"] for cell in cells if cell["row"]]
        people.append(
            {
                "worker": worker,
                "cells": cells,
                "half_days": sum(row.half_days for row in rows),
                "overtime": sum(row.overtime_minutes for row in rows),
            }
        )
    return people


@router.get("")
def attendance_page(request: Request, session: Db, now: Now, day: Day, show: Show = "all"):
    today, week = now.date(), week_of(day)
    people = week_register(session, week, today)
    for person in people:
        person["today"] = person["cells"][day.weekday()]
    present = [person for person in people if person["today"]["row"]]
    not_marked = [person for person in people if not person["today"]["row"]]
    page = {
        "people": {"all": people, "present": present, "not_marked": not_marked}[show],
        "chips": [
            ("all", "All", len(people)),
            ("present", "Present", len(present)),
            ("not_marked", "Not marked", len(not_marked)),
        ],
        "came": [sum(bool(person["cells"][number]["row"]) for person in people) for number in range(7)],
        "show": show,
        "day": day,
        "week": week,
        "today": today,
        "month_start": day.replace(day=1),
        "before": day - timedelta(days=7),
        "after": min(day + timedelta(days=7), today),
    }
    return templates.TemplateResponse(request, "attendance.html", page)


@router.get("/{worker_id}/edit", dependencies=[Depends(staff_only)])
def edit_day(request: Request, session: Db, day: Day, worker_id: int, show: Show = "all"):
    worker = session.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(404, "No such worker")
    row = rules.find_attendance(session, worker_id, day)
    told_by = session.get(Worker, row.reported_by) if row and row.reported_by else None
    page = {"worker": worker, "row": row, "told_by": told_by, "day": day, "show": show}
    return templates.TemplateResponse(request, "_attendance_day.html", page)


@router.post("/{worker_id}", dependencies=[Depends(staff_only)])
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
        row.earned_paise = rules.day_pay(worker, half_days, form.overtime_minutes)
        row.source, row.call_id, row.reported_by, row.updated_at = "console", None, None, now
        row.edited_by = who
        session.add(row)
        overtime = rules.hours_text(row.overtime_minutes).lower()
        what = f"{rules.day_text(half_days).lower()}, overtime {overtime}"
    else:
        if row:
            session.delete(row)
        what = "not marked"
    note(session, who, f"Set {worker.label} on {day:%d %b} to {what}")
    session.commit()
    return RedirectResponse(f"/attendance?day={day}&show={show}", 303)


@router.get("/export.csv")
def export(session: Db, start: date, end: date):
    if not timedelta(0) <= end - start <= timedelta(days=MAX_EXPORT_DAYS):
        raise HTTPException(422, "Pick a start and end no more than a year apart")
    rows = session.exec(
        select(Attendance, Worker)
        .join(Worker, Worker.id == Attendance.worker_id)
        .where(Attendance.day >= start, Attendance.day <= end)
        .order_by(Attendance.day, Worker.name)
    )
    labels = {worker.id: worker.label for worker in session.exec(select(Worker))}
    titles = ["Date", "Worker", "Employee ID", "Trade", "Days", "Overtime hours", "Came in", "Told by"]
    lines = (
        [
            row.day.isoformat(),
            worker.name,
            worker.number or "",
            worker.trade,
            row.half_days / 2,
            round(row.overtime_minutes / 60, 2),
            rules.SOURCES[row.source],
            labels[row.reported_by] if row.reported_by else "",
        ]
        for row, worker in rows
    )
    return csv_file(f"attendance-{start}-to-{end}", titles, lines)
