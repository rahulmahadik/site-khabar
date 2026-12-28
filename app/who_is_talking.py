"""Who is talking: the welcome, the PIN on another phone, a new worker, and a report for a coworker."""

from contextlib import suppress

from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app import callers, identity, pins, records
from app import parts as parts_of
from app.about_line import SAFETY_QUESTION, TOUR_QUESTION
from app.from_outside import are_alike
from app.greeting import ask_if_safe
from app.languages import names_a_danger, supported
from app.models import Alert, Turn, Worker
from app.notices import news_for
from app.noting import LIKELY, MAX_MISSES, SURE, UNCLEAR_TWICE, id_after, in_own_words
from app.site_words import (
    is_about_another,
    is_about_both,
    is_about_me,
    leaves_open_whose,
    nothing_more,
    only_a_filler,
    plain_no,
    plain_yes,
)
from app.spoken_numbers import digit_runs, one_by_one, spoken_id
from app.topics import IN_WORDS, TOPICS, IdentityShape, instructions

# "For Suresh Kumar" and no longer.
A_NAME = 4

CANCEL_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker want to cancel instead of answering the question?",
}


def without_digits(said: str) -> str:
    return " ".join(word for word in said.split() if not digit_runs(word))


class WhoIsTalking:
    """The part of a conversation that settles who the caller is, and whose report it is."""

    # What the caller told together with the ID, before anybody asked for it.
    told_pin = ""

    def now_talking_to(self, worker: Worker) -> str:
        self.stop_tour()
        self.worker, self.call.worker_id = worker, worker.id
        self.settled = "identified"
        told = callers.now_known(self.session, self.call)
        if self.call.source == "phone" and not self.call.switched_language:
            self.call.language = supported(worker.language)
        self.clear()
        if told:
            self.ask_about(told)
        if worker.phone == self.call.phone:
            return ("" if told else ask_if_safe(self.session, self.call, worker)) or self.welcome("")
        if not pins.in_use(self.session, worker):
            return self.welcome(self.say("other_phone") + " ")
        self.told_pin = pins.told_with(". ".join([*self.guest["said"], self.turn.said]), worker)
        if self.told_pin:
            self.forget_pin(self.told_pin)
        if pins.is_locked(worker, self.now):
            return self.go_on_without_pin("pin_locked")
        self.call.state = "pin"
        return f"{self.say('person_known', name=worker.name, notice='').strip()} {self.say('ask_pin')}"

    def is_someone_else(self) -> str:
        """The name was wrong. Someone who was only just signed up under it is taken off the list again."""
        wrong = self.worker
        self.worker, self.call.worker_id, self.call.pin_was_right = None, None, False
        self.call.state, self.call.draft, self.call.misses, self.call.guest = "identity", None, 0, None
        if wrong.number is None and not wrong.verified and wrong.phone == self.call.phone:
            # Someone who has called before stays on it.
            with suppress(IntegrityError), self.session.begin_nested():
                self.session.delete(wrong)
        return self.say("ask_identity")

    @property
    def may_be_someone_else(self) -> bool:
        return self.worker is not None and not self.call.noted and (self.worker.phone != self.call.phone or not self.worker.verified)

    def hear_pin(self) -> str:
        """Code compares the digits. They are never sent on to a model or kept with the words."""
        given = "".join(digit_runs(self.turn.said))
        words = without_digits(self.turn.said)
        self.turn.said = words or "•" * pins.LENGTH
        if words and (not given or names_a_danger(words)):
            self.hear_safety_first()
        if self.call.danger:
            return ""
        if self.turn.alerted:
            return self.go_on_without_pin()
        if len(given) == pins.LENGTH:
            return self.check_pin(given)
        self.call.misses += 1
        return self.go_on_without_pin() if self.call.misses >= MAX_MISSES else self.say("ask_pin")

    def check_pin(self, given: str) -> str:
        if pins.is_right(self.session, self.worker, given, self.now):
            self.call.pin_was_right = True
            self.forget_pin(given)
            self.clear()
            return self.welcome(self.say("pin_right") + " ")
        if pins.is_locked(self.worker, self.now):
            return self.go_on_without_pin("pin_locked")
        return self.say("pin_wrong")

    def forget_pin(self, pin: str) -> None:
        """They may have said it together with the ID, before anybody asked for it."""

        def left_out(words: str) -> str:
            return pins.left_out(words, pin, self.worker.number)

        self.remember(said=[words for words in (left_out(said) for said in self.guest["said"]) if words])
        self.call.before = None
        for turn in self.session.exec(select(Turn).where(Turn.call_id == self.call.id)):
            if (said := left_out(turn.said)) != turn.said:
                turn.said = said or "•" * pins.LENGTH
            turn.reply = left_out(turn.reply)
        for alert in self.session.exec(select(Alert).where(Alert.call_id == self.call.id)):
            alert.said = left_out(alert.said)
        if self.call.danger:
            self.call.danger = self.call.danger | {"said": left_out(self.call.danger["said"])}

    def go_on_without_pin(self, *reason: str) -> str:
        self.clear()
        return self.welcome("".join(f"{self.say(key)} " for key in (*reason, "other_phone")))

    def welcome(self, notice: str) -> str:
        notice += news_for(self.session, self.call, self.worker, self.today)
        self.answers.append(self.say("person_known", name=self.worker.name, notice=notice).strip())
        return self.go_on()

    def go_on(self) -> str:
        """The phone agent goes on by itself, because it may already have heard the report."""
        if earlier := self.guest["said"]:
            self.remember(said=[])
            self.take_up(earlier)
        if self.call.danger or self.call.waiting:
            hello, self.answers, self.settled = self.answers, [], ""
            noted = self.go_through()
            return " ".join([*hello, noted]) if noted else ""
        return " ".join([*self.answers, *([] if self.call.source == "phone" else [self.say("ask_topic")])])

    def gave_their_name(self) -> bool:
        """A name that is not the one of the worker behind the ID may never have been said."""
        return are_alike(parts_of.words_of(f"{self.guest['name']} {self.guest['name_en']}"), parts_of.words_of(self.worker.name))

    def sign_up(self, name: str, site: str) -> str:
        self.worker = Worker(name=name, stated_site=site, phone=self.call.phone, language=self.call.language, verified=False)
        self.session.add(self.worker)
        self.session.flush()
        self.call.worker_id = self.worker.id
        self.clear()
        self.settled = "identified"
        self.turn.record = {"topic": "identity", "shown": {"Name": name, "Site": site}}
        self.answers.append(self.say("identity_saved", name=name))
        return self.go_on()

    def hear_message(self) -> str:
        """The caller could not be made out, so the words are kept for a supervisor."""
        if nothing_more(self.turn.said) or plain_no(self.turn.said):
            return self.finish()
        if started := self.start_if_they_try():
            return started
        answers = self.sort({"safety": SAFETY_QUESTION, "tour": TOUR_QUESTION}, self.say("ask_message"))
        if answers and answers["tour"] >= LIKELY and not self.turn.alerted and not self.guest["why"]:
            return self.tell_and_start()
        return self.keep_message(self.so_far() or [self.turn.said])

    def keep_message(self, said: list[str], english: str = "") -> str:
        self.hold_message(said, english)
        self.remember(said=[], saved=True)
        self.call.draft, self.call.state = None, "identity" if self.call.source == "phone" else "ended"
        self.settled = "saved"
        return f"{self.say('noted')} {self.say('goodbye', who='')}"

    def hold_message(self, said: list[str], english: str = "") -> None:
        note = in_own_words(id_after({"id": self.call.id}, " / ".join(said)), said)
        note["fields"]["summary_en"] = english
        origin = records.Origin(self.call.source, self.call.id, self.call.phone)
        records.hold_for_review(self.session, None, note, origin, self.now)

    def is_told_whose(self, said: list[str]) -> bool:
        """Finds the other worker the waiting reports are about, if their ID was said."""
        shape = self.sarvam.extract(
            instructions("coworker", self.language_name()), "\n".join(said), IdentityShape
        )
        spoken = spoken_id(self.turn.said, shape.employee_id)
        other = identity.coworker(self.session, self.worker, spoken)
        if other:
            about = None if other.id == self.worker.id else other.id
            self.call.waiting = [
                {**item, "about": about} if item["about"] == "ask" else item for item in self.call.waiting
            ]
        return other is not None

    def whose(self, words: str, is_theirs: bool = False) -> int | str | None:
        """Whose report it is. Beside a coworker the words decide: "I" and "my" are the caller, "him" is the coworker.
        What does not tell it is asked about."""
        other = self.call.speaks_for
        if not other:
            return "ask" if is_theirs else None
        if is_theirs and (named := identity.coworker(self.session, self.worker, spoken_id(words, ""))):
            # "And a full day for 1007" is for a third one.
            return named.id if named.id != self.worker.id else None
        if is_about_both(words) and not is_theirs:
            # "He hit me" can be told by either of the two.
            return "ask"
        if is_about_another(words) or (is_theirs and not is_about_me(words)):
            return other
        told = any(note["about"] == other for note in (*self.call.noted, *self.call.waiting))
        if is_about_me(words):
            return "ask" if is_theirs or not told else None
        # Right after "tell me for ID 1002" it is theirs. Later it can be for either of the two.
        return "ask" if told else other

    def is_told_which(self, answers: dict) -> bool:
        """The answer to "is this for you or for Suresh?". A short one that is not about themselves names the other."""
        said, asked = self.turn.said, [item["said"] for item in self.call.waiting if item["about"] == "ask"]
        if spoken_id(said, ""):
            return self.is_told_whose([said])
        if leaves_open_whose(said):
            return False
        says_nothing = plain_yes(said) or plain_no(said) or only_a_filler(said) or self.turn_is(answers)
        is_repeat = any(parts_of.is_within(said, words) for words in asked)
        is_answer = len(said.split()) <= A_NAME and not (says_nothing or is_repeat)
        if not (is_about_me(said) or is_about_another(said) or is_answer):
            return False
        about = None if is_about_me(said) else self.call.speaks_for
        self.call.waiting = [item | {"about": about} if item["about"] == "ask" else item for item in self.call.waiting]
        return True

    def find_whose(self, said: list[str], answers: dict) -> str:
        known = self.is_told_which(answers) if self.call.speaks_for else self.is_told_whose(said)
        return self.go_through() if known else self.ask_whose(said)

    def ask_whose(self, said: list[str]) -> str:
        self.call.misses += 1
        if self.call.misses > UNCLEAR_TWICE:
            for item in [item for item in self.call.waiting if item["about"] == "ask"]:
                self.note_words([item["said"]])
            self.call.waiting = [item for item in self.call.waiting if item["about"] != "ask"]
            self.clear()
            return self.go_through()
        self.start_draft("whose", said)
        self.call.state = "whose"
        other = self.session.get(Worker, self.call.speaks_for) if self.call.speaks_for else None
        return self.tell(self.ask_in_words(self.say("ask_which", name=other.name) if other else self.say("ask_other_id")))

    def hear_whose(self) -> str:
        answers = self.ask({**self.topic_questions(), "cancel": CANCEL_QUESTION}, self.call.draft["read_back"])
        if self.call.danger:
            return ""
        if answers["cancel"] >= SURE:
            self.refused = "dropped"
            self.call.waiting = [item for item in self.call.waiting if item["about"] != "ask"]
            self.clear()
            self.answers.append(self.say("dropped"))
            return self.go_through()
        told = [item["topic"] for item in self.call.waiting if item["topic"] not in (*IN_WORDS, "material")]
        self.take_beside(answers, (*told, "cancel", "correction"), self.call.draft)
        if all(item["about"] != "ask" for item in self.call.waiting):
            self.clear()
            return self.go_through()
        return "" if self.call.danger else self.find_whose([*self.call.draft["said"], self.turn.said], answers)

    def take_beside(self, answers: dict, known: tuple, asked: dict | None = None) -> None:
        """Puts in line what was told in the same breath as an answer, if it is surely something else."""
        new, before = [topic for topic in TOPICS if answers[topic] >= SURE and topic not in known], len(self.call.waiting)
        if not (new or self.trouble):
            return
        self.heard = answers
        self.take_parts(new, answers["for_other"] >= LIKELY, asked, new)
        more = [item for item in self.call.waiting[before:] if item["topic"] not in (*known, parts_of.NOT_CLEAR)]
        self.call.waiting = [*self.call.waiting[:before], *more]

    def ask_if_other(self, other: Worker) -> str:
        """Someone gave another ID on a phone that is known. The phone stays theirs, but the next report can be for the other."""
        self.start_draft("other", [self.turn.said])
        self.set_fields({"worker_id": other.id}, {"For": f"ID {other.number}"})
        whose = {"name": self.worker.name, "number": one_by_one(self.worker.number or "")}
        return self.read_back("ask_if_other", other=one_by_one(other.number), **whose)

    def speak_for(self) -> str:
        """The next report is for the other worker."""
        other = self.session.get(Worker, self.call.draft["fields"]["worker_id"])
        self.call.speaks_for = None if self.call.waiting else other.id
        self.call.waiting = [item if item["topic"] == "cancel" else item | {"about": other.id} for item in self.call.waiting]
        self.clear()
        self.answers.append(self.say("for_other", other=one_by_one(other.number)))
        return self.go_on()
