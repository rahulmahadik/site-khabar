"""Every language is one file in words/languages. Adding a file adds the language."""

import tomllib
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from unicodedata import name as letter_name

from app.config import SITE_TIMEZONE
from app.topics import WORDS

DEFAULT = HINDI = "hi-IN"
ENGLISH = "en-IN"
SCRIPTS = {
    "LATIN": ENGLISH, "DEVANAGARI": HINDI, "BENGALI": "bn-IN", "GUJARATI": "gu-IN", "ORIYA": "od-IN",
    "TAMIL": "ta-IN", "TELUGU": "te-IN", "KANNADA": "kn-IN",
    "GURMUKHI": "pa-IN", "MALAYALAM": "ml-IN",
}
FILES = Path(__file__).resolve().parent / "words" / "languages"
LANGUAGES = {file.stem: tomllib.loads(file.read_text("utf-8")) for file in sorted(FILES.glob("*.toml"))}

NAMES = {code: language["name"] for code, language in LANGUAGES.items()}
VOICES = {code: language["voice"] for code, language in LANGUAGES.items()}


def names_a_danger(said: str) -> bool:
    """A plain word check in every language at once, for when Sarvam cannot sort a sentence."""
    words = [*WORDS["danger_words"], *(word for language in LANGUAGES.values() for word in language["danger_words"])]
    return any(word in said.lower() for word in words)


def language_of(text: str, spoken: str = "") -> str:
    """Told from the letters. English words inside a Hindi sentence do not make it English."""
    scripts = Counter(letter_name(letter, "").split(" ")[0] for letter in text if letter.isalpha())
    del scripts["LATIN"]
    script = scripts.most_common(1)[0][0] if scripts else "LATIN"
    # Marathi and Hindi share their letters.
    return spoken if script == "DEVANAGARI" and spoken == "mr-IN" else SCRIPTS.get(script, ENGLISH)


def from_dictate(code: str | None) -> str | None:
    """Dictate calls Odia or-IN. Every other Sarvam product used here calls it od-IN."""
    return "od-IN" if code == "or-IN" else code


def spoken_now(code: str | None, words: str, before: str) -> str:
    """A word or two of English, such as ok, is heard in every language and changes nothing."""
    is_a_word = code == ENGLISH and len(words.split()) < 3
    return before if is_a_word else supported(code)


def supported(code: str | None) -> str:
    return code if code in LANGUAGES else DEFAULT


def ways(language: str, key: str) -> list[str]:
    """Every wording of a line. Most lines have one."""
    lines = LANGUAGES[language]["say"][key]
    return [lines] if isinstance(lines, str) else lines


def say(language: str, key: str, **values) -> str:
    return ways(language, key)[0].format(**values)


def hello(language: str, now: datetime, name: str = "") -> str:
    """By the clock of the site. Late at night there is only a hello, because good night is a goodbye."""
    hour = now.astimezone(SITE_TIMEZONE).hour
    part = "_morning" if 4 <= hour < 12 else "_afternoon" if 12 <= hour < 16 else "_evening" if 16 <= hour < 21 else ""
    who = say(language, "to_name", name=name) if name else ""
    return f"{say(language, f'hello{part}', who=who)} {say(language, 'welcome')}"


def say_date(language: str, day: date) -> str:
    """Where an ending follows the number, as in Kannada, the month comes first, so the two can be one word."""
    words = LANGUAGES[language]
    return words.get("date", "{day} {month}").format(day=day.day, month=words["months"].split()[day.month - 1])


def with_day(language: str, what: str, day: date | None) -> str:
    return f"{what}, {say_date(language, day)}" if day else what


def say_time(language: str, minutes: int) -> str:
    """With the part of the day, so eight in the morning never sounds like eight at night."""
    hour, minute = divmod(minutes % (24 * 60), 60)
    part = "morning" if 4 <= hour < 12 else "afternoon" if 12 <= hour < 16 else "evening" if 16 <= hour < 20 else "night"
    return say(language, part, time=f"{hour % 12 or 12}" + (f":{minute:02d}" if minute else ""))


def say_overtime(language: str, minutes: int) -> str:
    if not minutes:
        return say(language, "no_overtime")
    parts = []
    for key, count in zip(("hours", "minutes"), divmod(minutes, 60), strict=True):
        if count:
            one = language == ENGLISH and count == 1
            parts.append(say(language, key, n=count).removesuffix("s" if one else ""))
    return say(language, "overtime", time=" ".join(parts))
