"""A worker takes out one part of what is noted, or only says that something is wrong. The named part goes and the rest
stays. In doubt the line asks, each time in other words."""

import re

from app import overtime
from app.amounts import numbers
from app.languages import ways
from app.noting import is_about_a_note
from app.putting_right import (
    BETWEEN,
    EXTRA_HOURS,
    GEAR,
    KEEP,
    THINGS,
    has,
    lets_it_stay,
    only_names,
    only_takes_out,
    parts_of,
    plain,
    spelled,
    takes_out,
    takes_out_everything,
    takes_out_something_else,
    things_in,
    what_goes,
)
from app.site_words import ME, NO, NOT_WANTED, made_of, plain_no, plain_words, plain_yes, refuses, starts_with_no, starts_with_yes
from app.sorting import as_waiting
from app.topics import SHORT_NAMES, AttendanceShape, short_names

# A shorter word in the name of a thing, such as an M in "8 mm", is in too many sentences.
A_NAME = 4
MOST_NAMED = 4
A_FEW = 3
# After "how many days of leave do you need?" these words alone are clear.
DO_NOT_WANT = {"नको", "வேண்டாம்", "వద్దు", "ಬೇಡ", "വേണ്ട", "nako", "vendam", "vaddu", "beda", "venda"}
# What is asked if the thing shall stay after all.
DETAIL = {"overtime": "bad_overtime", "advance": "ask_amount", "leave": "ask_leave_start"}


def tells_a_number(words: str) -> bool:
    return any(overtime.is_number(word) for word in plain(words).split()) or bool(numbers(words))


def without_the_leave(told: str) -> str:
    """"I do not want leave" is "I do not want it" here. In "no, I want leave" the no stands in front, and nothing is left out."""
    words = told.split()
    while words and (words[0] in ME or has(f" {words[0]} ", THINGS["leave"])):
        words.pop(0)
    while words and (words[-1] in ME or has(f" {words[-1]} ", THINGS["leave"])):
        words.pop()
    return " ".join(words)


def is_not_to_go(told: str) -> bool:
    """"Do not remove it" has the word for removing in it too. In "no, not wanted" the no is there twice."""
    words = told.split()
    pairs = ((words[0], words[1:]), (words[-1], words[:-1])) if len(words) > 1 and told not in NOT_WANTED else ()
    return any(no in NO and " ".join(rest) in NOT_WANTED and not NO & {*rest} for no, rest in pairs)


def is_unwanted(said: str) -> bool:
    """"No, I do not want it", and nothing else beside it. "No, I want it" has the same words, and only the comma tells them apart."""
    parts = [plain(part) for part in re.split(r"[,.;!?।]", said) if part.strip()]
    wanted_not = [
        part for part in parts
        if not (lets_it_stay(part) or is_not_to_go(without_the_leave(part))) and (made_of(part, NOT_WANTED)[0] or made_of(without_the_leave(part), NOT_WANTED | DO_NOT_WANT)[0])
    ]
    return bool(wanted_not) and all(part in wanted_not or only_takes_out(part) or plain_no(part) for part in parts)


class TakingOut:
    """The part of a conversation that takes one thing out by its name."""

    def names_of(self, note: dict) -> list[str]:
        """What a thing that was asked for is called, in any language or in the words of the worker."""
        from app.missing import THINGS as GOODS

        read, item = note.get("read") or {}, note["fields"].get("item", "")
        said = " ".join(plain_words(f"{read.get('name_said', '')} {item}"))
        gear = [word for name, words in GEAR.items() if name in item.lower() for word in words]
        goods = [f" {spelled(start.rstrip('='))}" for start in GOODS.get(item, ())]
        return [*(f" {word}" for word in plain(said).split() if len(word) >= A_NAME), *gear, *goods]

    def names(self) -> dict[str, list[str]]:
        """What each note can be called. Beside a day with overtime, "those two extra hours" are the overtime."""
        things = {note["id"]: self.names_of(note) for note in self.call.noted if note["topic"] in ("tools", "material")}
        attendance = self.day_noted()
        hours = EXTRA_HOURS if attendance and attendance["fields"]["overtime_minutes"] and overtime.names_hours(self.turn.said) else []
        return THINGS | things | {"overtime": [*THINGS["overtime"], *hours]}

    def names_the_overtime(self) -> bool:
        named = things_in(plain(self.turn.said), self.names())
        return "overtime" in named and "attendance" not in named

    def what_goes(self) -> tuple[list[dict], list[dict], bool]:
        """The notes that go and those that shall stay, by their names, and whether the overtime goes."""
        if takes_out_everything(self.turn.said) and not self.has_wishes():
            # A danger that was told stays with the manager.
            return [note for note in self.call.noted if note["topic"] != "safety"], [], False
        gone, stays = what_goes(self.turn.said, self.names())
        attendance, last = self.day_noted(), overtime.last_told(self.turn.said)
        no_more = last == overtime.NO_MORE or ("overtime" in gone and not last)
        go, stay = ([note for note in self.call.noted if {note["id"], note["topic"]} & things] for things in (gone, stays))
        if "overtime" in stays and attendance and not (no_more or last or attendance in go):
            stay.append(attendance)
        return go, stay, no_more and bool(attendance) and attendance not in go

    def is_about_something_else(self) -> bool:
        return takes_out_something_else(self.turn.said, self.names())

    def day_noted(self) -> dict | None:
        return next((note for note in reversed(self.call.noted) if note["topic"] == "attendance"), None)

    def put_right(self, answers: dict) -> str | None:
        """What plain code is sure about. Nothing, if the words name nothing that is noted."""
        if not self.call.noted or self.turn.alerted or self.call.danger:
            return None
        gone, stays, no_more = self.what_goes()
        if not (gone or stays or no_more) or (not (gone or no_more) and tells_a_number(self.turn.said)):
            return None
        self.call.state, self.call.draft, self.call.misses = "listening", None, 0
        noted = [note["topic"] for note in self.call.noted]
        others = self.told_beside(answers, noted)
        # A day that is taken out is no day off, and "I went home at six" is why there was no overtime.
        named = things_in(plain(self.turn.said))
        others = [topic for topic in others if topic not in ("leave", "times") or topic in named]
        self.told_again = True
        self.take_out(gone)
        if no_more or not gone:
            chosen = self.day_noted() if no_more else stays[-1]
            self.no_more = no_more
            if no_more and self.change(chosen, tells_more=True):
                self.clear()
            # What is noted now is said, also if it stays as it was.
            self.changed = self.changed or (stays if not no_more else [self.day_noted() or chosen])
        for note in self.changed_beside(gone):
            self.change(note, tells_more=True)
        if others or self.trouble:
            self.take_new_things(others, answers, (*noted, "cancel"))
        return self.go_through()

    def changed_beside(self, gone: list[dict]) -> list[dict]:
        """"No helmets, and twenty bags of cement, not ten": the goods that stay, named with a number of their own."""
        names = {note["id"]: self.names_of(note) for note in self.call.noted if note["topic"] in ("tools", "material") and note not in gone}
        told = [text for text in parts_of(self.turn.said) if tells_a_number(text) and not takes_out(text)]
        return [note for note in self.call.noted if note["id"] in names and any(has(text, names[note["id"]]) for text in told)][:1]

    def put_right_beside(self, draft: dict, answers: dict, tries: int) -> str | None:
        """The same while a question about something else is open. That question comes again after it."""
        is_noted, waiting = is_about_a_note(self.call), self.call.waiting
        if not is_noted:
            self.call.waiting = [*waiting, as_waiting(draft, tries)]
        text = self.put_right(answers)
        if text is None:
            self.call.waiting = waiting
        return text

    def without_the_overtime(self, parts: list) -> list:
        """"Two hours of overtime, no, no overtime" is one day of work, and nothing to cancel or to tell the manager."""
        if overtime.last_told(self.turn.said) != overtime.NO_MORE or not (self.day_noted() or any(part.topic == "attendance" for part in parts)):
            return parts
        return [
            part for part in parts
            if part.topic in ("attendance", "safety") or overtime.last_told(part.words) != overtime.NO_MORE or things_in(plain(part.words)) != {"overtime"}
        ]

    # Only that something is wrong

    def things_noted(self) -> list[str]:
        """Short names of what could be wrong. Nothing, if there is no short name for one of them."""
        if any(note["topic"] not in SHORT_NAMES for note in self.call.noted):
            return []
        return [self.say(key) for key in short_names(self.call.noted)]

    def ask_what_to_change(self) -> str:
        """The first time with the things to choose from."""
        things = self.things_noted()
        asked = self.once("which_to_change", things=self.say("or").join(things)) if 1 < len(things) <= MOST_NAMED else ""
        return asked or self.once("what_to_change")

    def hear_what_is_wrong(self) -> str:
        """"The overtime", and nothing told about it. The line offers to take it out."""
        thing = (only_names(self.turn.said) or ("attendance" if self.says_the_day() else "")) if self.asks_what_is_wrong else ""
        topic = "attendance" if thing == "overtime" else thing
        note = next((note for note in reversed(self.call.noted) if note["topic"] == topic), None)
        if note is None:
            return ""
        if thing == "attendance":
            return self.ask_the_detail(note, "ask_part")
        if thing == "overtime" and not note["fields"]["overtime_minutes"]:
            return self.ask_the_detail(note, "bad_overtime")
        return self.ask_how_long(note) if thing == "leave" and note.get("read") else self.offer_to_take_out(thing, note)

    def says_the_day(self) -> bool:
        """The short name that the question offered. In another place "the day" could be any day."""
        said, day = (set(plain(words).split()) for words in (self.turn.said, self.say("the_day").removeprefix("the ")))
        return day <= said and said - day <= set(BETWEEN)

    def ask_the_detail(self, note: dict, key: str) -> str:
        question = self.question(key)
        self.call.draft = {key: note[key] for key in ("id", "of", "topic", "said", "danger", "about")} | {
            "fields": {}, "source": note.get("source", self.source), "read_back": question,
        }
        self.call.state = "clarifying"
        return question

    def ask_how_long(self, note: dict) -> str:
        """The leave stays as it is noted until the answer is known. Its first day needs no second word."""
        question = self.ask_the_detail(note, "ask_leave_length")
        # A day alone answers "until which day?" with the last one, and "how many days?" with another day.
        until = {"last_day": "not_said", "last_date": 0, "last_month": 0, "number_of_days": 0} if question == ways(self.call.language, "ask_leave_length")[-1] else {}
        self.call.draft = self.call.draft | {"read": note["read"] | until}
        return question

    def leave_in_question(self) -> dict | None:
        """The leave that is noted and that the open question is about."""
        draft = self.call.draft
        return next((note for note in self.call.noted if draft["topic"] == "leave" and note["id"] == draft["id"]), None)

    def hear_if_the_leave_goes(self) -> str:
        """"Take it out" or "let it be" as the answer to how many days the noted leave has."""
        noted, told = self.leave_in_question(), plain(self.turn.said)
        rest = without_the_leave(told)
        # "Let it be two days" is neither of them.
        names_nothing = only_takes_out(rest)
        goes = is_unwanted(self.turn.said) or (names_nothing and takes_out(told))
        stays = not goes and (refuses(rest) or (names_nothing and (lets_it_stay(told) or has(told, KEEP))))
        if noted is None or not (goes or stays):
            return ""
        self.clear()
        if goes:
            self.take_out([noted])
        else:
            self.changed = [noted]
        return self.go_through()

    def offer_to_take_out(self, thing: str, note: dict) -> str:
        """The question that a yes or a no can answer, when the detail itself was not understood."""
        question = self.once("take_out_it", thing=self.say(f"the_{thing}"))
        if not question:
            return self.ask_the_detail(note, DETAIL[thing])
        self.call.draft = {key: value for key, value in note.items() if key not in ("fields", "shown")} | {"offers": thing, "fields": {}, "read_back": question}
        self.call.state = "clarifying"
        return question

    def hear_if_taken_out(self) -> str:
        """The answer to "shall I take it out?". Nothing, if it is neither a yes nor a no: then it is heard like any other detail."""
        said, draft = self.turn.said, self.call.draft
        thing = draft["offers"]
        self.call.draft = {key: value for key, value in draft.items() if key != "offers"}
        noted = next((note for note in self.call.noted if note["id"] == draft["id"]), None)
        told, last = plain(said), overtime.last_told(said) if thing == "overtime" else ""
        only_a_no = (plain_no(said) and not refuses(said)) or (starts_with_no(said) and len(said.split()) == 1)
        if isinstance(last, float) or (starts_with_yes(said) and not plain_yes(said) and not takes_out(told)):
            # "Yes, I did two hours."
            return ""
        if only_a_no or lets_it_stay(told) or has(told, KEEP):
            if noted and (thing == "leave" or not only_a_no):
                self.clear()
                self.changed = [noted]
                return self.go_through()
            return self.ask_the_detail(draft, DETAIL[thing])
        there_was_none = last == overtime.NO_MORE or (thing == "overtime" and len(told.split()) <= A_FEW and overtime.says_none(said))
        is_refused = is_unwanted(said) if thing == "leave" else refuses(said)
        if not (plain_yes(said) or is_refused or takes_out(told) or there_was_none):
            return ""
        self.told_again = True
        if thing != "overtime":
            self.clear()
            self.take_out([noted] if noted else [])
            return self.go_through()
        self.take_out_overtime_of(draft, noted)
        return self.go_through() if self.call.state == "listening" else self.call.draft["read_back"]

    def only_drops_the_overtime(self) -> bool:
        """"Cancel it" as the answer to how many hours it was. The day of work was told all the same."""
        draft, said = self.call.draft, plain(self.turn.said)
        about = (draft.get("read") or {}).get("overtime_said") or any(map(overtime.is_named, draft["said"]))
        return draft["topic"] == "attendance" and bool(about) and takes_out(said) and only_takes_out(said)

    def take_out_overtime_of(self, draft: dict, noted: dict | None) -> None:
        """The day of work stays, also if it was not noted yet because only its hours were open."""
        self.no_more = True
        read = {key: value for key, value in (draft.get("read") or {}).items() if key in AttendanceShape.model_fields}
        told = {"day": "today", "part": "not_said"} | read | {"overtime_said": True, "overtime_hours": 0, "overtime_minutes": 0, "overtime_later": False}
        asked = self.fill_shape("attendance", AttendanceShape(**told), draft["said"], draft["id"], draft["danger"], draft["about"])
        if asked:
            self.call.draft = self.call.draft | {"read_back": asked}
        elif noted:
            self.changed, self.new = [*self.changed, *(note for note in self.new if note not in self.changed)], []
