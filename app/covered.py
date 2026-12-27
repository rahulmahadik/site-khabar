"""Covers phone numbers and PINs with dots, before the words of a person are shown to somebody else or read aloud."""

import re

from app.report_lines import UNITS, named
from app.spoken_numbers import DIGITS, TWICE

DOTS = "••••"
# The word for PIN in the eleven languages. In Tamil a longer word that begins like it means "later".
A_PIN = re.compile(r"(?<![a-z])p\.?\s?i\.?\s?n(?:code|number)?(?![a-z])|पिन|পিন|પિન|ਪਿੰ?ਨ|ପିନ|பின்(?!\w)|பின்னை|పిన్|ಪಿನ್|പിൻ|പിന്\u200d", re.IGNORECASE)
SENTENCES = re.compile(r"((?<=[.!?।])(?<!\bno\.)\s+|\n+)", re.IGNORECASE)
# "My PIN? It is 4821." The answer stands in the next sentence, and has few words of its own.
FEW_WORDS = 3
SPELLED = "|".join(map(re.escape, sorted({*DIGITS, *TWICE}, key=len, reverse=True)))


def runs(digit: str, between: str, least: int) -> re.Pattern:
    return re.compile(rf"\+?{digit}(?:{between}{digit}){{{least - 1},}}", re.IGNORECASE)


# Written in digits, and said one digit at a time. The second is slow, so it is only for words with numbers in them.
BETWEEN = (r"[\s().,/-]{0,3}", 10), (r"[\s,.-]{0,2}", 4)
WRITTEN = tuple(runs(r"\d", *one) for one in BETWEEN)
SAID = tuple(runs(rf"(?:\d|(?<!\w)(?:{SPELLED})(?!\w))", *one) for one in BETWEEN)
DATE = re.compile(r"(?<!\d)(?:\d{1,2}([./-])\d{1,2}\1(?:\d{4}|\d{2})|\d{4}-\d{2}-\d{2})(?!\d)")
# Stands for a date while the numbers are looked at.
A_DATE = "\ue000"
# What is counted or paid is no secret, and has to be read.
RUPEES = re.compile(r"(?:₹|\brs\.?|\binr)\s*$", re.IGNORECASE)
COUNTED = re.compile(
    r"\s*(?:₹|/-|(?:rs|inr|rupees?|mm|cm|km|kgs?|gm|grams?|kilos?|ton(?:ne)?s?|met(?:er|re)s?|m|feet|foot|ft|inch(?:es)?|lit(?:er|re)s?|pieces?|pcs|bags?|bricks|workers|people|days|hours)\b"
    r"|रु|मीटर|किलो|पीस|टका|টাকা|মিটার|কেজি|রুপি|ரூபா|மீட்டர்|கிலோ|రూపా|మీటర|కిలో|ರೂಪಾ|ಮೀಟರ|ಕಿಲೋ|രൂപ|മീറ്റർ|കിലോ|રૂપિ|મીટર|કિલો|ਰੁਪ|ਮੀਟਰ|ਕਿਲੋ|ଟଙ୍କା|ମିଟର|କିଲୋ)", re.IGNORECASE,
)


def is_counted(found: re.Match) -> bool:
    after = found.string[found.end() :]
    return bool(RUPEES.search(found.string[: found.start()]) or COUNTED.match(after) or named(next(iter(after.split()), ""), UNITS))


def is_phone(found: re.Match) -> bool:
    """Ten digits from a six on, also with a zero, a one or the code of the country in front. Three lengths of steel are none."""
    groups = re.findall(r"\d+", found[0])
    digits = "".join(str(int(digit)) for digit in "".join(groups))
    if found[0].startswith("+") or any(len(group) >= 10 for group in groups) or re.search(r"[^\W\d]", found[0]):
        return True
    if is_counted(found):
        return False
    whole = {"0": 11, "1": 11, "9": 10, "8": 10, "7": 10, "6": 10}.get(digits[0], 0)
    ends = {sum(map(len, groups[: at + 1])) for at in range(len(groups))}
    return whole in ends or (digits.startswith("91") and 12 in ends)


def covered(text: str) -> str:
    """A long number is a phone number. Four digits or more are a PIN if a word for it stands in the same sentence."""
    is_said = sum(word.strip(",.।") in DIGITS for word in text.lower().split()) > 2
    phone, pin = SAID if is_said else WRITTEN
    dates = [found[0] for found in DATE.finditer(text)]
    text = phone.sub(lambda found: DOTS if is_phone(found) else found[0], DATE.sub(A_DATE, text))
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
            parts[at] = pin.sub(lambda found: found[0] if is_counted(found) else DOTS, parts[at])
    return "".join(parts)
