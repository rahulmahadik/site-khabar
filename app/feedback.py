"""The page people from outside open from the poster, and the poster itself. The page needs no sign in.

It opens only through the code in its address, which the manager makes with the poster and can turn off.
"""

import tomllib
from datetime import datetime, time
from ipaddress import ip_address
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID, uuid4

import segno
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from markupsafe import Markup
from sqlmodel import Session, func, select

from app.auth import is_outside, not_for_guests, signed_in
from app.config import SITE_TIMEZONE
from app.deps import Db, Now
from app.languages import ENGLISH, HINDI, LANGUAGES, language_of, names_a_danger, say
from app.models import Alert, Site, Visit
from app.phones import spaced
from app.sites import this_site
from app.templating import templates
from app.visits import ABOUT, needs_follow_up

public = APIRouter(prefix="/feedback")
router = APIRouter(dependencies=[Depends(signed_in), Depends(not_for_guests)])

WORDS = tomllib.loads((Path(__file__).parent / "words" / "feedback.toml").read_text("utf-8"))
OWN_NAMES = {code: words["own_name"] for code, words in WORDS.items()}
AN_HOUR, FROM_ONE_ADDRESS, A_DAY = 3600, 5, 100
# In the demo every copy has the same address, because a poster is scanned with another phone.
DEMO = "demo"
# These come from questions that only the agent asks.
ONLY_ON_THE_LINE = ("work", "question")


def in_words(language: str) -> dict:
    about = {key: label if language == ENGLISH else say(language, f"visit_{key}") for key, label in ABOUT.items() if key not in ONLY_ON_THE_LINE}
    return WORDS[language] | {"choices": about, "html": LANGUAGES[language]["html"] if language in LANGUAGES else "en"}


def language_for(request: Request, chosen: str) -> str:
    """The one they chose, or the first language of their phone that the page has."""
    wanted = [chosen, *(f"{part[:2].lower()}-IN" for part in request.headers.get("accept-language", "").split(","))]
    # Browsers write Odia as "or".
    wanted = ["od-IN" if code == "or-IN" else code for code in wanted]
    return next((code for code in wanted if code in WORDS), ENGLISH)


def site_behind(request: Request, session: Db, code: str) -> Site:
    if request.app.state.demo:
        found = session.exec(select(Site).order_by(Site.id)).first() if code == DEMO else None
    else:
        found = session.exec(select(Site).where(Site.feedback_code == code)).first()
    if found is None:
        raise HTTPException(404, "This page is not open")
    return found


Behind = Annotated[Site, Depends(site_behind)]


def show(request: Request, site: Site, language: str, status: int = 200, **more) -> HTMLResponse:
    page = {
        "request": request, "site": site, "language": language, "words": in_words(language), "names": OWN_NAMES,
        "given": {}, "problem": "", "done": False, "kept": True, "draft": uuid4(),
    }
    # Never put into the Hindi of the console, because this page has its own words in every language.
    return HTMLResponse(templates.get_template("feedback.html").render(page | more), status)


@public.get("/{code}")
def feedback_page(request: Request, site: Behind, language: str = ""):
    return show(request, site, language_for(request, language))


def told_today(session: Session, now: datetime) -> int:
    midnight = datetime.combine(now.date(), time.min, SITE_TIMEZONE)
    return session.exec(select(func.count()).select_from(Visit).where(Visit.source == "page", Visit.created_at >= midnight)).one()


@public.post("/{code}")
def send(
    request: Request,
    session: Db,
    now: Now,
    site: Behind,
    draft: Annotated[UUID, Form()],
    name: Annotated[str, Form(max_length=500)] = "",
    about: Annotated[Literal["delivery", "feedback", "complaint", "other"], Form()] = "other",
    words: Annotated[str, Form(max_length=5000)] = "",
    rating: Annotated[int, Form(ge=0, le=5)] = 0,
    language: Annotated[str, Form(max_length=10)] = "",
    website: Annotated[str, Form(max_length=500)] = "",
):
    language = language_for(request, language)
    name, words = " ".join(name.split())[:80], " ".join(words.split())[:600]
    given = {"name": name, "about": about, "words": words, "rating": rating}
    if not name or not words:
        return show(request, site, language, 422, given=given, problem="missing")
    # Programs that fill in every field also fill in the one people do not see. A stranger to the demo has no copy to keep it in.
    # Without a last page it is the copy that everyone sees. It is also shown when no other is left, and keeps nothing.
    is_kept = not website and request.app.state.last_page is not None and not is_outside(request, session, now)
    if is_kept and session.exec(select(Visit.id).where(Visit.draft_id == str(draft))).first() is None:
        address = request.client.host if request.client else ""
        if request.app.state.feedback_from.is_too_many(address, monotonic()) or told_today(session, now) >= A_DAY:
            return show(request, site, language, 429, given=given, problem="too_many")
        spoken = language_of(words, language)
        session.add(
            Visit(
                draft_id=str(draft), site_id=site.id, name=name, about=about, said=words, summary=words,
                summary_en=words if spoken == ENGLISH else "", rating=rating or None, language=spoken, source="page",
                follow_up=needs_follow_up(about, rating or None), created_at=now,
            )
        )
        if names_a_danger(words):
            session.add(Alert(turn_id=str(draft), phone="", said=words, state="to_confirm", created_at=now))
        session.commit()
    return show(request, site, language, done=True, kept=is_kept or bool(website))


def opens_elsewhere(request: Request) -> bool:
    """Whether another phone can open the address this page was opened with."""
    host = request.url.hostname or ""
    try:
        return ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".localhost"))


@router.get("/print/poster")
def poster(request: Request, session: Db, language: str = "bn-IN"):
    site, demo = this_site(session), request.app.state.demo
    code = DEMO if demo else site.feedback_code
    if not code:
        return RedirectResponse("/settings#poster", 303)
    third = language if language in LANGUAGES and language not in (HINDI, ENGLISH) else "bn-IN"
    address = str(request.url_for("feedback_page", code=code))
    page = {
        "site": site,
        "languages_shown": [in_words(ENGLISH), in_words(HINDI), in_words(third)],
        "number": "" if demo else spaced(site.line_number),
        "square": Markup(segno.make(address, error="m", micro=False).svg_inline(border=0, omitsize=True)),
        "reachable": opens_elsewhere(request),
    }
    return templates.TemplateResponse(request, "poster.html", page)
