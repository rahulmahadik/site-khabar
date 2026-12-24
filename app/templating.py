from datetime import datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app import rules
from app.config import SITE_TIMEZONE
from app.languages import LANGUAGES, NAMES, supported


def when(stored: datetime) -> str:
    return f"{stored.astimezone(SITE_TIMEZONE):%d %b, %H:%M}"


templates = Jinja2Templates(Path(__file__).resolve().parent / "templates")
templates.env.filters.update(
    when=when,
    quantity=lambda thousandths: f"{thousandths / 1000:,.10g}",
    site_day=rules.site_day,
    day_text=rules.day_text,
    source=rules.SOURCES.get,
    days=rules.days_text,
    mask=rules.mask_phone,
    money=rules.money,
    hours=rules.hours_text,
    topic=lambda topic: topic.replace("_", " ").capitalize(),
    language=lambda code: NAMES.get(code, "Hindi"),
    html_lang=lambda code: LANGUAGES[supported(code)]["html"],
)

templates.env.globals["languages"] = NAMES
templates.env.globals["menu"] = [
    ("Today", [("/", "Now"), ("/summary", "Morning summary"), ("/reports", "Daily reports")]),
    (
        "People",
        [("/attendance", "Attendance"), ("/plan", "Plan"), ("/requests", "Requests"), ("/workers", "Workers")],
    ),
    ("Site", [("/issues", "Issues"), ("/stock", "Stock"), ("/changes", "Changes")]),
    ("Calls", [("/calls", "Call log"), ("/voice", "Worker line")]),
    ("Emergency", [("/emergency", "Emergency")]),
]
