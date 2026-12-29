"""What the words of one turn are about. Each thing that was told is put in line and taken one after the other."""

from textwrap import shorten

from app import identity, overtime, two_days
from app import parts as parts_of
from app.leave_answers import DAYS_QUESTION, leave_of_both, names_a_day, read_answer, refuses_a_day, without_its_end
from app.models import new_id
from app.noting import LIKELY, SURE, is_about_a_note
from app.putting_right import only_wrong, plain, things_in
from app.site_words import (
    A_SENTENCE,
    is_about_me,
    is_only_a_number,
    only_a_filler,
    plain_no,
    plain_yes,
    refuses,
    starts_with_no,
    takes_back,
)
from app.spoken_numbers import digit_runs, spoken_id
from app.topics import IN_WORDS, TOPICS, LeaveShape
from app.who_is_talking import CANCEL_QUESTION

MAYBE, UNLIKELY = 0.4, 0.25
# One note too many for the manager is better than a complaint that nobody reads.
WENT_WRONG, BESIDE_A_DAY = 0.5, 0.7
NOT_ME_QUESTION = {
    "type": "noul",
    "instructions": "The phone line has just called the caller by a name. Do they say that this is not them, or that the name or ID is wrong?",
}
ASKS_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker ask something that only a person at the site can know, such as when material comes, who is "
    "on leave or where to work? It is false for a question about their own records, pay or today's task, about this phone "
    "line, and for a request.",
}
TROUBLE_QUESTION = {
    "type": "noul",
    "instructions": "Is there anything in these words, also in only a part of them, that went wrong for the worker or others and that a "
    "manager should hear: somebody who abuses, threatens or hits them, pay or overtime money that did not come, something stolen or "
    "missing, an illness, bad food, no water or power, or a dirty or broken room or toilet? It is false for a plain question about "
    "their pay, for a normal request, for news about the work, and if all is well.",
}
WRONGED_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that somebody did something to them against their will or behind their back, such as keeping "
    "back their papers or belongings, taking their name off a list, sending them away, or cheating them?",
}
UNPAID_QUESTION = {
    "type": "noul",
    "instructions": "Is there anything in these words, also in only a part of them, that says that pay, wages or overtime money they have "
    "worked for has not come, is late or is less than it should be? It is false if they only ask how much it is or when it comes, or ask for an advance.",
}
FOR_OTHER_QUESTION = {
    "type": "noul",
    "instructions": "Is the caller reporting for another worker by name or ID, such as marking that "
    "worker's attendance, and not about themselves?",
}

WHICH_DANGER = {"type": "choice", "instructions": "A worker told a phone line several things, and one of them is a danger to somebody. Which one is it?"}
# These can be the danger itself. A day of work or an advance is a report of its own.
CAN_BE_THE_DANGER = ("tools", "material", "work_update", "message")
WHICH_UNPAID = {"type": "choice", "instructions": "A worker told a phone line several things. Which one says that pay or overtime money has not come?"}
NEEDS_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker need something for themselves here, such as a new helmet, gloves, a tool or material? It is false if they only "
    "tell that a part of the building, a machine or a crane is loose, broken or open.",
}
WHY_QUESTION = {
    "type": "noul",
    "instructions": "The worker asks for leave. Do the words '{words}' only tell why they cannot come? It is false if these words ask for a thing or for money, "
    "or tell of the work or of something that is wrong at the site.",
}
MORE_QUESTION = {
    "type": "noul",
    "instructions": "The line has just said what it can do and offered to tell more. Does the caller want to hear more?",
}
# With one of these a person reads what went wrong. Any other note, such as a day of work, does not tell it.
READ_BY_A_PERSON = ("wish", "message", "work_update", "tools", "material", "leave", "advance", "cancel")


def topic_questions() -> dict:
    questions = {
        topic: {"type": "noul", "instructions": f"Is this true of the worker: {meaning}?"}
        for topic, meaning in TOPICS.items()
    }
    return questions | {"for_other": FOR_OTHER_QUESTION, "asks": ASKS_QUESTION, "trouble": TROUBLE_QUESTION, "wronged": WRONGED_QUESTION, "unpaid": UNPAID_QUESTION}


def as_waiting(draft: dict, tries: int = 0) -> dict:
    words = "\n".join(draft["said"])
    return {"topic": draft["topic"], "said": words, "danger": draft["danger"], "about": draft["about"], "tries": tries} | ({"day": draft["day"]} if draft.get("day") else {})


class Sorting:
    """The part of a conversation that finds out what was said, and asks once about what is not clear."""

    def take_up(self, sentences: list[str]) -> None:
        """Takes up what they told before the line knew who they are."""
        earlier, before = " ".join(sentences), " ".join(words for words in sentences if words != self.turn.said)
        said, self.turn.said = self.turn.said, earlier
        try:
            answers = self.ask_or_guess(topic_questions())
            if answers is None:
                self.put_in_line("message", earlier)
                return
            self.heard = answers
            # "I came to work today" of somebody who is new only tells that they are new.
            passed = ("safety", "help", *(("attendance",) if self.guest["is"] == "new" else ()))
            found = [topic for topic in self.topics_in(answers) if topic not in passed]
            if found or self.trouble:
                self.take_parts(found, answers["for_other"] >= LIKELY, sure=[topic for topic in found if answers[topic] >= SURE])
                # The part that only says who they are needs no question, because that is known now.
                self.call.waiting = [item for item in self.call.waiting if item["topic"] not in (parts_of.NOT_CLEAR, *passed)]
            if self.call.waiting or self.turn.alerted:
                return
            if answers["asks"] >= LIKELY:
                self.put_in_line("message", earlier)
            elif len(before.split()) >= A_SENTENCE and not self.gave_their_name():
                self.put_in_line(parts_of.NOT_CLEAR, before)
        finally:
            self.turn.said = said

    def put_in_line(self, topic: str, said: str) -> None:
        self.call.waiting = [*self.call.waiting, {"topic": topic, "said": said, "danger": False, "about": None}]

    def topic_questions(self) -> dict:
        """Everything that is asked about one turn goes in one request."""
        questions = topic_questions() | {"finished": self.finished_question(bool(self.call.noted)), "turn": self.turn_question()}
        return questions | ({"not_me": NOT_ME_QUESTION} if self.may_be_someone_else else {})

    def topics_in(self, answers: dict) -> list[str]:
        return sorted((topic for topic in TOPICS if answers[topic] >= LIKELY), key=lambda topic: -answers[topic])

    def hear_topics(self) -> str:
        if takes_back(self.turn.said) and self.has_wishes():
            return self.take_back()
        if self.call.noted and only_wrong(self.turn.said):
            return self.not_right_yet(is_no=True)
        if self.is_all():
            return self.sum_up()
        if only_a_filler(self.turn.said):
            return self.once("go_ahead") or self.once("not_heard") or self.sum_up()
        offer = self.offered_more()
        if plain_yes(self.turn.said) and not offer:
            # "Anything else?" "Yes." The thing itself is still to come. Said again, it means that all is well.
            return self.once("go_ahead") or (self.sum_up() if self.call.noted else self.say("ask_topic"))
        if plain_no(self.turn.said) and not offer and not (self.call.noted and takes_back(self.turn.said)):
            return self.sum_up()
        leave = self.leave_just_told()
        questions = self.topic_questions() | self.questions_about_notes() | ({"more": MORE_QUESTION} if offer else {})
        if leave:
            questions["leave_days"] = DAYS_QUESTION | {"instructions": DAYS_QUESTION["instructions"].format(leave=self.phrase(leave))}
        answers = self.ask_or_guess(questions, offer)
        if answers is None:
            # Splitting names the topics too, and it has a backup model.
            answers = {key: {} if question["type"] == "choice" else 0.0 for key, question in questions.items()}
            if not self.call.danger:
                self.take_parts([])
            return self.go_on_with(answers)
        self.heard = answers
        if answers.get("not_me", 0) >= SURE and not self.turn.alerted:
            return self.is_someone_else()
        put_right = self.put_right(answers)
        if put_right is not None:
            return put_right
        if leave and self.only_tells_its_days(answers) and (more := self.hear_its_days(leave, answers)):
            return more
        short = self.hear_short_answer(answers)
        if short:
            return short
        if offer and answers["more"] >= LIKELY and max(answers[topic] for topic in TOPICS if topic != "help") < SURE:
            # "Tell me more" on its own can sound a little like many things.
            self.call.waiting = [*self.call.waiting, {"topic": "help", "said": self.turn.said, "danger": False, "about": None}]
            return self.go_through()
        return self.hear_among_notes(answers, self.change_asked_for(answers))

    def leave_just_told(self) -> dict | None:
        """The own leave that the last answer has read out. With two leaves in the notes it is not clear which one is meant."""
        leaves = [note for note in self.call.noted if note["topic"] == "leave"]
        is_clear = len(leaves) == 1 and leaves[0]["about"] is None and leaves[0].get("read") and self.phrase(leaves[0]) in self.call.last_line
        return leaves[0] if is_clear else None

    def only_tells_its_days(self, answers: dict) -> bool:
        """Yesterday and tomorrow are one word, so a day of work beside it counts for nothing. Everything else that was said must not get lost."""
        if answers["leave_days"] < LIKELY or answers["for_other"] >= LIKELY or self.turn.alerted or self.call.danger or self.trouble:
            return False
        return answers["does"].get("removes", 0) < LIKELY and not {*self.topics_in(answers)} - {"leave", "attendance", "correction"}

    def hear_its_days(self, leave: dict, answers: dict) -> str:
        """"Only tomorrow" or "till Friday" after a leave that is noted. Nothing, if no day is found in the words."""
        days = read_answer(self.sarvam, self.turn.said)
        noted, names_the_first = leave["read"], days["first_day"] != "not_said"
        another_day = names_the_first and any(days[key] != noted[key] for key in ("first_day", "first_date", "first_month"))
        if not names_a_day(days) or (another_day and answers["does"].get("changes", 0) < LIKELY and not refuses_a_day(days)):
            return ""
        if not (names_the_first or self.belongs_to(noted, noted["summary"], LeaveShape(**days), self.turn.said)):
            return ""
        self.told_again = True
        asked = self.change(leave, shape=leave_of_both(without_its_end(noted, days), days))
        return self.tell(asked) if asked else self.go_through()

    def hear_short_answer(self, answers: dict) -> str:
        """Words that only answer what the agent has just said, or hold the talk. Nothing in them is a report."""
        if self.turn.alerted or self.call.danger or self.trouble:
            return ""
        kind, sure = self.turn_is(answers), max(answers[topic] for topic in TOPICS)
        if kind == "again":
            return self.call.last_line
        if self.change_asked_for(answers) or sure >= SURE or self.offered_more():
            return ""
        if kind == "wait":
            return self.say("wait")
        if kind == "will_tell":
            return self.say("go_ahead")
        if kind == "nothing_more" or (starts_with_no(self.turn.said) and sure < LIKELY and answers["asks"] < LIKELY):
            # A no in front answers "anything else?", whatever was mumbled after it.
            return self.sum_up()
        return self.ask_what_it_is([self.turn.said]) if kind == "no_meaning" and sure < LIKELY else ""

    def hear_among_notes(self, answers: dict, does: str) -> str:
        """Something new, or a change of what is noted already."""
        if does == "removes":
            gone = self.meant(answers)
            topics = [note["topic"] for note in gone]
            others = self.told_beside(answers, topics)
            only_wishes = all(topic == "wish" for topic in topics)
            if only_wishes:
                self.call.noted = [note for note in self.call.noted if note not in gone]
            else:
                self.take_out(gone)
            if "wish" in topics:
                # Else the manager would still hear it, as something that went wrong.
                self.trouble = ""
            if not (others or self.trouble):
                return self.say("not_told") if only_wishes else self.tell()
            self.take_new_things(others, answers, (*topics, "cancel"))
            return f"{self.say('not_told')} {self.go_through()}" if only_wishes else self.go_through()
        chosen = self.to_change(answers) if does == "changes" else None
        if chosen:
            others = self.told_beside(answers, [chosen["topic"]])
            others = [] if is_only_a_number(self.turn.said) else others
            self.told_again = True
            asked = self.change(chosen, bool(others))
            if others:
                self.take_parts(others, asked=chosen | {"read_back": ""})
            return self.tell(asked) if asked else self.go_through()
        if does == "separate":
            if self.stands_beside(self.meant(answers)[-1]):
                return self.tell()
            self.separate = True
        does = "" if does == "changes" else does
        else_told = any(answers[topic] >= MAYBE for topic in TOPICS if topic != "safety")
        if self.no_danger == "safe" and answers["now"]["safe"] >= LIKELY and not (does or else_told or self.trouble or self.is_all(answers)):
            # "There is no danger, all is well" is nothing to note. What may be a request or a complaint is never dropped.
            self.answers.append(f"{self.okay()},")
            return self.tell().rstrip(",")
        self.take_found(answers)
        return self.go_on_with(answers)

    def told_beside(self, answers: dict, but: list[str]) -> list[str]:
        """What is surely told next to an answer or a change."""
        return [topic for topic in self.topics_in(answers) if answers[topic] >= SURE and topic not in (*but, "cancel", "correction")]

    def take_new_things(self, others: list[str], answers: dict, but: tuple, asked: dict | None = None) -> None:
        """Puts only the new things in line, without the words that gave the answer or took something out."""
        before = self.call.waiting
        self.take_parts(others, answers["for_other"] >= LIKELY, asked, others)
        new = [item for item in self.call.waiting[len(before) :] if item["topic"] not in (*but, parts_of.NOT_CLEAR)]
        self.call.waiting = [*before, *new]

    def go_on_with(self, answers: dict) -> str:
        if self.call.danger:
            return ""
        if self.call.waiting:
            return self.go_through()
        if self.turn.alerted:
            return self.tell()
        if self.is_all(answers):
            return self.sum_up()
        if answers["asks"] >= LIKELY:
            self.note_words([self.turn.said], quiet=True)
            self.answers.append(self.say("ask_the_manager"))
            return self.tell()
        other = identity.coworker(self.session, self.worker, spoken_id(self.turn.said, ""))
        if other and other.id != self.worker.id:
            return self.ask_if_other(other)
        return self.ask_what_it_is([self.turn.said])

    def ask_what_it_is(self, words: list[str], question: str = "unclear") -> str:
        """Asks what was heard. The second time it offers to pass the words on, and the third time the manager gets them as
        they were said."""
        self.refused = "unclear"
        heard = shorten(", ".join(word.strip(" .।,?!") for word in words), 120, placeholder="")
        asked = self.once(question, said=heard)
        offered = "" if asked else self.once("pass_on")
        self.clear()
        if not (asked or offered):
            if len(set(" ".join(words).split())) > 1:
                self.refused = ""
                self.note_words(words)
            return self.tell()
        self.call.draft = {"id": new_id(), "topic": "message", "said": words, "danger": False, "about": None, "offered": bool(offered)}
        self.call.state, self.call.misses = "clarifying", 1
        return self.tell(self.ask_in_words(asked or offered))

    def take_found(self, answers: dict, asked: dict | None = None) -> list[str]:
        found = self.topics_in(answers)
        if found or self.trouble or (answers["finished"] < SURE and answers["asks"] < LIKELY):
            sure = [topic for topic in found if answers[topic] >= SURE]
            self.take_parts(found, answers["for_other"] >= LIKELY, asked, sure)
        return found

    def take_parts(
        self,
        found: list[str],
        for_other: bool = False,
        asked: dict | None = None,
        sure: list[str] = (),
    ) -> list[str]:
        """Puts each thing that was said in line, with only its own words. Danger comes first. Returns the topics."""
        corrects = "correction" in sure
        found, sure = ([topic for topic in topics if topic != "correction"] for topics in (found, sure))
        parts = parts_of.split(self.sarvam, self.turn.said, found)
        if parts is None and self.not_sorted and not self.turn.alerted:
            raise self.not_sorted
        if parts is None or (found and not any(part.topic in TOPICS for part in parts)):
            parts = parts_of.without_split(self.turn.said, found or [parts_of.NOT_CLEAR])
        if "my_records" in sure and len(parts) == 1 and parts[0].topic not in ("safety", "cancel"):
            # "Was my advance approved?" is not a new request for one.
            parts[0].topic = "my_records"
        elif corrects and len(parts) == 1 and "cancel" not in sure and not asked and self.takes_correction():
            return ["correction"]
        best = max(TOPICS, key=lambda topic: (self.heard or {}).get(topic, 0))
        if not found and len(parts) == 1 and parts[0].topic in TOPICS and self.heard and self.heard[best] >= MAYBE and self.heard[parts[0].topic] < UNLIKELY:
            # Two models disagree. The one that saw every topic by itself knows better what it is not.
            parts[0].topic = best
        if "wish" in found and "wages" not in sure:
            # "This pay is not enough" asks nobody for the sum.
            parts = [part.model_copy(update={"topic": "wish"}) if part.topic == "wages" else part for part in parts]
        if "wish" in found and "transport" not in found:
            # A vehicle for tomorrow is for the manager to send. There is no ride to write down yet.
            parts = [part.model_copy(update={"topic": "wish"}) if part.topic == "transport" else part for part in parts]
        if self.is_unpaid:
            parts = self.with_the_missing_pay(parts, "wages" in sure)
        parts = self.without_the_overtime(parts)
        if "times" in sure and "attendance" not in found and not any(part.topic == "times" for part in parts):
            # "I came late today" tells no day of work, only that there is a time to ask for.
            parts = [part.model_copy(update={"topic": "times"}) if part.topic == "attendance" else part for part in parts]
        missing = parts_of.missing_from(parts, sure)
        if missing:
            # Better noted from the whole sentence than passed over in silence.
            parts = [part for part in parts if part.topic != parts_of.NOT_CLEAR]
            parts += [parts_of.PartShape(words=self.turn.said, topic=topic, for_other=False) for topic in missing]
        parts = parts_of.joined(parts)
        if self.turn.alerted and not self.no_danger and not any(part.topic == "safety" for part in parts):
            parts = self.with_the_danger(parts)
        heard = [part.topic for part in parts]
        if asked:
            answered = [part.words for part in parts if self.is_answered(part, asked)]
            parts = [part for part in parts if not self.is_answered(part, asked)]
            # A sum next to something new still answers the question.
            asked["said"] = [*asked["said"], *(words for words in answered if not parts_of.is_within(words, " ".join(asked["said"])))]
        dangers = [part.words for part in parts if part.topic == "safety"]
        # A machine that only stands still is news about the work. A danger that is over is told to the manager.
        no_danger = "work_update" if self.no_danger == "out_of_order" else "message"
        stories = [{"topic": no_danger, "said": words, "danger": False, "about": None} for words in dangers if self.no_danger]
        if dangers and not stories:
            self.alert_about(dangers)
            if self.taken_for_danger and self.call.danger:
                self.call.danger = self.call.danger | {"else": self.taken_for_danger}
        if self.heard and self.heard.get("for_other", 0) < UNLIKELY:
            # "My child is ill" is about somebody else, but the leave is their own.
            parts = [part.model_copy(update={"for_other": part.for_other and bool(digit_runs(part.words))}) for part in parts]
        for_other = for_other and not any(part.for_other for part in parts)
        rest = [part for part in parts if part.topic in TOPICS and part.topic != "safety"]
        # Taking something back comes before anything new.
        rest.sort(key=lambda part: part.topic != "cancel")
        # Something that was not understood is only worth a question next to something that was.
        unclear = [part for part in parts if part.topic == parts_of.NOT_CLEAR] if rest or asked or dangers else []
        is_why = not (dangers or asked or any(part.topic != "leave" for part in rest)) and self.is_the_reason(unclear)
        if self.trouble and not dangers and not any(part.topic in READ_BY_A_PERSON for part in rest):
            # What went wrong got no place of its own, so the manager reads the whole sentence.
            rest.append(parts_of.PartShape(words=self.turn.said, topic="wish", for_other=False))
            heard, unclear = [*heard, "wish"], []
        new = [{"topic": part.topic, "said": part.words, "danger": False, "about": None} for part in [*rest, *unclear]]
        if is_why:
            new = [item | {"topic": "leave", "why": True} if item["topic"] == parts_of.NOT_CLEAR else item for item in new]
        # "His day, and I need an advance": the coworker's is the part that does not say "I".
        one_is_theirs = for_other and not all(is_about_me(part.words) for part in rest)
        for item, part in zip(new, rest, strict=False):
            if part.topic not in ("cancel", "help"):
                is_theirs = part.for_other or (for_other and not (one_is_theirs and is_about_me(part.words)))
                item["about"] = self.whose(part.words, is_theirs)
        # A new list each time, because the database does not see a change inside the old one.
        self.call.waiting = [*self.call.waiting, *self.one_for_each_day(new), *stories]
        if any(item["about"] == "ask" for item in new) and not self.call.speaks_for:
            self.is_told_whose([self.turn.said])
        return heard

    def is_the_reason(self, unclear: list) -> bool:
        """"The child has to go to the doctor" next to a leave is why they need it. It goes with the leave and is not asked about."""
        words = ", ".join(part.words for part in unclear)
        return bool(words) and self.asked_of(self.turn.said, {"why": WHY_QUESTION | {"instructions": WHY_QUESTION["instructions"].format(words=words)}}).get("why", 0) >= LIKELY

    def one_for_each_day(self, items: list[dict]) -> list[dict]:
        """"Yesterday I did not come, today half a day" is two reports, also if a model made one of it."""
        found = []
        for item in items:
            days = two_days.by_day(item["said"]) if item["topic"] == "attendance" else {}
            days = days if days and self.asked_of(item["said"], {"two_days": two_days.TWO_DAYS_QUESTION}).get("two_days", 0) >= LIKELY else {}
            found += [item | {"said": said, "day": day} for day, said in days.items()] or [item]
        return found

    @property
    def is_unpaid(self) -> bool:
        return (self.heard or {}).get("unpaid", 0) >= LIKELY

    def with_the_missing_pay(self, parts: list, asks_too: bool) -> list:
        """Pay that did not come is for the manager. An answer with the sum does not settle it, and neither does an advance."""
        if any(part.topic in ("wish", "message") for part in parts):
            return self.with_pay_beside_a_wish(parts, asks_too)
        about = [part for part in parts if part.topic == "wages"]
        left_out = [part for part in parts if part.topic == parts_of.NOT_CLEAR]
        if not about and len(left_out) == 1:
            # The model that splits did not know what to do with it.
            return [part.model_copy(update={"topic": "wish"}) if part is left_out[0] else part for part in parts]
        told = [part.model_copy(update={"topic": "wish"}) for part in about] or [parts_of.PartShape(words=self.turn.said, topic="wish", for_other=False)]
        return [*(part for part in parts if asks_too or part not in about), *told]

    def with_pay_beside_a_wish(self, parts: list, asks_too: bool) -> list:
        """The wish can be the pay itself, or something else that they want to tell the manager."""
        if not any(part.topic == "wages" for part in parts):
            return parts
        chosen = self.which_part(parts, WHICH_UNPAID)
        if chosen is None or chosen.topic != "wages":
            return parts
        told = chosen.model_copy(update={"topic": "wish"})
        return [*parts, told] if asks_too else [told if part is chosen else part for part in parts]

    def which_part(self, parts: list, question: dict):
        """The part that the question is about. None if it is no single one."""
        told = {str(at): part.words for at, part in enumerate(parts, 1)}
        chosen = self.asked_of(self.turn.said, {"which": question | {"criteria": told | {"none": "None of them alone"}}}).get("which", {})
        best = max(chosen, key=chosen.get, default="none")
        return None if best == "none" or chosen[best] < LIKELY else parts[int(best) - 1]

    def with_the_danger(self, parts: list) -> list:
        """A danger was heard, and the model that splits took it for something else, such as a tool or work that stands still."""
        is_all = len(parts) == 1 and parts_of.is_within(self.turn.said, parts[0].words)
        danger = parts[0] if is_all else self.which_part(parts, WHICH_DANGER) if parts else None
        if danger is None:
            # The alert keeps the whole sentence.
            return parts
        needs = danger.topic in ("tools", "material") and self.asked_of(danger.words, {"needs": NEEDS_QUESTION}).get("needs", 1) >= LIKELY
        others = [part for part in parts if part is not danger or needs or part.topic not in CAN_BE_THE_DANGER]
        if len(others) < len(parts) and danger.topic in TOPICS:
            # If they say that it is no danger, it is still what it was before.
            self.taken_for_danger = {"topic": danger.topic, "said": danger.words, "danger": False, "about": None}
        return [danger.model_copy(update={"topic": "safety"}), *others]

    def is_answered(self, part, asked: dict) -> bool:
        """The words with a yes or a no can repeat what was just read back, or only give another number for it."""
        if part.topic != "safety" and is_only_a_number(part.words):
            return True
        same = part.topic == asked["topic"] and part.topic not in (*IN_WORDS, "material")
        return same or parts_of.is_within(part.words, f"{asked['read_back']} {' '.join(asked['said'])}")

    def go_through(self) -> str:
        """Notes everything that was told, in one breath, and stops only at something that has to be asked."""
        if self.call.danger:
            return ""
        shapes = self.leaves_in_one(self.read_together(self.call.waiting))
        while self.call.waiting:
            unclear = [item["said"].strip(" .।") for item in self.call.waiting if item["topic"] == parts_of.NOT_CLEAR]
            if len(unclear) == len(self.call.waiting):
                self.call.waiting = []
                return self.ask_what_it_is(unclear, "left_out" if self.new or self.changed or self.answers else "unclear")
            first = next(item for item in self.call.waiting if item["topic"] != parts_of.NOT_CLEAR)
            self.call.misses = first.get("tries", 0)
            if first["about"] == "ask":
                return self.ask_whose([first["said"]])
            self.call.waiting = [item for item in self.call.waiting if item is not first]
            asked = self.fill(first["topic"], [first["said"]], new_id(), first["danger"], first["about"], shapes.get(id(first)), first.get("day", ""))
            if asked:
                return self.tell(asked)
        told = [note["topic"] for note in (*self.new, *self.changed, *self.same)]
        if self.trouble and not self.turn.alerted and not any(topic in (*READ_BY_A_PERSON, "wages") for topic in told):
            # "My money was stolen" was only answered, with the sum of the pay.
            self.note_words([self.trouble])
        return self.tell()

    def hear_missing_detail(self) -> str:
        """The answer to a question about one thing. It can also be about something else."""
        draft, tries = self.call.draft, self.call.misses
        if draft["topic"] == "leave_out":
            return self.hear_what_to_leave_out()
        if draft.get("offers") and (text := self.hear_if_taken_out()):
            return text
        if self.only_drops_the_overtime():
            noted = next((note for note in self.call.noted if note["id"] == draft["id"]), None)
            self.take_out_overtime_of(draft, noted)
            return self.go_through() if self.call.state == "listening" else self.call.draft["read_back"]
        only_a_sound, is_unclear = only_a_filler(self.turn.said), draft["topic"] == "message"
        if only_a_sound and (more := self.once("go_ahead") or self.once("not_heard")):
            return more
        if is_unclear and takes_back(self.turn.said):
            self.clear()
            return self.say("not_told")
        if only_a_sound or self.is_all():
            if not (is_unclear or is_about_a_note(self.call)):
                self.note_words(draft["said"], draft["about"])
            self.clear()
            return self.sum_up()
        if text := self.hear_if_the_leave_goes():
            return text
        if not is_unclear and refuses(self.turn.said):
            return self.drop_it()
        if is_unclear and (plain_no(self.turn.said) or plain_yes(self.turn.said)):
            return self.hear_if_passed_on(plain_yes(self.turn.said))
        answers = self.ask({**self.topic_questions(), "cancel": CANCEL_QUESTION}, draft["read_back"])
        if self.call.danger:
            return ""
        self.heard, kind = answers, self.turn_is(answers)
        if kind == "wait":
            return self.say("wait")
        if kind == "again":
            return self.call.last_line
        if is_unclear:
            return self.hear_what_it_was(answers, kind)
        if draft["topic"] not in ("cancel", "correction") and (put_right := self.put_right_beside(draft, answers, tries)) is not None:
            return put_right
        # An answer to "what shall I cancel?" or "what was wrong?" names a topic without being about it.
        others = [] if draft["topic"] in ("cancel", "correction") else self.told_beside(answers, [draft["topic"]])
        if answers["cancel"] >= SURE and not (draft["topic"] == "attendance" and overtime.last_told(self.turn.said) == overtime.NO_MORE):
            leave, named = self.leave_in_question(), things_in(plain(self.turn.said))
            if leave and not (named or others):
                # "Cancel my old request" can be about something else.
                return self.offer_to_take_out("leave", leave)
            self.clear()
            if leave:
                # It was noted before the question, so to cancel it is to take it out.
                if "leave" in named:
                    self.take_out([leave])
                else:
                    self.changed = [leave]
                self.take_new_things(others, answers, ("leave", "cancel"))
                return self.go_through()
            self.refused = "dropped"
            if others:
                self.take_new_things(others, answers, (draft["topic"], "cancel"))
                return f"{self.say('dropped')} {self.go_through()}"
            self.answers.append(self.say("dropped"))
            return self.go_through()
        if (others or self.trouble) and draft["topic"] != "cancel" and answers[draft["topic"]] < LIKELY:
            self.take_found(answers, asked=draft)
            self.call.waiting = [*self.call.waiting, as_waiting(draft, tries)]
            self.clear()
            return self.go_through()
        if others:
            self.take_new_things([draft["topic"], *others], answers, (draft["topic"],), draft | {"read_back": ""})
        # A leave that was noted before is said again, also if the answer changes nothing. This holds for nothing else that was told.
        self.told_again = self.leave_in_question() is not None
        asked = self.fill(draft["topic"], [*draft["said"], self.turn.said], draft["id"], draft["danger"], draft["about"], self.read_answer(draft), draft.get("day", ""))
        self.told_again = False
        return self.tell(asked) if asked else self.go_through()

    def hear_what_it_was(self, answers: dict, kind: str) -> str:
        """The answer to "what shall I note about it?", or to the offer to pass the words on."""
        draft = self.call.draft
        if self.trouble or (self.topics_in(answers) and kind != "no_meaning"):
            self.asked_what_it_was = True
            self.clear()
            self.take_found(answers)
            return self.go_through()
        if kind == "nothing_more" or answers["cancel"] >= SURE or starts_with_no(self.turn.said):
            self.clear()
            return self.sum_up()
        if kind == "will_tell":
            self.clear()
            return self.say("go_ahead")
        return self.ask_what_it_is([*draft["said"], self.turn.said])

    def hear_if_passed_on(self, is_yes: bool) -> str:
        draft = self.call.draft
        self.clear()
        if is_yes and not draft.get("offered"):
            return self.say("go_ahead")
        if is_yes:
            self.note_words(draft["said"], draft["about"])
            return self.tell()
        return self.tell() if draft.get("offered") else self.sum_up()
