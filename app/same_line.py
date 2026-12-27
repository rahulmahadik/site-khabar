"""The same line of the agent in another language, for a visitor who does not read the language of the worker they play.

The lines are written once for every language, so nothing is translated here. Only what fills them is looked up.
"""

import re
from collections.abc import Callable
from functools import lru_cache

from app.languages import LANGUAGES, ways
from app.round_words import WORDS

# The lines that hold nothing but what fills them would match anything.
FEW_LETTERS = 6


@lru_cache
def lines_of(language: str) -> list[tuple[re.Pattern, str, str]]:
    """Every line of the calls as a pattern, with where it stands. The longest are tried first."""
    lines = [("round", key, text) for key, text in WORDS[language]["say"].items()]
    lines += [("call", key, ways(language, key)[0]) for key in LANGUAGES[language]["say"] if ways(language, key)]
    found = []
    for place, key, text in lines:
        parts = re.split(r"\{(\w+)\}", text)
        if len("".join(parts[::2]).strip()) < FEW_LETTERS:
            continue
        # A name that stands twice in a line is the same one both times.
        pattern = "".join(re.escape(part) if at % 2 == 0 else f"(?P={part})" if part in parts[1:at:2] else f"(?P<{part}>.*?)" for at, part in enumerate(parts))
        found.append((re.compile(rf"{pattern}(?:\s+|$)", re.DOTALL), place, key))
    return sorted(found, key=lambda one: len(one[0].pattern), reverse=True)


def in_other_words(text: str, spoken: str, wanted: str, known: Callable[[str], str]) -> str:
    """The whole text line by line, or nothing if one of them is not known. `known` gives what fills a line."""
    told, rest = [], text.strip()
    while rest:
        found, place, key = next(((found, place, key) for pattern, place, key in lines_of(spoken) if (found := pattern.match(rest))), (None, "", ""))
        if found is None:
            return ""
        line = WORDS[wanted]["say"][key] if place == "round" else ways(wanted, key)[0]
        told.append(line.format(**{name: known(value) for name, value in found.groupdict().items()}))
        rest = rest[found.end() :]
    return " ".join(told)
