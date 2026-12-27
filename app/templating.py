from datetime import datetime
from functools import cache
from hashlib import sha256
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from starlette.background import BackgroundTasks

from app import hours, round_words, rules, samples
from app.callers import names_of
from app.config import SITE_TIMEZONE, STATIC
from app.hindi import page_in_hindi
from app.languages import LANGUAGES, NAMES, say, supported
from app.models import Call, CallEnd
from app.reading import translate_afterwards
from app.spoken_clips import clip_address
from app.topics import NEED_ANSWER
from app.tour import step_at
from app.waiting import menu_counts

LANGUAGE_COOKIE = "site_khabar_language"


def when(stored: datetime) -> str:
    return f"{stored.astimezone(SITE_TIMEZONE):%d %b, %H:%M}"


def unconfirmed(call: Call, end: CallEnd | None) -> list[str]:
    """The topics that had no last yes when the call stopped. A browser call has no end of its own."""
    if end and end.unconfirmed:
        return end.unconfirmed.split(", ")
    visit = [call.draft] if call.draft and call.draft["topic"] == "visit" else []
    return list(dict.fromkeys(note["topic"] for note in [*call.noted, *visit]))


class Pages(Jinja2Templates):
    """English pages, or the same pages in Hindi for people who chose it."""

    def TemplateResponse(self, request: Request, *args, **more):
        response = super().TemplateResponse(request, *args, **more)
        remember_page(request, response.status_code)
        if request.cookies.get(LANGUAGE_COOKIE) == "hi":
            response.body = page_in_hindi(response.body.decode()).encode()
            response.headers["content-length"] = str(len(response.body))
        reader = getattr(request.state, "reader", None)
        if reader and reader.missing:
            state = request.app.state
            wanted = (state.engine, state.sarvam, state.tried, reader.missing, reader.language)
            # Work that is already waiting, like ringing the manager, goes first and is never replaced.
            response.background = getattr(request.state, "afterwards", None) or BackgroundTasks()
            response.background.add_task(translate_afterwards, *wanted)
        return response


MENU = [
    (
        "Overview",
        [
            ("/", "Today", "sun"),
            ("/search", "Search", "search"),
            ("/summary", "Morning summary", "sunrise"),
            ("/sales", "Sales", "handshake"),
        ],
    ),
    (
        "People",
        [
            ("/attendance", "Attendance", "calendar-check"),
            ("/review", "To check", "shield-check"),
            ("/plan", "Plan", "clipboard-list"),
            ("/work-round", "Work round", "clock"),
            ("/khabar", "The Khabar", "volume-2"),
            ("/requests", "Requests", "inbox"),
            ("/visitors", "Visitors", "truck"),
            ("/workers", "Workers", "users"),
            ("/wages", "Wages", "wallet"),
        ],
    ),
    (
        "Site",
        [
            ("/issues", "Issues", "triangle-alert"),
            ("/reports", "Daily reports", "file-text"),
            ("/stock", "Stock", "package"),
            ("/gear", "Safety gear", "hard-hat"),
            ("/announcements", "Announcements", "megaphone"),
        ],
    ),
    (
        "Records",
        [
            ("/voice", "Talk to the agent", "mic"),
            ("/calls", "Call log", "phone"),
            ("/changes", "Changes", "history"),
            ("/print/week", "Weekly report", "printer"),
            ("/settings", "Settings", "settings"),
            ("/help", "Help", "circle-question-mark"),
        ],
    ),
]
CLOSED_TO_GUESTS = {"/sales", "/work-round", "/khabar", "/visitors", "/summary", "/wages", "/calls", "/changes"}
TABS = [
    ("/", "Today", "sun"),
    ("/attendance", "Attendance", "calendar-check"),
    ("/issues", "Issues", "triangle-alert"),
    ("/voice", "Call", "mic"),
]


def moment(written: str) -> datetime:
    return datetime.fromisoformat(written)


def is_here(current: str, path: str) -> bool:
    return current == path or (path != "/" and current.startswith(f"{path}/"))


def ask_is_on(request: Request) -> bool:
    state = request.app.state
    return bool(state.settings.cowork_agent_id) and state.sarvam.ready


def today_at(request: Request) -> str:
    """In the demo the main address is always the start page."""
    return "/today" if request.app.state.demo else "/"


def remember_page(request: Request, status: int) -> None:
    """The page someone in the demo looks at, so that the start page can lead back to it."""
    is_page = request.method == "GET" and status == 200 and "HX-Request" not in request.headers
    has_a_place = request.app.state.demo and request.app.state.last_page is not None
    if is_page and has_a_place and getattr(request.state, "role", ""):
        # A card on the start page says its sentence once, not each time someone comes back.
        query = "" if "say" in request.query_params else request.url.query
        request.app.state.last_page = request.url.path + (f"?{query}" if query else "")


@cache
def asset(name: str) -> str:
    """The address changes with the content, so browsers never show an old style."""
    mark = sha256((STATIC / name).read_bytes()).hexdigest()[:10]
    return f"/static/{name}?v={mark}"


def icon(name: str) -> Markup:
    return Markup('<svg class="icon" aria-hidden="true"><use href="{}#{}"></use></svg>').format(
        asset("icons.svg"), name
    )


def initials(name: str) -> str:
    words = name.split()
    return "".join(word[0] for word in (words[0], words[-1])[: len(words)]).upper()


# Written out in full so the stylesheet build finds every name.
TONES = {"good": "tag-good", "wait": "tag-wait", "bad": "tag-bad", "off": "tag-off"}

templates = Pages(Path(__file__).resolve().parent / "templates")
templates.env.filters.update(
    when=when,
    quantity=lambda thousandths: f"{thousandths / 1000:,.10g}",
    moment=moment,
    site_day=rules.site_day,
    day_text=rules.day_text,
    source=rules.SOURCES.get,
    days=rules.days_text,
    mask=rules.mask_phone,
    money=rules.money,
    hours=rules.hours_text,
    clock=hours.clock,
    ride=hours.describe_ride,
    topic=lambda topic: topic.replace("_", " ").capitalize(),
    language=lambda code: NAMES.get(code, "Hindi"),
    request=rules.describe_request,
    initials=initials,
    unconfirmed=unconfirmed,
    html_lang=lambda code: LANGUAGES[supported(code)]["html"],
    not_heard=lambda code: LANGUAGES[supported(code)]["say"]["say_again"][0],
)
templates.env.globals.update(
    names_of=names_of,
    languages=NAMES,
    need_answer=NEED_ANSWER,
    tour_step=step_at,
    today_at=today_at,
    tone=TONES,
    menu=MENU,
    menu_counts=menu_counts,
    closed_to_guests=CLOSED_TO_GUESTS,
    tabs=TABS,
    is_here=is_here,
    asset=asset,
    clip_address=clip_address,
    samples=samples,
    round_words=round_words,
    ready_to_say=samples.to_say,
    buyer_ready_to_say=samples.for_a_buyer,
    icon=icon,
    line=say,
    ask_is_on=ask_is_on,
)
