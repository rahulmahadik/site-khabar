"""When a worker leaves or changes site, and when they ask for their details to be removed."""

import re
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, delete, func, or_, select, update

from app import app_phones, identity
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.deps import Db, Now
from app.models import (
    Alert,
    Answer,
    Call,
    CallEnd,
    Change,
    EmergencyCall,
    PlanLine,
    Report,
    Review,
    TaskCall,
    Translation,
    Turn,
    Worker,
)
from app.reading import forget
from app.sites import any_site, this_site, work_in
from app.workers import Found

router = APIRouter(prefix="/workers", dependencies=[Depends(signed_in)])

REMOVED = "Removed worker"
# Lines of the change log that can repeat what someone said. Days and money in them stay.
REPEATS = "Changed for|Cancelled for|Approved a report for|Refused a report for|Asked"
COUNTED = r"(?:₹[\d,.]+ advance|Leave, \d\d \w{3} to \d\d \w{3}|(?:Full|Half) day on \d\d \w{3}(?:, [\dhmin ]+ overtime)?)"
OF_A_DANGER = re.compile(r"((?:Undid: )?(?:Marked|Confirmed|Closed) a danger[\w ]*: )(.*)", re.DOTALL)


@router.post("/{worker_id}/left", dependencies=[Depends(manager_only)])
def left(session: Db, now: Now, who: Who, worker: Found, back: Annotated[bool, Form()] = False):
    """Someone who left keeps their history and what they are owed, and is never called or planned for."""
    today = now.date()
    worker.left_on = None if back else today
    session.add(worker)
    if not back:
        app_phones.forget_phones(session, worker)
        drop_plan(session, worker, today)
    note(session, who, f"{worker.label} {'came back to' if back else 'left'} the site")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


@router.post("/{worker_id}/move", dependencies=[Depends(manager_only)])
def move(request: Request, session: Db, now: Now, who: Who, worker: Found, site_id: Annotated[int, Form()]):
    """Their days, wages and reports go with them, so what they are owed stays one sum."""
    old, known_as = this_site(session), worker.label
    new = next((site for site in request.state.sites if site.id == site_id and site.id != old.id), None)
    if new is None:
        raise HTTPException(404, "No such site")
    any_site(session)
    drop_plan(session, worker, now.date())
    part_joined_issues(session, worker)
    taken = select(Worker.id).where(Worker.site_id == new.id, Worker.number == worker.number)
    if worker.number is None or session.exec(taken).first():
        worker.number = identity.next_number(session, new.id)
    worker.site_id = new.id
    session.add(worker)
    session.add(Change(site_id=old.id, who=who, what=f"Moved {known_as} to {new.name}"))
    session.add(Change(site_id=new.id, who=who, what=f"{worker.label} moved here from {old.name}"))
    session.commit()
    return RedirectResponse("/workers", 303)


@router.post("/{worker_id}/erase", dependencies=[Depends(manager_only)])
def erase(session: Db, who: Who, worker: Found):
    """Removes who they are and what they said. Days, wages and payments stay, without a name."""
    if worker.left_on is None:
        raise HTTPException(409, "Mark the worker as left first")
    here, dangers = this_site(session).id, words_of_dangers(session, worker)
    for site_id in worked_on(session, worker):
        work_in(session, site_id)
        clear_changes(session, worker, dangers)
    work_in(session, here)
    remove_words(session, worker)
    app_phones.forget_phones(session, worker)
    worker.name, worker.phone = REMOVED, f"removed:{worker.id}"
    worker.home_state = worker.stated_site = ""
    worker.pin_hash = ""
    worker.verified = worker.agreed_to_calls = False
    session.add(worker)
    note(session, who, f"Removed the details of worker ID {worker.number}")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


def drop_plan(session: Session, worker: Worker, today: date) -> None:
    ahead = (PlanLine.worker_id == worker.id, PlanLine.day >= today, PlanLine.done_at.is_(None))
    session.exec(delete(PlanLine).where(*ahead))


def part_joined_issues(session: Session, worker: Worker) -> None:
    """An issue joined with a report from another site would be seen on neither."""
    theirs = select(Report.id).where(Report.worker_id == worker.id)
    joined = or_(Report.worker_id == worker.id, Report.same_as.in_(theirs))
    session.exec(update(Report).where(joined).values(same_as=None))


def has_namesake(session: Session, worker: Worker, name: str) -> bool:
    return bool(session.exec(select(Worker.id).where(Worker.name == name, Worker.id != worker.id)).first())


def told_by(worker: Worker):
    """The dangers this worker told, also from a phone that is not theirs."""
    return or_(Alert.worker_id == worker.id, Alert.claimed_by == worker.id)


def words_of_dangers(session: Session, worker: Worker) -> set[str]:
    said = session.exec(select(Alert.said).where(told_by(worker))).all()
    translated = session.exec(select(Translation.text).where(Translation.said.in_(said))).all()
    return {part for text in (*said, *translated) for part in text.split(" / ")}


def worked_on(session: Session, worker: Worker) -> set[int]:
    """After a move, a part of their change log is on the old site. With a namesake nobody can tell whose lines those are."""
    here = this_site(session).id
    any_site(session)
    if has_namesake(session, worker, worker.name):
        return {here}
    return {here, *session.exec(select(Change.site_id).where(Change.what.startswith(f"Moved {worker.name}, ", autoescape=True)))}


def clear_changes(session: Session, worker: Worker, dangers: set[str]) -> None:
    """The change log still tells what was done, without their name and words."""
    alone, name = not has_namesake(session, worker, worker.name), worker.name
    who = rf"{re.escape(name)}, (?:ID \d+|no ID yet)" if alone else re.escape(worker.label)
    line = re.compile(rf"((?:Undid: )?(?:{REPEATS}) {who}: )(?!{COUNTED}(?:\. Now: {COUNTED})?$).*", re.DOTALL)
    for change in session.exec(select(Change).where(Change.what.contains(name, autoescape=True))):
        if found := line.fullmatch(change.what):
            change.what = found[1] + ("…. Now: …" if "Changed for" in found[1] else "…")
    for change in session.exec(select(Change).where(Change.what.contains(" a danger"))):
        if found := OF_A_DANGER.fullmatch(change.what):
            parts = re.split(r"( / |\. Reason: )", found[2])
            change.what = found[1] + "".join(REMOVED if part in dangers else part for part in parts)
    old = name if alone else worker.label
    changes = update(Change).where(Change.what.contains(old, autoescape=True))
    session.exec(changes.values(what=func.replace(Change.what, old, old.replace(name, REMOVED, 1))))


def all_words(session: Session, worker: Worker, calls) -> set[str]:
    turns = session.exec(select(Turn.said, Turn.reply).where(Turn.call_id.in_(calls))).all()
    transcripts = session.exec(select(CallEnd.transcript).where(CallEnd.call_id.in_(calls))).all()
    reports = session.exec(select(Report.summary, Report.summary_en).where(Report.worker_id == worker.id)).all()
    alerts = session.exec(select(Alert.said).where(told_by(worker))).all()
    roll_calls = session.exec(select(EmergencyCall.said).where(EmergencyCall.worker_id == worker.id)).all()
    answers = session.exec(select(Answer.said, Answer.words).where(Answer.worker_id == worker.id)).all()
    tasks = session.exec(select(TaskCall.said).where(TaskCall.worker_id == worker.id)).all()
    lines = [line["text"] for transcript in transcripts for line in transcript]
    return {text for pair in (*turns, *reports, *answers) for text in pair} | {*lines, *alerts, *roll_calls, *tasks}


def remove_words(session: Session, worker: Worker) -> None:
    calls = select(Call.id).where(Call.worker_id == worker.id)
    forget(session, all_words(session, worker, calls))
    session.exec(update(Turn).where(Turn.call_id.in_(calls)).values(said="", reply="", record=None))
    session.exec(update(CallEnd).where(CallEnd.call_id.in_(calls)).values(transcript=[]))
    session.exec(
        update(Report)
        .where(Report.worker_id == worker.id)
        .values(said="", summary=REMOVED, summary_en=REMOVED, spoken="", unproven_phone="")
    )
    session.exec(update(Alert).where(told_by(worker)).values(said=REMOVED, phone=""))
    session.exec(update(EmergencyCall).where(EmergencyCall.worker_id == worker.id).values(said="", floor=""))
    session.exec(update(TaskCall).where(TaskCall.worker_id == worker.id).values(said="", offer=[], talk=[]))
    held = select(Review.id).where(or_(Review.worker_id == worker.id, Review.reporter_id == worker.id))
    session.exec(delete(Answer).where(or_(Answer.worker_id == worker.id, Answer.review_id.in_(held))))
    session.exec(delete(Review).where(or_(Review.worker_id == worker.id, Review.reporter_id == worker.id)))
    session.exec(update(Call).where(Call.worker_id == worker.id).values(phone="", draft=None, waiting=[], noted=[], told=[], danger=None, before=None, asked_by_manager=None, guest=None, last_line=""))
