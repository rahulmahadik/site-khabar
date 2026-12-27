"""Safety, tools, work and wage reports, followed until someone closes them."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, or_, select, update

from app import alarms, records, undo
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.callers import given_by, names_of, with_giver
from app.deps import Db, Now, follow_up
from app.export import csv_file
from app.models import Alert, Answer, Report, Worker
from app.rules import site_day
from app.templating import templates, today_at
from app.topics import ISSUES, LABELS

router = APIRouter(prefix="/issues", dependencies=[Depends(signed_in)])

TOPICS = {topic: LABELS[topic] for topic in ISSUES}
STATUSES = {"open": "Open", "in_progress": "In progress", "closed": "Closed"}

MOST_DANGERS = 30
# How a danger report stands or ended, and its colour.
DANGER_STATES = {
    "asking": ("Being checked with the worker", "wait"), "unconfirmed": ("Could not be confirmed", "wait"),
    "to_confirm": ("Waiting for a check", "wait"), "live": ("Confirmed", "bad"), "taken_back": ("Taken back by the worker", "off"),
    "false_alarm": ("False alarm", "off"), "not_real": ("Not real", "off"),
}

REPAIR_OPEN = ("Handled, repair still open", "wait")

Topic = Literal["all", "safety", "tools", "work_update", "wages"]
Status = Literal["open", "in_progress", "closed"]


def find_issues(session: Session, topic: Topic):
    topics = list(TOPICS) if topic == "all" else [topic]
    query = (
        select(Report, Worker)
        .outerjoin(Worker, Worker.id == Report.worker_id)
        .where(Report.topic.in_(topics), Report.status.not_in(("noted", "cancelled")))
        .order_by(Report.danger.desc(), Report.id.desc())
    )
    return with_giver(session.exec(query))


@router.get("")
def issues_page(request: Request, session: Db, now: Now, topic: Topic = "all", show: Status = "open"):
    everything = find_issues(session, topic)
    found = [pair for pair in everything if pair[0].same_as is None]
    others = {}
    for report, worker in everything:
        others.setdefault(report.same_as, []).append(worker)
    dangers = session.exec(select(Alert).where(Alert.state != "joined").order_by(Alert.id.desc()).limit(MOST_DANGERS)).all()
    handled = alarms.repair_still_open(session)
    repairs = {report.draft_id for report, _ in everything if report.id in handled}
    page = {
        "workers": {worker.id: worker for worker in session.exec(select(Worker))},
        "issues": [pair for pair in found if pair[0].status == show],
        "count": {status: sum(report.status == status for report, _ in found) for status in STATUSES},
        "others": others,
        "statuses": STATUSES,
        "topics": {"all": "Everything"} | TOPICS,
        "topic": topic,
        "show": show,
        "today": now.date(),
        "dangers": [(alert, REPAIR_OPEN if alarms.report_id_of(alert) in repairs else DANGER_STATES[alert.state]) for alert in dangers],
        "handled": handled,
    }
    return templates.TemplateResponse(request, "issues.html", page)


@router.get("/export.csv")
def export(session: Db, topic: Topic = "all"):
    titles = ["Reported", "Worker", "Employee ID", "Topic", "Danger", "Item", "Count", "What was said", "In their own words", "Status", "Closed", "Told by"]
    everyone = {worker.id: worker.label for worker in session.exec(select(Worker))}
    rows = (
        [
            site_day(report.created_at).isoformat(),
            worker.name,
            worker.number or "",
            TOPICS[report.topic],
            "Yes" if report.danger else "No",
            report.item,
            report.item_count or "",
            report.summary_en or report.summary,
            report.summary,
            STATUSES[report.status],
            site_day(report.decided_at).isoformat() if report.status == "closed" else "",
            everyone.get(report.reported_by, worker.name),
        ]
        for report, worker in find_issues(session, topic)
    )
    return csv_file(f"issues-{topic}", titles, rows)


@router.post("/alerts/{alert_id}", dependencies=[Depends(staff_only), Depends(follow_up)])
def decide_alert(
    request: Request, session: Db, now: Now, who: Who, alert_id: int,
    decision: Annotated[Literal["handled", "real", "false_alarm"], Form()] = "handled",
):
    """One press for one danger, whoever told of it. Nobody but a person calls it handled or false."""
    if session.get(Alert, alert_id) is None:
        raise HTTPException(404, "No such danger report")
    alerts = alarms.group_of(session, alert_id)
    if not alerts and decision != "handled":
        # One that the worker took back can still be called real or false.
        alerts = [alert for alert in alarms.taken_back(session, now) if alert.id == alert_id]
    if not alerts:
        return RedirectResponse(today_at(request), 303)
    step = undo.Step(session)
    step.watch((Alert, Alert.id.in_([alert.id for alert in alerts])))
    step.watch((Report, Report.draft_id.in_([alarms.report_id_of(alert) for alert in alerts])))
    for alert in alerts:
        if decision == "false_alarm":
            alarms.was_false(session, alert, now, who)
        elif decision == "real" and alert.state != alarms.LIVE:
            alarms.confirm(session, alert, now, who)
        elif decision == "handled":
            alert.handled_at = now
            session.add(alert)
    done = {"handled": "Marked a danger report as handled", "real": "Confirmed a danger", "false_alarm": "Closed a danger as a false alarm"}
    what = f"{done[decision]}: {request.state.reader.read(alerts[0].said).first}"
    note(session, who, what)
    session.commit()
    return undo.offer(request, step, what, today_at(request))


def step_of(session: Session, report_id: int) -> undo.Step:
    """The issue, the same one told by others, and what was written to the worker before. That stays when this is undone."""
    step, joined = undo.Step(session), select(Report.id).where(or_(Report.id == report_id, Report.same_as == report_id))
    step.watch((Report, Report.id.in_(joined)), (Answer, Answer.report_id.in_(joined)))
    return step


@router.post("/{report_id}", dependencies=[Depends(staff_only)])
def move(request: Request, session: Db, now: Now, who: Who, report_id: int, status: Annotated[Status, Form()], topic: Topic = "all", show: Status = "open"):
    report = session.get(Report, report_id)
    if report is None or report.topic not in TOPICS or report.status not in STATUSES:
        raise HTTPException(404, "No such issue")
    # Back to the list that the person was in.
    back = f"/issues?topic={topic}&show={show}"
    if report.status != status:
        step = step_of(session, report_id)
        worker = given_by(report, session.get(Worker, report.worker_id) if report.worker_id else None)
        teller = session.get(Worker, report.reported_by) if report.reported_by else None
        label = f"{TOPICS[report.topic].lower()} issue from {names_of(teller, worker)}"
        what = f"Moved {label} to {STATUSES[status].lower()}"
        note(session, who, what)
        report.status, report.decided_at, report.decided_by, report.told_in_call = status, now, who, ""
        session.add(report)
        session.exec(
            update(Report)
            .where(Report.same_as == report.id)
            .values(status=status, decided_at=now, decided_by=who, told_in_call="")
        )
        session.commit()
        return undo.offer(request, step, what, back)
    return RedirectResponse(back, 303)


@router.post("/{report_id}/mistake", dependencies=[Depends(staff_only)])
def never_an_issue(request: Request, session: Db, now: Now, who: Who, report_id: int):
    """Takes away what the agent understood wrongly. The worker is not told that something was settled. A danger is
    never taken away like this, it is closed."""
    report = session.get(Report, report_id)
    if report is None or report.topic not in TOPICS or report.danger or report.status != "open" or not report.worker_id:
        raise HTTPException(404, "No such issue")
    step = step_of(session, report_id)
    records.cancel(session, session.get(Worker, report.worker_id), report, now, who)
    session.commit()
    return undo.offer(request, step, f"Took an issue off the list: {records.describe(report)}", "/issues")
