"""Reports that need a person to check who sent them. Nothing here counts until it is approved."""

from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, func, select, update

from app import call_back, hours, records, rules, to_confirm, undo
from app.attendance import on_leave
from app.audit import Who, note
from app.auth import manager_only, signed_in, staff_only
from app.callers import waits_for_approval
from app.deps import Db, Now, follow_up
from app.models import DayTimes, Report, Review, Ride, Worker
from app.reading import Words
from app.templating import templates
from app.topics import LABELS, NEED_ANSWER

router = APIRouter(prefix="/review", dependencies=[Depends(signed_in)])

Show = Literal["waiting", "approved", "refused"]
MANY_PEOPLE = 3
LOOK_BACK = timedelta(days=7)
MESSAGE_TOPICS = ("safety", "tools", "work_update", "wages")


def describe(review: Review) -> str:
    old = review.draft["fields"].get("old")
    if review.topic == "cancel":
        return f"Cancel: {old}"
    return f"{describe_new(review)}, in place of {old}" if old else describe_new(review)


def describe_new(review: Review) -> str:
    fields = review.draft["fields"]
    if review.topic == "attendance":
        overtime = fields["overtime_minutes"]
        extra = f", {rules.hours_text(overtime)} overtime" if overtime else ""
        return f"{rules.day_text(fields['half_days'])} on {date.fromisoformat(fields['day']):%d %b}{extra}"
    if review.topic == "times":
        told = hours.describe_times(DayTimes(came=fields["came"], left=fields["left"]))
        return f"{told[0].upper()}{told[1:]} on {date.fromisoformat(fields['day']):%d %b}"
    if review.topic == "transport":
        ride = Ride(way=fields["way"], status=fields["status"], said_at=fields["said_at"])
        return f"{hours.describe_ride(ride)} on {date.fromisoformat(fields['day']):%d %b}"
    if review.topic == "advance":
        return f"{rules.money(fields['amount_rupees'] * 100)} advance"
    if review.topic == "leave":
        start, end = (date.fromisoformat(fields[key]) for key in ("leave_from", "leave_to"))
        return f"Leave, {start:%d %b} to {end:%d %b}"
    if review.topic == "material":
        day = fields.get("needed_on")
        return rules.with_need(rules.with_quantity(fields["item"], fields["quantity"]), date.fromisoformat(day) if day else None)
    return fields.get("summary_en") or fields.get("summary") or LABELS[review.topic]


def told(review: Review) -> tuple[str, str]:
    """In their words, and the same in English."""
    return tuple(review.draft["fields"].get(key) or "" for key in ("summary", "summary_en"))


def words(request: Request, review: Review, worker: Worker | None) -> Words | None:
    said, english = told(review)
    return request.state.reader.read(said, english, worker.language if worker else "") if said or english else None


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
        if not same and fields.get("old") not in (None, "", records.describe(row)):
            flags.append("The register was changed after this was told")
    if review.worker_id in on_leave(session, day):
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
    missed = ["The app was not answering during this call"] if review.draft["fields"].get("missed") else []
    if review.draft["fields"].get("unconfirmed"):
        missed.append("Call ended before the last yes")
    if worker is None:
        return ["Caller not known", *missed]
    flags = [*missed]
    if worker.phone != review.phone:
        flags.append("Not from their phone")
        many = people_reported_from(session, review)
        if many >= MANY_PEOPLE:
            flags.append(f"This number reported for {many} people this week")
    if worker.left_on:
        flags.append("Has left the site")
    if review.topic == "message" and not missed:
        flags.append("The agent could not tell what it is about")
    if waits_for_approval(worker):
        flags.append("Waiting for approval as a worker")
    settled = records.already_settled(session, records.target(session, worker, review.topic, review.draft["fields"]))
    if settled:
        flags.append(settled)
    if review.topic == "attendance":
        flags += attendance_flags(session, review)
    if review.topic == "times" and review.draft["fields"].get("late"):
        flags.append("Told a day late")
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


def changes_an_approval(session: Session, worker: Worker, review: Review) -> bool:
    """Whether it changes or cancels a request that the manager has approved."""
    old = records.target(session, worker, review.topic, review.draft["fields"])
    return isinstance(old, Report) and old.topic in NEED_ANSWER and old.status == "approved"


@router.get("")
def review_page(request: Request, session: Db, show: Show = "waiting"):
    found = session.exec(select(Review).order_by(Review.id.desc())).all()
    workers = {worker.id: worker for worker in session.exec(select(Worker).order_by(Worker.name))}
    rows = [
        {
            "review": review,
            "worker": workers.get(review.worker_id),
            "reporter": workers.get(review.reporter_id),
            "what": "" if describe(review) in told(review) else describe(review),
            "words": words(request, review, workers.get(review.worker_id)),
            "flags": flags_for(session, review, workers.get(review.worker_id)) if show == "waiting" else [],
            "can_be_told": call_back.can_be_answered(session, review) is not None,
        }
        for review in found
        if review.status == show
    ]
    names = [("waiting", "To check"), ("approved", "Approved"), ("refused", "Refused")]
    page = {
        "rows": rows,
        "chips": [(key, label, sum(review.status == key for review in found)) for key, label in names],
        "show": show,
        "workers": [worker for worker in workers.values() if not waits_for_approval(worker)],
        "dangers": to_confirm.rows(request, session) if show == "waiting" else [],
        "topics": [(topic, LABELS[topic]) for topic in MESSAGE_TOPICS],
    }
    return templates.TemplateResponse(request, "review.html", page)


@router.post("/{review_id}", dependencies=[Depends(staff_only), Depends(follow_up)])
def decide(
    request: Request,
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
    if decision == "approved" and waits_for_approval(worker):
        raise HTTPException(409, "Approve the worker first, under Workers")
    if decision == "approved" and changes_an_approval(session, worker, review):
        manager_only(request)
    step = undo.Step(session)
    step.watch((Review, Review.id == review_id))
    claimed = session.exec(
        update(Review)
        .where(Review.id == review_id, Review.status == "waiting")
        .values(status=decision, decided_at=now, decided_by=who)
    )
    if not claimed.rowcount:
        return RedirectResponse("/review", 303)
    what = describe(review)
    if decision == "approved":
        if unsorted:
            review.worker_id = worker.id
            review.topic = topic
            review.draft = review.draft | {"topic": topic}
            review.draft["fields"] = review.draft["fields"] | {"blocked": True}
            session.add(review)
        step.watch(*records.touched(worker, review.draft))
        records.save_record(
            session,
            worker,
            review.draft,
            records.Origin(review.source, review.call_id, review.phone, review.reporter_id, told_at=review.created_at),
            now,
            who,
        )
    name = worker.label if worker else "an unknown caller"
    what = f"{decision.capitalize()} a report for {name}: {what}"
    note(session, who, what)
    session.commit()
    return undo.offer(request, step, what, "/review")
