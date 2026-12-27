"""Numbers said one digit at a time, in any of the languages or mixed with English."""

import re

from app.languages import LANGUAGES
from app.rules import digits_in
from app.topics import WORDS

DIGITS = {
    word: str(digit)
    for words in (WORDS["digits"], *(language["digits"] for language in LANGUAGES.values()))
    for digit, same in enumerate(words)
    for word in same.split()
}
TWICE = {"double", "डबल", "ডাবল", "ડબલ", "ಡಬಲ್", "ଡବଲ", "டபுள்", "డబుల్", "ਡਬਲ", "ഡബിൾ"}


def digit_runs(said: str) -> list[str]:
    """Each number in the words, such as 1001 from "one zero zero one" or "एक शून्य शून्य एक"."""
    runs, run, times = [], "", 1
    for word in re.split(r"[\s,.;:।?!\-–]+", said.lower()):
        digit = DIGITS.get(word) or (digits_in(word) if word.isdecimal() else "")
        if digit:
            run, times = run + digit * times, 1
        elif word in TWICE:
            times = 2
        elif word:
            runs, run, times = [*runs, run], "", 1
    return [found for found in [*runs, run] if found]


def spoken_id(said: str, understood: str) -> str:
    """The ID the model picked out, unless the words spell out another one digit by digit."""
    runs = digit_runs(said)
    spelled = [run for run in runs if len(run) >= 3]
    known = digits_in(understood)
    # An ID said twice, or with "50 bags" right behind it, makes one long number.
    goes_on = len(known) >= 4 and spelled and spelled[0].startswith(known)
    if len(spelled) == 1 and known not in runs and not goes_on:
        return spelled[0]
    return understood


def without_number(said: str, number: str) -> str:
    """The words without this one number, written together or digit by digit."""
    words = said.split()
    for size in range(1, len(number) + 1):
        for start in range(len(words) - size + 1):
            if digit_runs(" ".join(words[start : start + size])) == [number]:
                return without_number(" ".join([*words[:start], *words[start + size :]]), number)
    return said


def one_by_one(number: int | str) -> str:
    """Written so that it is read out digit by digit."""
    return " ".join(str(number))
