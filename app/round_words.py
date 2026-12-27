"""What the agent says when it gives out work and asks how far it is, and what workers answer. One file for each language.

Every answer has its English and what it `is`. One marked as a trap sounds like done, and is not.
The ones that the demo offers have their Hindi beside them where it is not the same as the Hindi answer of this kind.
What has not come depends on the work: whoever lays pipes waits for the pipe.
"""

import re
import tomllib
import unicodedata
from pathlib import Path

from app.languages import ENGLISH, HINDI
from app.site_words import ME, SOMEBODY_ELSE, plain_words

FILES = Path(__file__).resolve().parent / "words" / "work_round"
NOT_DONE = tomllib.loads((FILES.parent / "not_done.toml").read_text("utf-8"))
NO_CALLS = tomllib.loads((FILES.parent / "no_calls.toml").read_text("utf-8"))
WORDS = {file.stem: tomllib.loads(file.read_text("utf-8")) for file in sorted(FILES.glob("*.toml"))}


def line(language: str, key: str, **values) -> str:
    return WORDS[language]["say"][key].format(**values)


def as_words(said: str) -> str:
    return " ".join(plain_words(said))


def sounds_unsure(said: str, language: str) -> bool:
    """Almost, not, half, tomorrow or a question. People mix languages, so all lists count, but very short words only in their own."""
    listed = {word for code, words in NOT_DONE.items() for word in words if code == language or len(word) > 2}
    return "?" in said or any(word == one or (len(one) > 2 and word.startswith(one)) for word in plain_words(said) for one in listed)


# The kinds of answers that the demo offers.
OFFERED = ("done", "half", "stuck", "danger", "no_calls")
# In the usual ready answers the cement or the sand has run out. In these something else has not come.
CEMENT = "Cement"


def has_not_come(language: str, goods: str, kind: str) -> str:
    words = WORDS[language]["has_not_come"]
    text = words[kind].format(missing=words[goods])
    return text[:1].upper() + text[1:]


def not_come(language: str, goods: str, kind: str) -> dict:
    english = has_not_come(ENGLISH, goods, kind)
    return {"says": has_not_come(language, goods, kind), "english": english, "is": kind, "hindi": has_not_come(HINDI, goods, kind)}


NOT_COME = {
    (language, goods, kind): not_come(language, goods, kind)
    for language, words in WORDS.items() for goods in words["has_not_come"] if goods not in ("half", "stuck") for kind in ("half", "stuck")
}
KNOWN = {as_words(one["says"]): one for one in (*(one for words in WORDS.values() for one in words["answers"]), *NOT_COME.values())}


def without_dots(said: str) -> str:
    """Some write a dot below a letter and some do not. The words stay the same."""
    return "".join(sign for sign in unicodedata.normalize("NFD", as_words(said)) if "NUKTA" not in unicodedata.name(sign, ""))


CORES = [({without_dots(core) for core in words["core"]}, {without_dots(word) for word in words["around"]}) for words in NO_CALLS.values()]
JOINS = {without_dots(word) for words in NO_CALLS.values() for word in words["joins"]}
MINE = {without_dots(word) for word in ME}


def asks_for_no_calls(said: str) -> bool:
    """The whole answer has to say it. "Do not call the supplier" is something else."""
    words = without_dots(said).split()
    return any(" ".join(word for word in words if word not in around) in cores for cores, around in CORES)


def ends_with_no_calls(said: str) -> bool:
    """Such as "the cement has not come, and do not call me again". What somebody else said counts for nobody."""
    if set(plain_words(said)) & SOMEBODY_ELSE:
        return False
    for part in re.split(r"[,;।.!?\n]+", said):
        words = without_dots(part).split()
        after = max((at + 1 for at, word in enumerate(words) if word in JOINS), default=0)
        if any(asks_for_no_calls(" ".join(one)) and any(word in MINE for word in one) for one in (words, words[after:])):
            return True
    return False


def known(said: str) -> dict | None:
    """What these very words mean, if somebody wrote that down before. It also works while Sarvam cannot be reached."""
    if one := KNOWN.get(as_words(said)):
        return one
    return {"is": "no_calls", "english": "Do not call me."} if asks_for_no_calls(said) else None


def is_no_calls(said: str) -> bool:
    one = known(said)
    return one["is"] == "no_calls" if one else ends_with_no_calls(said)


def english_of(said: str) -> str:
    """The English of an answer, if all of its parts are known."""
    parts = [known(part) for part in said.split(" / ")]
    return " / ".join(part["english"] for part in parts) if all(parts) else ""


def ready(language: str, kind: str, goods: str = CEMENT) -> dict:
    """An answer of this kind for the demo. In the one for half of the work something is missing."""
    if one := NOT_COME.get((language, goods, kind)):
        return one
    return next(one for one in WORDS[language]["answers"] if one["is"] == kind and (kind != "half" or "cement" in one["english"]))


def ready_in_hindi(language: str, kind: str) -> str:
    return ready(language, kind).get("hindi") or ready(HINDI, kind)["says"]


def all_ready(language: str) -> list[dict]:
    """Every answer that the demo can offer in this language, each with its Hindi."""
    usual = [ready(language, kind) | {"hindi": ready_in_hindi(language, kind)} for kind in OFFERED]
    return usual + [one for (code, _, _), one in NOT_COME.items() if code == language]


IN_HINDI = {as_words(one["says"]): one["hindi"] for language in WORDS for one in all_ready(language)}


def hindi_of(said: str) -> str:
    """The Hindi of the ready answers, also of two calls one after the other."""
    parts = [IN_HINDI.get(as_words(part), "") for part in said.split(" / ")]
    return " / ".join(parts) if all(parts) else ""
