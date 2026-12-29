"""What a call in the demo says, for a visitor who does not read the language of the worker they play.

Every line of the agent is written in all languages, so a reply is put together again from the same lines in the other
language. If any part is not known for certain, there is no meaning at all. Nothing is translated and no model is asked.
"""

import re
from collections.abc import Callable
from datetime import date, timedelta
from functools import lru_cache

from fastapi import Request
from sqlmodel import Session, select

from app.danger_talk import words_asked
from app.hindi import PHRASES
from app.languages import ENGLISH, HINDI, LANGUAGES, language_of, say, say_date, say_overtime, say_time, ways
from app.models import Alert, Answer, Call, Emergency, Notice, PlanLine, Translation, Turn, Worker
from app.own_records import as_sentence
from app.samples import READY, plain
from app.site_words import inside_a_sentence, to_you
from app.topics import SHORT_NAMES

NUMBERS = {"amount", "earned", "balance", "days", "n"}
DAYS = {"day", "start", "end"}
THINGS = {"about", "list", "old", "new", "item", "said", "summary", "work", "words", "alert"}
NAMES = {"who", "name"}
CHOICES = {"thing", "things"}
KNOWN_SLOTS = NUMBERS | DAYS | THINGS | NAMES | CHOICES | {"part", "overtime", "pay_day", "notice"}
# What a note is called inside a line.
ABOUT = ("about_today", "about_attendance", "about_advance", "about_leave", "about_leave_day", "about_wages", "about_message", "about_cancel", "in_place_of", "task_done")
# These end with what fills them, and are whole sentences all the same.
OPEN_ENDED = ("back_question", "wages", "wages_unknown", "person_known")


@lru_cache
def patterns(language: str) -> list[tuple[str, re.Pattern, str, int]]:
    """Every line as what it begins with, a pattern, its key and which wording it is."""
    found = []
    for key in LANGUAGES[language]["say"]:
        for at, line in enumerate(ways(language, key)):
            parts = re.split(r"\{(\w+)\}", line.strip())
            if not set(parts[1::2]) <= KNOWN_SLOTS or len(set(parts[1::2])) < len(parts[1::2]):
                continue
            pattern = "".join(re.escape(part) if place % 2 == 0 else f"(?P<{part}>.*?)" for place, part in enumerate(parts))
            found.append((parts[0], re.compile(pattern, re.DOTALL), key, at))
    return found


@lru_cache
def sentences(language: str) -> list[tuple[str, re.Pattern, str, int]]:
    whole = [one for one in patterns(language) if one[2] in OPEN_ENDED or ways(language, one[2])[one[3]].strip()[-1] in ".।?!"]
    return sorted(whole, key=lambda one: len(one[1].pattern), reverse=True)


@lru_cache
def spoken_days(language: str) -> dict[str, date]:
    first = date(2024, 1, 1)
    return {say_date(language, day): day for day in (first + timedelta(days=ahead) for ahead in range(366))}


@lru_cache
def spoken_overtime(language: str) -> dict[str, int]:
    return {say_overtime(language, minutes): minutes for minutes in range(24 * 60)}


@lru_cache
def spoken_times(language: str) -> dict[str, int]:
    return {say(language, key, time=say_time(language, minutes)): (key, minutes) for key in ("came_at", "left_at") for minutes in range(24 * 60)}


def line_in(language: str, spoken: str, key: str, at: int) -> str:
    """The same wording where both languages have as many."""
    lines = ways(language, key)
    return lines[at] if len(lines) == len(ways(spoken, key)) else lines[0]


class Meaning:
    """The replies of one call in the language of the visitor. `known` holds words of the site that are saved in both
    languages, and `quoted` the caller's own words about a danger."""

    def __init__(self, spoken: str, wanted: str, name: str = "", known: dict[str, str] | None = None, quoted: dict[str, str] | None = None):
        self.spoken, self.wanted, self.name = spoken, wanted, name
        self.known, self.quoted = known or {}, quoted or {}

    def of(self, reply: str) -> str:
        told = self.sentences_of(reply.strip(), {})
        # Only English says "1 day" and "2 days".
        return (told or "").replace(" 1 days ", " 1 day ")

    def sentences_of(self, text: str, tried: dict[str, str | None]) -> str | None:
        """All of the text or nothing. A stop can also stand inside a sentence, so every end is tried."""
        if not text:
            return ""
        if text not in tried:
            tried[text] = next(self.readings(text, tried), None)
        return tried[text]

    def readings(self, text: str, tried: dict):
        for at, okay in enumerate(ways(self.spoken, "okay")):
            if text.startswith(f"{okay}, ") and (rest := self.sentences_of(as_sentence(text[len(okay) + 2 :]), tried)):
                yield f"{line_in(self.wanted, self.spoken, 'okay', at)}, {inside_a_sentence(rest)}"
        ends = [space.start() for space in re.finditer(r"\s+|$", text)]
        for begins, pattern, key, at in sentences(self.spoken):
            if not text.startswith(begins):
                continue
            for end in ends:
                if (found := pattern.fullmatch(text, 0, end)) and (line := self.filled(key, at, found.groupdict())):
                    if (rest := self.sentences_of(text[end:].strip(), tried)) is not None:
                        yield f"{line} {rest}".strip()
        # A record or an announcement is a sentence of its own.
        for end in ends:
            if text[:end].endswith((".", "।")) and (thing := self.begins(text[: end - 1])):
                if (rest := self.sentences_of(text[end:].strip(), tried)) is not None:
                    yield f"{as_sentence(thing)}. {rest}".strip()
        # What was read back to a visitor is kept as a whole.
        if whole := self.known.get(plain(text)):
            yield whole

    def begins(self, text: str) -> str | None:
        """English writes the first letter large where a note begins a sentence."""
        return self.thing(text) or self.thing(text[:1].lower() + text[1:])

    def filled(self, key: str, at: int, slots: dict[str, str]) -> str:
        """A line with everything that fills it, or nothing."""
        told = {}
        for slot, value in slots.items():
            if (inside := self.slot(slot, value)) is None:
                return ""
            told[slot] = inside
        if self.wanted == ENGLISH and key in ("ask_danger", "ask_danger_again"):
            told["said"] = as_sentence(told["said"])
        return line_in(self.wanted, self.spoken, key, at).strip().format(**told).strip()

    def slot(self, slot: str, value: str) -> str | None:
        if slot in NUMBERS:
            return value if re.fullmatch(r"\d+(\.\d+)?", value) else None
        if slot in DAYS:
            day = spoken_days(self.spoken).get(value)
            return say_date(self.wanted, day) if day else None
        if slot in CHOICES:
            return self.choices(value)
        if slot in NAMES:
            return self.who(slot, value)
        if slot == "part":
            part = next((part for part in ("full", "half") if say(self.spoken, part) == value), "")
            return say(self.wanted, part) if part else None
        if slot == "overtime":
            minutes = spoken_overtime(self.spoken).get(value)
            return None if minutes is None else say_overtime(self.wanted, minutes)
        if slot in ("pay_day", "notice"):
            return self.sentences_of(value.strip(), {})
        things = [self.thing(one) for one in value.split("; ")]
        return "; ".join(things) if all(things) else self.quoted.get(plain(value))

    def choices(self, value: str) -> str | None:
        """Such as "the day or the overtime"."""
        keys = {say(self.spoken, key): key for names in SHORT_NAMES.values() for key in names}
        named = [keys.get(name) for name in value.split(say(self.spoken, "or"))]
        return say(self.wanted, "or").join(say(self.wanted, key) for key in named) if all(named) else None

    def who(self, slot: str, value: str) -> str | None:
        if not value.strip():
            return "" if slot == "who" else None
        if slot == "name":
            return value if value == self.name else self.known.get(plain(value))
        # The space before the name is gone where the name begins the reply.
        is_them = self.name and value.strip() == say(self.spoken, "to_name", name=self.name).strip()
        there = say(self.wanted, "to_name", name=self.name)
        return (there if value[0] == " " else there.strip()) if is_them else None

    def thing(self, text: str) -> str | None:
        """What was noted, asked for or said."""
        text = text.strip(" .।")
        words = plain(text)
        if written := self.known.get(words):
            # Here "I" is the manager and not the worker, so it stays as it was written.
            return written.strip(" .।")
        ready = next((texts.get(self.wanted) for texts in both_ways(words) if texts.get(self.wanted)), "")
        if not ready and self.spoken == ENGLISH and self.wanted == HINDI:
            # A tool or a material by its name in the console.
            ready = PHRASES.get(text, "")
        if ready:
            return inside_a_sentence(to_you(ready.strip(" .।"))) if self.wanted == ENGLISH else ready.strip(" .।")
        times = [spoken_times(self.spoken).get(part) for part in text.split(", ")]
        if all(times):
            return ", ".join(say(self.wanted, key, time=say_time(self.wanted, minutes)) for key, minutes in times)
        for _begins, pattern, key, at in patterns(self.spoken):
            if key in ABOUT and (found := pattern.fullmatch(text)) and (line := self.filled(key, at, found.groupdict())):
                return line
        return self.with_more(text)

    def with_more(self, text: str) -> str | None:
        """A note with more beside it: the overtime, how many, or the day."""
        first, _, last = text.rpartition(", ")
        behind = last if last.isdecimal() else self.slot("overtime", last) or self.slot("day", last)
        if first and behind and (thing := self.thing(first)):
            return f"{thing}, {behind}"
        day, _, part = text.partition(": ")
        if part and (date_told := self.slot("day", day)) and (told := self.slot("part", part.partition(", ")[0])):
            extra = part.partition(", ")[2]
            overtime = self.slot("overtime", extra) if extra else ""
            return None if overtime is None else ", ".join(filter(None, [f"{date_told}: {told}", overtime]))
        return None


@lru_cache
def as_the_agent_says_them() -> dict[str, dict[str, str]]:
    """The agent says "you need" where the worker said "I need"."""
    return {plain(to_you(texts[ENGLISH])): texts for texts in READY.values() if ENGLISH in texts}


def both_ways(words: str) -> list[dict[str, str]]:
    return [texts for texts in (READY.get(words), as_the_agent_says_them().get(words)) if texts]


def kept_in_both(session: Session, worker: Worker | None, spoken: str, wanted: str) -> dict[str, str]:
    """Announcements, tasks and the manager's own words are saved as they were written and as the worker hears them."""
    known = {}
    for texts in [*session.exec(select(Notice.texts)), *session.exec(select(Emergency.texts))]:
        if spoken in texts and wanted in texts:
            known[plain(texts[spoken])] = texts[wanted]
    if worker is None:
        return known
    tasks = session.exec(select(PlanLine.spoken, PlanLine.text).where(PlanLine.worker_id == worker.id)).all()
    answers = session.exec(select(Answer.spoken, Answer.words).where(Answer.worker_id == worker.id, Answer.words != "")).all()
    for told, written in [*tasks, *answers]:
        kept = session.get(Translation, (written, wanted))
        same = written if language_of(written) == wanted else kept.text if kept else PHRASES.get(written) if wanted == HINDI else ""
        if same:
            known[plain(told or written)] = same
    return known


def noted_in(session: Session, call: Call) -> dict[str, str]:
    """The notes of this call in English, as they stand in the records."""
    records = session.exec(select(Turn.record).where(Turn.call_id == call.id, Turn.done)).all()
    return {plain(said): english for record in records for said, english in ((record or {}).get("meant") or {}).items()}


def name_of_the_visitor(call: Call) -> dict[str, str]:
    guest = call.guest or {}
    return {plain(guest["name"]): guest["name_en"]} if guest.get("name") and guest.get("name_en") else {}


def dangers_of(session: Session, call: Call, wanted: str) -> dict[str, str]:
    """Nobody shall say yes to a danger without knowing what is asked. The words are those of the caller."""
    quoted = {}
    for said in session.exec(select(Alert.said).where(Alert.call_id == call.id)):
        told = said.split(" / ")
        # More about the danger can have come after the first question.
        for so_far in (" / ".join(told[:many]) for many in range(1, len(told) + 1)):
            asked = words_asked(so_far)
            kept = session.get(Translation, (so_far, wanted))
            meant = asked if language_of(asked) == wanted else words_asked(kept.text) if kept else f"“{asked}”"
            quoted |= {plain(asked): meant, plain(to_you(asked)): meant}
    return quoted


def meaning_in(request: Request, session: Session, call: Call) -> Callable[[str, bool], str]:
    """For the pages of the call: what a reply or a ready sentence means. Always nothing outside of the demo."""
    wanted = request.state.reader.language
    if not request.app.state.demo:
        return lambda text, own=False: ""
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    found = {}

    def meaning(text: str, own: bool = False) -> str:
        spoken = language_of(text, call.language)
        if spoken == wanted:
            return ""
        if own:
            return READY.get(plain(text), {}).get(wanted) or as_sentence(in_the_call(spoken).thing(text) or "")
        return in_the_call(spoken).of(text)

    def in_the_call(spoken: str) -> Meaning:
        if spoken not in found:
            known = (noted_in(session, call) | name_of_the_visitor(call) if wanted == ENGLISH else {}) | kept_in_both(session, worker, spoken, wanted)
            found[spoken] = Meaning(spoken, wanted, worker.name if worker else "", known, dangers_of(session, call, wanted))
        return found[spoken]

    return meaning
