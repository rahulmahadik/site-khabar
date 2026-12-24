from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import history, identity, rules
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.deps import Db, Now
from app.forms import ConsoleForm, Given, check
from app.languages import NAMES
from app.models import Payment, Site, Worker
from app.templating import templates

router = APIRouter(prefix="/workers", dependencies=[Depends(signed_in)])

MAX_RUPEES = 1_000_000


class WorkerForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=80)
    number: int | None = Field(default=None, ge=1, le=999_999)
    phone: str = ""
    language: str
    trade: str = Field(default="", max_length=40)
    home_state: str = Field(default="", max_length=40)
    daily_wage: int = Field(ge=0, le=MAX_RUPEES)
    overtime_hour: int = Field(ge=0, le=MAX_RUPEES)
    verified: bool = False
    agreed_to_calls: bool = False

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
    def real_phone(cls, given: str) -> str:
        phone = rules.normal_phone(given)
        if given and not phone:
            raise ValueError("Enter a full phone number.")
        return phone


class PayDayForm(ConsoleForm):
    pay_day: int = Field(ge=0, le=31)


class PaymentForm(ConsoleForm):
    amount: int = Field(gt=0, le=MAX_RUPEES)


def find(session: Db, worker_id: int) -> Worker:
    worker = session.get(Worker, worker_id)
    if worker is None:
        raise HTTPException(404, "No such worker")
    return worker


Found = Annotated[Worker, Depends(find)]


def show_all(request: Request, session: Session, now: datetime, problems=None):
    page = {
        "workers": session.exec(select(Worker).order_by(Worker.name)).all(),
        "totals": rules.month_totals(session, now.date()),
        "site": session.exec(select(Site)).first(),
        "problems": problems,
    }
    return templates.TemplateResponse(request, "workers.html", page, status_code=422 if problems else 200)


def show_one(
    request: Request, session: Session, now: datetime, worker: Worker, problems=None, kind="all", page=1
):
    items = history.history(session, worker, kind)
    start = (page - 1) * history.PAGE_SIZE
    details = {
        "worker": worker,
        "sharing": [other for other in identity.with_phone(session, worker.phone) if other.id != worker.id],
        "wages": rules.work_out_wages(session, worker, now.date()),
        "days": history.recent_days(session, worker, now.date()),
        "items": items[start : start + history.PAGE_SIZE],
        "kinds": history.KINDS,
        "kind": kind,
        "page": page,
        "more": len(items) > start + history.PAGE_SIZE,
        "problems": problems,
    }
    return templates.TemplateResponse(
        request, "worker.html", details, status_code=422 if problems else 200
    )


def show_form(request: Request, given: dict, worker: Worker | None = None, problems=None):
    page = {"given": given, "worker": worker, "problems": problems or {}}
    status = 422 if problems else 200
    return templates.TemplateResponse(request, "worker_form.html", page, status_code=status)


def fill(worker: Worker, form: WorkerForm) -> None:
    for field in ("name", "language", "trade", "home_state", "verified", "agreed_to_calls"):
        setattr(worker, field, getattr(form, field))
    worker.phone = form.phone or worker.phone
    worker.daily_wage_paise = form.daily_wage * 100
    worker.overtime_hour_paise = form.overtime_hour * 100


def save(request: Request, session: Session, who: str, given, worker: Worker | None):
    form, problems = check(WorkerForm, given)
    if form and not form.phone and worker is None:
        problems = {"phone": "Enter a full phone number."}
    if problems:
        return show_form(request, given, worker, problems)
    adding = worker is None
    worker = worker or Worker(name="", phone="")
    fill(worker, form)
    # A caller who registered by voice joins the site once someone has checked them.
    if worker.site_id is None and (adding or form.verified):
        worker.site_id = session.exec(select(Site.id)).first()
    if worker.site_id:
        worker.number = form.number or worker.number or identity.next_number(session, worker.site_id)
    session.add(worker)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        problems = {"number": "Another worker on this site has this ID."}
        return show_form(request, given, None if adding else worker, problems)
    if not adding:
        rules.price_unpriced_days(session, worker)
    note(session, who, f"{'Added' if adding else 'Edited'} worker {worker.label}")
    session.commit()
    return RedirectResponse(f"/workers/{worker.id}", 303)


@router.get("")
def everyone(request: Request, session: Db, now: Now):
    return show_all(request, session, now)


@router.get("/new", dependencies=[Depends(manager_only)])
def new_worker(request: Request):
    return show_form(request, {"language": "hi-IN", "agreed_to_calls": False})


@router.post("", dependencies=[Depends(manager_only)])
def add_worker(request: Request, session: Db, who: Who, given: Given):
    return save(request, session, who, given, None)


@router.post("/pay-day", dependencies=[Depends(manager_only)])
def set_pay_day(request: Request, session: Db, now: Now, who: Who, given: Given):
    form, problems = check(PayDayForm, given)
    if problems:
        return show_all(request, session, now, problems)
    site = session.exec(select(Site)).first()
    site.pay_day = form.pay_day
    session.add(site)
    note(session, who, f"Set pay day to {form.pay_day} of each month" if form.pay_day else "Removed the pay day")
    session.commit()
    return RedirectResponse("/workers", 303)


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
def edit_worker(request: Request, worker: Found):
    given = worker.model_dump(exclude={"phone"}) | {
        "daily_wage": worker.daily_wage_paise // 100,
        "overtime_hour": worker.overtime_hour_paise // 100,
    }
    return show_form(request, given, worker)


@router.post("/{worker_id}", dependencies=[Depends(manager_only)])
def change_worker(request: Request, session: Db, who: Who, worker: Found, given: Given):
    return save(request, session, who, given, worker)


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
