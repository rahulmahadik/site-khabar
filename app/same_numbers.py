"""Translations of alerts and announcements that keep every number, because workers act on them at once."""

import re

from app.sarvam import Sarvam, SarvamUnavailable

TIME = re.compile(r"(?<!\d)(\d{1,2}):([0-5]\d)(?!\d)")
# 4.30 pm is a time too.
WITH_A_DOT = re.compile(r"\b(\d{1,2})\.([0-5]\d)(?= ?(?:[ap]\.?m\b|बजे))", re.IGNORECASE)


def with_colons(text: str, other: str) -> str:
    """4.30 is the same time where the other text has 4:30."""
    for hour, minutes in TIME.findall(other):
        text = text.replace(f"{hour}.{minutes}", f"{hour}:{minutes}")
    return text


def lost_a_number(spoken: str, words: str) -> bool:
    """Whether the translation leaves out a number in digits or tells of another floor. It can also write them in words."""
    # Imported here, because the daily report needs the pages, and those need this module.
    from app.report_lines import FLOORS, floors_in, letters, named, numbers_said

    def floors(text: str) -> set[float]:
        """In English or Hindi. The ground floor has too many names to look for it."""
        in_hindi = " ".join(re.findall(r"(\S+) (?:मंजिल|माले|फ्लोर)", letters(text)))
        return set(map(float, floors_in(text) | named(in_hindi, FLOORS))) - {0}

    said, known = (numbers_said(text) | set(map(float, named(text, FLOORS))) for text in (spoken, words))
    whole = re.sub(r"(?<=\d),(?=\d)", "", words)
    # Half past nine is one word in Hindi, and nine is enough for 9:00.
    whole = TIME.sub(lambda time: " " if int(time[1]) + int(time[2]) / 60 in said else time[0], whole)
    needed = set(map(float, re.findall(r"\d+(?:\.\d+)?", whole))) | floors(words)
    return not needed <= said or not floors(spoken) <= known


def in_their_language(sarvam: Sarvam, words: str, source: str, target: str) -> str:
    """Nothing if it cannot be translated or a number is not the same any more. It is asked only once, because nobody may wait."""
    # Imported here, because the calls back need the alerts, and those need this module.
    from app.call_back import with_the_same_numbers

    if source == target:
        return words
    try:
        spoken = sarvam.translate(words, source, target).strip()
    except SarvamUnavailable:
        return ""
    words = WITH_A_DOT.sub(r"\1:\2", words)
    # Some languages have digits of their own.
    read = with_colons(re.sub(r"\d", lambda digit: str(int(digit[0])), spoken), words)
    words = with_colons(words, read)
    return "" if not with_the_same_numbers(read, words) or lost_a_number(read, words) else spoken
