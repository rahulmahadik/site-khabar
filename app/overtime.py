"""What plain code can tell about overtime from the words themselves, so that no model alone decides whether it counts."""

import re
from unicodedata import normalize

from app.amounts import has_a_half
from app.languages import LANGUAGES
from app.site_words import NO, ONE, asks_about_pay, is_only_a_number
from app.spoken_numbers import DIGITS
from app.topics import SITE_WORDS

LATER, WORKED, BOTH = "later", "worked", "both"
# A word that is only written with these signs in some phones is still the same word.
JOINERS = dict.fromkeys(map(ord, "\u200b\u200c\u200d"))
BREAK = r"[।;:!?\n]+|[.,](?!\d)"


def plain(words: str) -> str:
    """Small letters and the digits 0 to 9, with a space around every word and sum such as 2.5."""
    text = normalize("NFC", words).translate(JOINERS).lower()
    text = "".join(str(int(letter)) if letter.isdecimal() else letter for letter in text)
    return f" {' '.join(re.sub(rf'{BREAK}|[\"\'’()–…-]', ' ', text).split())} "


def listed(kind: str) -> list[str]:
    """A space in the list is the start or the end of a word, as endings hang on to it in many of the languages."""
    return [normalize("NFC", word).translate(JOINERS) for words in SITE_WORDS[kind].values() for word in words]


OVERTIME, HOURS, STILL_TO_COME, IS_DONE, NONE = map(listed, ("overtime", "hours", "still_to_come", "is_done", "no_overtime"))
MINUTES = [plain(language["say"]["minutes"].replace("{n}", "")).strip() for language in LANGUAGES.values()]
NUMBERS = {normalize("NFC", word).translate(JOINERS): int(digit) for word, digit in [*DIGITS.items(), *((one, 1) for one in ONE)]}
IN_FRONT = re.compile(rf"(?<= )(\d+(?:\.\d+)?|{'|'.join(map(re.escape, NUMBERS))}) ?(?:{'|'.join(re.escape(word.strip()) for word in HOURS)})")


def places(text: str, wanted: list[str]) -> list[int]:
    return [found.start() for word in wanted for found in re.finditer(re.escape(word), text)]


def is_named(words: str) -> bool:
    return bool(places(plain(words), OVERTIME))


def is_about_its_pay(words: str) -> bool:
    """"The overtime money did not come" says nothing about the hours of today."""
    return is_named(words) and asks_about_pay(words)


def names_hours(words: str) -> bool:
    return bool(places(plain(words), HOURS))


def says_none(words: str) -> bool:
    """That there was no overtime, or that it is to be taken out. A no in front only answers a question."""
    text = plain(words)
    first, _, rest = text.strip().partition(" ")
    return bool(places(f" {rest} " if first in NO and hours_in(rest) else text, NONE))


def hours_in(words: str) -> float:
    """The one number of hours in the words, or 0 if that is not clear."""
    text = plain(words)
    if is_only_a_number(words) and len(text.split()) == 1:
        number = text.strip()
        return float(number) if number[0].isdigit() else NUMBERS.get(number, 0)
    if has_a_half(words) or any(word in text for word in MINUTES):
        return 0
    found = {float(number) if number[0].isdigit() else NUMBERS[number] for number in IN_FRONT.findall(text)}
    return found.pop() if len(found) == 1 and all(number * 2 % 1 == 0 for number in found) else 0


def when(words: str) -> str:
    """Whether the overtime was worked or is still to come, or nothing if the words do not tell."""
    parts = [part for part in re.split(BREAK, words) if is_named(part) or names_hours(part)]
    told = {one for part in parts if (one := verb_beside(part))} or {verb_beside(words)}
    return BOTH if len(told) > 1 else told.pop()


def verb_beside(words: str) -> str:
    """In "I did two hours of overtime and will go home" the did counts. It comes before in English and after in the others."""
    text = plain(words).replace(" will you ", " ")
    verbs = sorted([(at, LATER) for at in places(text, STILL_TO_COME)] + [(at, WORKED) for at in places(text, IS_DONE)])
    overtime = max(places(text, OVERTIME) + places(text, HOURS), default=0)
    before = [kind for at, kind in verbs if at < overtime][-1:]
    after = [kind for at, kind in verbs if at >= overtime][:1]
    return "".join((before or after) if text.isascii() else (after or before))
