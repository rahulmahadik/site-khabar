"""The talk with a caller who is not on the list: someone from outside, a new worker, or a worker on another phone.

What they have said stays known for the whole call, so nothing is asked twice, and every question comes once. Whoever
has no ID goes on without one."""

from difflib import SequenceMatcher
from textwrap import shorten

from sqlmodel import Session, select

from app import identity, visitor_info, visits
from app.about_line import (
    LANGUAGE_QUESTION,
    NEXT_QUESTION,
    PRACTICE,
    SAFETY_QUESTION,
    TOUR_QUESTION,
    Tour,
    likely,
)
from app.amounts import brings_something, got_lost
from app.languages import ENGLISH, say, ways
from app.models import Call, Site, Worker, new_id
from app.noting import LIKELY, REPLY_QUESTION, SURE
from app.parts import words_of
from app.site_words import (
    has_grown,
    is_only_a_number,
    nothing_more,
    numbers_in,
    only_says_hello,
    plain_no,
    plain_yes,
    starts_with_yes,
)
from app.spoken_numbers import digit_runs, spoken_id
from app.topics import LATER, TOPICS, IdentityShape, VisitShape, instructions

HELP_QUESTION = {"type": "noul", "instructions": f"Is this true of the caller: {TOPICS['help']}?"}
VISITOR_QUESTION = {
    "type": "noul",
    "instructions": "Does the caller tell that they come from outside: they are a driver, brought or will bring a delivery, "
    "supply goods, live next door, are a client or a visitor, are looking for a job here, or give feedback or a complaint "
    "about the site? It is false for only a question, a greeting, a yes, a name, a number, or a worker telling about "
    "their own work, pay, leave or tools.",
}
WORKER_QUESTION = {
    "type": "noul",
    "instructions": "Does the caller say that they work on this site, give an employee ID, "
    "or tell or ask about their own day at work, attendance, leave or pay? It is false for only a name, a company, a rating, "
    "someone who is looking for a job, or words about a delivery or a visit.",
}
STARTS_QUESTION = {
    "type": "noul",
    "instructions": "Does the caller say that they are a new worker here, that today is their first day at work, that they "
    "want to register as a worker, or that they came to work? It is false for a driver, a supplier, a visitor or someone "
    "who is still looking for a job.",
}
VISIT_REPLY_QUESTION = REPLY_QUESTION | {
    "instructions": "A visitor's words were read back to them, or they were asked a question. What did they answer?",
}
NOBODY_YET = {
    "said": [], "name": "", "name_en": "", "is": "", "call_back": False, "saved": False,
    # What a yes means in the tour, its last lines and their language, and whether they have told why they call.
    "tour": "", "lines": [], "spoke": "", "why": False,
    # What holds in the practice, as a form, and all the words it was told with.
    "parts": {}, "practised": [],
    # They have only asked what this is. The dangers they had told before the practice.
    "only_asked": False, "alerts_before": [],
}
MARK = "visit_ask_rating"
SAME_NAME = 0.6


def once(call: Call, key: str) -> str:
    """The sentence, if it was not said in this call yet."""
    if f"{key} 0" in call.told:
        return ""
    call.told = [*call.told, f"{key} 0"]
    return ways(call.language, key)[0]


def ask_who(session: Session, call: Call) -> str:
    """First the ID, then the name and what it is about, and then only a message."""
    shared = bool(identity.with_phone(session, call.phone))
    if shared:
        line = once(call, "ask_id_shared")
    else:
        line = once(call, "ask_identity") and f"{say(call.language, 'not_registered')} {say(call.language, 'ask_identity')}"
    if line := line or once(call, "no_id"):
        return line
    call.state, call.draft = "message", None
    return say(call.language, "ask_message")


def is_named(shape: IdentityShape, said: list[str]) -> bool:
    """The model gives a name even when none was said. A spelling may differ, such as Ramesh and Rameesh. A name in
    other letters than the words cannot be compared, so it counts."""
    spoken, names = words_of(" ".join(said)), words_of(f"{shape.name} {shape.name_en}")
    if shape.name.isascii() and any(not word.isascii() for word in spoken):
        return True
    return are_alike(names, spoken)


def are_alike(names: list[str], others: list[str]) -> bool:
    return any(SequenceMatcher(None, name, other).ratio() >= SAME_NAME for name in names for other in others)


def joined(before: list[str], said: str) -> list[str]:
    """A sentence that came once more with more of it takes the place of its start."""
    return [*(words for words in before if words != said and not has_grown(words, said)), said]


class FromOutside(Tour):
    """The part of a conversation before the caller is known."""

    settled = ""

    @property
    def guest(self) -> dict:
        return NOBODY_YET | (self.call.guest or {})

    def remember(self, **known) -> None:
        self.call.guest = self.guest | known

    def so_far(self) -> list[str]:
        """Everything they told, without the numbers that answered nothing."""
        said = self.turn.said
        return self.guest["said"] if not said or is_only_a_number(said) else joined(self.guest["said"], said)

    def sort(self, questions: dict, asked: str = "") -> dict | None:
        answers = self.ask_or_guess(questions, asked)
        if answers and answers.get("safety", 0) >= LIKELY and not self.no_danger:
            self.hear_danger(answers)
        return answers

    def hear_unknown(self) -> str:
        open_question, tour = (self.call.draft or {}).get("read_back", ""), self.guest["tour"]
        if self.practises:
            return self.hear_practice()
        if self.call.state == "message":
            return self.hear_message()
        if self.call.state == "confirming":
            return self.hear_about_the_visit(open_question)
        said, visiting = self.turn.said, self.call.state == "visiting"
        if nothing_more(said):
            return self.finish()
        if not visiting and (started := self.start_if_they_try()):
            return started
        if self.has_not_begun and only_says_hello(said) and (told := self.tell_how_to_begin()):
            return told
        if tour and (plain_yes(said) or plain_no(said)):
            return self.say_yes_on_tour() if plain_yes(said) else self.say_no_on_tour()
        answers = self.sort(
            ({"next": NEXT_QUESTION, "language": LANGUAGE_QUESTION} if tour else {})
            | {
                "safety": SAFETY_QUESTION, "help": HELP_QUESTION, "visitor": VISITOR_QUESTION, "worker": WORKER_QUESTION,
                "starts": STARTS_QUESTION, "asks": visitor_info.ASKS, "wants": visitor_info.WANTS,
                "tour": TOUR_QUESTION, "finished": self.finished_question(self.guest["saved"]),
            },
            open_question or (self.lines_of(self.guest["lines"]) if tour else ""),
        )
        if answers is None or self.turn.alerted or self.call.danger:
            self.stop_tour()
            if answers is None:
                self.remember(said=self.so_far())
            return open_question if visiting else self.ask_who_it_is()
        # "I brought 1001 bricks" is an amount, unless they also say that they work here.
        if self.names_a_worker(said) and (answers["worker"] >= LIKELY or not brings_something(said)):
            self.remember(why=self.guest["why"] or not is_only_a_number(said))
            return self.find_worker()
        is_visitor = answers["visitor"] >= LIKELY and answers["visitor"] >= answers["starts"]
        is_visitor |= brings_something(said) and max(answers["worker"], answers["starts"]) < LIKELY
        works = max(answers["worker"], answers["starts"]) >= LIKELY and not is_visitor
        wants = [] if works else visitor_info.wanted(answers["asks"], answers["wants"])
        if tour and not brings_something(said) and (text := self.go_on_with_tour(answers, wants, is_visitor, works)):
            return text
        # A friend is a visitor too. Only who has told why they call, such as a driver, gets no tour.
        gives_an_id = any(len(run) > 2 for run in digit_runs(said))
        about_it = self.asks_about_it(answers, wants) and not (works or visiting or brings_something(said) or gives_an_id)
        if about_it and not (is_visitor and (self.guest["why"] or answers["tour"] < LIKELY)):
            return self.tell_and_start() if answers["tour"] >= LIKELY and not tour else self.give_tour()
        if answers["finished"] >= SURE and not (is_visitor or works or wants):
            return self.finish()
        if works:
            self.stop_tour()
            self.remember(**{"is": "new" if answers["starts"] >= LIKELY else "worker", "why": True})
            return self.find_worker()
        if wants:
            return self.answer_a_question(wants, is_visitor)
        if visiting or is_visitor:
            return self.fill_visit(self.so_far())
        if tour and likely(answers["next"]) != "name" and (text := self.bring_back_to_tour()):
            return text
        if self.guest["is"] == "visitor":
            return once(self.call, "visitor_can") or self.finish()
        return self.find_worker()

    def names_a_worker(self, said: str) -> bool:
        number = spoken_id(said, "")
        return bool(number) and self.session.exec(select(Worker.id).where(Worker.number == int(number[:9]))).first() is not None

    def ask_who_it_is(self) -> str:
        return ask_who(self.session, self.call)

    # Questions about the site

    def answer_a_question(self, wants: list[str], tells_too: bool) -> str:
        """In the manager's words. What they do not cover is noted for the manager."""
        told = visitor_info.answer(self.session, self.sarvam, wants, self.turn.said, self.call.language)
        self.remember(**{"is": "visitor"})
        if tells_too:
            return f"{told} {self.fill_visit(self.so_far())}".strip()
        if not told:
            return self.note_question()
        self.settled = "done"
        if not visitor_info.covers(self.session, wants, self.turn.said):
            # A visit that is still open stays as it is.
            question = {"id": new_id(), "said": [self.turn.said], "fields": self.question_fields()}
            visits.keep(self.session, self.call, question, self.now, call_back=self.guest["call_back"])
            self.settled, told = "saved", f"{told} {once(self.call, 'question_noted')}".strip()
        return f"{told} {self.once('more')}".strip()

    def question_fields(self) -> dict:
        return self.visit_fields("question", shorten(self.turn.said, 600, placeholder=""))

    def note_question(self) -> str:
        """Kept also without a yes. The yes is only for being called back."""
        self.start_draft("question", [self.turn.said])
        self.set_fields(self.question_fields(), {"About": visits.ABOUT["question"]})
        can = "" if visitor_info.sites_with_words(self.session) else once(self.call, "visitor_can")
        offer = "" if self.call.phone.startswith("hidden:") else once(self.call, "site_not_known")
        if offer:
            return self.ask_yes_or_no(f"{can} {offer}".strip())
        return self.keep_question(self.guest["call_back"], once(self.call, "question_noted") or f"{self.okay()}. {self.once('more')}")

    def keep_question(self, call_back: bool, line: str) -> str:
        visits.keep(self.session, self.call, self.call.draft, self.now, call_back=call_back)
        self.remember(call_back=call_back, saved=True)
        self.call.state, self.call.draft, self.call.misses = "identity", None, 0
        self.settled = "saved"
        return line.strip()

    # A visit

    def visit_fields(self, about: str, summary: str, summary_en: str = "", site: str = "", rating: int | None = None) -> dict:
        guest = self.guest
        return {
            "name": guest["name"], "name_en": guest["name_en"], "site": site, "about": about, "rating": rating,
            "summary": summary, "summary_en": summary_en,
        }

    def fill_visit(self, said: list[str]) -> str:
        """Asks once for what is missing, and reads the rest back. A visitor needs no ID and hears nothing about the site."""
        before = self.call.draft or {}
        if before.get("asked") == MARK and (is_only_a_number(self.turn.said) or plain_no(self.turn.said)):
            given = next((number for number in sorted(numbers_in(self.turn.said)) if 1 <= number <= 5), None)
            self.call.draft = {**before, "fields": before["fields"] | {"rating": given}}
            return self.read_visit_back()
        said = said or [self.turn.said]
        shape = self.read_visit(said)
        if not shape.summary.strip() and before.get("asked") == "visit_ask_words":
            # Next to all the rest the answer itself can get lost.
            shape = self.read_visit([self.turn.said])
            shape.summary = shape.summary.strip() or self.turn.said
        name = shape.name_en if self.call.language == ENGLISH and not shape.name.isascii() else shape.name
        if name := name.strip(" .।,")[:80]:
            self.remember(name=name, name_en=shape.name_en.strip()[:80])
        self.stop_tour()
        self.remember(said=said, why=True, **{"is": "visitor"})
        summary = shape.summary.strip()[:600]
        about = "other" if shape.about == "not_said" else shape.about
        rating = shape.rating if 1 <= shape.rating <= 5 else None
        self.start_draft("visit", said)
        in_short, english = summary or shorten(" / ".join(said), 600, placeholder=""), shape.summary_en.strip()[:600]
        if got_lost(said, in_short, rating):
            # Only the turns with an amount or a thing in them: who they are is said already.
            own = " ".join(words.removeprefix(LATER).strip(" .।,") + ("।" if "।" in words else ".") for words in said if got_lost([words], ""))
            in_short, english = shorten(own, 600, placeholder=""), ""
        self.set_fields(self.visit_fields(about, in_short, english, shape.site.strip()[:80], rating), {})
        told = shape.read_back.strip()
        self.call.draft = {**self.call.draft, "told": "" if got_lost(said, told, rating) else told}
        self.call.state = "visiting"
        missing = [
            ("visit_ask_name", not self.guest["name"]),
            # "I am new, I am a driver" does not tell yet what they came for.
            ("visit_ask_words", not (summary and shape.read_back.strip()) and shape.about in ("not_said", "other")),
            (MARK, about == "feedback" and rating is None),
        ]
        for key, is_missing in missing:
            if is_missing and (question := once(self.call, key)):
                self.call.draft = {**self.call.draft, "asked": key}
                return self.ask_in_words(question)
        return self.read_visit_back()

    def read_visit(self, said: list[str]) -> VisitShape:
        return self.sarvam.extract(instructions("visit", self.language_name()), "\n".join(said), VisitShape)

    def read_visit_back(self) -> str:
        fields = self.call.draft["fields"]
        about, name, rating = fields["about"], fields["name"], fields["rating"]
        shown = ({"Name": name} if name else {}) | {"About": visits.ABOUT[about]} | ({"Rating": f"{rating} of 5"} if rating else {})
        self.set_fields(fields, shown)
        mark = f" {self.say('visit_rating', rating=rating)}" if rating else ""
        told = self.call.draft.get("told")
        words = shorten(told or fields["summary"], 300, placeholder="").strip(" .।,")
        if told and name:
            words = words[:1].lower() + words[1:]
        text = self.say("confirm_visit" if told else "confirm_visit_words", name=name, words=words, rating=mark).removeprefix(", ")
        text = text[:1].upper() + text[1:]
        if self.demo and self.sarvam and self.call.language != ENGLISH and (english := self.english_of(fields["summary"], fields["summary_en"])):
            mark = f" {say(ENGLISH, 'visit_rating', rating=rating)}" if rating else ""
            line = say(ENGLISH, "confirm_visit_words", name=fields["name_en"] or name, words=english.strip(" ."), rating=mark).removeprefix(", ")
            self.in_english[text] = line[:1].upper() + line[1:]
        return self.ask_yes_or_no(text)

    def ask_yes_or_no(self, text: str) -> str:
        self.call.draft = {**self.call.draft, "read_back": text, "language": self.call.language}
        self.call.state = "confirming"
        self.turn.record = {"topic": "visit", "shown": self.call.draft["shown"]}
        return text

    def hear_about_the_visit(self, asked: str) -> str:
        said, topic = self.turn.said, self.call.draft["topic"]
        if nothing_more(said):
            return self.finish()
        if plain_yes(said):
            return self.save()
        if plain_no(said):
            return self.drop()
        if topic == "visit" and is_only_a_number(said) and len(said.split()) == 1:
            # A number alone changes nothing in what was read back, and it is no mark.
            return self.say("yes_or_no")
        answers = self.sort({"safety": SAFETY_QUESTION, "asks": visitor_info.ASKS, "wants": visitor_info.WANTS, "answer": VISIT_REPLY_QUESTION}, asked)
        if answers is None or self.turn.alerted or self.call.danger:
            return asked
        reply, wants = answers["answer"], visitor_info.wanted(answers["asks"], answers["wants"])
        if topic == "question":
            agrees = reply["yes"] >= SURE or (starts_with_yes(said) and reply["no"] < LIKELY)
            if agrees and wants in ([], ["other"]) and not brings_something(said):
                # What comes after the yes can say when to call.
                draft = self.call.draft
                told = [*draft["said"], said]
                words = shorten(" / ".join(told), 600, placeholder="")
                self.call.draft = {**draft, "said": told, "fields": draft["fields"] | {"summary": words}}
                return self.save()
            if reply["no"] >= LIKELY:
                return self.drop()
            # They go on with something else. The question is kept, and nobody has to call back without a yes.
            self.keep_question(agrees, "")
            self.settled = ""
            return self.hear_unknown()
        if reply["yes"] >= SURE and not got_lost([said], asked):
            return self.save()
        if wants and (told := visitor_info.answer(self.session, self.sarvam, wants, said, self.call.language)):
            return f"{told} {self.say('yes_or_no')}"
        if reply["no"] >= LIKELY:
            return self.drop()
        text = self.fill_visit([*self.call.draft["said"], f"{LATER}{said}"])
        return self.say("yes_or_no") if text == asked else text

    def save_visit(self) -> str:
        if self.practises:
            return self.danger_is_real() if self.call.draft.get("danger_told") else self.end_practice()
        if self.call.draft["topic"] == "question":
            return self.keep_question(True, self.say("call_back_yes"))
        visits.keep(self.session, self.call, self.call.draft, self.now)
        self.remember(said=[], saved=True)
        self.call.state, self.call.draft, self.call.misses = "identity", None, 0
        self.settled = "saved"
        if self.call.source == "phone":
            return self.say("visit_saved")
        self.call.state = "ended"
        return f"{self.say('visit_saved')} {self.say('goodbye', who='')}"

    def drop_visit(self) -> str:
        if self.practises:
            return self.danger_was_practice() if self.call.draft.get("danger_told") else self.practise_again()
        if self.call.draft["topic"] == "question":
            text = self.keep_question(False, self.say("call_back_no"))
            self.settled = "done"
            return text
        self.refused = "dropped"
        self.start_draft("visit", [])
        self.remember(said=[])
        self.call.state = "visiting"
        return f"{self.say('dropped')} {self.ask_in_words(once(self.call, 'visit_ask_words') or self.say('ask_topic'))}"

    def finish(self) -> str:
        """The end of the call is always polite. What had no yes yet is kept for a person to look at."""
        draft, guest, kept = self.call.draft or {}, self.guest, ""
        if draft.get("fields") and draft["topic"] in ("visit", "question"):
            visits.keep(self.session, self.call, draft, self.now, follow_up=draft["topic"] == "visit")
            kept = self.say("noted")
        elif draft.get("danger_told"):
            # Without an answer it stays with the site.
            kept = self.say("noted")
        elif draft.get("topic") == PRACTICE:
            kept = self.lines_of([self.new_line("try_done") or "try_done 1"])
        elif guest["said"] and (guest["is"] or guest["name"]):
            self.hold_message(guest["said"])
            kept = self.say("noted")
        self.remember(said=[], saved=True, tour="", parts={})
        self.call.state, self.call.draft, self.call.misses = "identity" if self.call.source == "phone" else "ended", None, 0
        self.settled = "done"
        return f"{kept} {self.say('goodbye', who='')}".strip()

    # Someone who works here

    def find_worker(self) -> str:
        before = self.call.draft["said"] if self.call.draft and self.call.draft["topic"] == "identity" else []
        said = [*before, self.turn.said]
        shape = self.sarvam.extract(instructions("identity", self.language_name()), "\n".join(said), IdentityShape)
        shape.employee_id = spoken_id(self.turn.said, shape.employee_id)
        if not is_named(shape, said):
            shape.name = shape.name_en = ""
        self.remember(said=self.so_far())
        return self.identify(shape, said)

    def identify(self, shape: IdentityShape, said: list[str]) -> str:
        """Takes the caller at their word and says who that is, or asks once for what would settle it. A name proves
        nothing: what is told from here on still waits for a check."""
        if name := shape.name.strip()[:80]:
            self.remember(name=name, name_en=shape.name_en.strip()[:80])
        guest, site = self.guest, shape.site.strip()[:80]
        match = identity.recognise(self.session, self.call.phone, [guest["name"], guest["name_en"]], site, shape.employee_id)
        if match.kind == "found":
            return self.now_talking_to(match.worker)
        self.call.state, question = "identity", ""
        if match.kind in ("new", "incomplete"):
            asked_for_id = "ask_identity 0" in self.call.told
            question = self.ask_a_new_one(site) if guest["name"] else once(self.call, "ask_name") if guest["is"] and asked_for_id else ""
            if self.worker:
                return question
        elif match.kind == "name_taken" or (match.kind == "shared_phone" and guest["name"]):
            question = once(self.call, "ask_id_name")
            if not question and guest["is"] == "new":
                return self.sign_up(guest["name"], site)
        elif match.kind != "shared_phone":
            question = once(self.call, {"no_such_id": "ask_id_again", "which_site": "ask_id_site"}[match.kind])
        # Only the site is missing here, so what was said stays. Otherwise start clean.
        self.start_draft("identity", said if match.kind == "which_site" else [])
        if question:
            return self.ask_in_words(question)
        if match.kind in ("incomplete", "shared_phone"):
            return self.leave_or_ask()
        return self.leave_a_message()

    def ask_a_new_one(self, site: str) -> str:
        """Signs them up as soon as it is clear that they came to work. The only site needs no name."""
        guest, sites = self.guest, self.session.exec(select(Site)).all()
        if not guest["is"] and not site and (question := once(self.call, "ask_here_to_work")):
            return question.format(name=guest["name"])
        site = site or (sites[0].name if len(sites) == 1 else "")
        return (not site and once(self.call, "ask_site")) or self.sign_up(guest["name"], site)

    def leave_or_ask(self) -> str:
        text = ask_who(self.session, self.call)
        return self.keep_all() if self.call.state == "message" and self.guest["is"] else text

    def leave_a_message(self) -> str:
        if self.guest["is"] and self.guest["said"]:
            return self.keep_all()
        self.call.state, self.call.draft = "message", None
        return self.say("ask_message")

    def keep_all(self) -> str:
        """They have told what it is about, so it goes to a person instead of one more question."""
        return self.keep_message(self.guest["said"])

    def for_workers_only(self) -> str:
        """The answer to someone who is not known, when the agent asks for something that only workers get."""
        if self.guest["is"] == "visitor" or self.guest["tour"]:
            return once(self.call, "visitor_private") or once(self.call, "visitor_can") or self.say("ask_topic")
        return ask_who(self.session, self.call)
