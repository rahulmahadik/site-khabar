"""Reports that need a person to check who sent them. Nothing here counts until it is approved."""

from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, func, select, update

from app import rules
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now, follow_up
from app.models import Report, Review, Worker
from app.templating import templates
from app.topics import LABELS

router = APIRouter(prefix="/review", dependencies=[Depends(signed_in)])

Show = Literal["waiting", "approved", "refused"]
MANY_PEOPLE = 3
LOOK_BACK = timedelta(days=7)
MESSAGE_TOPICS = ("safety", "tools", "work_update", "wages")


def describe(review: Review) -> str:
    fields = review.draft["fields"]
    if review.topic == "attendance":
        overtime = fields["overtime_minutes"]
        extra = f", {rules.hours_text(overtime)} overtime" if overtime else ""
        return f"{rules.day_text(fields['half_days'])} on {date.fromisoformat(fields['day']):%d %b}{extra}"
    if review.topic == "advance":
        return f"{rules.money(fields['amount_rupees'] * 100)} advance"
    if review.topic == "leave":
        start, end = (date.fromisoformat(fields[key]) for key in ("leave_from", "leave_to"))
        return f"Leave, {start:%d %b} to {end:%d %b}"
    if review.topic == "material":
        return rules.with_quantity(fields["item"], fields["quantity"])
    return fields.get("summary_en") or fields.get("summary") or LABELS[review.topic]


def people_reported_from(session: Session, review: Review) -> int:
    """How many different people this number has reported for in a week, not counting its owners."""
    return session.exec(
        select(func.count(func.distinct(Review.worker_id)))
        .join(Worker, Worker.id == Review.worker_id)
        .where(
            Review.phone == review.phone,
            Worker.phone != review.phone,
            Review.created_at > review.created_at - LOOK_BACK,
        )
    ).one()


def attendance_flags(session: Session, review: Review) -> list[str]:
    fields, flags = review.draft["fields"], []
    day, claim = date.fromisoformat(fields["day"]), (fields["half_days"], fields["overtime_minutes"])
    if fields.get("late"):
        flags.append("Told a day late")
    row = rules.find_attendance(session, review.worker_id, day)
    if row:
        same = (row.half_days, row.overtime_minutes) == claim
        flags.append(
            "Already on the register" if same else f"The register says {rules.day_text(row.half_days).lower()}"
        )
    on_leave = session.exec(
        select(Report.id).where(
            Report.worker_id == review.worker_id,
            Report.topic == "leave",
            Report.status == "approved",
            Report.leave_from <= day,
            Report.leave_to >= day,
        )
    ).first()
    if on_leave:
        flags.append("On approved leave that day")
    others = session.exec(
        select(Review).where(
            Review.worker_id == review.worker_id,
            Review.topic == "attendance",
            Review.status == "waiting",
            Review.id != review.id,
        )
    )
    for other in others:
        theirs = other.draft["fields"]
        if theirs["day"] == fields["day"]:
            same = (theirs["half_days"], theirs["overtime_minutes"]) == claim
            flags.append("Sent twice" if same else "Another report for this day differs")
    return list(dict.fromkeys(flags))


def flags_for(session: Session, review: Review, worker: Worker | None) -> list[str]:
    if worker is None:
        return ["Caller not known"]
    flags = []
    if worker.phone != review.phone:
        flags.append("Not from their phone")
        many = people_reported_from(session, review)
        if many >= MANY_PEOPLE:
            flags.append(f"This number reported for {many} people this week")
    if worker.left_on:
        flags.append("Has left the site")
    if review.topic == "message":
        flags.append("The line could not tell what it is about")
    if not worker.verified:
        flags.append("New worker, not checked yet")
    if review.topic == "attendance":
        flags += attendance_flags(session, review)
    if review.topic == "advance":
        amount = review.draft["fields"]["amount_rupees"]
        others = session.exec(
            select(Review).where(
                Review.worker_id == worker.id,
                Review.topic == "advance",
                Review.status == "waiting",
                Review.id != review.id,
            )
        )
        if any(other.draft["fields"]["amount_rupees"] == amount for other in others):
            flags.append("Sent twice")
    return flags


def waiting_count(session: Session) -> int:
    return session.exec(select(func.count()).select_from(Review).where(Review.status == "waiting")).one()


@router.get("")
def review_page(request: Request, session: Db, show: Show = "waiting"):
    found = session.exec(select(Review).order_by(Review.id.desc())).all()
    workers = {worker.id: worker for worker in session.exec(select(Worker).order_by(Worker.name))}
    rows = [
        {
            "review": review,
            "worker": workers.get(review.worker_id),
            "reporter": workers.get(review.reporter_id),
            "what": describe(review),
            "flags": flags_for(session, review, workers.get(review.worker_id)) if show == "waiting" else [],
        }
        for review in found
        if review.status == show
    ]
    names = [("waiting", "To check"), ("approved", "Approved"), ("refused", "Refused")]
    page = {
        "rows": rows,
        "chips": [(key, label, sum(review.status == key for review in found)) for key, label in names],
        "show": show,
        "workers": list(workers.values()),
        "topics": [(topic, LABELS[topic]) for topic in MESSAGE_TOPICS],
    }
    return templates.TemplateResponse(request, "review.html", page)


@router.post("/{review_id}", dependencies=[Depends(staff_only), Depends(follow_up)])
def decide(
    session: Db,
    now: Now,
    who: Who,
    review_id: int,
    decision: Annotated[Literal["approved", "refused"], Form()],
    worker_id: Annotated[int | None, Form()] = None,
    topic: Annotated[Literal["safety", "tools", "work_update", "wages"] | None, Form()] = None,
):
    review = session.get(Review, review_id)
    if review is None:
        raise HTTPException(404, "No such report")
    unknown, unsorted = review.worker_id is None, review.topic == "message"
    worker = session.get(Worker, worker_id if unknown else review.worker_id) if worker_id or not unknown else None
    if decision == "approved" and (worker is None or (unsorted and topic is None)):
        raise HTTPException(422, "Choose the worker and what it is about")
    claimed = session.exec(
        update(Review)
        .where(Review.id == review_id, Review.status == "waiting")
        .values(status=decision, decided_at=now)
    )
    if claimed.rowcount:
        what = describe(review)
        if decision == "approved":
            if unsorted:
                review.worker_id = worker.id
                review.topic = topic
                review.draft = review.draft | {"topic": topic}
                review.draft["fields"] = review.draft["fields"] | {"blocked": True}
                session.add(review)
            rules.save_record(
                session,
                worker,
                review.draft,
                rules.Origin(review.source, review.call_id, review.phone, review.reporter_id),
                now,
            )
        name = worker.label if worker else "an unknown caller"
        note(session, who, f"{decision.capitalize()} a report for {name}: {what}")
    session.commit()
    return RedirectResponse("/review", 303)

