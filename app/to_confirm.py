"""A danger told by someone who is not an approved worker. A person confirms it, or closes it with a reason."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app import alarms, undo
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.callers import is_blocked, to_confirm
from app.deps import Db, Now, follow_up
from app.models import Alert, Report, Worker
from app.sites import this_site
from app.templating import today_at

router = APIRouter(prefix="/review/dangers", dependencies=[Depends(signed_in)])

MOST_SHOWN = 5


def joined(alerts: list[Alert]) -> str:
    """Everything one number said about it, once each, the oldest first."""
    return " / ".join(dict.fromkeys(alert.said for alert in reversed(alerts)))


def rows(request: Request, session: Session) -> list[dict]:
    found = []
    for alerts in to_confirm(session):
        newest = alerts[0]
        told_by = newest.worker_id or newest.claimed_by
        worker = session.get(Worker, told_by) if told_by else None
        said = list(dict.fromkeys(alert.said for alert in alerts))
        found.append(
            {
                "alert": newest,
                "worker": worker,
                "about": session.get(Worker, newest.about_id) if newest.about_id else None,
                "times": len(alerts),
                "blocked": is_blocked(session, newest.phone),
                "words": [request.state.reader.read(words, spoken=worker.language if worker else "") for words in said[:MOST_SHOWN]],
                "more": len(said[MOST_SHOWN:]),
            }
        )
    return found


@router.post("/{alert_id}", dependencies=[Depends(staff_only), Depends(follow_up)])
def decide(
    request: Request,
    session: Db,
    now: Now,
    who: Who,
    alert_id: int,
    decision: Annotated[Literal["real", "not_real"], Form()],
    reason: Annotated[str, Form(max_length=200)] = "",
):
    if session.get(Alert, alert_id) is None:
        raise HTTPException(404, "No such danger report")
    alerts = next((group for group in to_confirm(session) if alert_id in [alert.id for alert in group]), None)
    if alerts is None:
        return RedirectResponse("/review", 303)
    reason = " ".join(reason.split())
    if decision == "not_real" and not reason:
        raise HTTPException(422, "Say why it is not real")
    step = undo.Step(session)
    step.watch((Alert, Alert.id.in_([alert.id for alert in alerts])))
    for alert in alerts:
        alert.state, alert.reason, alert.decided_by, alert.handled_at = "not_real", reason, who, now
    words = joined(alerts)
    if decision == "real":
        first = alerts[0]
        for alert in alerts:
            alert.state = "joined"
        first.said = words
        step.watch((Report, Report.draft_id == alarms.report_id_of(first)))
        alarms.confirm(session, first, now, who).site_id = this_site(session).id
    session.add_all(alerts)
    shown = request.state.reader.read(words).first
    what = f"Confirmed a danger: {shown}" if decision == "real" else f"Closed a danger as not real: {shown}. Reason: {reason}"
    note(session, who, what)
    session.commit()
    return undo.offer(request, step, what, today_at(request) if decision == "real" else "/review")
