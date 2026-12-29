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
UNITS = {unit: tuple(normalize("NFC", words).split()) for unit, words in FOUND["units"].items()}
GIVE = set(normalize("NFC", FOUND["give"]["words"]).split())
BESIDE = GIVE | {word for words in FOUND["beside"].values() for word in normalize("NFC", words).split()}
IS = {tuple(normalize("NFC", words).split()) for words in FOUND["is"].values()}
# "0.5", "50-60", "50 60" and "50,60", but not "1,000" and "1,50,000".
UNCLEAR = re.compile(r"₹|\d\s*[-–—.:/]\s*\d|\d,?\s+\d|\d,(?!\d{3}(?!\d)|\d{2},)\d")
STOPS = re.compile(r"[।.,;:!?…/]+")
OF = {"की", "का", "के"}
# "किलो" with an ending is still a kilo, and "किलोमीटर" is not.
LONGEST_ENDING = 3
BROUGHT = tuple(word for words in FOUND["brought"].values() for word in words.split())
# A number with this many digits is a phone number.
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


def begins(word: str, start: str) -> bool:
    """English and very short words have to be the whole word."""
    return word == start or not start.isascii() and len(start) > 2 and word.startswith(start) and len(word) - len(start) <= LONGEST_ENDING


def unit_of(word: str) -> str:
    return next((unit for unit, starts in UNITS.items() if any(begins(word, start) for start in starts)), "")


def without_give(words: list[str]) -> list[str] | None:
    """Takes the "दो" out of "मंगवा दो". In "दे दो सौ" nobody can tell."""
    kept = []
    for at, word in enumerate(words):
        if word == "दो" and at and (words[at - 1] in GIVE or unit_of(words[at - 1])):
            if NUMBERS.get("".join(words[at + 1 : at + 2])) in (100, 1000):
                return None
            continue
        kept.append(word)
    return kept


def one_number(words: list[str]) -> int:
    """Only shapes that mean one thing: "fifty", "two hundred", "two hundred fifty" and in English "fifty five".
    "दो सौ तीन सौ" is from two to three hundred, "सौ पचास" fifty to a hundred, and "बीस एक" about twenty."""
    values = [sum(numbers(word)) for word in words]
    if len(values) == 1:
        return values[0]
    match values:
        case [count, (100 | 1000) as times] if count < (10 if times == 100 else 100):
            return count * times
        case [count, 100, rest] if count < 10 and rest < 100:
            return count * 100 + rest
        case [100, rest] if words[0] == "hundred" and rest < 100:
            return 100 + rest
        case [tens, rest] if words[0].isascii() and 20 <= tens < 100 and tens % 10 == 0 and rest < 10:
            return tens + rest
    return 0


def amount_asked_for(said: str, thing: frozenset[str] = frozenset()) -> tuple[int, str, str] | None:
    """In "yes, fifty bags" it is 50, "bags" and their own word for it. It takes one number right before the one unit,
    and every other word has to be known too, such as the thing that was offered."""
    if UNCLEAR.search(said):
        return None
    text = re.sub(r"(?<=\d),(?=\d)", "", AND.sub(r"\1 ", normalize("NFC", said)))
    words = without_give(plain_words(STOPS.sub(" | ", text))) or []
    words = [word for at, word in enumerate(words) if tuple(words[max(at - 1, 0) : at + 1]) not in IS]
    units = [at for at, word in enumerate(words) if unit_of(word)]
    if len(units) != 1:
        return None
    at = first = units[0]
    while first and numbers(words[first - 1]):
        first -= 1
    others = {word for word in words[:first] + words[at + 1 :] if word != "|"}
    amount = one_number(words[first:at])
    if amount < 2 or others - BESIDE - thing or OF & set(words[at + 1 :]):
        return None
    return amount, unit_of(words[at]), words[at]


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
