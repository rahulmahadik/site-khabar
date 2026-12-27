"""One spoken turn at a time: understand, note it and go on. One yes at the end of the call saves all of it."""

from datetime import date, datetime, timedelta
from functools import cached_property
from textwrap import shorten
from types import SimpleNamespace

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import call_back, callers, hours, identity, own_records, pins, records, roll_call, rules
from app import parts as parts_of
from app.about_line import SAFETY_QUESTION, TOUR_QUESTION
from app.danger_talk import DANGER_QUESTIONS, DangerTalk, is_danger, is_no_danger, sounds_hurt
from app.from_outside import FromOutside, are_alike, ask_who
from app.languages import (
    DEFAULT,
    NAMES,
    hello,
    language_of,
    names_a_danger,
    say,
    say_date,
    say_overtime,
    say_time,
    spoken_now,
    supported,
    with_day,
)
from app.models import (
    Alert,
    Answer,
    Attendance,
    Call,
    DayTimes,
    Emergency,
    EmergencyCall,
    PlanLine,
    Report,
    Review,
    Ride,
    Site,
    Turn,
    Worker,
    new_id,
    utc_now,
)
from app.notices import news_for
from app.noting import (
    LIKELY,
    MAX_MISSES,
    REPLY_QUESTION,
    SURE,
    UNCLEAR_TWICE,
    Notes,
    end_call,
    end_quiet_calls,
    id_after,
    in_own_words,
    left_open,
    without_wording,
)
from app.repeats import same_problem, text_of
from app.sarvam import Heard, Sarvam, SarvamUnavailable
from app.site_words import (
    A_SENTENCE,
    amounts_in,
    asks_about_pay,
    count_said,
    is_only_a_number,
    item_named,
    language_in,
    names_more_than_a_day,
    nothing_more,
    numbers_in,
    only_a_filler,
    plain_no,
    plain_yes,
    says_one,
    starts_with_no,
    takes_back,
    tells_of_a_past_advance,
    without_ending,
)
from app.spoken_numbers import digit_runs, one_by_one, spoken_id
from app.topics import (
    CHANGES,
    CORRECTED,
    IN_WORDS,
    LISTS,
    PAY,
    SHAPES,
    TOPICS,
    IdentityShape,
    Material,
    OwnNumbersShape,
    Tool,
    in_order,
    instructions,
)

MAYBE, UNLIKELY = 0.4, 0.25
# One note too many for the manager is better than a complaint that nobody reads.
WENT_WRONG, BESIDE_A_DAY = 0.5, 0.7
STALE_TURN = timedelta(minutes=2)

WHOSE_QUESTION = REPLY_QUESTION | {
    "instructions": "The worker was asked whether they are reporting for a coworker. What did the worker answer?"
}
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
FOR_OTHER_QUESTION = {
    "type": "noul",
    "instructions": "Is the caller reporting for another worker by name or ID, such as marking that "
    "worker's attendance, and not about themselves?",
}
FINISHED_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that the task given today is completely finished? "
    "A different task, or part of it, is not enough.",
}
# Words such as "today" in these mean another day once the day is over.
OF_ONE_DAY = ("attendance", "times", "transport", "leave")

MORE_QUESTION = {
    "type": "noul",
    "instructions": "The line has just said what it can do and offered to tell more. Does the caller want to hear more?",
}
# With one of these a person reads what went wrong. Any other note, such as a day of work, does not tell it.
READ_BY_A_PERSON = ("wish", "message", "work_update", "tools", "material", "leave", "advance", "cancel")
# These are answered at once, and there is nothing to save.
ANSWERED = ("todays_work", "help", "my_records")
CANCEL_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker want to cancel instead of answering the question?",
}


def topic_questions() -> dict:
    questions = {
        topic: {"type": "noul", "instructions": f"Is this true of the worker: {meaning}?"}
        for topic, meaning in TOPICS.items()
    }
    return questions | {"for_other": FOR_OTHER_QUESTION, "asks": ASKS_QUESTION, "trouble": TROUBLE_QUESTION, "wronged": WRONGED_QUESTION}


def as_waiting(draft: dict, tries: int = 0) -> dict:
    words = "\n".join(draft["said"])
    return {"topic": draft["topic"], "said": words, "danger": draft["danger"], "about": draft["about"], "tries": tries}


def without_doubles(items: list[dict], amount: str) -> list[dict]:
    """Two names for one thing count once. With two different amounts they stay two."""
    kept = []
    for item in items:
        name, much = item["fields"]["item"].lower(), item["fields"][amount]
        same = next((one for one in kept if name and one["fields"]["item"].lower() == name), None)
        if same is None or (much and same["fields"][amount] not in ("", 0, much)):
            kept.append(item)
        elif much and not same["fields"][amount]:
            kept[kept.index(same)] = item
    return kept


def iso(day: date | None) -> str:
    return day.isoformat() if day else ""


def with_what_was_known(item: dict, old: Report) -> dict:
    """"For tomorrow" adds a day to what was asked for before, and a new quantity keeps the day."""
    fields = item["fields"]
    if fields["needed_on"] and not fields["quantity"]:
        return item | {"fields": fields | {"quantity": old.quantity, "spoken": old.spoken}, "shown": item["shown"] | {"How much": old.quantity or "Not said"}}
    if old.needed_on and not fields["needed_on"]:
        return item | {"fields": fields | {"needed_on": iso(old.needed_on)}, "shown": item["shown"] | {"Needed": f"{old.needed_on:%d %b %Y}"}}
    return item


def in_place_of(item: dict, old: Report) -> dict:
    was = records.describe(old)
    return item | {
        "fields": item["fields"] | {"replaces": old.id, "old": was},
        "shown": item["shown"] | {"In place of": was},
    }


class TurnInProgress(Exception):
    pass


class CallEnded(Exception):
    pass


def decisions_text(session: Session, call: Call, now: datetime) -> str:
    """Answers and closed issues, spoken the next time the worker calls."""
    language, today = call.language, now.date()
    spoken = [line + " " for line in call_back.news(session, call, now)]
    for report in rules.new_decisions(session, call.worker_id, call.id):
        spoken.append(own_records.decision(language, report) + " ")
    for report in rules.newly_closed(session, call.worker_id, call.id, today):
        summary = shorten(report.summary, 120, placeholder="").strip(" .।,")
        spoken.append(say(language, "issue_closed", summary=summary) + " ")
    return "".join(spoken)


def own_words(name: str, *said: str) -> str:
    """The first of these that is not in English. The name in English is for the console."""
    spoken = (words.strip(" .।,") for words in said)
    return next((words for words in spoken if words and not words.isascii()), name)


def ask_if_safe(session: Session, call: Call, worker: Worker | None) -> str:
    """While an emergency alert is on, this comes before anything else for a worker who has not answered it."""
    missed = roll_call.waiting_for(session, worker, call.phone)
    if missed is None:
        return ""
    call.roll_call = missed.id
    session.add(call)
    text = session.get(Emergency, missed.emergency_id).texts[missed.language].strip(" .।")
    return say(call.language, "alert_on_site", alert=text)


def greet(session: Session, call: Call, worker: Worker | None, now: datetime) -> str:
    """The hello and the welcome come once, before any news."""
    end_quiet_calls(session, now, call.phone, but=call.id)
    held = callers.held_back(session, call)
    if held:
        return say(call.language, held)
    if worker is None:
        outside = "" if identity.with_phone(session, call.phone) else f" {say(call.language, 'ask_visitor')}"
        # The greeting always starts with the ID, also if it is sent twice.
        call.told = [line for line in call.told if line not in ("ask_identity 0", "ask_id_shared 0")]
        return f"{hello(call.language, now)} {ask_who(session, call)}{outside}"
    if asked := ask_if_safe(session, call, worker):
        return asked
    today = now.date()
    own_phone = worker.phone == call.phone
    news = decisions_text(session, call, now) if own_phone else ""
    news += news_for(session, call, worker, today)
    # The manager's question is the last thing they hear, so that their next words are the answer to it.
    question = call_back.question_for(session, call, now) if own_phone else ""
    return f"{hello(call.language, now, worker.name)} {news}{question or say(call.language, 'ask_topic')}"


def open_call(session: Session, phone: str, language: str = DEFAULT, worker: Worker | None = None, **more) -> Call:
    """A phone with one owner names the caller. Any other phone has to be asked, unless it has proved whose it is."""
    owners = [worker] if worker else identity.with_phone(session, phone)
    worker = owners[0] if len(owners) == 1 else None
    return Call(
        phone=phone,
        worker_id=worker.id if worker else None,
        language=supported(owners[0].language if owners else language),
        state="listening" if worker else "identity",
        **more,
    )


def start_call(session: Session, phone: str, now: datetime, language: str = DEFAULT, **more) -> tuple[Call, str]:
    call = open_call(session, phone, language, created_at=now, **more)
    session.add(call)
    session.flush()
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    greeting = call.last_line = greet(session, call, worker, now)
    session.commit()
    return call, greeting


def claim_turn(session: Session, call: Call, turn_id: str) -> Turn | None:
    """Returns the finished turn if this one was already handled, otherwise claims it."""
    turn = session.get(Turn, turn_id)
    if turn is None:
        session.add(Turn(id=turn_id, call_id=call.id))
        try:
            session.commit()
            return None
        except IntegrityError:
            session.rollback()
            raise TurnInProgress from None
    if turn.call_id != call.id:
        raise TurnInProgress
    if turn.done:
        return turn
    if utc_now() - turn.started_at < STALE_TURN:
        raise TurnInProgress
    turn.started_at = utc_now()
    session.commit()
    return None


def take_turn(
    session: Session, sarvam: Sarvam, call: Call, turn_id: str, parts: list[tuple[bytes, str]], now: datetime, typed: str = ""
) -> Turn:
    finished = claim_turn(session, call, turn_id)
    if finished:
        return finished
    heard = None
    try:
        if call.state == "ended":
            raise CallEnded
        turn = session.get(Turn, turn_id)
        known = call.language if call.worker_id else "unknown"
        if typed:
            heard = Heard(typed, language_of(typed, call.language))
        for audio, mime in parts:
            more = sarvam.transcribe(audio, mime, known)
            heard = heard.then(more) if heard else more
        if heard.text:
            known_now = call.language if call.worker_id else spoken_now(heard.language, heard.text, call.language)
            call.language = language_in(heard.text, known_now)
        turn.said = heard.text
        # Nothing may be half written while a model is thinking, or every other call has to wait.
        with session.no_autoflush:
            turn.reply = call.last_line = Conversation(session, sarvam, call, turn, now).reply()
        turn.done, call.last_at = True, utc_now()
        session.add_all([call, turn])
        session.commit()
        return turn
    except Exception:
        saved = after_a_failure(session, call, turn_id, heard.text if heard else "", now)
        if saved:
            return saved
        raise


def after_a_failure(session: Session, call: Call, turn_id: str, said: str, now: datetime) -> Turn | None:
    """Keeps a danger that was heard. Without one, the turn is free to be tried again."""
    session.rollback()
    abandoned = session.get(Turn, turn_id)
    if said and (names_a_danger(said) or was_alerted(session, turn_id)):
        return keep_only_the_danger(session, call, abandoned, said, now)
    if abandoned and not abandoned.done:
        session.delete(abandoned)
        session.commit()
    return None


def was_alerted(session: Session, turn_id: str) -> bool:
    return session.exec(select(Alert).where(Alert.turn_id == turn_id)).first() is not None


def keep_only_the_danger(session: Session, call: Call, turn: Turn, said: str, now: datetime) -> Turn:
    """The words were heard and then something failed. The danger in them is still asked about."""
    turn.said = said
    conversation = Conversation(session, None, call, turn, now)
    conversation.alert(hurt=names_a_danger(said))
    turn.reply, turn.done = conversation.danger_heard(), True
    session.add_all([call, turn])
    session.commit()
    return turn


class Conversation(Notes, DangerTalk, FromOutside):
    def __init__(
        self, session: Session, sarvam: Sarvam | None, call: Call, turn: Turn, now: datetime
    ):
        self.session = session
        self.sarvam = sarvam
        self.call = call
        self.turn = turn
        self.now = now
        self.today = now.date()
        self.refused = ""
        self.begin_notes()
        self.not_sorted, self.no_danger, self.trouble = None, "", ""
        self.corrected = self.heard = None
        self.worker = session.get(Worker, call.worker_id) if call.worker_id else None

    @property
    def site(self) -> Site | None:
        known = self.worker and self.worker.site_id
        return self.session.get(Site, self.worker.site_id) if known else None

    @property
    def shift_day(self) -> date:
        """At four in the morning a night shift is still working on yesterday's date."""
        return hours.shift_day(self.site, self.now)

    @property
    def subject(self) -> Worker | None:
        """The worker the current draft is about, which can be someone else."""
        about = (self.call.draft or {}).get("about")
        return self.session.get(Worker, about) if about else self.worker

    @property
    def may_hear_private(self) -> bool:
        """Money and plans are told only to the worker's own registered phone."""
        subject = self.subject
        return subject is self.worker and subject is not None and subject.phone == self.call.phone

    @property
    def gave_pin(self) -> bool:
        return self.call.pin_was_right and self.subject is self.worker and self.worker is not None

    def is_proven(self, topic: str) -> bool:
        """The right PIN on another phone is enough for everything but pay."""
        known = self.may_hear_private or (self.gave_pin and topic not in PAY)
        return known and self.subject.verified and self.subject.left_on is None

    def say(self, key: str, **values) -> str:
        return say(self.call.language, key, **values)

    def reply(self) -> str:
        if not self.turn.said:
            return self.hear_silence()
        self.call.silences = 0
        if self.call.danger:
            return self.hear_danger_answer()
        if self.call.roll_call:
            return self.hear_if_safe()
        if self.held:
            return self.hear_held_back()
        if self.call.asked_by_manager and self.call.state == "listening":
            return self.hear_answer()
        handler = {
            "identity": self.hear_unknown,
            "visiting": self.hear_unknown,
            "message": self.hear_message,
            "pin": self.hear_pin,
            "whose": self.hear_whose,
            "listening": self.hear_topics,
            "clarifying": self.hear_missing_detail,
            "confirming": self.hear_confirmation,
        }[self.call.state]
        return self.danger_first(handler())

    def danger_first(self, text: str) -> str:
        """While a worker is asked about a danger, everything else waits. A stranger hears the advice and goes on."""
        if self.call.danger:
            return self.danger_heard()
        return f"{self.danger_heard()} {text}" if self.turn.alerted else text

    def go_on_after_danger(self) -> str:
        """The talk stands where it stood. What was told in the same breath is taken now."""
        if self.call.state == "listening":
            try:
                return self.go_on() if self.guest["said"] else self.go_through()
            except SarvamUnavailable:
                self.session.rollback()
                return self.tell()
        if self.call.state == "pin":
            return self.say("ask_pin")
        if self.call.state == "identity":
            return ask_who(self.session, self.call)
        return (self.call.draft or {}).get("read_back", "")

    @cached_property
    def held(self) -> str:
        return callers.held_back(self.session, self.call)

    def hear_held_back(self) -> str:
        """Only a danger is taken from a blocked number or one that calls too often. Other words are not kept."""
        self.refused = self.held
        try:
            answers = self.sarvam.decide({"worker_said": self.turn.said}, DANGER_QUESTIONS)
            dangerous = is_danger(answers)
        except SarvamUnavailable:
            answers, dangerous = None, False
        if dangerous or names_a_danger(self.turn.said):
            if not self.told_before(self.turn.said):
                self.alert(hurt=sounds_hurt(answers, self.turn.said))
            return self.danger_heard()
        self.turn.said = ""
        return self.say(self.held)

    def alert(self, words: str = "", hurt: bool = False) -> None:
        super().alert(words, hurt)
        if hurt and self.call.worker_id:
            roll_call.someone_is_hurt(self.session, self.call, words or self.turn.said)

    def hear_if_safe(self) -> str:
        """The answer of a worker who rang back. Only a clear yes makes them safe."""
        asked = self.session.get(EmergencyCall, self.call.roll_call)
        line = roll_call.hear(self.session, self.sarvam, asked, self.turn.said, rang_back=self.call.id)
        if line != "alert_again":
            self.call.roll_call = None
        return f"{self.say(line)} {self.say('ask_topic')}" if line == "alert_safe" else self.say(line)

    def hear_answer(self) -> str:
        """Kept for the manager in the worker's own words. Nothing is noted or decided from it, but a danger comes first."""
        try:
            self.ask({}, self.session.get(Answer, self.call.asked_by_manager).spoken)
        except SarvamUnavailable:
            if names_a_danger(self.turn.said):
                self.hear_danger()
        if self.call.danger or self.turn.alerted:
            call_back.ask_next_time(self.session, self.call)
            return self.danger_first(self.say("ask_topic"))
        call_back.answered_in(self.session, self.call, self.turn.said)
        return f"{self.say('back_noted')} {self.say('ask_topic')}"

    def hear_silence(self) -> str:
        """One gentle reminder, then the summary. If nobody answers that, a person looks at what was noted."""
        if self.call.danger:
            return self.no_clear_answer()
        self.call.silences += 1
        if self.call.silences == 1:
            return self.say("alert_again" if self.call.roll_call else "not_heard")
        if self.call.silences == 2 and self.call.noted and self.call.state == "listening":
            return self.sum_up()
        kept = f"{self.say('kept')} " if left_open(self.call) else ""
        end_call(self.session, self.call, self.now)
        return f"{kept}{self.say('silent_end')}"

    def ask(self, questions: dict, asked: str = "") -> dict:
        state = {"worker_said": self.turn.said}
        if asked:
            state["phone_line_asked"] = asked
        answers = self.sarvam.decide(state, DANGER_QUESTIONS | questions)
        self.no_danger = max(answers["now"], key=answers["now"].get) if is_no_danger(answers) else ""
        # A full day with overtime can sound a little like pay that did not come.
        enough = BESIDE_A_DAY if answers.get("attendance", 0) >= SURE else WENT_WRONG
        wrong = max(answers.get("trouble", 0), answers.get("wronged", 0))
        self.trouble = self.turn.said if wrong >= enough else ""
        if is_danger(answers):
            self.hear_danger(answers)
        return answers

    def ask_or_guess(self, questions: dict, asked: str = "") -> dict | None:
        """Nothing if the model that sorts cannot be reached. A danger word is heard even then."""
        try:
            return self.ask(questions, asked)
        except SarvamUnavailable as error:
            self.not_sorted = error
            if names_a_danger(self.turn.said) and not self.turn.alerted:
                self.hear_danger()
            return None

    def hear_danger(self, answers: dict | None = None) -> None:
        if not self.turn.alerted and not self.told_before(self.turn.said):
            self.alert(hurt=sounds_hurt(answers, self.turn.said))

    def hear_safety_first(self) -> None:
        """A danger is taken from anyone."""
        answers = self.ask({"safety": SAFETY_QUESTION})
        if answers["safety"] >= LIKELY and not self.no_danger:
            self.hear_danger(answers)

    def now_talking_to(self, worker: Worker) -> str:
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
            self.session.flush()
            self.session.delete(wrong)
        return self.say("ask_identity")

    @property
    def may_be_someone_else(self) -> bool:
        return self.worker is not None and not self.call.noted and (self.worker.phone != self.call.phone or not self.worker.verified)

    def hear_pin(self) -> str:
        """Code compares the digits. They are never sent on to a model or kept with the words."""
        given = "".join(digit_runs(self.turn.said))
        words = " ".join(word for word in self.turn.said.split() if not digit_runs(word))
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
            self.clear()
            return self.welcome(self.say("pin_right") + " ")
        if pins.is_locked(self.worker, self.now):
            return self.go_on_without_pin("pin_locked")
        return self.say("pin_wrong")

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

    def take_up(self, sentences: list[str]) -> None:
        """What they told before the line knew them was only waiting for that."""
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
                # Next to the report stands who they are, and that is known now.
                self.call.waiting = [item for item in self.call.waiting if item["topic"] not in (parts_of.NOT_CLEAR, *passed)]
            if self.call.waiting or self.turn.alerted:
                return
            if answers["asks"] >= LIKELY:
                self.put_in_line("message", earlier)
            elif len(before.split()) >= A_SENTENCE and not self.gave_their_name():
                self.put_in_line(parts_of.NOT_CLEAR, before)
        finally:
            self.turn.said = said

    def gave_their_name(self) -> bool:
        """A name that is not the one of the worker behind the ID may never have been said."""
        return are_alike(parts_of.words_of(f"{self.guest['name']} {self.guest['name_en']}"), parts_of.words_of(self.worker.name))

    def put_in_line(self, topic: str, said: str) -> None:
        self.call.waiting = [*self.call.waiting, {"topic": topic, "said": said, "danger": False, "about": None}]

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
        if nothing_more(self.turn.said):
            return self.finish()
        answers = self.sort({"safety": SAFETY_QUESTION, "tour": TOUR_QUESTION}, self.say("ask_message"))
        if answers and answers["tour"] >= LIKELY and not self.turn.alerted and not self.guest["why"]:
            return self.give_tour()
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

    def find_whose(self, said: list[str]) -> str:
        return self.go_through() if self.is_told_whose(said) else self.ask_whose(said)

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
        return self.tell(self.ask_for("ask_other_id"))

    def hear_whose(self) -> str:
        answers = self.ask({"cancel": CANCEL_QUESTION}, self.call.draft["read_back"])
        if self.call.danger:
            return ""
        if answers["cancel"] >= SURE:
            self.refused = "dropped"
            self.call.waiting = [item for item in self.call.waiting if item["about"] != "ask"]
            self.clear()
            self.answers.append(self.say("dropped"))
            return self.go_through()
        return self.find_whose([*self.call.draft["said"], self.turn.said])

    def topic_questions(self) -> dict:
        """Everything that is asked about one turn goes in one request."""
        questions = topic_questions() | {"finished": self.finished_question(bool(self.call.noted)), "turn": self.turn_question()}
        return questions | ({"not_me": NOT_ME_QUESTION} if self.may_be_someone_else else {})

    def topics_in(self, answers: dict) -> list[str]:
        return sorted((topic for topic in TOPICS if answers[topic] >= LIKELY), key=lambda topic: -answers[topic])

    def hear_topics(self) -> str:
        if takes_back(self.turn.said) and self.has_wishes():
            return self.take_back()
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
        questions = self.topic_questions() | self.questions_about_notes() | ({"more": MORE_QUESTION} if offer else {})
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
        short = self.hear_short_answer(answers)
        if short:
            return short
        if offer and answers["more"] >= LIKELY and max(answers[topic] for topic in TOPICS if topic != "help") < SURE:
            # "Tell me more" on its own can sound a little like many things.
            self.call.waiting = [*self.call.waiting, {"topic": "help", "said": self.turn.said, "danger": False, "about": None}]
            return self.go_through()
        return self.hear_among_notes(answers, self.change_asked_for(answers))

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
            if all(note["topic"] == "wish" for note in gone):
                self.call.noted = [note for note in self.call.noted if note not in gone]
                return self.say("not_told")
            self.take_out(gone)
            return self.tell()
        chosen = self.to_change(answers) if does == "changes" else None
        if chosen:
            others = [topic for topic in self.topics_in(answers) if answers[topic] >= SURE and topic not in (chosen["topic"], "cancel", "correction")]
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
            # "There is no danger, all is well" is good to hear, and nothing to note. What may be a request or a complaint is never dropped.
            self.answers.append(f"{self.okay()},")
            return self.tell().rstrip(",")
        self.take_found(answers)
        return self.go_on_with(answers)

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
        """One short question about what was heard. The second time the line offers to pass the words on. It never
        asks a third time: then the manager gets the words as they were said."""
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
        missing = parts_of.missing_from(parts, sure)
        if missing:
            # Better noted from the whole sentence than passed over in silence.
            parts = [part for part in parts if part.topic != parts_of.NOT_CLEAR]
            parts += [parts_of.PartShape(words=self.turn.said, topic=topic, for_other=False) for topic in missing]
        parts = parts_of.joined(parts)
        heard = [part.topic for part in parts]
        if asked:
            parts = [part for part in parts if not self.is_answered(part, asked)]
        dangers = [part.words for part in parts if part.topic == "safety"]
        # A machine that only stands still is news about the work. A danger that is over is told to the manager.
        no_danger = "work_update" if self.no_danger == "out_of_order" else "message"
        stories = [{"topic": no_danger, "said": words, "danger": False, "about": None} for words in dangers if self.no_danger]
        if dangers and not stories:
            self.alert_about(dangers)
        if self.heard and self.heard.get("for_other", 0) < UNLIKELY:
            # "My child is ill" is about somebody else, but the leave is their own.
            parts = [part.model_copy(update={"for_other": part.for_other and bool(digit_runs(part.words))}) for part in parts]
        for_other = for_other and not any(part.for_other for part in parts)
        rest = [part for part in parts if part.topic in TOPICS and part.topic != "safety"]
        # Taking something back comes before anything new.
        rest.sort(key=lambda part: part.topic != "cancel")
        # Something that was not understood is only worth a question next to something that was.
        unclear = [part for part in parts if part.topic == parts_of.NOT_CLEAR] if rest or asked or dangers else []
        if self.trouble and not dangers and not any(part.topic in READ_BY_A_PERSON for part in rest):
            # What went wrong got no place of its own, so the manager reads the whole sentence.
            rest.append(parts_of.PartShape(words=self.turn.said, topic="wish", for_other=False))
            heard, unclear = [*heard, "wish"], []
        new = [{"topic": part.topic, "said": part.words, "danger": False, "about": None} for part in [*rest, *unclear]]
        for item, part in zip(new, rest, strict=False):
            if part.topic != "cancel" and (part.for_other or for_other or self.call.speaks_for):
                item["about"] = self.call.speaks_for or "ask"
        # A new list each time, because the database does not see a change inside the old one.
        self.call.waiting = [*self.call.waiting, *new, *stories]
        if any(item["about"] == "ask" for item in new):
            self.is_told_whose([self.turn.said])
        return heard

    def takes_correction(self) -> bool:
        """New words for an earlier report. With a danger in them they are a danger report of their own."""
        if self.turn.alerted or not self.to_correct():
            return False
        item = {"topic": "correction", "said": self.turn.said, "danger": False, "about": None}
        self.call.waiting = [item, *self.call.waiting]
        return True

    def to_correct(self) -> list[Report]:
        if not self.may_hear_private:
            return []
        told = records.told_today(self.session, self.worker, self.shift_day)
        return [record for record in told if records.topic_of(record) in CORRECTED]

    def being_corrected(self, said: list[str]) -> Report | None:
        told = self.to_correct()
        chosen = (self.call.draft or {}).get("fields", {}).get("replaces")
        if len(told) > 1 and not chosen:
            chosen = same_problem(self.sarvam, " ".join(said), {str(report.id): text_of(report) for report in told})
        return next((report for report in told if str(report.id) == str(chosen)), told[0] if told else None)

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
        shapes = self.read_together(self.call.waiting)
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
            asked = self.fill(first["topic"], [first["said"]], new_id(), first["danger"], first["about"], shapes.get(id(first)))
            if asked:
                return self.tell(asked)
        told = [note["topic"] for note in (*self.new, *self.changed, *self.same)]
        if self.trouble and not self.turn.alerted and not any(topic in (*READ_BY_A_PERSON, "wages") for topic in told):
            # "My money was stolen" was only answered, with the sum of the pay.
            self.note_words([self.trouble])
        return self.tell()

    def fill(self, topic: str, said: list[str], draft_id: str, danger: bool, about: int | None, shape=None) -> str:
        """Notes or answers one thing. Returns a question if something is missing."""
        if isinstance(shape, SarvamUnavailable):
            raise shape
        if topic == "message":
            self.note_words(said, about)
            self.clear()
            return ""
        if topic in ("help", "todays_work") and not self.may_tell(topic):
            return ""
        if topic in ANSWERED:
            self.call.draft = {"topic": topic, "about": about, "said": said, "danger": False}
            self.answers.append(getattr(self, topic)())
            self.clear()
            return ""
        if topic == "correction":
            self.corrected = self.being_corrected(said)
            earlier = self.corrected.summary if self.corrected else ""
            said_so_far = f"Reported earlier: {earlier}\nNow they put it right: {in_order(said)}"
            shape = self.sarvam.extract(instructions(topic, self.language_name()), said_so_far, SHAPES[topic])
        elif topic in SHAPES and shape is None:
            shape = self.sarvam.extract(
                instructions(topic, self.language_name()), in_order(said), SHAPES[topic]
            )
        if topic == "wish" and not self.trouble and not shape.summary_en.strip() and ((self.heard or {}).get("wish", 0) < LIKELY or self.asked_what_it_was):
            # Only one of two models took it for a wish, or anything sounds like one after "shall I tell the manager?".
            # A sure one goes on in their own words.
            self.clear()
            self.call.waiting = [*self.call.waiting, {"topic": parts_of.NOT_CLEAR, "said": " / ".join(said), "danger": False, "about": None}]
            return ""
        return self.fill_shape(topic, shape, said, draft_id, danger, about)

    def fill_shape(
        self, topic: str, shape, said: list[str], draft_id: str, danger: bool, about: int | None = None, question: str = ""
    ) -> str:
        """Works out the record and notes it, or asks for what is missing."""
        self.call.draft = {
            "id": draft_id, "of": draft_id, "topic": topic, "said": said, "danger": danger, "about": about, "fields": {},
        }
        if topic in CHANGES and topic not in LISTS and shape is not None:
            self.call.draft["read"] = {key: getattr(shape, key) for key in SHAPES[topic].model_fields}
        try:
            if question:
                raise rules.Missing(question)
            getattr(self, f"fill_{topic}", self.fill_note)(shape)
            if self.call.draft is None:
                # A question that was answered, or something taken out of the notes. There is nothing to note.
                self.clear()
            elif self.told_in_this_call():
                raise rules.NotAllowed("already_saved")
            else:
                self.turn.record = {"topic": topic, "shown": self.call.draft["shown"]}
                self.keep_note()
            return ""
        except rules.Missing as missing:
            self.call.misses += 1
            if self.call.misses > UNCLEAR_TWICE:
                self.note_words(said, about)
                self.clear()
                return ""
            self.call.state = "clarifying"
            return self.ask_in_words(self.question(missing.question))
        except rules.NotAllowed as refused:
            self.refused = refused.reason
            self.answers.append(refused.words or self.say(refused.reason))
            self.clear()
            return ""

    def told_in_this_call(self) -> bool:
        """The phone agent can pass on the same thing with two tools, and it is only saved once."""
        draft = self.call.draft
        if self.call.source != "phone" or self.sarvam is None or draft["topic"] in ("wages", "cancel", "message"):
            return False
        about = draft["about"] or self.worker.id
        if "items" in draft:
            return False
        of_call = self.call.id, draft["topic"], about
        held = self.session.exec(
            select(Review).where(
                Review.call_id == of_call[0],
                Review.topic == of_call[1],
                Review.worker_id == of_call[2],
                Review.status == "waiting",
            )
        ).all()
        if draft["topic"] not in IN_WORDS:
            told = [without_wording(review.draft["fields"]) for review in held]
            return without_wording(draft["fields"]) in told
        saved = self.session.exec(
            select(Report).where(
                Report.call_id == of_call[0],
                Report.topic == of_call[1],
                Report.worker_id == of_call[2],
                Report.status.in_(records.LIVE),
            )
        ).all()
        known = [review.draft["fields"] for review in held] + [{"summary": text_of(report)} for report in saved]
        if not known:
            return False
        told = {str(at): fields.get("summary_en") or fields["summary"] for at, fields in enumerate(known)}
        new = draft["fields"]["summary_en"] or draft["fields"]["summary"]
        return new in told.values() or same_problem(self.sarvam, new, told) is not None

    def todays_work(self) -> str:
        if callers.waits_for_approval(self.worker):
            return self.say("work_after_approval")
        if not (self.may_hear_private or self.gave_pin):
            return self.say("private")
        line = self.plan_line()
        return self.say("work", work=self.spoken_task(line)) if line else self.say("no_work")

    def help(self) -> str:
        """Two or three examples that fit the caller. The rest only when they ask for more."""
        own, self.asks_already = self.worker.phone == self.call.phone, True
        if self.offered_more():
            self.asks_already = False
            return self.say("help_more_own" if own else "help_more_other")
        own = self.say("help_own" if own else "help_other")
        return f"{own} {self.say('help_offer')}"

    def offered_more(self) -> str:
        """The last reply, if it told what the agent can do and offered to tell the rest."""
        turns = select(Turn).where(Turn.call_id == self.call.id, Turn.done, Turn.id != self.turn.id)
        last = self.session.exec(turns.order_by(Turn.started_at.desc())).first()
        return last.reply if last and self.say("help_offer") in last.reply else ""

    def my_records(self) -> str:
        if not self.may_hear_private:
            return self.say("private")
        said = in_order(self.call.draft["said"])
        shape = self.sarvam.extract(instructions("my_records", self.language_name()), said, SHAPES["my_records"])
        return own_records.tell(self, shape)

    def plan_line(self) -> PlanLine | None:
        return self.session.exec(
            select(PlanLine).where(PlanLine.worker_id == self.worker.id, PlanLine.day == self.today)
        ).first()

    def spoken_task(self, line: PlanLine) -> str:
        return (line.spoken or line.text).strip(" .।")

    def pay_day(self) -> str:
        day = rules.next_pay_day(self.site.pay_day, self.today) if self.site else None
        return self.say("pay_day", day=say_date(self.call.language, day)) + " " if day else ""

    def fill_attendance(self, shape) -> None:
        day = self.day_of(shape.day)
        existing, noted = self.on_register(day), self.noted_day(day)
        half_days, minutes = rules.work_out_attendance(shape, noted or existing)
        if noted:
            part = "full" if half_days == 2 else "half"
            hours, rest = divmod(minutes, 60)
            overtime = {"overtime_said": shape.overtime_said or bool(minutes), "overtime_hours": hours, "overtime_minutes": rest}
            self.call.draft = self.call.draft | {"read": self.call.draft["read"] | {"part": part} | overtime}
        if existing and (existing.half_days, existing.overtime_minutes) == (half_days, minutes):
            raise self.already_saved(existing)
        self.read_attendance(day, half_days, minutes)

    def noted_day(self, day: date, topic: str = "attendance") -> SimpleNamespace | None:
        """What this call has noted for that day. New words about it leave the rest as it was."""
        about = self.call.draft["about"]
        for note in [] if self.separate else self.call.noted:
            if (note["topic"], note["about"], note["fields"].get("day")) == (topic, about, day.isoformat()):
                return SimpleNamespace(**note["fields"])
        return None

    def day_of(self, word: str) -> date:
        """Yesterday and today can be the same shift, for someone who worked through the night."""
        return self.today - timedelta(days=1) if word == "yesterday" else self.shift_day

    def on_register(self, day: date) -> Attendance | None:
        """What is already on the register is not told to another phone."""
        return rules.find_attendance(self.session, self.worker.id, day) if self.may_hear_private else None

    def read_attendance(self, day: date, half_days: int, minutes: int) -> None:
        late = day < self.shift_day
        self.set_fields(
            {"day": day.isoformat(), "half_days": half_days, "overtime_minutes": minutes, "late": late},
            {
                "Day": f"{day:%d %b %Y}",
                "Worked": rules.day_text(half_days),
                "Overtime": rules.hours_text(minutes),
            },
        )

    def fill_times(self, shape) -> None:
        if shape.day == "earlier_day":
            raise rules.NotAllowed("too_old")
        if not (shape.came or shape.left):
            raise rules.Missing("ask_times")
        day, old = self.day_of(shape.day), self.told_times(self.day_of(shape.day))
        if day != self.shift_day and "now" in (shape.came, shape.left):
            raise rules.Missing("bad_time")
        start, end = hours.site_hours(self.site) or (None, None)
        came = left = None
        noted = self.noted_day(day, "times")
        # "Came at half past eight, left at seven" can arrive in two parts, and then the second time stands in both fields.
        twice = noted and noted.came is not None and shape.came == shape.left and shape.came_part == "not_said"
        if shape.came and not twice:
            part = shape.came_part
            if shape.left and part == "not_said":
                part = hours.part_that_fits(shape.came, shape.left, shape.left_part, day, self.now, start, end)
            came = hours.work_out_time(shape.came, part, day, self.now, start)
        if shape.left:
            after = came if came is not None else noted.came if twice else old and old.came
            left = hours.work_out_time(shape.left, shape.left_part, day, self.now, end, after)
        elif old and old.left is not None and old.left <= came:
            raise rules.Missing("bad_time")
        if old and all(new in (None, saved) for new, saved in ((came, old.came), (left, old.left))):
            raise self.already_saved(old)
        self.read_times(day, came, left)

    def told_times(self, day: date) -> DayTimes | None:
        """What is already saved is not told to another phone."""
        return hours.find_times(self.session, self.worker.id, day) if self.may_hear_private else None

    def read_times(self, day: date, came: int | None, left: int | None) -> None:
        old = self.told_times(day)
        shown = {"Came": came, "Left": left}
        self.set_fields(
            {"day": day.isoformat(), "came": came, "left": left, "late": day < self.shift_day},
            {"Day": f"{day:%d %b %Y}"} | {key: hours.clock(at) for key, at in shown.items() if at is not None},
        )
        if old and any(
            at is not None and saved not in (None, at) for at, saved in ((came, old.came), (left, old.left))
        ):
            fields, shown = self.call.draft["fields"], self.call.draft["shown"]
            before = hours.describe_times(old)
            self.set_fields(fields | {"old": before}, shown | {"In place of": before})

    def fill_transport(self, shape) -> None:
        if shape.status == "not_said":
            raise rules.Missing("ask_ride")
        day, usual = self.shift_day, hours.site_hours(self.site)
        way = shape.way
        if way == "not_said":
            if usual is None:
                raise rules.Missing("ask_way")
            now = hours.minutes_into(day, self.now)
            way = "to_site" if abs(now - usual[0]) <= abs(now - usual[1]) else "from_site"
        said_at = None
        if shape.at not in ("", "now"):
            near = usual and usual[0 if way == "to_site" else 1]
            said_at = hours.work_out_time(shape.at, shape.at_part, day, self.now, near)
        ride = Ride(way=way, status=shape.status, said_at=said_at)
        if self.may_hear_private:
            last = hours.newest_rides(self.session, day).get((self.worker.id, way))
            if last and hours.describe_ride(last) == hours.describe_ride(ride):
                raise self.already_saved(last)
        shown = {"Way": hours.WAYS[way], "Vehicle": hours.RIDES[shape.status]}
        self.set_fields(
            {"day": day.isoformat(), "way": way, "status": shape.status, "said_at": said_at},
            shown | ({"Time": hours.clock(said_at)} if said_at is not None else {}),
        )

    def version(self, topic: str) -> str:
        """Different once something about this topic has been saved, so the same words can count again."""
        told = records.told_today(self.session, self.worker, self.shift_day)
        found = [record for record in told if topic in ("cancel", records.topic_of(record))]
        return repr([getattr(record, "draft_id", None) or str(record.updated_at) for record in found])

    def earlier_today(self, topic: str, item: str = "", **same) -> Report | None:
        """What the worker already asked for today: the very same thing if there is one, else the newest."""
        if not self.may_hear_private:
            return None
        told = [
            record
            for record in records.told_today(self.session, self.worker, self.shift_day)
            if isinstance(record, Report) and record.topic == topic and (not item or record.item.lower() == item.lower())
        ]
        alike = (record for record in told if same and all(getattr(record, key) == value for key, value in same.items()))
        found = next(alike, None)
        if found is None and self.separate:
            return None
        return found or (told[0] if told else None)

    def in_place_of_old(self, old: Report, same: bool) -> None:
        """What was asked for earlier today is changed, not asked for twice."""
        if same:
            raise self.already_saved(old)
        self.call.draft = in_place_of(self.call.draft, old)

    def already_saved(self, record: records.Record) -> rules.NotAllowed:
        """Says what is recorded, so nothing the worker said is passed over in silence."""
        about = self.aloud(record)
        if isinstance(record, Attendance) and record.day == self.today:
            part = self.say("full" if record.half_days == 2 else "half")
            overtime = say_overtime(self.call.language, record.overtime_minutes)
            return rules.NotAllowed("already_saved", self.say("attendance_known", part=part, overtime=overtime))
        return rules.NotAllowed("already_saved", f"{about}. {self.say('already_saved')}")

    def aloud(self, record: records.Record) -> str:
        """A saved record, in the caller's language."""
        if isinstance(record, Attendance):
            return self.say(
                "about_attendance",
                day=say_date(self.call.language, record.day),
                part=self.say("full" if record.half_days == 2 else "half"),
                overtime=say_overtime(self.call.language, record.overtime_minutes),
            )
        if isinstance(record, DayTimes):
            told = ("came_at", record.came), ("left_at", record.left)
            return ", ".join(self.say(key, time=say_time(self.call.language, at)) for key, at in told if at is not None)
        if isinstance(record, Ride):
            text = f"{self.say(record.way)}, {self.say(f'ride_{record.status}')}"
            return text if record.said_at is None else f"{text}, {say_time(self.call.language, record.said_at)}"
        if record.topic == "advance":
            return self.say("about_advance", amount=rules.rupees(record.amount_paise))
        if record.topic == "leave":
            return self.about_leave(record.leave_from, record.leave_to)
        if record.topic == "material":
            what = record.spoken or rules.with_quantity(record.item, record.quantity)
            return with_day(self.call.language, what, record.needed_on)
        if record.spoken:
            return record.spoken
        if record.item:
            return rules.with_quantity(record.item, str(record.item_count or ""))
        return shorten(record.summary, 120, placeholder="").strip(" .।,")

    def about_leave(self, start: date, end: date) -> str:
        language = self.call.language
        if start == end:
            return self.say("about_leave_day", day=say_date(language, start))
        return self.say("about_leave", start=say_date(language, start), end=say_date(language, end))

    def fill_cancel(self, shape) -> None:
        """Something from this call only leaves the notes. Something saved earlier today is cancelled with the last yes."""
        noted = [note for note in self.call.noted if note["topic"] == shape.what or shape.what == "not_said"]
        if noted:
            self.take_out(noted[-1:])
            self.call.draft = None
            return
        if not self.may_hear_private:
            raise rules.NotAllowed("private")
        told = records.told_today(self.session, self.worker, self.shift_day)
        if shape.what != "not_said":
            told = [record for record in told if records.topic_of(record) == shape.what]
        if not told:
            raise rules.NotAllowed("nothing_to_cancel")
        if shape.what == "not_said" and len(told) > 1:
            raise rules.Missing("ask_cancel")
        topic = records.topic_of(told[0])
        where = {"day": self.shift_day.isoformat()} if topic in ("attendance", "times") else {"replaces": told[0].id}
        old = records.describe(told[0])
        self.set_fields({"what": topic, "old": old, **where}, {"Cancel": old})
        # "I do not need the advance" can also sound like a request for one.
        said = " ".join(self.call.draft["said"])
        self.call.waiting = [item for item in self.call.waiting if item["topic"] != topic or not parts_of.is_within(item["said"], said)]

    def fill_correction(self, shape) -> None:
        if self.corrected is None:
            raise rules.NotAllowed("nothing_to_cancel")
        earlier, summary, english = self.corrected.summary.strip(" .।"), shape.summary.strip(" .।")[:600], shape.summary_en
        wrong, right = shape.wrong_detail.strip(" .।"), shape.right_detail.strip(" .।")
        if wrong and right and wrong in earlier and (wrong in summary or right not in summary):
            # The model names the two details well, and sometimes still keeps the wrong one in the sentence.
            summary, english = earlier.replace(wrong, right), ""
        self.set_fields(
            {"what": self.corrected.topic, "summary": summary, "summary_en": english}, {"Details": summary}
        )
        if summary in ("", earlier):
            raise rules.Missing("say_again")
        self.in_place_of_old(self.corrected, same=False)

    def fill_advance(self, shape) -> None:
        # New words for one that is noted are about the same money, also if they only name the sum.
        if not self.told_again and (not shape.wants_money_now or tells_of_a_past_advance(" ".join(self.call.draft["said"]))):
            self.ask_about_it()
            return
        amount = rules.check_advance(shape.amount_rupees)
        self.set_fields(
            {"amount_rupees": amount, "summary": shape.summary, "summary_en": shape.summary_en},
            {"Amount": rules.money(amount * 100), "Status": "Request only"},
        )
        old = self.earlier_today("advance", amount_paise=amount * 100)
        if old:
            self.in_place_of_old(old, old.amount_paise == amount * 100)

    def fill_leave(self, shape) -> None:
        said = " ".join(self.call.draft["said"])
        only_the_first = shape.first_day != "not_said" and shape.last_day == "not_said" and not shape.number_of_days
        # A phone tool can come without the words themselves. Then there is nothing to judge by, and the agent asks.
        if only_the_first and said not in ("", "leave") and not names_more_than_a_day(said):
            shape = shape.model_copy(update={"last_day": shape.first_day, "last_date": shape.first_date, "last_month": shape.first_month})
        start, end, days = rules.work_out_leave(shape, self.today)
        self.set_fields(
            {
                "leave_from": start.isoformat(),
                "leave_to": end.isoformat(),
                "summary": shape.summary,
                "summary_en": shape.summary_en,
            },
            {
                "From": f"{start:%d %b %Y}",
                "To": f"{end:%d %b %Y}",
                "Days": str(days),
                "Status": "Request only",
            },
        )
        old = self.earlier_today("leave")
        if old:
            self.in_place_of_old(old, (old.leave_from, old.leave_to) == (start, end))

    def ask_about_it(self) -> None:
        """An advance from before is no request. It goes to the manager as one question, with what was said about pay."""
        about = self.call.draft["about"]
        said = [*self.call.draft["said"]]
        for item in self.call.waiting:
            if (item["topic"], item["about"]) == ("wages", about) and not parts_of.is_within(item["said"], " ".join(said)):
                said = [words for words in said if not parts_of.is_within(words, item["said"])] + [item["said"]]
        self.call.waiting = [item for item in self.call.waiting if (item["topic"], item["about"]) != ("wages", about)]
        self.call.draft = self.call.draft | {"topic": "wages", "said": said}
        self.fill_wages(None)

    def own_numbers(self, said: str) -> dict:
        """The pay, the advance and the cut, if the caller named them. A number that was never said does not count."""
        spoken = amounts_in(said)
        if self.sarvam is None or len(spoken) < 2:
            return {}
        try:
            shape = self.sarvam.extract(instructions("own_numbers", self.language_name()), said, OwnNumbersShape)
        except SarvamUnavailable:
            return {}
        pay, taken, cut = shape.pay_rupees, shape.advance_taken_rupees, shape.cut_now_rupees
        if not {pay, cut} <= spoken or taken not in spoken | {0} or cut > pay or (taken and cut > taken):
            return {}
        return {"pay": pay, "taken": taken, "cut": cut}

    def is_a_wish(self, said: str) -> bool:
        """A raise, or pay that is late, is for a person to settle. The records only tell what there is."""
        questions = {topic: question for topic, question in topic_questions().items() if topic in ("wages", "wish")}
        answers = self.sarvam.decide({"worker_said": said}, questions)
        return answers["wish"] >= LIKELY and answers["wish"] > answers["wages"]

    def is_asked_for_pay(self, said: str) -> bool:
        """Pay is told only to someone who asks for it. The phone agent has a tool that is only for that question."""
        if self.sarvam is None or asks_about_pay(said):
            return True
        return self.sarvam.decide({"worker_said": said}, {"wages": topic_questions()["wages"]})["wages"] >= SURE

    def fill_wages(self, _shape) -> None:
        """A question is answered in full. Only what the agent cannot know goes to the manager, and only once."""
        said = " / ".join(self.call.draft["said"])
        asked = {"Question": "Wages and dues"}
        if self.is_noted(said) and not (self.may_hear_private and self.worker.verified):
            raise rules.NotAllowed("already_saved")
        numbers = self.own_numbers(in_order(self.call.draft["said"]))
        if numbers:
            asked |= self.own_sum(numbers)
        elif not self.may_hear_private:
            self.answers.append(self.say("wages_other"))
        elif not self.worker.verified or not self.is_asked_for_pay(said):
            self.answers.append(self.say("wages_noted"))
        elif self.call.source == "app" and pins.in_use(self.session, self.worker):
            # Whoever holds the phone could ask. The screen for it wants the PIN first.
            self.answers.append(self.say("wages_in_app"))
            self.call.draft = None
            return
        elif not self.worker.daily_wage_paise:
            self.answers.append(self.say("wages_unknown", pay_day=self.pay_day()).strip())
        else:
            if self.may_tell("wages"):
                self.tell_wages()
            self.call.draft = None
            return
        # The answer says that the manager will see it, so it is not told again as a note.
        self.call.draft = self.call.draft | {"quiet": True}
        self.set_fields({"summary": said}, asked)

    def may_tell(self, topic: str) -> bool:
        """The same answer comes a second time only if they clearly ask for it again."""
        if f"told {topic}" in self.call.told:
            if topic == "help" and self.offered_more():
                return True
            return self.heard is None or self.heard.get(topic, 0) >= SURE
        self.call.told = [*self.call.told, f"told {topic}"]
        return True

    def fill_wish(self, shape) -> None:
        """For the manager, in the words of the worker. The agent only says shortly what it understood."""
        said = in_order(self.call.draft["said"]).strip()
        spoken = shape.read_back.strip(" .।?")
        self.set_fields(
            {
                "summary": said, "summary_en": shape.summary_en.strip(), "item": shape.title_en.strip(" .")[:40] or "Wish",
                # A model can write the name of the field instead of a sentence.
                "spoken": spoken if spoken and "_" not in spoken else said,
            },
            {"Details": said, "Status": "Request only"},
        )

    def tell_wages(self) -> None:
        wages = rules.work_out_wages(self.session, self.worker, self.today)
        text = self.say(
            "wages",
            days=rules.days_text(wages["half_days"]),
            overtime=say_overtime(self.call.language, wages["overtime_minutes"]),
            earned=rules.rupees(wages["earned_paise"]),
            balance=rules.rupees(wages["balance_paise"]),
            pay_day=self.pay_day(),
        )
        self.answers.append(text.strip())

    def own_sum(self, numbers: dict) -> dict:
        """Only what the caller said, and one sum that plain code does with it."""
        pay, taken, cut = numbers["pay"], numbers["taken"], numbers["cut"]
        left = self.say("own_sum_left", left=taken - cut) if taken else ""
        self.answers.append(self.say("own_sum", pay=pay, cut=cut, rest=pay - cut, left=left))
        shown = f"{rules.money(pay * 100)} less {rules.money(cut * 100)} is {rules.money((pay - cut) * 100)}"
        return {"By their own numbers": shown} | ({"Advance left": rules.money((taken - cut) * 100)} if taken else {})

    def is_noted(self, said: str) -> bool:
        """The same question about pay, already kept in this call."""
        of_call = (Review.call_id == self.call.id, Review.topic == "wages", Review.status == "waiting")
        held = [review.draft["fields"]["summary"] for review in self.session.exec(select(Review).where(*of_call))]
        saved = select(Report.summary).where(Report.call_id == self.call.id, Report.topic == "wages")
        told = [*held, *self.session.exec(saved)]
        return any(parts_of.is_within(said, words) or parts_of.is_within(words, said) for words in told)

    def fill_tools(self, shape) -> None:
        nothing_named = Tool(item="", name_said="", count=0, summary="", summary_en="")
        self.read_items([self.tool(item) for item in shape.items or [nothing_named]])

    def tool(self, asked: Tool) -> dict:
        summary = asked.summary.strip(" .।") or self.call.draft["said"][-1]
        item, count = asked.item.strip()[:80], min(max(asked.count, 0), 10_000)
        said = " / ".join(self.call.draft["said"])
        if count == 1 and self.sarvam is not None and numbers_in(said) and not says_one(said):
            count = count_said(said, count)
        shown = {"Item": item, "Count": str(count)} if count else {"Item": item}
        spoken = rules.with_quantity(own_words(item, asked.name_said, asked.summary), str(count or "")) if item else ""
        return {
            "fields": {"summary": summary, "summary_en": asked.summary_en, "item": item, "item_count": count, "spoken": spoken},
            "shown": {"Details": summary} | (shown if item else {}),
            "read": asked.model_dump(),
        }

    def fill_material(self, shape) -> None:
        items = [self.material(item) for item in shape.items if item.material.strip()]
        if not items:
            raise rules.Missing("ask_material")
        self.read_items(items)

    def material(self, asked: Material) -> dict:
        """The name on the site's own list counts more than what a model made of the word."""
        item = item_named(asked.name_said) or asked.material.strip()[:60]
        said = asked.summary if self.sarvam is None else " / ".join(self.call.draft["said"])
        told = asked.quantity > 0 and (self.sarvam is None or asked.quantity != 1 or says_one(said))
        amount = f"{asked.quantity:.10g} {asked.unit.strip()[:20]}".strip() if told else ""
        name, spoken_amount = own_words(item, without_ending(asked.name_said), asked.summary), amount
        if amount and name != item:
            spoken_amount = f"{asked.quantity:.10g} {own_words('', asked.unit_said)}".strip()
        needed_on = rules.needed_on(asked, self.today)
        return {
            "fields": {
                "item": item, "quantity": amount, "needed_on": needed_on.isoformat() if needed_on else "", "spoken": rules.with_quantity(name, spoken_amount),
                "summary": said, "summary_en": f"{rules.with_quantity(item, amount)} needed",
            },
            "shown": {"Material": item, "How much": amount or "Not said"} | ({"Needed": f"{needed_on:%d %b %Y}"} if needed_on else {}) | {"Status": "Request only"},
            "read": asked.model_dump(),
        }

    def read_items(self, items: list[dict]) -> None:
        """Everything of one kind from one sentence is noted together. What is saved already is left out."""
        topic = self.call.draft["topic"]
        amount = "quantity" if topic == "material" else "item_count"
        kept, known = [], None
        for item in without_doubles(items, amount):
            fields = item["fields"]
            old = self.earlier_today(topic, fields["item"], **{amount: fields[amount]}) if fields["item"] else None
            if old and topic == "material":
                item = with_what_was_known(item, old)
                fields = item["fields"]
            if old and getattr(old, amount) == fields[amount] and (topic != "material" or fields["needed_on"] == iso(old.needed_on)):
                known = old
                continue
            kept.append(in_place_of(item, old) if old and (topic == "material" or fields[amount]) else item)
        if not kept:
            raise self.already_saved(known)
        self.call.draft = self.call.draft | kept[0]
        if len(kept) > 1:
            self.call.draft = self.call.draft | {"items": kept}

    def fill_work_update(self, shape) -> None:
        self.fill_note(shape)
        line = self.plan_line() if self.is_proven("work_update") and not shape.blocked else None
        finished = line is not None and line.done_at is None and self.finishes(line, shape)
        self.set_fields(
            self.call.draft["fields"]
            | {"blocked": shape.blocked, "finished_plan_id": line.id if finished else None},
            self.call.draft["shown"]
            | {"Work": "Blocked" if shape.blocked else "Going on"}
            | ({"Today's task": f"Done, {line.text}"} if finished else {}),
        )

    def finishes(self, line: PlanLine, shape) -> bool:
        """The phone agent says so itself. In the browser the model compares the two."""
        if self.sarvam is None:
            return shape.finished_task
        state = {"task_given_today": line.text, "worker_said": shape.summary_en or shape.summary}
        return self.sarvam.decide(state, {"finished": FINISHED_QUESTION})["finished"] >= SURE

    def fill_note(self, shape) -> None:
        summary = shape.summary.strip(" .।") or self.call.draft["said"][-1]
        self.set_fields(
            {"summary": summary, "summary_en": shape.summary_en}, {"Details": summary}
        )

    def hear_missing_detail(self) -> str:
        """The answer to a question about one thing. It can also be about something else."""
        draft, tries = self.call.draft, self.call.misses
        only_a_sound, is_unclear = only_a_filler(self.turn.said), draft["topic"] == "message"
        if only_a_sound and (more := self.once("go_ahead") or self.once("not_heard")):
            return more
        if is_unclear and takes_back(self.turn.said):
            self.clear()
            return self.say("not_told")
        if only_a_sound or self.is_all():
            if not is_unclear:
                self.note_words(draft["said"], draft["about"])
            self.clear()
            return self.sum_up()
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
        if answers["cancel"] >= SURE:
            self.clear()
            self.refused = "dropped"
            self.answers.append(self.say("dropped"))
            return self.go_through()
        # An answer to "what shall I cancel?" names a topic without being about it.
        new = [topic for topic in TOPICS if answers[topic] >= SURE and topic not in ("cancel", "correction")]
        if (new or self.trouble) and draft["topic"] != "cancel" and answers[draft["topic"]] < LIKELY:
            self.take_found(answers, asked=draft)
            self.call.waiting = [*self.call.waiting, as_waiting(draft, tries)]
            self.clear()
            return self.go_through()
        asked = self.fill(draft["topic"], [*draft["said"], self.turn.said], draft["id"], draft["danger"], draft["about"])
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

    def hear_confirmation(self) -> str:
        """The last yes of a call, or a question that needs its own."""
        if self.worker is None:
            return self.hear_unknown()
        topic = self.call.draft["topic"]
        if topic == "all":
            return self.hear_the_end()
        if plain_yes(self.turn.said):
            return self.save()
        if plain_no(self.turn.said):
            return self.drop()
        answer = self.ask({"answer": WHOSE_QUESTION}, self.call.draft["read_back"])["answer"]
        if self.call.danger:
            return ""
        # Nothing is saved by a yes to whose report it is, and what follows is still checked by a person.
        if answer["yes"] >= LIKELY:
            return self.save()
        if answer["no"] >= LIKELY:
            return self.drop()
        self.call.misses += 1
        return self.drop() if self.call.misses >= MAX_MISSES else self.say("yes_or_no")

    def hear_words(self) -> str:
        """Words the phone agent passes on, whatever they are about."""
        self.call.silences = 0
        if self.call.danger:
            return self.hear_danger_answer()
        if self.call.roll_call:
            return self.hear_if_safe()
        if self.held:
            return self.hear_held_back()
        if self.call.asked_by_manager and self.call.state == "listening":
            return self.hear_answer()
        if self.call.state == "ended":
            self.refused = "dropped"
            return self.say("dropped")
        if self.worker is None:
            return self.danger_first(self.hear_unknown())
        before = self.call.state
        handler = {
            "confirming": self.hear_confirmation,
            "clarifying": self.hear_missing_detail,
            "whose": self.hear_whose,
            "message": self.hear_message,
        }
        text = handler.get(before, self.hear_topics)()
        if before == "pin" and self.call.state == "listening":
            self.call.state = "pin"
            text = f"{text} {self.say('ask_pin')}"
        return self.danger_first(text)

    @property
    def outcome(self) -> str:
        """What the phone agent does after the reply."""
        if self.call.danger:
            return "confirm"
        if self.call.roll_call:
            return "ask"
        if self.held:
            return "done"
        if self.settled and self.call.state not in ("confirming", "pin") and not (self.new or self.saved):
            return self.settled
        waiting_for = {
            "confirming": "confirm",
            "clarifying": "ask",
            "whose": "ask",
            "identity": "ask",
            "visiting": "ask",
            "pin": "pin",
            # A known worker who was not understood gives the whole report with the same tool.
            "message": "ask" if self.worker else "message",
        }
        if self.call.state in waiting_for:
            return waiting_for[self.call.state]
        if self.saved:
            return "saved"
        if not self.refused or self.new or self.changed or self.gone:
            return "done"
        return {"already_saved": "saved", "unclear": "ask"}.get(self.refused, "not_saved")

    def save(self) -> str:
        """A yes to one of the questions that are not about notes."""
        return self.speak_for() if self.call.draft["topic"] == "other" else self.save_visit()

    def save_one(self, draft: dict, subject: Worker, origin: records.Origin) -> bool:
        """Whether it counts at once. If not, a person looks at it first."""
        if draft["topic"] == "message":
            records.hold_for_review(self.session, subject, draft, origin, self.now)
            return False
        # A day that has passed changes pay, so a person looks at it first.
        late = draft["fields"].get("late", False)
        old = records.target(self.session, subject, draft["topic"], draft["fields"])
        settled = records.already_settled(self.session, old)
        trusted = callers.is_trusted(self.session, self.call.phone, self.call.worker_id)
        if (self.is_proven(draft["topic"]) and not late and not settled) or (draft["topic"] == "safety" and trusted):
            records.save_record(self.session, subject, draft, origin, self.now)
            return True
        if not (draft["danger"] and records.waits_to_be_confirmed(self.session, self.call.id)):
            records.hold_for_review(self.session, subject, draft, origin, self.now)
        return False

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

    def drop(self) -> str:
        """A no to whose report it is, or from a visitor to their own words."""
        if self.call.draft["topic"] != "other":
            return self.drop_visit()
        self.refused = "dropped"
        self.clear()
        return f"{self.say('for_you')} {self.say('ask_topic')}"

    def start_draft(self, topic: str, said: list[str]) -> None:
        self.call.draft = {"id": new_id(), "topic": topic, "said": said, "danger": False}

    def set_fields(self, fields: dict, shown: dict) -> None:
        self.call.draft = {**self.call.draft, "fields": fields, "shown": shown}

    def read_back(self, key: str, **values) -> str:
        """Only for the questions that need their own yes: a visit, and whose report it is."""
        text = self.say(key, **values)
        self.call.draft = {**self.call.draft, "read_back": text, "language": self.call.language}
        self.call.state = "confirming"
        self.turn.record = {"topic": self.call.draft["topic"], "shown": self.call.draft["shown"]}
        return text

    def ask_for(self, question: str) -> str:
        return self.ask_in_words(self.say(question))

    def ask_in_words(self, text: str) -> str:
        self.call.draft = {**self.call.draft, "read_back": text}
        return text

    def clear(self) -> None:
        self.call.state, self.call.draft, self.call.misses = "listening", None, 0

    def language_name(self) -> str:
        return NAMES[self.call.language]
