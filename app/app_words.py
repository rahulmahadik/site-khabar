"""The words of the app on a phone, in ten Indian languages and English, so that it says the same as the phone line.

uv run python -m app.app_words writes mobile/assets/words.json again.
"""

import json
import tomllib
from pathlib import Path

from app.config import ROOT
from app.languages import LANGUAGES
from app.topics import SITE_WORDS

OWN = tomllib.loads((Path(__file__).parent / "words" / "phone_app.toml").read_text("utf-8"))
FROM_THE_LINE = (
    "try_again", "app_down", "pin_locked", "pin_wrong", "full", "half", "hours", "hello", "hello_morning", "hello_afternoon", "hello_evening",
)
FILE = ROOT / "mobile" / "assets" / "words.json"


def every_word() -> dict:
    found = {}
    for code, language in LANGUAGES.items():
        answers = {answer: SITE_WORDS[answer][code][0].capitalize() for answer in ("yes", "no")}
        lines = {key: language["say"][key] for key in FROM_THE_LINE} | {"not_heard": language["say"]["say_again"][0]}
        found[code] = OWN[code] | answers | lines | {"html": language["html"], "months": language["months"].split()}
    return found


def as_text() -> str:
    return json.dumps(every_word(), ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(as_text(), "utf-8")
