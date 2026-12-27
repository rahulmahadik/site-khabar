"""Covers phone numbers and PINs with dots, before the words of a person are shown to somebody else or read aloud."""

import re

from app.spoken_numbers import DIGITS, TWICE

DOTS = "••••"
# The word for PIN in the eleven languages. In Tamil a longer word that begins like it means "later".
A_PIN = re.compile(r"(?<![a-z])pin(?:s|code|number)?(?![a-z])|पिन|পিন|પિન|ਪਿੰ?ਨ|ପିନ|பின்(?!\w)|பின்னை|పిన్|ಪಿನ್|പിൻ|പിന്\u200d", re.IGNORECASE)
SENTENCES = re.compile(r"((?<=[.!?।])(?<!\bno\.)\s+|\n+)", re.IGNORECASE)
# "My PIN? It is 4821." The answer stands in the next sentence, and has few words of its own.
FEW_WORDS = 3
SPELLED = "|".join(map(re.escape, sorted({*DIGITS, *TWICE}, key=len, reverse=True)))


def runs(digit: str, between: str, least: int) -> re.Pattern:
    return re.compile(rf"\+?{digit}(?:{between}{digit}){{{least - 1},}}", re.IGNORECASE)


# Written in digits, and said one digit at a time. The second is slow, so it is only for words with numbers in them.
WRITTEN = runs(r"\d", r"[\s().-]{0,2}", 10), runs(r"\d", r"[\s,.-]{0,2}", 4)
SAID = tuple(runs(rf"(?:\d|(?<!\w)(?:{SPELLED})(?!\w))", between, least) for between, least in ((r"[\s().-]{0,2}", 10), (r"[\s,.-]{0,2}", 4)))


def covered(text: str) -> str:
    """A long number is a phone number. Four digits or more are a PIN if a word for it stands in the same sentence."""
    is_said = sum(word.strip(",.।") in DIGITS for word in text.lower().split()) > 2
    phone, pin = SAID if is_said else WRITTEN
    text = phone.sub(DOTS, text)
    if not A_PIN.search(text):
        return text
    parts = SENTENCES.split(text)
    # Every second part is only the space between two sentences.
    about = [bool(A_PIN.search(part)) for part in parts]
    for at in range(0, len(parts), 2):
        rest = len(pin.sub("", parts[at]).strip(" .!?।").split())
        if about[at] or (at and about[at - 2] and rest <= FEW_WORDS) or (at + 2 < len(parts) and about[at + 2] and not rest):
            parts[at] = pin.sub(DOTS, parts[at])
    return "".join(parts)
