"""Whether a clock time was really said. A model makes "after noon" or "late" into an hour, and that hour then stands in the records."""

import re
from unicodedata import category, normalize

from app.amounts import HALVES, NUMBERS
from app.overtime import AND_A_HALF, names_hours
from app.site_words import ONE, plain_words

# Below this, "I came late" would count as well.
SURELY_NOW = 0.75
JUST_NOW_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that they have reached the site just now, or are leaving it right now, at this very moment? It is false "
    "if they came or left earlier, such as in the morning, after lunch or before the evening, and if they only say that they came late or left early.",
}
WHEN = {"came": "came to the site", "left": "left the site", "at": "waited for the vehicle, or at which that vehicle comes"}
HOUR_QUESTION = (
    "Does the worker name the hour on the clock at which they {when}, such as at nine, half past two, or noon as an hour? 'From seven to five' names both, the hour they came and the hour they left. It is false if they only "
    "name a part of the day, such as in the morning, after noon, after lunch or in the evening, if they only say late or early, if the hour is that "
    "of something else, and if a number counts something else, such as days, people, trips or by how many hours they were late."
)
ROUGHLY_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker tell only roughly when they came or left, such as after lunch, in the evening, late or early, and names no hour "
    "on the clock at all?",
}
# Right behind a number, or hanging on to it, these make it an hour of the clock and nothing else.
CLOCK = tuple("बजे बजकर बजने वाजता वाजले बाजे বাজে மணிக்கு గంటలకు గంటకు ಗಂಟೆಗೆ ਵਜੇ વાગ્યે વાગે മണിക്ക് baje bajay am pm clock".split())
ON_THE_HOUR = tuple("টায় টার ଟାରେ ଟାବେଳେ वाजता மணிக்கு గంటలకు ಗಂಟೆಗೆ".split())
HOURS = {word: number for word, number in NUMBERS.items() if number <= 24} | {word: int(number) for word, number in AND_A_HALF.items()}
# "ஒரு மணி" is one o'clock, and Telugu has a word of its own for it.
HOURS |= {word: 1 for word in ONE} | {"ఒంటిగంట": 1}
# Some letters can be written in two ways that look the same.
HOURS = {normalize("NFC", word): number for word, number in HOURS.items()}
# These stand in front of the hour, in Marathi in one word with it: "साडेआठ" is half past eight.
IN_FRONT = sorted({*HALVES, "सव्वा", "पावणे"} - set(HOURS), key=len, reverse=True)
# What hangs on to an hour: at eight, half past eight, eight o'clock.
ENDINGS = tuple("টা টো ଟା ला वाजता वाजल्या च्या மணி ക്ക് க்கு ரை కి కు ున్నర ింటి గంట ಕ್ಕೆ ೂವರೆ ಗಂಟೆ ര ുമണി മണി વાગ".split())
# A shorter word is also the beginning of other words, as "दो" is of "दोपहर". There one of these endings has to follow.
LONG_ENOUGH = 3
# "दोनों", "तीनों" and "दोन्ही" are all of them, and no hour.
ALL_OF_THEM = "ों", "्ही"


def stem(word: str) -> str:
    """Without the vowel at the end, which goes away where an ending follows: "எட்டு" and "எட்டரை"."""
    return word[:-1] if category(word[-1]).startswith("M") else word


STARTS = {start: number for word, number in HOURS.items() if not word.isascii() for start in (word, stem(word)) if len(start) > 1}


def begins_with(word: str, start: str) -> bool:
    ending = word[len(start) :]
    if not word.startswith(start) or ending.startswith(ALL_OF_THEM):
        return False
    return len(start) >= LONG_ENOUGH or not ending or ending.startswith(ENDINGS)


def hours_said(words: str) -> set[int]:
    """Every hour that these words can name, on a clock of 12 or 24 hours."""
    found = set()
    for word in plain_words(re.sub(r"(?<=\d)[:.](?=\d)", " ", normalize("NFC", words))):
        half = next((half for half in IN_FRONT if word.startswith(half) and word != half), "")
        rest = word.removeprefix(half)
        if digits := re.match(r"\d+", rest):
            number = int(digits[0])
            # 830 and 1730 are times too.
            found.add(number // 100 if 100 <= number < 2400 else number)
        found |= {HOURS[one] for one in (word, rest) if one in HOURS}
        found |= {number for start, number in STARTS.items() if begins_with(rest, start)}
    return found


def is_among(time: str, hours: set[int]) -> bool:
    """A quarter to nine is 8:45, so the next hour counts as well."""
    hour = re.match(r"\d+", time.strip())
    return bool(hour) and not {number % 12 for number in hours}.isdisjoint({int(hour[0]) % 12, (int(hour[0]) + 1) % 12})


def was_said(time: str, words: str) -> bool:
    """Whether a number in the words can be this hour. It can also count days or people."""
    return is_among(time, hours_said(words))


def surely_said(time: str, words: str) -> bool:
    """Whether this hour stands there as an hour of the clock, such as "nine o'clock" or 8:30. All else a model has to judge."""
    text = normalize("NFC", words)
    # "2.30 hours late" is a length of time.
    hours = set() if names_hours(text) else {int(hour) for hour in re.findall(r"(?<!\d)(\d{1,2})[:.]\d{2}(?!\d)", text)}
    spoken = plain_words(text)
    for word, behind in zip(spoken, [*spoken[1:], ""], strict=True):
        if word.endswith(ON_THE_HOUR) or behind == "o" or behind.startswith(CLOCK):
            hours |= hours_said(word)
    return is_among(time, hours)
