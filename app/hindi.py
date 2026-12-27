"""The console in Hindi. A finished English page is put into Hindi just before it is sent.

What is marked data-as-is is left alone, such as a poster in several languages, and so are the words of a person, which say their language. Only text people read is changed, never the value of a form field, so nothing that is saved changes.
"""

import re
import tomllib
from functools import lru_cache
from html import escape, unescape
from pathlib import Path

WORDS = tomllib.loads((Path(__file__).parent / "words" / "console_hindi.toml").read_text())
PHRASES, DATES = WORDS["phrases"], WORDS["dates"]

READ_ALOUD = "aria-label|title|placeholder|data-tip|data-label|data-confirm|data-leave|data-busy|data-opening"
LABEL = rf'(?P<before>\s(?:{READ_ALOUD})=")(?P<label>[^"]*)(?=")'
PARTS = re.compile(
    r"(?P<skip><(script|style)\b.*?</\2>|<section data-as-is.*?</section>|<span[^>]* lang=\"[^\"]+\">[^<]*</span>)"
    # What is typed in a box stays, only its example is read. A drawing has only its name.
    r"|(?P<box><(?P<kind>textarea|svg)\b[^>]*>)(?P<inside>.*?)(?=</(?P=kind)>)"
    rf"|{LABEL}"
    r"|(?<=>)(?P<text>[^<>]+)(?=<)",
    re.DOTALL,
)
NAME = re.compile(rf"\b(?:{'|'.join(DATES)})\b")
# A date is only changed at the end of a line, so English sentences are left whole.
DATE = re.compile(rf"(?:{NAME.pattern}|[\d:, ])+$")


PLACES = {"{}": "(.+?)", "{n}": r"([\d.,:₹+•\- ]*[\d•])"}


def as_pattern(phrase: str) -> re.Pattern:
    parts = re.split(r"(\{n?\})", phrase)
    return re.compile("".join(PLACES.get(part) or re.escape(part) for part in parts), re.DOTALL)


# The most exact phrase is tried first.
PATTERNS = sorted(
    ((as_pattern(phrase), phrase) for phrase in PHRASES if "{" in phrase),
    key=lambda pair: len(re.sub(r"\{n?\}", "", pair[1])),
    reverse=True,
)


@lru_cache(4096)
def phrase(text: str) -> str | None:
    """The Hindi for a phrase, or nothing if it is not one of ours."""
    if text in PHRASES:
        return PHRASES[text]
    if text in DATES:
        return DATES[text]
    for pattern, english in PATTERNS:
        if found := pattern.fullmatch(text):
            return PHRASES[english].format(*(phrase(part) or with_dates(part) for part in found.groups()))
    return a_list(text)


def a_list(text: str) -> str | None:
    """Such as "Cement, 50 bags": known when every part of it is known. A number is the same in both."""
    between = next((one for one in ("; ", ", ") if one in text), None)
    parts = [part if part.isdecimal() else phrase(part) for part in text.split(between)] if between else []
    return between.join(parts) if parts and all(parts) and not all(part.isdecimal() for part in parts) else None


def with_dates(text: str) -> str:
    found = DATE.search(text)
    if not found or not re.search(r"\d", found[0]):
        return text
    return text[: found.start()] + NAME.sub(lambda name: DATES[name[0]], found[0])


def in_hindi(text: str) -> str:
    plain = " ".join(unescape(text).split())
    if not plain:
        return text
    start, end = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]
    return start + escape(phrase(plain) or with_dates(plain)) + end


def label_in_hindi(found: re.Match) -> str:
    return found["before"] + in_hindi(found["label"])


def page_in_hindi(page: str) -> str:
    def change(found: re.Match) -> str:
        if found["skip"]:
            return found[0]
        if found["box"]:
            return re.sub(LABEL, label_in_hindi, found["box"]) + found["inside"]
        if found["label"] is not None:
            return label_in_hindi(found)
        return in_hindi(found["text"])

    return PARTS.sub(change, page).replace('<html lang="en"', '<html lang="hi"', 1)
