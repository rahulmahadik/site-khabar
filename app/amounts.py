"""Finds the amounts and the usual goods in what someone said, so that plain code can see if one of them got lost."""

import re
import tomllib
from pathlib import Path
from unicodedata import normalize

from app.site_words import plain_words
from app.spoken_numbers import DIGITS
from app.topics import LATER

FOUND = tomllib.loads((Path(__file__).parent / "words" / "amounts.toml").read_text("utf-8"))
NUMBERS = {word: int(digit) for word, digit in DIGITS.items()} | {
    word: int(number) for language in FOUND["numbers"].values() for number, words in language.items() for word in words.split()
}
# Some letters can be written in two ways that look the same.
NUMBERS = {normalize("NFC", word): number for word, number in NUMBERS.items()}
HALVES = {normalize("NFC", word) for word in FOUND["halves"]["words"].split()}
THINGS = {thing: tuple(words.split()) for thing, words in FOUND["things"].items()}
BROUGHT = tuple(word for words in FOUND["brought"].values() for word in words.split())
# From here on it is a phone number.
TOO_LONG = 7
# "One hundred and fifty" is one number, "one hundred and two hundred" are two.
AND = re.compile(r"\b(hundred|thousand) and (?!\w+ (?:hundred|thousand)\b)", re.IGNORECASE)


def joined(so_far: int, number: int) -> int | None:
    """"Two hundred fifty" is one number, and "two three" are two."""
    if number in (100, 1000) and so_far:
        whole = so_far // 1000 * 1000 if number == 100 else 0
        return whole + max(so_far - whole, 1) * number
    if so_far >= 1000 and so_far % 1000 == 0 and number % 100 == 0:
        return so_far + number if number < 1000 else None
    fits = so_far >= 100 and so_far % 100 == 0 or 20 <= so_far % 100 and so_far % 10 == 0 and number < 10
    return so_far + number if fits and number < 100 else None


def numbers(words: str) -> list[int]:
    found, so_far = [], 0
    for word in plain_words(AND.sub(r"\1 ", normalize("NFC", words))):
        number = NUMBERS.get(word) or (int(word) if word.isdecimal() and len(word) < TOO_LONG else 0)
        together = joined(so_far, number) if number else None
        if together is None and so_far:
            found.append(so_far)
        so_far = together or number
    return [*found, so_far] if so_far else found


def amounts(words: str) -> set[int]:
    """A one is also just "a", and digits said one after the other are a phone number or an ID."""
    found = numbers(words)
    one_by_one = len(found) > 3 and all(number < 10 for number in found)
    return set() if one_by_one else set(found) - {1}


def has_a_half(words: str) -> bool:
    return any(word in HALVES for word in plain_words(normalize("NFC", words)))


def things(words: str) -> set[str]:
    said = plain_words(words)
    return {thing for thing, starts in THINGS.items() if any(word.startswith(starts) for word in said)}


def brings_something(words: str) -> bool:
    return any(word.startswith(BROUGHT) for word in plain_words(words)) and bool(amounts(words) or things(words))


def got_lost(said: list[str], told: str, rating: int | None = None) -> bool:
    """After "not twenty, thirty" only one of the numbers has to be there, else all of them."""
    whole, last, has = " ".join(said), said[-1], amounts(told)
    if rating:
        # "Four out of five" is read back as a mark of its own.
        has |= {1, 2, 3, 4, 5}
    if last.startswith(LATER):
        return any(there and not there & kept for there, kept in ((amounts(last), has), (things(whole), things(told))))
    return bool(amounts(whole) - has or things(whole) - things(told))
