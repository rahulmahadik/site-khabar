"""What the agent says when it gives out work and asks how far it is, and what workers answer. One file for each language.

Every answer has its English and what it `is`. One marked as a trap sounds like done, and is not.
"""

import tomllib
import unicodedata
from pathlib import Path

from app.languages import ENGLISH
from app.site_words import item_named, plain_words

FILES = Path(__file__).resolve().parent / "words" / "work_round"
NOT_DONE = tomllib.loads((FILES.parent / "not_done.toml").read_text("utf-8"))
NO_CALLS = tomllib.loads((FILES.parent / "no_calls.toml").read_text("utf-8"))
WORDS = {file.stem: tomllib.loads(file.read_text("utf-8")) for file in sorted(FILES.glob("*.toml"))}


def line(language: str, key: str, **values) -> str:
    return WORDS[language]["say"][key].format(**values)


def as_words(said: str) -> str:
    return " ".join(plain_words(said))


def sounds_unsure(said: str, language: str) -> bool:
    """Almost, not, half, tomorrow or a question. English words count in every language."""
    listed = {*NOT_DONE[language], *NOT_DONE[ENGLISH]}
    return "?" in said or any(word == one or (len(one) > 2 and word.startswith(one)) for word in plain_words(said) for one in listed)


KNOWN = {as_words(one["says"]): one for words in WORDS.values() for one in words["answers"]}


def without_dots(said: str) -> str:
    """Some write a dot below a letter and some do not. The words stay the same."""
    return "".join(sign for sign in unicodedata.normalize("NFD", as_words(said)) if "NUKTA" not in unicodedata.name(sign, ""))


CORES = [({without_dots(core) for core in words["core"]}, {without_dots(word) for word in words["around"]}) for words in NO_CALLS.values()]


def asks_for_no_calls(said: str) -> bool:
    """The whole answer has to say it. "Do not call the supplier" is something else."""
    words = without_dots(said).split()
    return any(" ".join(word for word in words if word not in around) in cores for cores, around in CORES)


def known(said: str) -> dict | None:
    """What these very words mean, if somebody wrote that down before. It also works while Sarvam cannot be reached."""
    if one := KNOWN.get(as_words(said)):
        return one
    return {"is": "no_calls", "english": "Do not call me."} if asks_for_no_calls(said) else None


def english_of(said: str) -> str:
    """The English of an answer, if all of its parts are known."""
    parts = [known(part) for part in said.split(" / ")]
    return " / ".join(part["english"] for part in parts) if all(parts) else ""


def ready(language: str, kind: str) -> dict:
    """An answer of this kind for the demo. Half of the work is done, and a material is missing."""
    answers = [one for one in WORDS[language]["answers"] if one["is"] == kind]
    return next((one for one in answers if item_named(one["says"])), answers[0]) if kind == "half" else answers[0]
