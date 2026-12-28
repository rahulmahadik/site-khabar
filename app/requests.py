"""Advances, leave and material. A person decides, never the app."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select, true, update

from app import call_back, rules, suppliers, undo
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.deps import Db, Now
from app.models import Payment, Report, Worker
from app.templating import templates
from app.topics import NEED_ANSWER

router = APIRouter(prefix="/requests", dependencies=[Depends(signed_in)])

Show = Literal["open", "approved", "refused"]
# What stood on the screen. New words of the worker give a request a new mark, so an old page cannot decide about them.
Shown = Annotated[str, Form()]
CHANGED = "The worker has just changed this request. Open it again and look at it"


def as_shown(shown: str):
    return Report.draft_id == shown if shown else true()


def refuse_an_old_page(report: Report | None, shown: str) -> None:
    if report and shown and report.draft_id != shown:
        raise HTTPException(409, CHANGED)


def note_seen(session: Session, now: datetime, reports: list[Report]) -> None:
    """The worker's app shows that the manager has had the request on a screen."""
    fresh = [report.id for report in reports if report.seen_at is None]
    if fresh:
        session.exec(update(Report).where(Report.id.in_(fresh), Report.seen_at.is_(None)).values(seen_at=now))
        session.commit()


@router.get("")
def requests_page(request: Request, session: Db, now: Now, show: Show = "open"):
    found = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .where(Report.topic.in_(NEED_ANSWER))
        .order_by(Report.id.desc())
    ).all()
    chips = [
        (key, label, sum(report.status == key for report, _ in found))
        for key, label in [("open", "Waiting"), ("approved", "Approved"), ("refused", "Refused")]
    ]
    shown = [pair for pair in found if pair[0].status == show]
    if request.state.is_manager:
        note_seen(session, now, [report for report, _ in shown])
    answers = {report.id: call_back.newest(session, report) for report, _ in shown} if request.state.is_manager else {}
    page = {"requests": shown, "chips": chips, "show": show, "answers": answers, "call_status": call_back.STATUS}
    page["asks"] = suppliers.newest_for(session, [report for report, _ in shown]) if request.state.is_manager else {}
    return templates.TemplateResponse(request, "requests.html", page)


@router.post("/{report_id}/paid", dependencies=[Depends(manager_only)])
def pay(session: Db, now: Now, who: Who, report_id: int, shown: Shown = ""):
    """An approved advance is counted against the balance once, when the money is handed over."""
    refuse_an_old_page(session.get(Report, report_id), shown)
    paid = session.exec(
        update(Report)
        .where(
            Report.id == report_id,
            Report.topic == "advance",
            Report.status == "approved",
            Report.paid_at.is_(None),
            as_shown(shown),
        )
        .values(paid_at=now)
    )
    if paid.rowcount:
        report = session.get(Report, report_id, populate_existing=True)
        worker = session.get(Worker, report.worker_id)
        session.add(Payment(worker_id=worker.id, day=now.date(), amount_paise=report.amount_paise))
        note(session, who, f"Paid {worker.label}: {rules.describe_request(report)}")
    session.commit()
    return RedirectResponse("/requests?show=approved", 303)


@router.post("/{report_id}", dependencies=[Depends(manager_only)])
def decide(
    request: Request,
    session: Db,
    now: Now,
    who: Who,
    report_id: int,
    decision: Annotated[Literal["approved", "refused"], Form()],
    shown: Shown = "",
):
    report = session.get(Report, report_id)
    if report is None or report.topic not in NEED_ANSWER:
        raise HTTPException(404, "No such request")
    refuse_an_old_page(report, shown)
    step = undo.Step(session)
    step.watch((Report, Report.id == report_id))
    decided = session.exec(
        update(Report)
        .where(Report.id == report_id, Report.status == "open", as_shown(shown))
        .values(status=decision, decided_at=now, decided_by=who)
    )
    if not decided.rowcount:
        return RedirectResponse("/requests", 303)
    worker = session.get(Worker, report.worker_id)
    what = f"{decision.capitalize()} {worker.label}: {rules.describe_request(report)}"
    note(session, who, what)
    session.commit()
    return undo.offer(request, step, what, "/requests")
