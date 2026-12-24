"""Advance and leave requests. A person decides, never the app."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import select, update

from app import rules
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.deps import Db, Now
from app.models import Payment, Report, Worker
from app.templating import templates

router = APIRouter(prefix="/requests", dependencies=[Depends(signed_in)])

Show = Literal["open", "approved", "refused"]


@router.get("")
def requests_page(request: Request, session: Db, show: Show = "open"):
    found = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .where(Report.topic.in_(("advance", "leave")))
        .order_by(Report.id.desc())
    ).all()
    chips = [
        (key, label, sum(report.status == key for report, _ in found))
        for key, label in [("open", "Waiting"), ("approved", "Approved"), ("refused", "Refused")]
    ]
    page = {"requests": [pair for pair in found if pair[0].status == show], "chips": chips, "show": show}
    return templates.TemplateResponse(request, "requests.html", page)


@router.post("/{report_id}/paid", dependencies=[Depends(manager_only)])
def pay(session: Db, now: Now, who: Who, report_id: int):
    """An approved advance is counted against the balance once, when the money is handed over."""
    paid = session.exec(
        update(Report)
        .where(
            Report.id == report_id,
            Report.topic == "advance",
            Report.status == "approved",
            Report.paid_at.is_(None),
        )
        .values(paid_at=now)
    )
    if paid.rowcount:
        report = session.get(Report, report_id)
        worker = session.get(Worker, report.worker_id)
        session.add(Payment(worker_id=worker.id, day=now.date(), amount_paise=report.amount_paise))
        note(session, who, f"Paid {worker.label}'s {describe(report)}")
    session.commit()
    return RedirectResponse("/requests?show=approved", 303)


def describe(report: Report) -> str:
    if report.topic == "advance":
        return f"advance of {rules.money(report.amount_paise)}"
    return f"leave from {report.leave_from:%d %b} to {report.leave_to:%d %b}"


@router.post("/{report_id}", dependencies=[Depends(manager_only)])
def decide(
    session: Db,
    now: Now,
    who: Who,
    report_id: int,
    decision: Annotated[Literal["approved", "refused"], Form()],
):
    report = session.get(Report, report_id)
    if report is None or report.topic not in ("advance", "leave"):
        raise HTTPException(404, "No such request")
    decided = session.exec(
        update(Report)
        .where(Report.id == report_id, Report.status == "open")
        .values(status=decision, decided_at=now)
    )
    if decided.rowcount:
        worker = session.get(Worker, report.worker_id)
        note(session, who, f"{decision.capitalize()} {worker.label}'s {describe(report)}")
    session.commit()
    return RedirectResponse("/requests", 303)
