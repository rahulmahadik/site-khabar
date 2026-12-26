"""Sign in to the console as the manager, a supervisor or a guest who can only look."""

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import SecretStr
from sqlmodel import Session, delete, select

from app import sites
from app.config import Settings
from app.deps import Config, Db, Now
from app.languages import ENGLISH, HINDI
from app.models import LoginFailure, LoginSession, Supervisor
from app.passwords import is_password, same_name
from app.reading import Reader
from app.templating import LANGUAGE_COOKIE, templates, today_at

router = APIRouter()

COOKIE = "site_khabar_session"
SESSION_LENGTH = timedelta(hours=12)
MIN_PASSWORD, MIN_PIN = 12, 6
MAX_FAILURES, FAILURE_WINDOW = 10, timedelta(minutes=10)


class SignInNeeded(Exception):
    pass


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def matches(given: str, expected: SecretStr, shortest: int) -> bool:
    secret = expected.get_secret_value()
    return len(secret) >= shortest and secrets.compare_digest(digest(given), digest(secret))


def role_for(settings: Settings, given: str) -> str | None:
    if matches(given, settings.console_password, MIN_PASSWORD):
        return "manager"
    if matches(given, settings.guest_pin, MIN_PIN):
        return "guest"
    return None


def supervisor_for(session: Session, name: str, given: str) -> Supervisor | None:
    people = session.exec(select(Supervisor)).all()
    person = next((person for person in people if same_name(person.name) == same_name(name)), None)
    # Checked for an unknown name too, so the time taken does not tell which names exist.
    right = is_password(given, person.password_hash if person else "")
    return person if right and person.active else None


def full_name(settings: Settings, role: str, person: Supervisor | None) -> str:
    """The role always follows the name, so nobody can be added with a name that looks like the manager."""
    name = person.name if person else settings.manager_name.strip() if role == "manager" else ""
    return f"{name}, {role}" if name else role.capitalize()


def token_of(request: Request) -> str:
    """A browser keeps it in a cookie. The app sends it with every request."""
    kind, _, given = request.headers.get("authorization", "").partition(" ")
    is_app = request.url.path.startswith("/api/") and kind.lower() == "bearer"
    return given if is_app else request.cookies.get(COOKIE, "")


def login_of(request: Request, session: Session, now: datetime) -> LoginSession | None:
    token = token_of(request)
    found = session.get(LoginSession, digest(token)) if token else None
    return found if found and found.expires_at > now.timestamp() else None


def is_outside(request: Request, session: Session, now: datetime) -> bool:
    """Whether someone looks at the demo and has not chosen anything yet."""
    return request.app.state.door and login_of(request, session, now) is None


def signed_in(request: Request, session: Db, settings: Config, now: Now) -> None:
    found = login_of(request, session, now)
    if found is None and request.app.state.demo:
        found = LoginSession(role="manager")
    if found is None:
        raise SignInNeeded
    person = session.get(Supervisor, found.supervisor_id) if found.supervisor_id else None
    if (found.role == "supervisor" and person is None) or (person and not person.active):
        raise SignInNeeded
    request.state.role = found.role
    request.state.who = full_name(settings, found.role, person)
    request.state.is_manager = found.role == "manager"
    request.state.person = person
    request.state.can_edit = found.role in ("manager", "supervisor")
    allowed = person.site_id if person else None
    request.state.sites = [site for site in sites.all_sites(session) if allowed in (None, site.id)]
    here = next((site for site in request.state.sites if site.id == found.site_id), request.state.sites[0])
    request.state.site = here
    sites.work_in(session, here.id)
    if not request.state.can_edit:
        sites.hide_money(session)
    request.state.limits = session.info
    language = HINDI if request.cookies.get(LANGUAGE_COOKIE) == "hi" else ENGLISH
    request.state.reader = Reader(session, language, request.app.state.sarvam.ready)


def manager_only(request: Request) -> None:
    if not request.state.is_manager:
        raise HTTPException(403, "Only the manager can do this")


def staff_only(request: Request) -> None:
    if not request.state.can_edit:
        raise HTTPException(403, "Guests can only look")


def not_for_guests(request: Request) -> None:
    if not request.state.can_edit:
        raise HTTPException(403, "This page is not open to guests")


def sign_in_needed(request: Request, _error: SignInNeeded):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Sign in first"}, 401)
    if "HX-Request" in request.headers:
        return RedirectResponse("/login", 401, {"HX-Redirect": "/login"})
    return RedirectResponse("/login", 303)


def too_many_failures(session: Session, now: datetime, name: str) -> bool:
    """Counted for each name, so wrong tries for one person do not lock out the others."""
    session.exec(delete(LoginFailure).where(LoginFailure.at < (now - FAILURE_WINDOW).timestamp()))
    session.commit()
    return len(session.exec(select(LoginFailure.id).where(LoginFailure.name == name)).all()) >= MAX_FAILURES


def login_page(request: Request, settings: Settings, problem: str = "", status: int = 200, name: str = ""):
    if len(settings.console_password.get_secret_value()) < MIN_PASSWORD:
        problem = f"Set CONSOLE_PASSWORD in .env to at least {MIN_PASSWORD} characters, then restart."
    return templates.TemplateResponse(request, "login.html", {"problem": problem, "name": name}, status_code=status)


@router.get("/login")
def show_login(request: Request, settings: Config):
    if request.app.state.demo:
        return RedirectResponse("/", 303)
    return login_page(request, settings)


@router.post("/login")
def login(
    request: Request,
    session: Db,
    settings: Config,
    now: Now,
    password: Annotated[str, Form()] = "",
    name: Annotated[str, Form(max_length=200)] = "",
):
    """With a name it is one supervisor. Without one it is a password or PIN from the .env file."""
    role, person, problem, status = prove(session, settings, now, name, password)
    if problem:
        return login_page(request, settings, problem, status, name)
    return start_session(request, session, now, role, person)


def prove(session: Session, settings: Settings, now: datetime, name: str, password: str) -> tuple[str, Supervisor | None, str, int]:
    """Who it is, or what is wrong and its status. The browser and the app share the count of wrong tries."""
    key = same_name(name)
    if too_many_failures(session, now, key):
        return "", None, "Too many wrong tries. Wait ten minutes.", 429
    person = supervisor_for(session, name, password) if key else None
    role = ("supervisor" if person else None) if key else role_for(settings, password)
    if role is None:
        session.add(LoginFailure(name=key, at=now.timestamp()))
        session.commit()
        return "", None, "That name, password or PIN is not right.", 401
    return role, person, "", 200


def start_session(
    request: Request, session: Session, now: datetime, role: str, person: Supervisor | None = None
) -> RedirectResponse:
    response = RedirectResponse("/", 303)
    begin_session(request, session, now, response, role, person)
    return response


def begin_session(
    request: Request, session: Session, now: datetime, response: Response, role: str, person: Supervisor | None = None
) -> None:
    token = new_session(session, now, role, person)
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(SESSION_LENGTH.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def new_session(session: Session, now: datetime, role: str, person: Supervisor | None = None) -> str:
    token = secrets.token_urlsafe(32)
    session.exec(delete(LoginSession).where(LoginSession.expires_at <= now.timestamp()))
    expires_at = (now + SESSION_LENGTH).timestamp()
    supervisor_id = person.id if person else None
    session.add(
        LoginSession(token_hash=digest(token), role=role, supervisor_id=supervisor_id, expires_at=expires_at)
    )
    session.commit()
    return token


@router.post("/site", dependencies=[Depends(signed_in)])
def change_site(request: Request, session: Db, site_id: Annotated[int, Form()]):
    if site_id not in [site.id for site in request.state.sites]:
        raise HTTPException(404, "No such site")
    show_site(request, session, site_id)
    session.commit()
    return RedirectResponse(today_at(request), 303)


def show_site(request: Request, session: Session, site_id: int) -> None:
    """The choice belongs to this sign in, so two people can look at two sites."""
    found = session.get(LoginSession, digest(token_of(request)))
    if found is None:
        return
    found.site_id = site_id
    session.add(found)


@router.post("/language")
def change_language(language: Annotated[Literal["en", "hi"], Form()], back: Annotated[str, Form()] = "/"):
    """Anyone can choose, also before signing in. It is remembered in this browser."""
    inside = back.startswith("/") and not back.startswith(("//", "/\\"))
    response = RedirectResponse(back if inside else "/", 303)
    year = int(timedelta(days=365).total_seconds())
    response.set_cookie(LANGUAGE_COOKIE, language, max_age=year, httponly=True, samesite="lax")
    return response


@router.post("/logout")
def logout(request: Request, session: Db):
    token_hash = digest(request.cookies.get(COOKIE, ""))
    session.exec(delete(LoginSession).where(LoginSession.token_hash == token_hash))
    session.commit()
    response = RedirectResponse("/" if request.app.state.demo else "/login", 303)
    response.delete_cookie(COOKIE)
    return response
