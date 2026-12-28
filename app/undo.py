"""A short way back after marking a danger as handled or answering a request or a report.

The records are kept as they were before the step. They are put back only if nothing has touched
them since, so a worker who already heard the answer is never told something else in silence.
"""

import secrets
from dataclasses import dataclass, field
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, delete, select

from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db
from app.models import Answer, Report, Review, SupplyAsk

router = APIRouter(dependencies=[Depends(signed_in), Depends(staff_only)])

COOKIE = "site_khabar_undo"
SHOWN_FOR, ACCEPTED_FOR = 20, 120
# Filled in later by the search for repeats, which is not a change by a person.
NOT_COUNTED = {"compared", "same_as"}


@dataclass
class Step:
    """What a change is about to touch: pairs of a table and a condition."""

    session: Session
    places: list = field(default_factory=list)
    before: dict = field(default_factory=dict)

    def watch(self, *places) -> None:
        self.places += places
        self.before = find(self.session, places) | self.before


@dataclass
class Done:
    who: str
    site_id: int
    what: str
    back: str
    at: float
    before: dict
    after: dict


def find(session: Session, places) -> dict:
    return {
        (table, row.id): row.model_dump()
        for table, condition in places
        for row in session.exec(select(table).where(condition).execution_options(populate_existing=True))
    }


def by_key(session: Session, keys) -> dict:
    found = {key: session.get(*key, populate_existing=True) for key in keys}
    return {key: row.model_dump() for key, row in found.items() if row}


def offer(request: Request, step: Step, what: str, back: str) -> RedirectResponse:
    """Called after the change is saved. Goes back to the page, which then shows the way to undo it."""
    kept = request.app.state.undo
    for token in [token for token, done in kept.items() if monotonic() - done.at > ACCEPTED_FOR]:
        del kept[token]
    token, state = secrets.token_urlsafe(16), request.state
    after = find(step.session, step.places) | by_key(step.session, step.before)
    kept[token] = Done(state.who, state.site.id, what, back, monotonic(), step.before, after)
    response = RedirectResponse(back, 303)
    response.set_cookie(COOKIE, token, max_age=ACCEPTED_FOR, httponly=True, samesite="lax")
    return response


def on_offer(request: Request) -> dict | None:
    done = request.app.state.undo.get(request.cookies.get(COOKIE))
    seconds = SHOWN_FOR - (monotonic() - done.at) if done else 0
    return {"what": done.what, "seconds": round(seconds)} if seconds > 1 and is_theirs(request, done) else None


def is_theirs(request: Request, done: Done) -> bool:
    return (done.who, done.site_id) == (request.state.who, request.state.site.id)


def compared(rows: dict) -> dict:
    return {key: {name: row[name] for name in row.keys() - not_counted(*key, row)} for key, row in rows.items()}


def not_counted(table, _number, row: dict) -> set[str]:
    """A call back that was asked for and has not rung yet is stopped by the undo, so it does not stand in the way."""
    waits = table is Answer and not row["tries"] and not row["told_in_call"]
    return NOT_COUNTED | ({"status", "asked_by", "asked_at", "mode"} if waits else set())


def withdraw_answers(session: Session, done: Done) -> None:
    """What was written to the worker with a decision that is undone is never told, also if the same decision comes again."""
    known = [number for table, number in (*done.before, *done.after) if table is Answer]
    for column, kind in ((Answer.report_id, Report), (Answer.review_id, Review)):
        numbers = [number for table, number in done.before if table is kind]
        session.exec(delete(Answer).where(column.in_(numbers), Answer.id.not_in(known), Answer.told_in_call == "", Answer.sent_at.is_(None)))


@router.post("/undo")
def undo(request: Request, session: Db, who: Who):
    done = request.app.state.undo.get(request.cookies.get(COOKIE))
    if done is None or not is_theirs(request, done) or monotonic() - done.at > ACCEPTED_FOR:
        raise HTTPException(409, "It is too late to undo this")
    new = [key for key in done.after if key not in done.before]
    reports = [number for table, number in new if table is Report]
    decided = [number for (table, number), row in done.after.items() if table is Report and row["status"] == "approved" != done.before.get((table, number), row)["status"]]
    # An order hangs on the yes that would be taken back.
    ordered = session.exec(select(SupplyAsk.id).where(SupplyAsk.report_id.in_(decided), SupplyAsk.state.in_(("ordering", "ordered", "delivered")))).first()
    joined = session.exec(select(Report.id).where(Report.same_as.in_(reports))).first()
    if ordered or joined or compared(by_key(session, done.after)) != compared(done.after):
        raise HTTPException(409, "This has changed since, so it cannot be undone")
    del request.app.state.undo[request.cookies[COOKIE]]
    for key in new:
        session.delete(session.get(*key))
    withdraw_answers(session, done)
    for (table, number), row in done.before.items():
        session.add((session.get(table, number) or table()).sqlmodel_update(row))
    note(session, who, f"Undid: {done.what}")
    session.commit()
    response = RedirectResponse(done.back, 303)
    response.delete_cookie(COOKIE)
    return response
