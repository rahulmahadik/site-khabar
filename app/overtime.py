"""What plain code can tell about overtime from the words themselves, so that no model alone decides whether it counts."""

import re

from app.amounts import has_a_half
from app.languages import LANGUAGES
from app.putting_right import (
    A_BARE_NO,
    ANOTHER_DAY,
    BESIDE_TAKING_OUT,
    BETWEEN,
    BREAK,
    DID_NOT_GET,
    NO_AND_NAME,
    TAKE_OUT,
    asks,
    has,
    lets_it_stay,
    listed,
    only_takes_out,
    parts_of,
    plain,
    spelled,
    takes_out,
    things_in,
    what_goes,
)
from app.round_words import JOINS
from app.site_words import NO, ONE, asks_about_pay, is_only_a_number
from app.spoken_numbers import DIGITS
from app.topics import SITE_WORDS

LATER, WORKED, BOTH, NO_MORE = "later", "worked", "both", "none"
OVERTIME, HOURS, STILL_TO_COME, IS_DONE, NONE = (
    listed(SITE_WORDS[kind]) for kind in ("overtime", "hours", "still_to_come", "is_done", "no_overtime")
)
# What takes something out is judged with the words around it.
NONE = [word for word in NONE if not has(f"{word} ", TAKE_OUT) and not any(taking.startswith(word) for taking in TAKE_OUT)]
MINUTES = [plain(language["say"]["minutes"].replace("{n}", "")).strip() for language in LANGUAGES.values()]
# One word for one and a half, two and a half and so on.
AND_A_HALF = {
    spelled(word): number + 0.5
    for number, words in {
        1: "डेढ़ डेढ दीड দেড় ଦେଢ଼ ଦେଢ ஒன்றரை ஒண்ணரை ఒకటిన్నర ఒకటిన్నర్ర ಒಂದೂವರೆ ಒಂದುವರೆ ਡੇਢ ਡੇਢ਼ દોઢ ഒന്നര",
        2: "ढाई अढ़ाई अडीच আড়াই ଅଢ଼େଇ ଅଢେଇ இரண்டரை ரெண்டரை రెండున్నర ಎರಡೂವರೆ ಎರಡುವರೆ ਢਾਈ અઢી രണ്ടര",
        3: "மூன்றரை మూడున్నర ಮೂರೂವರೆ മൂന്നര",
    }.items()
    for word in words.split()
}
NUMBERS = {spelled(word): int(digit) for word, digit in [*DIGITS.items(), *((one, 1) for one in ONE)]} | AND_A_HALF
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


def about_overtime(words: str) -> list[str]:
    """The parts of a sentence that name overtime or hours. In "I did overtime, the food did not come" the no is about the food."""
    return [part for part in re.split(BREAK, words) if is_named(part) or names_hours(part)]


def says_none(words: str) -> bool:
    """That there was no overtime, or that it is to be taken out. A no in front only answers a question."""
    for text in map(plain, about_overtime(words) or [words]):
        if lets_it_stay(text):
            continue
        if takes_out(text):
            return True
        first, _, rest = text.strip().partition(" ")
        if places(f" {rest} " if first in NO and hours_in(rest) else text, NONE):
            return True
    return False


# In many of the languages the no hangs on to the end of a verb, and those are left to the sentence.
WHOLE_NO = {word.strip() for word in NONE if word.startswith(" ")} | {spelled(word) for word in NO if " " not in word}
A_NO = "|".join(re.escape(word) for word in sorted(WHOLE_NO, key=len, reverse=True))
ANY_NUMBER = rf"(?:\d+(?:\.\d+)?|{'|'.join(map(re.escape, NUMBERS))})"
AN_HOUR = rf"(?: ?(?:{'|'.join(re.escape(word.strip()) for word in HOURS)})[^ ]*)?"
OF_HOURS = re.compile(rf"(?:{'|'.join(map(re.escape, HOURS))})[^ ]*")
# "Two, no, three hours" and "not two, three hours": the two does not count.
DENIED = re.compile(rf"(?<= )(?:not {ANY_NUMBER}{AN_HOUR}|{ANY_NUMBER}{AN_HOUR} (?:{A_NO}))(?= )")
# A no so far from the word overtime can be about the food.
NEAR, IN_FRONT_IN_ENGLISH = 3, 4
STRESS = {"ही", "भी", "तो", "पण", "सुद्धा", "ও", "తో", "પણ", "ਵੀ", "ਹੀ", "ਤਾਂ"}


def none_beside(text: str) -> bool:
    """Whether the no in this breath is about the overtime that it names."""
    if has(text, DID_NOT_GET) or has(text, TAKE_OUT) or asks(text) or not places(text, OVERTIME):
        return False
    at = max(places(text, OVERTIME))
    behind = [word for word in text[at:].split() if word not in STRESS]
    # The word itself is one or two words long, such as over time.
    behind = behind[2 if behind[0] in OVER_ALONE else 1 :][:NEAR]
    behind = behind[: next((place for place, word in enumerate(behind) if word in JOINS), NEAR)]
    if any(is_number(word) for word in behind):
        # "Overtime, not two hours": only the number is wrong.
        return False
    no = next((place for place in range(len(behind)) if has(f" {' '.join(behind[place:])} ", NONE) and not has(f" {' '.join(behind[place + 1 :])} ", NONE)), None)
    if no is not None:
        # "The light was not there in the overtime": another word stands between the two.
        near = [*behind[:no], *(behind[no + 1 : no + 2] if text.isascii() else [])]
        if not all(word in BETWEEN or has(f" {word} ", IS_DONE) or has(f" {word} ", NONE) for word in near):
            return False
        # "Did overtime, the food did not come", without a stop between the two.
        done = next((place for place in range(no) if has(f" {behind[place]} ", IS_DONE)), None)
        return done is None or done == no - 1
    in_front = text[:at].split()[-IN_FRONT_IN_ENGLISH if text.isascii() else -1 :]
    at_no = next((place for place, word in enumerate(in_front) if has(f" {word} ", NONE)), None)
    is_near = at_no is not None and all(word in BETWEEN or has(f" {word} ", IS_DONE) or has(f" {word} ", NONE) or is_number(word) or names_hours(word) for word in in_front[at_no:])
    return is_near or (bool(NO_AND_NAME.intersection(in_front[-1:])) and not IN_FRONT.search(text))


OVER_ALONE = {word.split()[0] for word in OVERTIME if " " in word.strip()}


def behind_the_no(text: str) -> str:
    """"Two hours, oh, not two, three": what comes after the number that was taken back."""
    denied = list(DENIED.finditer(text))
    return text[denied[-1].end() :] if denied else ""


def number_left(text: str) -> float | str:
    """"Take out the two hours and make it three." The number that goes comes after the verb in English, and before it in the others."""
    at, found = min(places(text, TAKE_OUT)), list(IN_FRONT.finditer(text))
    before, after = ([spot for spot in found if (spot.start() < at) is is_before] for is_before in (True, False))
    goes = after[0] if after and (text.isascii() or not before) else before[-1]
    left = [spot.group(1) for spot in found if spot is not goes]
    return float(hours_in(left[0])) or "" if len(left) == 1 else ""


def last_told(words: str) -> float | str:
    """The hours of overtime that count in "two hours, no, three hours", or NO_MORE if the last words take it out.
    Nothing if plain code can not be sure. Money that did not come and other days say nothing about the hours of today."""
    gone, stays = what_goes(words)
    said, told, about, denied = "", 0, set(), False
    for part in parts_of(words, with_noes=True):
        if has(part, ANOTHER_DAY):
            return ""
        if part == A_BARE_NO:
            said = "" if said == NO_MORE else said
            continue
        named, others = places(part, OVERTIME), things_in(part) - {"overtime"}
        about = things_in(part) or about
        numbers = [spot.group(1) for spot in IN_FRONT.finditer(part)]
        if not named and not names_hours(part):
            if about == {"overtime"} and takes_out(part) and only_takes_out(part):
                said = NO_MORE
            elif told and is_only_a_number(part) and len(part.split()) == 1:
                said, told = float(hours_in(part)) or "", told + 1
            continue
        if not named and not all(is_number(word) or word in BESIDE_TAKING_OUT for word in OF_HOURS.sub(" ", part).split()):
            # Eight hours of work are no overtime.
            continue
        if asks_about_pay(part) or asks(part) or lets_it_stay(part):
            continue
        rest = DENIED.sub("", part)
        if named and takes_out(part) and not others and len(numbers) < 2:
            said = NO_MORE
        elif named and takes_out(part) and not others:
            said = number_left(part)
        elif rest != part and not (hours_in(rest) or hours_in(behind_the_no(part))):
            # "Not two hours" alone takes back that number. Another one that was told stays.
            denied = hours_in(part) or 0
            said = said if isinstance(said, float) and said != denied else NO_MORE if none_beside(rest) else ""
        elif (hours_in(rest) or hours_in(behind_the_no(part))) and not none_beside(part):
            said = float(hours_in(rest) or hours_in(behind_the_no(part)))
        elif named and none_beside(part):
            said, denied = NO_MORE, True
        elif numbers or has_a_half(without_known_halves(part)) or has(part, MINUTES):
            said = ""
        told += 1
    if "overtime" in stays and said == NO_MORE and not denied:
        return ""
    return NO_MORE if "overtime" in gone and not (said or told_numbers(words)) else said


def told_numbers(words: str) -> bool:
    """More than one number of hours in a breath, so "take it out" may be only about one of them."""
    return any(len(IN_FRONT.findall(part)) > 1 for part in parts_of(words))


def only_the_overtime(words: str) -> bool:
    """"I did not do overtime" is no day without work. The no is only about the overtime."""
    others = [part for part in parts_of(words) if not places(part, OVERTIME) and not only_takes_out(part)]
    return last_told(words) == NO_MORE and not any(has(part, NONE) for part in others)


def is_number(word: str) -> bool:
    return word[0].isdigit() or word in NUMBERS


def without_known_halves(text: str) -> str:
    return " ".join(word for word in text.split() if word not in AND_A_HALF)


def hours_in(words: str) -> float:
    """The one number of hours in the words, or 0 if that is not clear."""
    text = plain(words)
    if is_only_a_number(words) and len(text.split()) == 1:
        number = text.strip()
        return float(number) if number[0].isdigit() else NUMBERS.get(number, 0)
    if has_a_half(without_known_halves(text)) or any(word in text for word in MINUTES):
        return 0
    if any(is_number(word) and word != spot.group(1) for spot in IN_FRONT.finditer(text) for word in text[: spot.start()].split()[-2:]):
        # Two to three hours, or two three hours.
        return 0
    found = {float(number) if number[0].isdigit() else NUMBERS[number] for number in IN_FRONT.findall(text)}
    return found.pop() if len(found) == 1 and all(number * 2 % 1 == 0 for number in found) else 0


def when(words: str) -> str:
    """Whether the overtime was worked or is still to come, or nothing if the words do not tell."""
    told = set().union(*map(verbs_beside, about_overtime(words))) or verbs_beside(words)
    return BOTH if len(told) > 1 else "".join(told)


def is_told(words: str) -> bool:
    """That they did or will do so many hours. "How much overtime did I do?" only asks."""
    return is_named(words) and bool(hours_in(words) and when(words))


def verbs_beside(words: str) -> set[str]:
    """In "I did two hours of overtime and will go home" the did counts. It comes before in English and after in the others."""
    text = plain(words).replace(" will you ", " ")
    verbs = sorted([(at, LATER) for at in places(text, STILL_TO_COME)] + [(at, WORKED) for at in places(text, IS_DONE)])
    told = set()
    for named in places(text, OVERTIME) + places(text, HOURS) or [0]:
        before = [kind for at, kind in verbs if at < named][-1:]
        after = [kind for at, kind in verbs if at >= named][:1]
        told.update((before or after) if text.isascii() else (after or before))
    return told
