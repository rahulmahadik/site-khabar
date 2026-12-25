"""The manager gives each supervisor a login of their own, and takes it away again."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import ConfigDict, Field, ValidationInfo, field_validator
from sqlmodel import Session, delete, select

from app.audit import Who, note
from app.auth import COOKIE, MIN_PASSWORD, digest, manager_only, signed_in, too_many_failures
from app.deps import Db, Now
from app.forms import ConsoleForm, Given, check
from app.models import LoginFailure, LoginSession, Supervisor
from app.passwords import hash_password, is_password, new_password, same_name
from app.templating import templates

router = APIRouter(prefix="/settings/supervisors", dependencies=[Depends(signed_in), Depends(manager_only)])
own = APIRouter(prefix="/settings/password", dependencies=[Depends(signed_in)])


class LimitForm(ConsoleForm):
    """0 means every site."""

    site_id: int = 0


class SupervisorForm(LimitForm):
    name: str = Field(min_length=1, max_length=60)


def find(session: Db, supervisor_id: int) -> Supervisor:
    person = session.get(Supervisor, supervisor_id)
    if person is None:
        raise HTTPException(404, "No such supervisor")
    return person


Found = Annotated[Supervisor, Depends(find)]


def show(request: Request, session: Session, status=200, **more):
    page = {
        "people": session.exec(select(Supervisor).order_by(Supervisor.active.desc(), Supervisor.name)).all(),
        "site_names": {site.id: site.name for site in request.state.sites},
        "given": {},
        "problems": {},
    }
    return templates.TemplateResponse(request, "supervisors.html", page | more, status_code=status)


def chosen_site(request: Request, site_id: int) -> tuple[int | None, str]:
    """The limit to save, and how it reads under Changes."""
    if not site_id:
        return None, "every site"
    name = next((site.name for site in request.state.sites if site.id == site_id), None)
    if name is None:
        raise HTTPException(422, "Choose a site from the list")
    return site_id, name


def sign_out(session: Session, person: Supervisor) -> None:
    session.exec(delete(LoginSession).where(LoginSession.supervisor_id == person.id))


class PasswordForm(ConsoleForm):
    # A password is taken exactly as it is typed.
    model_config = ConfigDict(str_strip_whitespace=False)

    old: str = Field(min_length=1, max_length=200)
    new: str = Field(max_length=200)
    again: str = Field(max_length=200)

    @field_validator("new")
    @classmethod
    def long_enough(cls, new: str) -> str:
        if len(new) < MIN_PASSWORD:
            raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
        return new

    @field_validator("again")
    @classmethod
    def the_same(cls, again: str, info: ValidationInfo) -> str:
        if again != info.data.get("new", again):
            raise ValueError("This is not the same as the new password.")
        return again


def own_person(request: Request) -> Supervisor:
    if request.state.person is None:
        raise HTTPException(403, "Only a supervisor has a password here")
    return request.state.person


Own = Annotated[Supervisor, Depends(own_person)]


def password_page(request: Request, status: int = 200, problems: dict | None = None):
    page = {"problems": problems or {}, "shortest": MIN_PASSWORD}
    return templates.TemplateResponse(request, "password.html", page, status_code=status)


@own.get("")
def show_password(request: Request, _person: Own):
    return password_page(request)


@own.post("")
def change_password(request: Request, session: Db, now: Now, who: Who, person: Own, given: Given):
    """Every other place where they are signed in is signed out."""
    key = same_name(person.name)
    if too_many_failures(session, now, key):
        return password_page(request, 429, {"old": "Too many wrong tries. Wait ten minutes."})
    form, problems = check(PasswordForm, given)
    if form and not is_password(form.old, person.password_hash):
        session.add(LoginFailure(name=key, at=now.timestamp()))
        session.commit()
        problems = {"old": "That is not your password now."}
    if problems:
        return password_page(request, 422, problems)
    person.password_hash = hash_password(form.new)
    session.add(person)
    here = digest(request.cookies[COOKIE])
    session.exec(delete(LoginSession).where(LoginSession.supervisor_id == person.id, LoginSession.token_hash != here))
    note(session, who, "Changed their own password")
    session.commit()
    return RedirectResponse("/settings", 303)


@router.get("")
def supervisors_page(request: Request, session: Db):
    return show(request, session)


@router.post("")
def add(request: Request, session: Db, who: Who, given: Given):
    """The password is on this one page only. It is not saved, logged or put in a link."""
    form, problems = check(SupervisorForm, given)
    names = {same_name(name) for name in session.exec(select(Supervisor.name))}
    if form and same_name(form.name) in names:
        problems = {"name": "This person already has a login."}
    if problems:
        return show(request, session, 422, given=given, problems=problems)
    site_id, site_name = chosen_site(request, form.site_id)
    password = new_password()
    person = Supervisor(name=form.name, password_hash=hash_password(password), site_id=site_id)
    session.add(person)
    note(session, who, f"Gave {person.name} a supervisor login for {site_name}")
    session.commit()
    return show(request, session, fresh={"name": person.name, "password": password})


@router.post("/{supervisor_id}/password")
def reset(request: Request, session: Db, who: Who, person: Found):
    """Also turns a login on again."""
    password = new_password()
    person.password_hash, person.active = hash_password(password), True
    session.add(person)
    sign_out(session, person)
    note(session, who, f"Gave {person.name} a new password")
    session.commit()
    return show(request, session, fresh={"name": person.name, "password": password})


@router.post("/{supervisor_id}/off")
def turn_off(session: Db, who: Who, person: Found):
    if person.active:
        person.active, person.password_hash = False, ""
        session.add(person)
        sign_out(session, person)
        note(session, who, f"Turned off the login of {person.name}")
        session.commit()
    return RedirectResponse("/settings/supervisors", 303)


@router.post("/{supervisor_id}/site")
def limit(request: Request, session: Db, who: Who, person: Found, given: Given):
    form, problems = check(LimitForm, given)
    if problems:
        raise HTTPException(422, "Choose a site from the list")
    site_id, site_name = chosen_site(request, form.site_id)
    if person.site_id != site_id:
        person.site_id = site_id
        session.add(person)
        note(session, who, f"Limited {person.name} to {site_name}" if site_id else f"Let {person.name} open every site")
        session.commit()
    return RedirectResponse("/settings/supervisors", 303)
