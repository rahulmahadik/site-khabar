from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlencode

import segno
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from markupsafe import Markup
from pydantic import Field, ValidationInfo, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select, update

from app import app_phones, history, identity, pins, rules
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.callers import is_approved, waits_for_approval
from app.deps import Db, Now
from app.feedback import opens_elsewhere
from app.forms import ConsoleForm, Given, check
from app.languages import NAMES
from app.models import (
    Alert,
    Answer,
    AppPhone,
    Attendance,
    Call,
    DayTimes,
    EmergencyCall,
    GearIssue,
    NoticeHeard,
    Payment,
    PlanLine,
    Report,
    Review,
    Ride,
    TaskCall,
    Worker,
)
from app.phones import NOT_FULL, other_country, typed_phone
from app.sample_numbers import only_a_sample, sample_phone
from app.sites import any_site, this_site, work_in
from app.templating import templates

router = APIRouter(prefix="/workers", dependencies=[Depends(signed_in)])

MAX_RUPEES = 1_000_000
# These can name someone who called and was then refused.
NAMED_IN = (Alert.worker_id, Alert.about_id, Alert.claimed_by, Call.worker_id, Call.speaks_for, Review.worker_id, Review.reporter_id)


class WorkerForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=80)
    number: int | None = Field(default=None, ge=1, le=999_999)
    phone: str = ""
    language: str
    trade: str = Field(default="", max_length=40)
    home_state: str = Field(default="", max_length=40)
    daily_wage: int = Field(ge=0, le=MAX_RUPEES)
    overtime_hour: int = Field(ge=0, le=MAX_RUPEES)
    wage_is_right: bool = False
    verified: bool = False
    agreed_to_calls: bool = False
    pin: str = ""
    remove_pin: bool = False

    @field_validator("number", mode="before")
    @classmethod
    def empty_means_next(cls, given: str) -> str | None:
        return given or None

    @field_validator("language")
    @classmethod
    def known_language(cls, code: str) -> str:
        if code not in NAMES:
            raise ValueError("Choose one from the list.")
        return code

    @field_validator("phone")
    @classmethod
    def real_phone(cls, given: str, info: ValidationInfo) -> str:
        return only_a_sample(typed_phone(given), info) if given.strip() else ""


class PaymentForm(ConsoleForm):
    amount: int = Field(gt=0, le=MAX_RUPEES)


def find(session: Db, worker_id: int) -> Worker:
    worker = session.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(404, "No such worker")
    return worker


Found = Annotated[Worker, Depends(find)]
Show = Literal["here", "new", "left"]


def show_all(request: Request, session: Session, now: datetime, show: Show):
    everyone = session.exec(select(Worker).order_by(Worker.name)).all()
    groups = {
        "here": [worker for worker in everyone if is_approved(worker)],
        "new": [worker for worker in everyone if waits_for_approval(worker)],
        "left": [worker for worker in everyone if worker.left_on],
    }
    page = {
        "workers": groups[show],
        "chips": [("here", "On site", len(groups["here"])), ("new", "Waiting for approval", len(groups["new"])), ("left", "Left", len(groups["left"]))],
        "show": show,
        "totals": rules.month_totals(session, now.date()),
    }
    return templates.TemplateResponse(request, "workers.html", page)


def spoken_lately(session: Session, worker: Worker) -> str:
    """The language of their last call, if it was not the one that is saved for them."""
    own = select(Call).where(Call.worker_id == worker.id, Call.phone == worker.phone, Call.source == "phone")
    last = session.exec(own.order_by(Call.created_at.desc())).first()
    return last.language if last and last.switched_language and last.language != worker.language else ""


def pin_status(session: Session, worker: Worker, now: datetime) -> str:
    """Empty while the site does not use PINs."""
    if not this_site(session).worker_pins:
        return ""
    if pins.is_locked(worker, now):
        return "Locked for a while"
    return "Set" if worker.pin_hash else "Not set"


def show_one(
    request: Request, session: Session, now: datetime, worker: Worker, problems=None, kind="all", page=1
):
    shows_money = request.state.can_edit
    items = history.history(session, request.state.reader, worker, kind)
    if not shows_money:
        items = [item | {"side": ""} for item in items]
    start = (page - 1) * history.PAGE_SIZE
    details = {
        "worker": worker,
        "pin": pin_status(session, worker, now),
        "sharing": [other for other in identity.with_phone(session, worker.phone) if other.id != worker.id],
        "odd_wage": shows_money and rules.is_unusual_wage(worker.daily_wage_paise),
        "spoke": spoken_lately(session, worker),
        "phones": app_phones.phones_of(session, worker) if request.state.is_manager else [],
        "may_add_phone": request.state.is_manager and is_approved(worker) and not request.app.state.demo,
        "wages": rules.work_out_wages(session, worker, now.date()),
        "days": history.recent_days(session, worker, now.date()),
        "items": items[start : start + history.PAGE_SIZE],
        "kinds": {key: label for key, label in history.KINDS.items() if shows_money or key != "money"},
        "shows_money": shows_money,
        "kind": kind,
        "page": page,
        "more": len(items) > start + history.PAGE_SIZE,
        "problems": problems,
    }
    return templates.TemplateResponse(
        request, "worker.html", details, status_code=422 if problems else 200
    )


def show_form(request: Request, session: Session, given: dict, worker: Worker | None = None, problems=None):
    uses_pins = this_site(session).worker_pins
    doubt = other_country(worker.phone) if worker and not worker.verified else ""
    page = {"given": given, "worker": worker, "problems": problems or {}, "uses_pins": uses_pins, "doubt": doubt}
    status = 422 if problems else 200
    return templates.TemplateResponse(request, "worker_form.html", page, status_code=status)


def fill(worker: Worker, form: WorkerForm) -> None:
    for field in ("name", "language", "trade", "home_state", "verified", "agreed_to_calls"):
        setattr(worker, field, getattr(form, field))
    worker.phone = form.phone or worker.phone
    worker.daily_wage_paise = form.daily_wage * 100
    worker.overtime_hour_paise = form.overtime_hour * 100


def save(request: Request, session: Session, who: str, given, worker: Worker | None):
    form, problems = check(WorkerForm, given, request.app.state.demo)
    if form and not form.phone and worker is None:
        problems = {"phone": NOT_FULL}
    if form and form.pin and (wrong := pins.why_not(form.pin, form.number or (worker and worker.number))):
        problems = {"pin": wrong}
    if form and not form.wage_is_right and rules.is_unusual_wage(form.daily_wage * 100) and form.daily_wage * 100 != (worker and worker.daily_wage_paise):
        problems = {"daily_wage": f"{rules.money(form.daily_wage * 100)} for one day is unusual. Is it the pay for a month?"}
    if problems:
        return show_form(request, session, given, worker, problems)
    adding = worker is None
    worker = worker or Worker(name="", phone="")
    before = Worker(name="", phone="", daily_wage_paise=worker.daily_wage_paise, overtime_hour_paise=worker.overtime_hour_paise)
    fill(worker, form)
    # A caller who registered by voice joins the site once someone has checked them.
    if worker.site_id is None and (adding or form.verified):
        worker.site_id = this_site(session).id
    if worker.site_id:
        worker.number = form.number or worker.number or identity.next_number(session, worker.site_id)
    session.add(worker)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        problems = {"number": "Another worker on this site has this ID."}
        return show_form(request, session, given, None if adding else worker, problems)
    if not adding:
        rules.price_unpriced_days(session, worker, before)
    note(session, who, f"{'Added' if adding else 'Edited'} worker {worker.label}")
    if form.pin or form.remove_pin:
        pins.set_pin(worker, form.pin)
        session.add(worker)
        note(session, who, f"{'Set' if form.pin else 'Removed'} the PIN of {worker.label}")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


@router.get("")
def everyone(request: Request, session: Db, now: Now, show: Show = "here"):
    return show_all(request, session, now, show)


@router.get("/new", dependencies=[Depends(manager_only)])
def new_worker(request: Request, session: Db):
    return show_form(request, session, {"language": "hi-IN", "verified": True, "phone": sample_phone() if request.app.state.demo else ""})


@router.post("", dependencies=[Depends(manager_only)])
def add_worker(request: Request, session: Db, who: Who, given: Given):
    return save(request, session, who, given, None)


@router.get("/{worker_id}")
def one_worker(
    request: Request,
    session: Db,
    now: Now,
    worker: Found,
    kind: Literal["all", "attendance", "money", "requests", "reports"] = "all",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
):
    return show_one(request, session, now, worker, kind=kind, page=page)


@router.get("/{worker_id}/edit", dependencies=[Depends(manager_only)])
def edit_worker(request: Request, session: Db, worker: Found):
    given = worker.model_dump(exclude={"phone", "pin_hash"}) | {
        "daily_wage": worker.daily_wage_paise // 100,
        "overtime_hour": worker.overtime_hour_paise // 100,
    }
    return show_form(request, session, given, worker)


@router.post("/{worker_id}", dependencies=[Depends(manager_only)])
def change_worker(request: Request, session: Db, who: Who, worker: Found, given: Given):
    return save(request, session, who, given, worker)


@router.post("/{worker_id}/language", dependencies=[Depends(manager_only)])
def save_language(session: Db, who: Who, worker: Found):
    """The language of their last call, after the manager has said yes to it."""
    spoken = spoken_lately(session, worker)
    if spoken:
        worker.language = spoken
        session.add(worker)
        note(session, who, f"Changed the language of {worker.label} to {NAMES[spoken]}")
        session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


@router.post("/{worker_id}/calls-again", dependencies=[Depends(manager_only)])
def allow_calls(session: Db, who: Who, worker: Found):
    """Only a person does this, after asking them."""
    if worker.no_calls:
        worker.no_calls = False
        session.add(worker)
        note(session, who, f"{worker.label} agreed to calls about work again")
        session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


@router.post("/{worker_id}/approve", dependencies=[Depends(manager_only)])
def approve(session: Db, who: Who, worker: Found):
    """Someone who registered by voice. From now on what they tell counts at once."""
    if not waits_for_approval(worker):
        return RedirectResponse(f"/workers/{worker.id}", 303)
    worker.verified = True
    worker.site_id = worker.site_id or this_site(session).id
    worker.number = worker.number or identity.next_number(session, worker.site_id)
    session.add(worker)
    note(session, who, f"Approved the new worker {worker.label}")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}/edit", 303)


@router.post("/{worker_id}/refuse", dependencies=[Depends(manager_only)])
def refuse(session: Db, now: Now, who: Who, worker: Found):
    """Takes them off the list. What they told is refused as well, but a danger still waits to be looked at."""
    if not waits_for_approval(worker):
        return RedirectResponse(f"/workers/{worker.id}", 303)
    waiting = update(Review).where(Review.worker_id == worker.id, Review.status == "waiting")
    session.exec(waiting.values(status="refused", decided_at=now, decided_by=who))
    note(session, who, f"Refused the new worker {worker.label}")
    session.flush()
    # Someone on another site can have named them.
    here = this_site(session).id
    any_site(session)
    if has_records(session, worker):
        worker.left_on = now.date()
        session.add(worker)
    else:
        app_phones.forget_phones(session, worker)
        for column in NAMED_IN:
            session.exec(update(column.class_).where(column == worker.id).values({column.key: None}))
        session.delete(worker)
    session.commit()
    work_in(session, here)
    return RedirectResponse("/workers?show=new", 303)


def has_records(session: Session, worker: Worker) -> bool:
    kept = (Attendance.worker_id, DayTimes.worker_id, Payment.worker_id, PlanLine.worker_id, Report.worker_id, Ride.worker_id,
            GearIssue.worker_id, EmergencyCall.worker_id, NoticeHeard.worker_id, Answer.worker_id, TaskCall.worker_id,
            Attendance.reported_by, DayTimes.reported_by, Report.reported_by, Ride.reported_by)
    return any(session.exec(select(column).where(column == worker.id)).first() for column in kept)


@router.post("/{worker_id}/payments", dependencies=[Depends(manager_only)])
def add_payment(
    request: Request, session: Db, now: Now, who: Who, worker: Found, given: Given
):
    form, problems = check(PaymentForm, given)
    if problems:
        return show_one(request, session, now, worker, problems)
    session.add(Payment(worker_id=worker.id, day=now.date(), amount_paise=form.amount * 100))
    note(session, who, f"Recorded {rules.money(form.amount * 100)} paid to {worker.label}")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


@router.post("/{worker_id}/phones", dependencies=[Depends(manager_only)])
def add_phone(request: Request, session: Db, now: Now, who: Who, worker: Found):
    """The code is in the picture on this page and nowhere else. Only a hash of it is saved."""
    if request.app.state.demo or not is_approved(worker):
        raise HTTPException(409, "A phone can be added only for an approved worker")
    code = app_phones.new_code(session, worker, now, who)
    session.commit()
    link = "sitekhabar://add?" + urlencode({"server": str(request.base_url).rstrip("/"), "code": code})
    square = Markup(segno.make(link, error="m", micro=False).svg_inline(border=2, omitsize=True))
    page = {"worker": worker, "square": square, "reachable": opens_elsewhere(request)}
    return templates.TemplateResponse(request, "add_phone.html", page)


@router.post("/{worker_id}/phones/{phone_id}/off", dependencies=[Depends(manager_only)])
def switch_off_phone(session: Db, now: Now, who: Who, worker: Found, phone_id: int):
    phone = session.get(AppPhone, phone_id)
    if phone is None or phone.worker_id != worker.id:
        raise HTTPException(404, "No such phone")
    if phone.off_at is None:
        phone.off_at = now
        session.add(phone)
        note(session, who, f"Switched off a phone of {worker.label}")
        session.commit()
    return RedirectResponse(f"/workers/{worker.id}#phones", 303)
