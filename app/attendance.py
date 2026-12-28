from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlmodel import Session, and_, or_, select

from app import hours, rules
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now
from app.export import csv_file
from app.forms import ConsoleForm, Given, check
from app.models import Attendance, DayTimes, Report, Site, Worker
from app.sites import this_site
from app.templating import templates

router = APIRouter(prefix="/attendance", dependencies=[Depends(signed_in)])

Show = Literal["all", "present", "not_marked"]
MAX_EXPORT_DAYS = 366
# No site has a record from before.
FIRST_YEAR = 2000


class MarkForm(ConsoleForm):
    half_days: Literal["0", "1", "2"]
    overtime_minutes: int = Field(ge=0, le=rules.MAX_OVERTIME_MINUTES)


class TimesForm(ConsoleForm):
    came: str = Field(default="", pattern=hours.FROM_A_FORM)
    left: str = Field(default="", pattern=hours.FROM_A_FORM)


def chosen_day(now: Now, day: date | None = None) -> date:
    today = now.date()
    if day and day.year < FIRST_YEAR:
        raise HTTPException(404, "No such day")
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
    here = or_(and_(Worker.verified, Worker.left_on.is_(None)), Worker.left_on >= week[0])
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


def day_sheet(session: Session, day: date) -> list[dict]:
    """What workers told about their ride and their hours on one day, with what code worked out from it."""
    site, rides = this_site(session), hours.newest_rides(session, day)
    times = {row.worker_id: row for row in hours.day_times(session, day)}
    told = times.keys() | {worker_id for worker_id, _way in rides}
    return [
        {
            "worker": worker,
            "times": times.get(worker.id),
            "found": hours.compare(site, times[worker.id]) if worker.id in times else {},
            "rides": [rides[worker.id, way] for way in hours.WAYS if (worker.id, way) in rides],
        }
        for worker in session.exec(select(Worker).where(Worker.id.in_(told)).order_by(Worker.name))
    ]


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
        "sheet": day_sheet(session, day),
        "hours": hours.site_hours(this_site(session)),
        "rest": this_site(session).break_minutes,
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
    times = hours.find_times(session, worker_id, day)
    page = {"worker": worker, "row": row, "told_by": told_by, "times": times, "day": day, "show": show}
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
        worked = half_days, form.overtime_minutes
        if row is None or (row.half_days, row.overtime_minutes) != worked:
            row = row or Attendance(worker_id=worker_id, day=day, half_days=half_days)
            row.half_days, row.overtime_minutes = worked
            row.sqlmodel_update(rules.priced(worker, *worked))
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


@router.post("/{worker_id}/times", dependencies=[Depends(staff_only)])
def set_times(session: Db, now: Now, who: Who, day: Day, worker_id: int, given: Given, show: Show = "all"):
    """Never touches the days, the overtime or the pay."""
    worker = session.get(Worker, worker_id)
    form, problems = check(TimesForm, given)
    if worker is None or problems:
        raise HTTPException(422, "Check the times")
    typed = hours.from_console(form.came), hours.from_console(form.left)
    came, left = hours.on_shift(this_site(session), *typed)
    if max(came or 0, left or 0) > hours.minutes_into(day, now) + hours.SLACK:
        raise HTTPException(422, "That time has not come yet")
    row = hours.find_times(session, worker_id, day)
    if came is None and left is None:
        if row:
            session.delete(row)
        what = "not told"
    else:
        row = row or DayTimes(worker_id=worker_id, day=day)
        for key, minutes in (("came", came), ("left", left)):
            if getattr(row, key) != minutes:
                setattr(row, key, minutes)
                setattr(row, f"{key}_told_at", now if minutes is not None else None)
                setattr(row, f"{key}_call_id", None)
        row.source, row.reported_by, row.edited_by, row.updated_at = "console", None, who, now
        session.add(row)
        what = hours.describe_times(row)
    note(session, who, f"Set the times of {worker.label} on {day:%d %b} to {what}")
    session.commit()
    return RedirectResponse(f"/attendance?day={day}&show={show}", 303)


def register_cells(row: Attendance | None, workers: dict[int, Worker]) -> list:
    if row is None:
        return [""] * 4
    # Whoever told it may be on another site by now.
    told_by = workers[row.reported_by].label if row.reported_by in workers else ""
    return [row.half_days / 2, round(row.overtime_minutes / 60, 2), rules.SOURCES[row.source], told_by]


def time_cells(times: DayTimes | None, site: Site) -> list:
    if times is None:
        return [""] * 5
    clocks = ["" if at is None else hours.clock(at) for at in (times.came, times.left)]
    found = hours.compare(site, times)
    on_site = round(found["on_site"] / 60, 2) if "on_site" in found else ""
    return [*clocks, found.get("late", ""), found.get("early", ""), on_site]


@router.get("/export.csv")
def export(session: Db, start: date, end: date):
    if not timedelta(0) <= end - start <= timedelta(days=MAX_EXPORT_DAYS):
        raise HTTPException(422, "Pick a start and end no more than a year apart")
    marked, told = (
        {(row.worker_id, row.day): row for row in session.exec(select(kind).where(kind.day >= start, kind.day <= end))}
        for kind in (Attendance, DayTimes)
    )
    workers, site = {worker.id: worker for worker in session.exec(select(Worker))}, this_site(session)
    # Someone who told only their times is listed too, with no day worked.
    keys = sorted(marked.keys() | told.keys(), key=lambda key: (key[1], workers[key[0]].name, key[0]))
    titles = ["Date", "Worker", "Employee ID", "Trade", "Days", "Overtime hours", "Came in", "Told by"]
    titles += ["Arrived", "Left", "Minutes late", "Minutes left early", "Hours on site"]
    lines = (
        [day.isoformat(), workers[worker_id].name, workers[worker_id].number or "", workers[worker_id].trade]
        + register_cells(marked.get((worker_id, day)), workers)
        + time_cells(told.get((worker_id, day)), site)
        for worker_id, day in keys
    )
    return csv_file(f"attendance-{start}-to-{end}", titles, lines)
