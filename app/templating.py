from pathlib import Path

from fastapi.templating import Jinja2Templates

from app import rules
from app.languages import HTML_LANG, NAMES

templates = Jinja2Templates(Path(__file__).resolve().parent / "templates")
templates.env.filters.update(
    mask=rules.mask_phone,
    rupees=rules.rupees,
    hours=rules.hours_text,
    topic=lambda topic: topic.replace("_", " ").capitalize(),
    language=lambda code: NAMES.get(code, "Hindi"),
    html_lang=lambda code: HTML_LANG.get(code, "hi"),
)
