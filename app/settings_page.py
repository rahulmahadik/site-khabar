"""What the manager can change here, and what is set up in the .env file."""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import Field, ValidationInfo, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app import hours, old_records
from app.audit import Who, note
from app.auth import manager_only, show_site, signed_in
from app.blocking import everyone_blocked
from app.config import Settings
from app.deps import Config, Db, Phones, Voice
from app.forms import ConsoleForm, Given, check
from app.models import Change, Site
from app.phones import is_full
from app.sites import this_site
from app.templating import templates

router = APIRouter(prefix="/settings", dependencies=[Depends(signed_in)])


class SiteForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=60)
    pay_day: int = Field(ge=0, le=31)
    worker_pins: bool = False
    break_minutes: int = Field(default=0, ge=0, le=180)
    keep_months: Literal["0", "3", "6", "12", "24"] = "0"
    unknown_calls: int = Field(default=10, ge=1, le=200)
    starts_at: str = Field(default="", pattern=hours.FROM_A_FORM)
    ends_at: str = Field(default="", pattern=hours.FROM_A_FORM)

    @field_validator("ends_at")
    @classmethod
    def both_or_neither(cls, ends_at: str, info: ValidationInfo) -> str:
        starts_at = info.data.get("starts_at", "")
        if bool(starts_at) != bool(ends_at):
            raise ValueError("Fill in both times, or neither.")
        if starts_at and starts_at == ends_at:
            raise ValueError("Start and end cannot be the same.")
        return ends_at


def set_up(settings: Settings, can_hear: bool, can_call: bool, can_fetch: bool) -> list[tuple[str, bool, str]]:
    """Only whether something is set, never its value."""
    return [
        ("Hearing and speaking", can_hear, "SARVAM_API_KEY"),
        ("Phone agent", bool(settings.agent_secret.get_secret_value()), "AGENT_SECRET"),
        ("End of phone calls", bool(settings.webhook_signing_secret.get_secret_value()), "WEBHOOK_SIGNING_SECRET"),
        ("Fetching missed phone calls", can_fetch, "FETCH_MISSED_CALLS and VOICE_AGENTS_APP_ID"),
        ("Guest login", bool(settings.guest_pin.get_secret_value()), "GUEST_PIN"),
        ("Calling workers", can_call, "OUTBOUND_CALLS and the Voice Agents ids"),
        ("Ringing the manager about danger", can_call and is_full(settings.manager_phone), "MANAGER_PHONE"),
    ]


def show(request: Request, session: Session, settings, sarvam, outbound, status=200, **more):
    site = this_site(session)
    page = {
        "site": site,
        "given": {
            "name": site.name,
            "pay_day": site.pay_day,
            "worker_pins": site.worker_pins,
            "break_minutes": site.break_minutes,
            "keep_months": str(site.keep_months),
            "unknown_calls": site.unknown_calls,
            "starts_at": "" if site.starts_at is None else hours.clock(site.starts_at),
            "ends_at": "" if site.ends_at is None else hours.clock(site.ends_at),
        },
        "adding": {},
        "keep_choices": old_records.CHOICES,
        "blocked": everyone_blocked(session),
        "problems": {},
        "parts": set_up(settings, sarvam.ready, outbound.ready, request.app.state.call_log.ready),
    }
    return templates.TemplateResponse(request, "settings.html", page | more, status_code=status)


@router.get("")
def settings_page(request: Request, session: Db, settings: Config, sarvam: Voice, outbound: Phones):
    return show(request, session, settings, sarvam, outbound)


@router.post("", dependencies=[Depends(manager_only)])
def save(
    request: Request, session: Db, settings: Config, sarvam: Voice, outbound: Phones, who: Who, given: Given
):
    form, problems = check(SiteForm, given)
    if form:
        site = this_site(session)
        site.name, site.pay_day, site.break_minutes = form.name, form.pay_day, form.break_minutes
        site.starts_at, site.ends_at = hours.from_console(form.starts_at), hours.from_console(form.ends_at)
        session.add(site)
        if form.worker_pins != site.worker_pins:
            site.worker_pins = form.worker_pins
            note(session, who, f"Turned {'on' if form.worker_pins else 'off'} worker PINs")
        if int(form.keep_months) != site.keep_months:
            site.keep_months = int(form.keep_months)
            note(session, who, f"Old records are now {dict(old_records.CHOICES)[form.keep_months].lower()}")
        if form.unknown_calls != site.unknown_calls:
            site.unknown_calls = form.unknown_calls
            note(session, who, f"An unknown number may now call {form.unknown_calls} times a day")
        work = f", work from {form.starts_at} to {form.ends_at}" if form.starts_at else ""
        note(session, who, f"Changed settings: {form.name}, pay day {form.pay_day or 'not set'}{work}")
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            problems = {"name": "Another site already has this name."}
    if problems:
        return show(request, session, settings, sarvam, outbound, 422, given=given, problems=problems)
    return RedirectResponse("/settings", 303)


class NewSiteForm(ConsoleForm):
    new_name: str = Field(min_length=1, max_length=60)


@router.post("/sites", dependencies=[Depends(manager_only)])
def add_site(
    request: Request, session: Db, settings: Config, sarvam: Voice, outbound: Phones, who: Who, given: Given
):
    """Opens the new site straight away, so its workers can be added."""
    form, problems = check(NewSiteForm, given)
    if form and any(site.name.lower() == form.new_name.lower() for site in request.state.sites):
        problems = {"new_name": "Another site already has this name."}
    if problems:
        return show(request, session, settings, sarvam, outbound, 422, adding=given, problems=problems)
    site = Site(name=form.new_name)
    session.add(site)
    session.flush()
    session.add(Change(site_id=site.id, who=who, what=f"Added the site {site.name}"))
    show_site(request, session, site.id)
    session.commit()
    return RedirectResponse("/settings", 303)
