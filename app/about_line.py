"""What someone hears who is not registered and only wants to know what this is, or to try it.

A short tour, a little more if they ask, and a practice talk. A practice is only spoken: it makes no record of any kind
and no note for the manager. Only a danger in it is real."""

from datetime import timedelta
from textwrap import shorten

from app import rules, visitor_info
from app.languages import NAMES, ways
from app.noting import LIKELY, REPLY_QUESTION, SURE
from app.sarvam import SarvamUnavailable
from app.site_words import names_more_than_a_day, nothing_more, only_a_filler, plain_no, plain_yes
from app.topics import LATER, SHAPES, TOPICS, instructions

SAFETY_QUESTION = {"type": "noul", "instructions": f"Is this true of the caller: {TOPICS['safety']}?"}
TOUR_QUESTION = {
    "type": "noul",
    "instructions": "Does the caller ask what this phone line, system or agent is or what it can do, ask to be told about it, say "
    "that they are only trying, testing or looking at it, or say that they do not know what to say? It is false for a question "
    "about the building site itself, and if they tell why they call: a delivery, a job, a complaint, their own work or a danger.",
}
NEXT_QUESTION = {
    "type": "choice",
    "instructions": "The caller has just heard what this phone line can do and what they can do next. What do they want?",
    "criteria": {
        "try": "Try it, test it, see how it works, or do a practice",
        "more": "Hear more about the phone line, what else it can do, or how it helps",
        "site": "Hear about the building site itself",
        "message": "Leave a message for the manager or say something to the manager",
        "again": "Hear the same again, did not understand it, or want another language",
        "name": "Tells their name or an employee ID, or that they work here",
        "no": "Want nothing of this, or say goodbye",
        "other": "Anything else, such as a report about work, a delivery or a danger",
    },
}
LANGUAGE_QUESTION = {
    "type": "choice",
    "instructions": "Does the caller ask the phone line to go on in a certain language? Which one?",
    "criteria": {"none": "They do not ask for a language"} | {name: f"They ask for {name}" for name in NAMES.values()},
}
# These are read back like a real report. Everything else is read back in the caller's own words.
READ = ("attendance", "advance", "leave")
PRACTICE_QUESTION = {
    "type": "choice",
    "instructions": "The caller practises with the phone line of a building site and was asked to say something as a worker "
    "would. What do the new words do?",
    "criteria": {topic: f"The caller {TOPICS[topic]}" for topic in READ}
    | {
        "other": "Tell any other thing a worker could tell, such as a delivery, material, a tool, a time, or how the work goes",
        "unclear": "Ask how to do it or what to say, ask another question, only greet, or only say that they are ready",
        "again": "Ask to hear the same again or to go on in another language",
        "real": "Say that this is no practice but a real report, or tell their own name or employee ID",
        "stop": "Say that they do not want to practise any more, or goodbye",
    },
}
ALSO_TOLD = 0.3
PRACTICE = "practice"


def likely(choice: dict) -> str:
    """The clear choice, or nothing."""
    best = max(choice, key=choice.get)
    return best if choice[best] >= LIKELY else ""


class Tour:
    """The part of the talk with an unknown caller that tells about the phone line. What a yes means now is kept in
    guest["tour"]: try, more, message, over, or practice while one is going on."""

    @property
    def practises(self) -> bool:
        return self.guest["tour"] == PRACTICE or (self.call.draft or {}).get("topic") == PRACTICE

    def asks_about_it(self, answers: dict, wants: list[str]) -> bool:
        return answers["tour"] >= LIKELY or (answers["help"] >= LIKELY and not wants)

    def guide(self, *lines: str) -> str:
        """These lines and then one next step. What was said is remembered, so that it can go on in another language."""
        step, means = self.next_step()
        told = [*lines, *([step] if step else [])]
        self.call.state, self.call.draft = "identity", None
        self.remember(tour=means, lines=told, spoke=self.call.language)
        self.settled = "ask"
        return self.lines_of(told)

    def lines_of(self, told: list[str]) -> str:
        """Every line is marked with the wording that was used."""
        said = [line.rsplit(" ", 1) for line in told]
        return " ".join(ways(self.call.language, key)[int(at)] for key, at in said)

    def new_line(self, key: str) -> str:
        """The next wording of a line that was not used in this call yet, as "key 0"."""
        for at in range(len(ways(self.call.language, key))):
            if (line := f"{key} {at}") not in self.call.told:
                self.call.told = [*self.call.told, line]
                return line
        return ""

    def next_step(self) -> tuple[str, str]:
        told = self.call.told
        offer = "tour_offer" if visitor_info.sites_with_words(self.session) else "tour_offer_short"
        steps = [] if "try_done 0" in told else [(offer, "try"), ("tour_try", "try")]
        steps += [] if "tour_more 0" in told else [("tour_after", "more")]
        for key, means in [*steps, ("tour_message", "message"), ("more", "over")]:
            if line := self.new_line(key):
                return line, means
        return "", "over"

    def give_tour(self) -> str:
        """Short, and a little more if they ask again. Whoever has said why they call hears only what they can do."""
        if self.guest["why"]:
            return self.once("visitor_can") or self.say("ask_topic")
        self.remember(said=[])
        line = self.new_line("tour") or self.new_line("tour_more") or self.new_line("visitor_can")
        return self.guide(*([line] if line else [])) or self.say("ask_topic")

    def tell_again(self) -> str:
        self.remember(spoke=self.call.language)
        self.settled = "ask"
        return self.lines_of(self.guest["lines"])

    def change_language(self, answers: dict) -> bool:
        """Asked for by its name, such as "say it in Tamil" in Hindi. A whole sentence in it changes it anyway."""
        asked = next((code for code, name in NAMES.items() if name == likely(answers["language"])), "")
        if not asked or asked == self.call.language:
            return False
        self.call.language, self.call.switched_language = asked, True
        return True

    def say_yes_on_tour(self) -> str:
        means = self.guest["tour"]
        if means == "try":
            return self.start_practice()
        if means == "more":
            return self.give_tour()
        return self.ask_for_message() if means == "message" else self.say("ask_topic")

    def say_no_on_tour(self) -> str:
        line = "" if self.guest["tour"] == "over" else self.new_line("more")
        if not line:
            return self.finish()
        self.remember(tour="over", lines=[line], spoke=self.call.language)
        self.settled = "ask"
        return self.lines_of([line])

    def ask_for_message(self) -> str:
        """It goes on like the words of any visitor: they are read back, and saved with a yes."""
        self.remember(tour="", why=True, **{"is": "visitor"})
        self.start_draft("visit", [])
        self.call.draft = {**self.call.draft, "asked": "visit_ask_words"}
        self.call.told = [*self.call.told, "visit_ask_words 0"]
        self.call.state = "visiting"
        return self.ask_in_words(self.say("tour_your_message"))

    def go_on_with_tour(self, answers: dict, wants: list[str], is_visitor: bool, works: bool) -> str:
        """The answer to the next step that was offered, or nothing if they speak about something else."""
        step = likely(answers["next"])
        if self.change_language(answers) and step in ("", "again", "other", "more"):
            return self.tell_again()
        if works:
            plays = self.guest["tour"] == "try" and answers["starts"] < LIKELY and step not in ("name", "message")
            return self.hear_practice(self.say("try_only")) if plays else ""
        if is_visitor and step not in ("try", "more"):
            return ""
        if step == "site" or (step == "more" and wants and answers["tour"] < LIKELY):
            return self.tell_about_the_site(wants or list(visitor_info.GENERAL))
        if step == "again" and self.guest["lines"]:
            return self.tell_again()
        answer = {"try": self.start_practice, "more": self.give_tour, "message": self.ask_for_message, "no": self.say_no_on_tour}
        return answer[step]() if step in answer else ""

    def tell_about_the_site(self, wants: list[str]) -> str:
        told = visitor_info.answer(self.session, self.sarvam, wants, self.turn.said, self.call.language)
        if not told:
            return self.note_question()
        return f"{told} {self.guide()}".strip()

    def bring_back_to_tour(self) -> str:
        """Nothing was made out. In a new language they hear the last lines again, otherwise the next offer."""
        if self.guest["spoke"] != self.call.language and self.guest["lines"]:
            return self.tell_again()
        return self.guide()

    def stop_tour(self) -> None:
        """A danger was told, or they have told who they are or why they call. From here on everything is real."""
        if self.practises:
            self.call.state, self.call.draft = "identity", None
        if self.guest["tour"]:
            self.remember(tour="")

    # The practice

    def start_practice(self) -> str:
        self.call.state, self.call.draft = "identity", None
        line = self.new_line("try_start") or "try_start 1"
        self.remember(tour=PRACTICE, said=[], lines=[line], spoke=self.call.language)
        self.settled = "ask"
        return self.lines_of([line])

    def hear_practice(self, before: str = "") -> str:
        said, draft = self.turn.said, self.call.draft or {}
        asked = draft.get("read_back", "") if draft.get("topic") == PRACTICE else ""
        self.settled = "ask"
        if nothing_more(said):
            return self.finish()
        if asked and plain_yes(said):
            return self.end_practice()
        if plain_no(said):
            return self.practise_again() if asked else self.leave_practice()
        if not asked and (plain_yes(said) or only_a_filler(said)):
            return self.help_to_practise()
        questions = {"safety": SAFETY_QUESTION, "kind": PRACTICE_QUESTION, "language": LANGUAGE_QUESTION} | ({"answer": REPLY_QUESTION} if asked else {})
        answers = self.sort(questions, asked)
        if self.turn.alerted or self.call.danger:
            self.stop_tour()
            return self.ask_who_it_is()
        if answers is None:
            return asked or self.help_to_practise()
        if self.change_language(answers) and likely(answers["kind"]) not in (*READ, "other", "real", "stop"):
            return self.read_practice_back(draft["tried"], draft["kinds"]) if asked else self.tell_again()
        kind, reply = likely(answers["kind"]), answers.get("answer", {"yes": 0, "no": 0})
        if reply["yes"] >= SURE:
            return self.end_practice()
        if kind == "real":
            self.stop_tour()
            return self.find_worker()
        if kind == "stop":
            return self.leave_practice()
        kinds = [topic for topic in READ if answers["kind"][topic] >= ALSO_TOLD]
        if reply["no"] >= LIKELY and not kinds:
            return self.practise_again()
        if kind == "again":
            return self.read_practice_back(draft["tried"], draft["kinds"]) if asked else self.tell_again()
        if kind == "unclear":
            return self.say("yes_or_no") if asked else self.help_to_practise()
        words = [*draft["tried"], f"{LATER}{said}"] if asked else [said]
        text = self.read_practice_back(words, kinds or (draft["kinds"] if asked else []))
        return f"{before} {text}".strip()

    def help_to_practise(self) -> str:
        self.settled = "ask"
        if line := self.new_line("try_help"):
            self.remember(lines=[line], spoke=self.call.language)
            return self.lines_of([line])
        return self.leave_practice()

    def read_practice_back(self, words: list[str], kinds: list[str]) -> str:
        told = [text for kind in kinds if (text := self.understood(kind, words))]
        own = " / ".join(line.removeprefix(LATER).strip(" .।,") for line in words)
        return self.ask_about_practice("; ".join(told) or shorten(own, 300, placeholder=""), words, kinds)

    def ask_about_practice(self, about: str, words: list[str], kinds: list[str]) -> str:
        text = self.say("try_read", about=about)
        before = (self.call.draft or {}).get("read_back")
        # Without words and fields, so that nothing of it can be kept when the call ends.
        self.start_draft(PRACTICE, [])
        self.call.draft = {
            **self.call.draft, "fields": {}, "shown": {}, "read_back": text, "language": self.call.language, "tried": words, "kinds": kinds,
        }
        self.call.state, self.settled = "confirming", ""
        self.remember(tour=PRACTICE)
        return self.say("yes_or_no") if text == before else text

    def understood(self, kind: str, words: list[str]) -> str:
        """What a real report would be read back as, or nothing if a part of it is missing."""
        try:
            shape = self.sarvam.extract(instructions(kind, self.language_name()), "\n".join(words), SHAPES[kind])
        except SarvamUnavailable:
            return ""
        return self.phrase_of(kind, shape, " ".join(words))

    def phrase_of(self, kind: str, shape, said: str) -> str:
        fields = {"summary": "", "summary_en": ""}
        try:
            if kind == "attendance":
                half_days, minutes = rules.work_out_attendance(shape, None)
                day = self.today - timedelta(days=shape.day == "yesterday")
                fields |= {"day": day.isoformat(), "half_days": half_days, "overtime_minutes": minutes}
            elif kind == "advance":
                fields |= {"amount_rupees": rules.check_advance(shape.amount_rupees)}
            else:
                if shape.last_day == "not_said" and not shape.number_of_days and not names_more_than_a_day(said):
                    shape = shape.model_copy(update={"last_day": shape.first_day, "last_date": shape.first_date, "last_month": shape.first_month})
                start, end, _ = rules.work_out_leave(shape, self.today)
                fields |= {"leave_from": start.isoformat(), "leave_to": end.isoformat()}
        except (rules.Missing, rules.NotAllowed):
            return ""
        return self.phrase({"topic": kind, "fields": fields, "about": None})

    def practise_shape(self, kind: str, shape) -> str:
        """The phone agent can pass on a report without the words."""
        told = self.phrase_of(kind, shape, "") if kind in READ and shape else ""
        if told:
            return self.ask_about_practice(told, [told], [kind])
        return self.help_to_practise()

    def practise_again(self) -> str:
        self.call.state, self.call.draft = "identity", None
        line = self.new_line("practise_again")
        if not line:
            return self.leave_practice()
        self.remember(tour=PRACTICE, lines=[line], spoke=self.call.language)
        self.settled = "ask"
        return self.lines_of([line])

    def end_practice(self) -> str:
        return self.guide(self.new_line("try_done") or "try_done 1")

    def leave_practice(self) -> str:
        return f"{self.okay()}. {self.guide()}"
