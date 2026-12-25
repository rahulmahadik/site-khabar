"""Safety gear and tools handed out: who has what, since when, and what came back."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlmodel import Session, select, update

from app import rules
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now
from app.export import csv_file
from app.forms import ConsoleForm, Given, check
from app.models import GearIssue, Report, Worker
from app.templating import templates

router = APIRouter(prefix="/gear", dependencies=[Depends(signed_in)])

Show = Literal["out", "back", "lost"]
STATUSES = {"out": "With workers", "back": "Returned", "lost": "Lost or damaged"}
# What every worker on a building site should have.
MUST_HAVE = ("Helmet", "Safety shoes")


class GiveForm(ConsoleForm):
    worker_id: int
    item: str = Field(min_length=1, max_length=60)
    count: int = Field(default=1, ge=1, le=1000)
    report_id: int | None = None


def find_gear(session: Session, show: Show | None = None):
    query = (
        select(GearIssue, Worker).join(Worker, Worker.id == GearIssue.worker_id).order_by(GearIssue.id.desc())
    )
    return session.exec(query.where(GearIssue.status == show) if show else query).all()


def without_gear(session: Session, item: str) -> list[Worker]:
    have = select(GearIssue.worker_id).where(GearIssue.status == "out", GearIssue.item.ilike(item))
    return session.exec(rules.working().where(Worker.id.not_in(have)).order_by(Worker.name)).all()


def keep_the_others_open(session: Session, report_id: int) -> None:
    """One worker has their gear. The next one who asked now carries the issue."""
    others = session.exec(select(Report).where(Report.same_as == report_id).order_by(Report.id)).all()
    for other in others:
        other.same_as = None if other is others[0] else others[0].id
        session.add(other)


def show_gear(request: Request, session: Session, show: Show, status: int = 200, **more):
    everything = find_gear(session)
    asked = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .where(Report.topic == "tools", Report.status != "closed", Report.item != "")
        .order_by(Report.id)
    ).all()
    page = {
        "rows": [pair for pair in everything if pair[0].status == show],
        "chips": [
            (key, label, sum(gear.status == key for gear, _ in everything)) for key, label in STATUSES.items()
        ],
        "show": show,
        "workers": session.exec(rules.working().order_by(Worker.name)).all(),
        "items": sorted({gear.item for gear, _ in everything} | set(MUST_HAVE)),
        "missing": [(item, without_gear(session, item)) for item in MUST_HAVE],
        "asked": asked,
        "problems": {},
        "given": {},
    }
    return templates.TemplateResponse(request, "gear.html", page | more, status_code=status)


@router.get("")
def gear_page(request: Request, session: Db, show: Show = "out"):
    return show_gear(request, session, show)


@router.get("/export.csv")
def export(session: Db):
    titles = ["Given", "Worker", "Employee ID", "Item", "Count", "Status", "Closed"]
    rows = (
        [
            gear.given_on.isoformat(),
            worker.name,
            worker.number or "",
            gear.item,
            gear.count,
            STATUSES[gear.status],
            gear.closed_on.isoformat() if gear.closed_on else "",
        ]
        for gear, worker in find_gear(session)
    )
    return csv_file("gear", titles, rows)


@router.post("", dependencies=[Depends(staff_only)])
def give(request: Request, session: Db, now: Now, who: Who, given: Given):
    form, problems = check(GiveForm, given)
    worker = session.get(Worker, form.worker_id) if form else None
    if form and worker is None:
        problems = {"worker_id": "Choose one from the list."}
    if problems:
        return show_gear(request, session, "out", 422, problems=problems, given=given)
    item = form.item[0].upper() + form.item[1:]
    session.add(GearIssue(worker_id=worker.id, item=item, count=form.count, given_on=now.date()))
    note(session, who, f"Gave {form.count} {item} to {worker.label}")
    if form.report_id:
        met = session.exec(
            update(Report)
            .where(Report.id == form.report_id, Report.worker_id == worker.id, Report.topic == "tools")
            .values(status="closed", decided_at=now, decided_by=who)
        )
        if met.rowcount:
            keep_the_others_open(session, form.report_id)
    session.commit()
    return RedirectResponse("/gear", 303)


@router.post("/{gear_id}", dependencies=[Depends(staff_only)])
def close(
    session: Db, now: Now, who: Who, gear_id: int, status: Annotated[Literal["back", "lost"], Form()]
):
    gear = session.get(GearIssue, gear_id)
    if gear is None:
        raise HTTPException(404, "No such gear")
    if gear.status == "out":
        gear.status, gear.closed_on = status, now.date()
        session.add(gear)
        worker = session.get(Worker, gear.worker_id)
        note(session, who, f"{STATUSES[status]}: {gear.count} {gear.item} from {worker.label}")
        session.commit()
    return RedirectResponse("/gear", 303)
