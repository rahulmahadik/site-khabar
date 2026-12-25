"""The sentences, and how an answer is judged. Nothing here asks a model."""

import re
import tomllib
from collections import Counter
from pathlib import Path
from unicodedata import decimal, normalize

FOLDER = Path(__file__).parent
ANSWERS = FOLDER / "answers"
WRITTEN = tomllib.loads((FOLDER / "sentences.toml").read_text("utf-8"))
REPLIES = WRITTEN["replies"]
# Dots below letters, and marks that only change how letters join.
SMALL_MARKS = str.maketrans("", "", "\u093c\u09bc\u0a3c\u0abc\u0b3c\u200b\u200c\u200d")


def numbered(sentences: list[dict]) -> dict[str, dict]:
    seen = Counter()
    named = {}
    for sentence in sentences:
        seen[sentence["language"]] += 1
        named[f"{sentence['language']} {seen[sentence['language']]}"] = sentence
    return named


SENTENCES = {
    "main": numbered(WRITTEN["main"]),
    "separate": {f"separate {about}": sentence for about, sentence in numbered(WRITTEN["separate"]).items()},
}


def hours_and_rupees(language: str) -> tuple[int, int]:
    """For the spoken lines: the numbers this language already has in the main set."""
    fields = [sentence.get("fields", {}) for sentence in WRITTEN["main"] if sentence["language"] == language]
    return tuple(next(found[key] for found in fields if key in found) for key in ("overtime_hours", "amount_rupees"))


def plain(text: str) -> str:
    text = "".join(str(decimal(letter, letter)) for letter in normalize("NFKD", text).lower())
    return re.sub(r"(?<=\d),(?=\d)", "", " ".join(text.translate(SMALL_MARKS).split()))


def holds(text: str, form: str) -> bool:
    """English words and numbers count from their start, so "one" is not found in "someone"."""
    form = plain(form)
    if not form.isascii():
        return form in plain(text)
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(form)}{r'(?!\d)' if form.isdigit() else ''}", plain(text)))


def missing(text: str, facts: list[list[str]]) -> list[str]:
    return [facts_forms[0] for facts_forms in facts if not any(holds(text, form) for form in facts_forms)]


def wrong_fields(sentence: dict, records: list[dict]) -> list[str]:
    """Which topics or details are not as they should be."""
    wrong = []
    asked, found = Counter(sentence["topics"]), Counter(record["topic"] for record in records)
    wrong += [f"no {topic}" for topic in (asked - found).elements()]
    wrong += [f"extra {topic}" for topic in (found - asked).elements()]
    for key, right in sentence.get("fields", {}).items():
        given = [record[key] for record in records if record.get(key) not in (None, "", 0)]
        if not any(same(value, right) for value in given):
            wrong.append(f"{key} is {given[0] if given else 'missing'}, not {right}")
    return wrong


def same(value, right) -> bool:
    if isinstance(right, str):
        return right in str(value).lower()
    number = re.match(r"[\d.]+", str(value))
    return bool(number) and float(number[0]) == right
