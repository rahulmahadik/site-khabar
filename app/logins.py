"""The manager gives each supervisor a login of their own, and takes it away again."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlmodel import Session, delete, select

from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.deps import Config, Db
from app.forms import ConsoleForm, Given, check
from app.models import LoginSession, Supervisor
from app.passwords import hash_password, new_password, same_name
from app.templating import templates

router = APIRouter(prefix="/settings/supervisors", dependencies=[Depends(signed_in), Depends(manager_only)])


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


def show(request: Request, session: Session, settings, status=200, **more):
    page = {
        "people": session.exec(select(Supervisor).order_by(Supervisor.active.desc(), Supervisor.name)).all(),
        "site_names": {site.id: site.name for site in request.state.sites},
        "shared": bool(settings.supervisor_password.get_secret_value()),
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


@router.get("")
def supervisors_page(request: Request, session: Db, settings: Config):
    return show(request, session, settings)


@router.post("")
def add(request: Request, session: Db, settings: Config, who: Who, given: Given):
    """The password is on this one page only. It is not saved, logged or put in a link."""
    form, problems = check(SupervisorForm, given)
    names = {same_name(name) for name in session.exec(select(Supervisor.name))}
    if form and same_name(form.name) in names:
        problems = {"name": "This person already has a login."}
    if problems:
        return show(request, session, settings, 422, given=given, problems=problems)
    site_id, site_name = chosen_site(request, form.site_id)
    password = new_password()
    person = Supervisor(name=form.name, password_hash=hash_password(password), site_id=site_id)
    session.add(person)
    note(session, who, f"Gave {person.name} a supervisor login for {site_name}")
    session.commit()
    return show(request, session, settings, fresh={"name": person.name, "password": password})


@router.post("/{supervisor_id}/password")
def reset(request: Request, session: Db, settings: Config, who: Who, person: Found):
    """Also turns a login on again."""
    password = new_password()
    person.password_hash, person.active = hash_password(password), True
    session.add(person)
    sign_out(session, person)
    note(session, who, f"Gave {person.name} a new password")
    session.commit()
    return show(request, session, settings, fresh={"name": person.name, "password": password})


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
