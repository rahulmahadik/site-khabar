"""Covers phone numbers and PINs with dots, before the words of a person are shown to somebody else or read aloud."""

import re

from app.report_lines import UNITS, named
from app.spoken_numbers import DIGITS, TWICE

DOTS = "••••"
# The word for PIN in the eleven languages. In Tamil a longer word that begins like it means "later".
A_PIN = re.compile(r"(?<![a-z])p\.?\s?i\.?\s?n(?:s|code|number)?(?![a-z])|p-i-n(?![a-z])|पिन|পিন|પિન|ਪਿੰ?ਨ|ପିନ|பின்(?:\s?நம்பர்|(?!\w))|பின்னை|పిన్|ಪಿನ್|പിൻ|പിന്\u200d", re.IGNORECASE)
SENTENCES = re.compile(r"((?<=[.!?।])(?<!\bno\.)\s+|\n+)", re.IGNORECASE)
# "My PIN? It is 4821." The answer stands in the next sentence, and has few words of its own.
FEW_WORDS = 3
# Said in Hindi and written in English letters, and what stands for three of the same.
ROMAN = {"shunya", "ek", "do", "teen", "char", "chaar", "panch", "paanch", "chhe", "chhah", "saat", "aath", "nau"}
THREE_TIMES = {"triple", "ट्रिपल"}
SAID_ALONE = {*DIGITS, *ROMAN}
SPELLED = "|".join(map(re.escape, sorted({*DIGITS, *TWICE, *THREE_TIMES, *ROMAN}, key=len, reverse=True)))


def runs(digit: str, between: str, least: int) -> re.Pattern:
    return re.compile(rf"\+?{digit}(?:{between}{digit}){{{least - 1},}}", re.IGNORECASE)


# Written in digits, and said one digit at a time. The second is slow, so it is only for words with numbers in them.
BETWEEN = (r"[\s().,/:_\u2010-\u2015-]{0,5}", 10), (r"[\s,./\u2010-\u2015-]{0,3}", 4)
WRITTEN = tuple(runs(r"\d", *one) for one in BETWEEN)
# "Triple zero" is short for three, so a phone number can have few words.
SAID = tuple(runs(rf"(?:\d|(?<!\w)(?:{SPELLED})(?!\w))", between, 4) for between, _least in BETWEEN)
DATE = re.compile(r"(?<!\d)(?<!\d[./-])(?:(?:0?[1-9]|[12]\d|3[01])([./-])(?:0?[1-9]|1[0-2])\1(?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2})(?![./-]?\d)")
# Stands for a date while the numbers are looked at.
A_DATE = "\ue000"
# How ten digits are usually written, if another number stands before them.
GROUPS = {(5, 5), (4, 6), (6, 4), (3, 3, 4), (4, 3, 3), (3, 7), (2, 8), (2, 4, 4), (5, 3, 2), (2, 2, 2, 2, 2)}
# With 0091 in front.
LONGEST = 14
# What is counted or paid is no secret, and has to be read.
RUPEES = re.compile(r"(?:₹|\brs\.?|\binr)\s*$", re.IGNORECASE)
COUNTED = re.compile(
    r"\s*(?:₹|/-|(?:rs|inr|rupees?|mm|cm|km|kgs?|gm|grams?|kilos?|ton(?:ne)?s?|met(?:er|re)s?|m|feet|foot|ft|inch(?:es)?|lit(?:er|re)s?|pieces?|pcs|bags?|bricks|workers|people|days|hours)\b"
    r"|रु|मीटर|किलो|पीस|टका|টাকা|মিটার|কেজি|রুপি|ரூபா|மீட்டர்|கிலோ|రూపా|మీటర|కిలో|ರೂಪಾ|ಮೀಟರ|ಕಿಲೋ|രൂപ|മീറ്റർ|കിലോ|રૂપિ|મીટર|કિલો|ਰੁਪ|ਮੀਟਰ|ਕਿਲੋ|ଟଙ୍କା|ମିଟର|କିଲୋ)", re.IGNORECASE,
)


def is_counted(found: re.Match) -> bool:
    after = found.string[found.end() :]
    return bool(RUPEES.search(found.string[: found.start()]) or COUNTED.match(after) or named(next(iter(after.split()), ""), UNITS))


def without_phone(found: re.Match) -> str:
    """What stands before the number stays, and also what is counted behind it."""
    place = phone_in(found)
    if place is None:
        return found[0]
    begins, ends = place
    rest = found[0][ends:]
    if rest and is_counted(found):
        # There can be a second phone number in it.
        more = found.re.search(found.string, found.start() + ends)
        if more and more.end() <= found.end():
            rest = found.string[found.start() + ends : more.start()] + without_phone(more) + found.string[more.end() : found.end()]
    else:
        rest = ""
    return found[0][:begins] + DOTS + rest


def how_many(run: str) -> int:
    """The digits in a number that is said one by one."""
    count, times = 0, 1
    for word in filter(None, re.split(r"[\s().,/:_\u2010-\u2015-]+", run.lower())):
        if word in TWICE or word in THREE_TIMES:
            times = 2 if word in TWICE else 3
        else:
            count, times = count + times * (len(word) if word.isdecimal() else 1), 1
    return count


def phone_in(found: re.Match) -> tuple[int, int] | None:
    """Where a phone number stands in a run of numbers. A room, an ID or an hour can stand before it."""
    run = found[0]
    if run.startswith("+"):
        return 0, len(run)
    if re.search(r"[^\W\d]", run):
        return (0, len(run)) if how_many(run) >= 10 else None
    groups = list(re.finditer(r"\d+", run))
    sizes = [len(group[0]) for group in groups]
    digits = ["".join(str(int(digit)) for digit in group[0]) for group in groups]
    for first in range(len(groups)):
        for last in range(first, len(groups)):
            if sum(sizes[first:last]) > LONGEST:
                break
            inside = run[groups[first].start() : groups[last].end()]
            if is_phone("".join(digits[first : last + 1]), sizes[first : last + 1], inside, is_first=first == 0, is_counted=last == len(groups) - 1 and is_counted(found)):
                return groups[first].start(), groups[last].end()
    return None


def is_phone(digits: str, sizes: list[int], written: str, is_first: bool, is_counted: bool) -> bool:
    """Ten digits from a six on, also with a zero, a one or the code of the country in front. Three lengths of steel are none."""
    if max(sizes) >= 10:
        return True
    front = re.match(r"(?:0{0,2}91|0|1)?(?=[6-9]\d{9}$)", digits)
    if sizes[-2:] == [5, 5] and front and len(digits) - 10 == sum(sizes[:-2]):
        return not (is_counted and "," in written)
    if is_counted or not (front or (is_first and digits[0] in "01" and len(digits) == 11)):
        return False
    # Hours such as 8.30, 9.30 and sums such as 7000, 8000, 90.
    is_list = (sizes[0] == 1 and sizes[1] in (2, 3) and digits[0] not in "01") or (len(sizes) > 2 and sizes[0] > 2 and re.search("[,/]", written))
    are_sizes = all(group.endswith("00") and group[0] != "0" for group in re.findall(r"\d+", written)) and len(sizes) > 2
    return not is_list and not are_sizes and (is_first or tuple(sizes) in GROUPS or max(sizes) == 1)


def covered(text: str) -> str:
    """A long number is a phone number. Four digits or more are a PIN if a word for it stands in the same sentence."""
    is_said = sum(word.strip(",.।") in SAID_ALONE for word in re.split(r"[\s,-]+", text.lower())) > 2
    phone, pin = SAID if is_said else WRITTEN
    dates = [found[0] for found in DATE.finditer(text)]
    text = phone.sub(without_phone, DATE.sub(A_DATE, text))
    if A_PIN.search(text):
        text = without_pin(text, pin)
    for date in dates:
        text = text.replace(A_DATE, date, 1)
    return text


def without_pin(text: str, pin: re.Pattern) -> str:
    parts = SENTENCES.split(text)
    # Every second part is only the space between two sentences.
    about = [bool(A_PIN.search(part)) for part in parts]
    for at in range(0, len(parts), 2):
        rest = len(pin.sub("", parts[at]).strip(" .!?।").split())
        if about[at] or (at and about[at - 2] and rest <= FEW_WORDS) or (at + 2 < len(parts) and about[at + 2] and not rest):
            parts[at] = pin.sub(cover_pin, parts[at])
    return "".join(parts)


def cover_pin(found: re.Match) -> str:
    """An amount in the same sentence stays, unless it stands right behind the word for PIN."""
    before = A_PIN.split(found.string[: found.start()])
    is_right_behind = len(before) > 1 and "," not in before[-1] and len(re.findall(r"\w+", RUPEES.sub("", before[-1]))) <= 1
    if not is_counted(found):
        return DOTS
    # "My PIN is 4821, 2000 rupees." Only the last one is counted.
    pin, comma, amount = found[0].rpartition(", ")
    if comma and len(re.sub(r"\D", "", pin)) >= 4 and is_right_behind:
        return f"{DOTS}, {amount}"
    return DOTS if is_right_behind else found[0]
