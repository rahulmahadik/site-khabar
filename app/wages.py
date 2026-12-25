"""The wage sheet for a month, and a payslip for each worker."""

import re
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session, case, func, select

from app import rules
from app.auth import not_for_guests, signed_in
from app.deps import Db, Now
from app.export import csv_file
from app.models import Attendance, Payment, Site, Worker
from app.templating import templates

router = APIRouter(prefix="/wages", dependencies=[Depends(signed_in), Depends(not_for_guests)])


def chosen_month(now: Now, month: str = "") -> date:
    """The first day of the month. A month that has not started becomes this month."""
    this_month = now.date().replace(day=1)
    if not month:
        return this_month
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
        raise HTTPException(422, "Write the month as year and month, such as 2026-12")
    return min(date.fromisoformat(f"{month}-01"), this_month)


Month = Annotated[date, Depends(chosen_month)]


def next_month(month: date) -> date:
    return (month + timedelta(days=32)).replace(day=1)


def wage_lines(session: Session, month: date, worker_id: int | None = None) -> list[dict]:
    """What was owed before the month, earned and paid in it, and owed after it."""
    end = next_month(month)

    def inside(day, amount):
        return func.sum(case((day >= month, amount), else_=0))

    def before(day, amount):
        return func.sum(case((day < month, amount), else_=0))

    worked = {
        row[0]: row[1:]
        for row in session.exec(
            select(
                Attendance.worker_id,
                inside(Attendance.day, case((Attendance.half_days == 2, 1), else_=0)),
                inside(Attendance.day, case((Attendance.half_days == 1, 1), else_=0)),
                inside(Attendance.day, Attendance.overtime_minutes),
                inside(Attendance.day, Attendance.earned_paise),
                before(Attendance.day, Attendance.earned_paise),
            )
            .where(Attendance.day < end)
            .group_by(Attendance.worker_id)
        )
    }
    paid = {
        row[0]: row[1:]
        for row in session.exec(
            select(
                Payment.worker_id,
                inside(Payment.day, Payment.amount_paise),
                before(Payment.day, Payment.amount_paise),
            )
            .where(Payment.day < end)
            .group_by(Payment.worker_id)
        )
    }
    workers = select(Worker).order_by(Worker.name)
    if worker_id:
        workers = workers.where(Worker.id == worker_id)
    lines = []
    for worker in session.exec(workers):
        full, half, overtime, earned, earned_before = worked.get(worker.id, (0, 0, 0, 0, 0))
        paid_now, paid_before = paid.get(worker.id, (0, 0))
        opening = earned_before - paid_before
        lines.append(
            {
                "worker": worker,
                "full": full,
                "half": half,
                "half_days": full * 2 + half,
                "overtime": overtime,
                "opening": opening,
                "earned": earned,
                "paid": paid_now,
                "closing": opening + earned - paid_now,
            }
        )
    return lines


@router.get("")
def wages_page(request: Request, session: Db, now: Now, month: Month):
    lines = wage_lines(session, month)
    page = {
        "lines": lines,
        "total": {key: sum(line[key] for line in lines) for key in ("opening", "earned", "paid", "closing")},
        "month": month,
        "this_month": now.date().replace(day=1),
        "before": (month - timedelta(days=1)).replace(day=1),
        "after": next_month(month),
    }
    return templates.TemplateResponse(request, "wages.html", page)


@router.get("/export.csv")
def export(session: Db, month: Month):
    titles = [
        "Worker", "Employee ID", "Trade", "Full days", "Half days", "Overtime hours",
        "Owed before", "Earned", "Paid", "Still to pay",
    ]  # fmt: skip
    rows = (
        [
            line["worker"].name,
            line["worker"].number or "",
            line["worker"].trade,
            line["full"],
            line["half"],
            round(line["overtime"] / 60, 2),
            *(line[key] / 100 for key in ("opening", "earned", "paid", "closing")),
        ]
        for line in wage_lines(session, month)
    )
    return csv_file(f"wages-{month:%Y-%m}", titles, rows)


@router.get("/{worker_id}")
def payslip(request: Request, session: Db, now: Now, month: Month, worker_id: int):
    line = next(iter(wage_lines(session, month, worker_id)), None)
    if line is None:
        raise HTTPException(404, "No such worker")
    end = next_month(month)
    worker = line["worker"]
    page = {
        "line": line,
        "worker": worker,
        "site": session.get(Site, worker.site_id) if worker.site_id else None,
        "days": session.exec(
            select(Attendance)
            .where(Attendance.worker_id == worker_id, Attendance.day >= month, Attendance.day < end)
            .order_by(Attendance.day)
        ).all(),
        "payments": session.exec(
            select(Payment)
            .where(Payment.worker_id == worker_id, Payment.day >= month, Payment.day < end)
            .order_by(Payment.day, Payment.id)
        ).all(),
        "month": month,
        "printed": now,
        "hours": rules.hours_text,
    }
    return templates.TemplateResponse(request, "payslip.html", page)
