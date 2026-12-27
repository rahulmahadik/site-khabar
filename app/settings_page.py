"""What the manager can change here, and what is set up in the .env file."""

import secrets
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import Field, ValidationInfo, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app import hours, old_records, visitor_info
from app.audit import Who, note
from app.auth import MIN_PIN, manager_only, show_site, signed_in
from app.blocking import everyone_blocked
from app.config import Settings
from app.deps import Config, Db, Phones, Voice
from app.forms import ConsoleForm, Given, check
from app.languages import ENGLISH, HINDI, NAMES
from app.models import Change, Site
from app.phones import UnclearPhone, is_full, spaced, typed_phone
from app.reading import forget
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
        ("Ask Site Khabar", can_hear and bool(settings.cowork_agent_id), "COWORK_AGENT_ID"),
        ("Phone agent", bool(settings.agent_secret.get_secret_value()), "AGENT_SECRET"),
        ("End of phone calls", bool(settings.webhook_signing_secret.get_secret_value()), "WEBHOOK_SIGNING_SECRET"),
        ("Fetching missed phone calls", can_fetch, "FETCH_MISSED_CALLS and VOICE_AGENTS_APP_ID"),
        ("Guest login", len(settings.guest_pin.get_secret_value()) >= MIN_PIN, "GUEST_PIN"),
        ("Calling workers", can_call, "OUTBOUND_CALLS and the settings below it"),
        ("Calling workers back", can_call and settings.call_backs == "on", "CALL_BACKS"),
        ("Work round by phone", can_call and settings.work_round == "on", "WORK_ROUND"),
        ("Test list, only these numbers are called", bool(settings.outbound_test_numbers.strip()), "OUTBOUND_TEST_NUMBERS"),
        ("Ringing the manager about danger", can_call and is_full(settings.manager_phone), "MANAGER_PHONE"),
        ("Daily copy of the records", bool(settings.backup_folder) and Path(settings.backup_folder).is_dir(), "BACKUP_FOLDER"),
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
        "visitor_parts": visitor_info.FIELDS,
        "longest": visitor_info.LONGEST,
        "for_visitors": site.for_visitors,
        "keep_choices": old_records.CHOICES,
        "blocked": everyone_blocked(session),
        "posters": {
            "line_number": spaced(site.line_number),
            "language": "bn-IN",
            "is_open": bool(site.feedback_code),
            "languages": [(code, name) for code, name in NAMES.items() if code not in (HINDI, ENGLISH)],
        },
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


class VisitorForm(ConsoleForm):
    what: str = Field(default="", max_length=visitor_info.LONGEST)
    place: str = Field(default="", max_length=visitor_info.LONGEST)
    hours: str = Field(default="", max_length=visitor_info.LONGEST)
    ask_for: str = Field(default="", max_length=visitor_info.LONGEST)
    deliver: str = Field(default="", max_length=visitor_info.LONGEST)
    work: str = Field(default="", max_length=visitor_info.LONGEST)


@router.post("/visitors", dependencies=[Depends(manager_only)])
def save_for_visitors(request: Request, background: BackgroundTasks, session: Db, settings: Config, sarvam: Voice, outbound: Phones, who: Who, given: Given):
    """Read out to anyone who calls, so only the manager writes it."""
    form, problems = check(VisitorForm, given)
    if problems:
        return show(request, session, settings, sarvam, outbound, 422, for_visitors=given, problems=problems)
    site = this_site(session)
    told = {part: words for part, words in form.model_dump().items() if words}
    if told != site.for_visitors:
        forget(session, set(site.for_visitors.values()) - set(told.values()))
        site.for_visitors = told
        session.add(site)
        note(session, who, "Changed what visitors may hear")
        session.commit()
        if sarvam.ready and not request.app.state.demo:
            background.add_task(visitor_info.translate_all, request.app.state.engine, sarvam, list(told.values()))
    return RedirectResponse("/settings#visitors", 303, background=background)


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


class PosterForm(ConsoleForm):
    language: str
    line_number: str = Field(default="", max_length=40)

    @field_validator("language")
    @classmethod
    def third_language(cls, language: str) -> str:
        if language not in NAMES or language in (HINDI, ENGLISH):
            raise ValueError("Choose one from the list.")
        return language

    @field_validator("line_number")
    @classmethod
    def full_number(cls, line_number: str) -> str:
        try:
            return typed_phone(line_number) if line_number else ""
        except UnclearPhone as error:
            raise ValueError(str(error)) from None


@router.post("/poster", dependencies=[Depends(manager_only)])
def make_poster(
    request: Request, session: Db, settings: Config, sarvam: Voice, outbound: Phones, who: Who, given: Given
):
    form, problems = check(PosterForm, given)
    if problems:
        typed = {"line_number": given.get("line_number", ""), "language": given.get("language", "")}
        return show(request, session, settings, sarvam, outbound, 422, poster_given=typed, problems=problems)
    # The demo has one address for everyone and never keeps a number.
    if not request.app.state.demo:
        site = this_site(session)
        if form.line_number != site.line_number:
            site.line_number = form.line_number
            note(session, who, "Changed the number of the phone line" if form.line_number else "Removed the number of the phone line")
        if not site.feedback_code:
            site.feedback_code = secrets.token_urlsafe(9)
            note(session, who, "Opened the feedback page for visitors")
        session.add(site)
        session.commit()
    return RedirectResponse(f"/print/poster?language={form.language}", 303)


@router.post("/poster/off", dependencies=[Depends(manager_only)])
def close_feedback_page(session: Db, who: Who):
    """The posters on the wall stop working. A new poster gets a new address."""
    site = this_site(session)
    if site.feedback_code:
        site.feedback_code = ""
        session.add(site)
        note(session, who, "Closed the feedback page for visitors")
        session.commit()
    return RedirectResponse("/settings#poster", 303)
