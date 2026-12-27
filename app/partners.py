"""The partners who bring buyers: who they are, whom they brought, and what is due to them."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field, ValidationInfo, field_validator
from sqlmodel import Session, select

from app import sales_partner
from app.audit import Who, note
from app.auth import manager_only, not_for_guests, signed_in
from app.deps import Db, Now
from app.forms import ConsoleForm, Given, check
from app.languages import NAMES
from app.models import Enquiry, Partner, SalesProject
from app.phones import is_full, typed_phone
from app.sample_numbers import only_a_sample, sample_phone
from app.templating import templates

router = APIRouter(prefix="/sales/partners", dependencies=[Depends(signed_in), Depends(not_for_guests)])
MOST_PERCENT = 10


class PartnerForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=60)
    phone: str = Field(max_length=20)
    language: str = "hi-IN"
    percent: str = Field(max_length=6)

    @field_validator("phone")
    @classmethod
    def full(cls, given: str, info: ValidationInfo) -> str:
        if not is_full(given):
            raise ValueError("Enter a full phone number.")
        return only_a_sample(typed_phone(given), info)

    @field_validator("language")
    @classmethod
    def known(cls, given: str) -> str:
        if given not in NAMES:
            raise ValueError("Choose one from the list.")
        return given

    @field_validator("percent")
    @classmethod
    def small(cls, given: str) -> str:
        if not re.fullmatch(r"[0-9]{1,2}(\.[0-9]{1,2})?", given) or hundredths(given) > MOST_PERCENT * 100:
            raise ValueError("Write a percentage up to 10, such as 1.5.")
        return given


def hundredths(percent: str) -> int:
    whole, _, rest = percent.partition(".")
    return int(whole) * 100 + int(rest.ljust(2, "0") or 0)


def percent_text(partner: Partner) -> str:
    return f"{partner.commission / 100:g}%"


def summed(session: Session, partner: Partner) -> dict:
    """A buyer who asked twice is one buyer."""
    brought = session.exec(select(Enquiry).where(Enquiry.partner_id == partner.id).order_by(Enquiry.id.desc())).all()
    return {
        "it": partner, "percent": percent_text(partner), "brought": brought, "buyers": len({one.phone for one in brought}),
        "visits": len({one.phone for one in brought if one.came}), "bookings": sum(one.status == "booked" for one in brought),
        "due": sum(one.commission_paise or 0 for one in brought if not one.commission_paid),
    }


def all_partners(session: Session) -> list[dict]:
    """One who was removed stays in the list as long as money is due."""
    found = [summed(session, one) for one in session.exec(select(Partner).order_by(Partner.name)).all()]
    return [one for one in found if not one["it"].removed or one["due"]]


def find_partner(session: Db, partner_id: int) -> Partner:
    partner = session.get(Partner, partner_id)
    if partner is None:
        raise HTTPException(404, "No such partner")
    return partner


FoundPartner = Annotated[Partner, Depends(find_partner)]


def form_page(request: Request, given, problems, status: int = 200):
    return templates.TemplateResponse(request, "sales_partner_new.html", {"given": given, "problems": problems}, status_code=status)


@router.get("/new", dependencies=[Depends(manager_only)])
def new_partner(request: Request):
    return form_page(request, {"language": "hi-IN", "phone": sample_phone() if request.app.state.demo else ""}, {})


@router.post("/new", dependencies=[Depends(manager_only)])
def add_partner(request: Request, session: Db, who: Who, given: Given):
    form, problems = check(PartnerForm, given, request.app.state.demo)
    if form and session.exec(select(Partner).where(Partner.phone == form.phone)).first():
        problems = {"phone": "This number is already in the list."}
    if problems:
        return form_page(request, given, problems, 422)
    partner = Partner(name=form.name, phone=form.phone, language=form.language, commission=hundredths(form.percent))
    session.add(partner)
    note(session, who, f"Added the partner {partner.name}")
    session.commit()
    return RedirectResponse(f"/sales/partners/{partner.id}", 303)


@router.get("/{partner_id:int}")
def partner_page(request: Request, session: Db, partner: FoundPartner):
    return templates.TemplateResponse(request, "sales_partner.html", summed(session, partner) | {"project": session.exec(select(SalesProject)).first()})


@router.post("/{partner_id:int}/talk")
def register_buyer(request: Request, session: Db, now: Now, partner: FoundPartner):
    project = session.exec(select(SalesProject)).first()
    if project is None or partner.removed:
        raise HTTPException(409, "This partner cannot register a buyer")
    # A visitor of the demo talks in the language of the pages, and gives no number.
    sample = {"number": sample_phone(), "language": request.state.reader.language} if request.app.state.demo else {}
    talk = sales_partner.begin(session, project, partner, now, **sample)
    session.commit()
    return RedirectResponse(f"/sales/talk/{talk.id}", 303)


@router.post("/{partner_id:int}/remove", dependencies=[Depends(manager_only)])
def remove_partner(session: Db, who: Who, partner: FoundPartner):
    partner.removed, partner.phone = True, ""
    session.add(partner)
    note(session, who, f"Removed the partner {partner.name}")
    session.commit()
    return RedirectResponse("/sales#partners", 303)


@router.post("/{partner_id:int}/paid", dependencies=[Depends(manager_only)])
def mark_paid(session: Db, who: Who, partner: FoundPartner, enquiry_id: Annotated[int, Form()]):
    """The app moves no money. It only remembers that it was paid."""
    enquiry = session.get(Enquiry, enquiry_id)
    if enquiry is None or enquiry.partner_id != partner.id or enquiry.status != "booked":
        raise HTTPException(404, "Nothing is due for this buyer")
    if not enquiry.commission_paid:
        enquiry.commission_paid = True
        session.add(enquiry)
        note(session, who, f"Noted the commission of {partner.name} as paid")
        session.commit()
    return RedirectResponse(f"/sales/partners/{partner.id}", 303)
