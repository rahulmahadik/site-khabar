"""One turn of a call: hear it, let the right part of the talk answer, and keep a danger whatever fails."""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import cached_property
from threading import Lock, RLock
from weakref import WeakValueDictionary

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import call_back, callers, hours, pins, records, roll_call, rules, samples
from app.about_line import SAFETY_QUESTION
from app.danger_talk import DANGER_QUESTIONS, DangerTalk, is_danger, is_no_danger, sounds_hurt
from app.day_reports import DayReports
from app.earlier import Earlier
from app.filling import Filling
from app.from_outside import FromOutside, ask_who
from app.greeting import greet, open_call, start_call
from app.languages import NAMES, language_of, names_a_danger, say, spoken_now
from app.models import Alert, Answer, Call, EmergencyCall, Site, Turn, Worker, new_id, utc_now
from app.noting import LIKELY, MAX_MISSES, REPLY_QUESTION, SURE, Notes, end_call, left_open
from app.own_questions import OwnQuestions
from app.sarvam import Heard, Sarvam, SarvamUnavailable, in_time
from app.site_words import language_in, plain_no, plain_yes
from app.sorting import BESIDE_A_DAY, WENT_WRONG, Sorting, topic_questions
from app.spoken_numbers import digit_runs
from app.taking_out import TakingOut
from app.topics import PAY
from app.typed import in_own_letters
from app.who_is_talking import WhoIsTalking, without_digits

# What the rest of the app and the checks take from here.
__all__ = ["CallEnded", "Conversation", "LIKELY", "SURE", "TurnInProgress", "after_a_failure", "claim_turn", "greet", "one_by_one", "open_call", "start_call", "take_turn", "topic_questions"]

STALE_TURN = timedelta(minutes=2)
# One lock for each call that is hearing something now. It goes away with the last one who holds it.
HEARING: WeakValueDictionary[str, RLock] = WeakValueDictionary()
MAKING = Lock()
# Seconds. The page gives up a little later.
LONGEST_WAIT = 20

WHOSE_QUESTION = REPLY_QUESTION | {
    "instructions": "The worker was asked whether they are reporting for a coworker. What did the worker answer?"
}


class TurnInProgress(Exception):
    pass


class CallEnded(Exception):
    pass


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


@contextmanager
def one_by_one(session: Session, call: Call):
    """A call hears one sentence after the other, so that two at the same moment do not write over each other. Whoever has
    waited too long is asked to say it again."""
    with MAKING:
        hearing = HEARING.setdefault(call.id, RLock())
    # Nothing may be half written while it waits.
    session.commit()
    if not hearing.acquire(timeout=max(0, in_time(LONGEST_WAIT))):
        raise SarvamUnavailable("the sentence before")
    try:
        session.refresh(call)
        yield
    finally:
        hearing.release()


def take_turn(
    session: Session, sarvam: Sarvam, call: Call, turn_id: str, parts: list[tuple[bytes, str]], now: datetime, typed: str = "", demo: bool = False
) -> Turn:
    finished = claim_turn(session, call, turn_id)
    if finished:
        return finished
    heard = None
    try:
        if call.state == "ended":
            raise CallEnded
        known = call.language if call.worker_id else "unknown"
        if typed:
            heard = Heard(typed, language_of(typed, call.language)) if samples.is_ready(typed) or call.state == "pin" else in_own_letters(sarvam, typed, call.language)
        for audio, mime in parts:
            more = sarvam.transcribe(audio, mime, known)
            heard = heard.then(more) if heard else more
        if demo:
            heard = samples.without_a_real_number(heard, bool(call.danger))
        with one_by_one(session, call):
            if call.state == "ended":
                raise CallEnded
            if heard.text:
                known_now = call.language if call.worker_id else spoken_now(heard.language, heard.text, call.language)
                call.language = language_in(heard.text, known_now)
            turn = session.get(Turn, turn_id)
            turn.said = heard.text
            # Nothing may be half written while a model is thinking, or every other call has to wait.
            with session.no_autoflush:
                talk = Conversation(session, sarvam, call, turn, now, told_how(call, typed), demo)
                turn.reply = call.last_line = talk.reply()
                if talk.in_english:
                    turn.record = (turn.record or {}) | {"meant": talk.in_english}
            turn.done, call.last_at = True, utc_now()
            session.add_all([call, turn])
            session.commit()
        return turn
    except Exception:
        saved = after_a_failure(session, call, turn_id, heard.text if heard else "", now)
        if saved:
            return saved
        raise


def told_how(call: Call, typed: str) -> str:
    """The source that the records of this sentence show. Nobody spoke a sentence that was typed or tapped."""
    if call.source != "browser":
        return call.source
    if not typed:
        return "voice"
    return "ready" if samples.is_ready(typed) else "typed"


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
    # A PIN is never kept or said.
    turn.said = said = without_digits(said) if call.state == "pin" else said
    conversation = Conversation(session, None, call, turn, now)
    conversation.alert(hurt=names_a_danger(said))
    turn.reply, turn.done = conversation.danger_heard(), True
    session.add_all([call, turn])
    session.commit()
    return turn


class Conversation(Sorting, TakingOut, WhoIsTalking, Filling, DayReports, OwnQuestions, Earlier, Notes, DangerTalk, FromOutside):
    """One turn. Each class it is made of holds one part of the talk."""

    def __init__(
        self, session: Session, sarvam: Sarvam | None, call: Call, turn: Turn, now: datetime, source: str = "", demo: bool = False
    ):
        self.session = session
        self.sarvam = sarvam
        self.call = call
        self.turn = turn
        self.now = now
        self.source = source or call.source
        self.today = now.date()
        self.demo = demo
        self.refused = ""
        self.begin_notes()
        self.not_sorted, self.no_danger, self.trouble = None, "", ""
        self.corrected = self.heard = self.beside = None
        self.worker = session.get(Worker, call.worker_id) if call.worker_id else None

    @property
    def site(self) -> Site | None:
        known = self.worker and self.worker.site_id
        return self.session.get(Site, self.worker.site_id) if known else None

    @property
    def shift_day(self) -> date:
        """Just after midnight, and through a night shift, "today" is still yesterday's date. The sample site has a full day
        behind it at any hour, so there the date counts."""
        return (hours.shift_day if self.demo else hours.told_day)(self.site, self.now)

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
        # A likely yes is enough. It only says whose report it is, and what follows is still checked by a person.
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
        beside = without_digits(self.turn.said)
        is_own_id = str(self.worker.number) in digit_runs(self.turn.said)
        only_digits = not is_own_id and (not beside or plain_yes(beside) or plain_no(beside))
        if before == "pin" and only_digits:
            return self.danger_first(self.hear_pin())
        if before == "listening" and self.call.pin_was_right and only_digits and pins.told_with(self.turn.said, self.worker):
            # The phone agent can send the PIN twice.
            self.turn.said = "•" * pins.LENGTH
            return self.say("pin_right")
        if before == "pin" and names_a_danger(self.turn.said):
            self.turn.said = pins.not_repeated(self.turn.said, self.worker)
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
        settled = records.already_settled(self.session, old) or records.changes_overtime(old, draft["fields"])
        if draft["topic"] == "attendance" and subject is self.worker and self.may_hear_private:
            # The day can have changed since it was noted, and the manager compares with what is there now.
            before = {"old": records.describe(old)} if old else {}
            draft = draft | {"fields": {key: value for key, value in draft["fields"].items() if key != "old"} | before}
        if draft["fields"].get("taken_back") and not records.changes_overtime(old, draft["fields"]):
            self.forget_older(draft, subject)
            return True
        trusted = callers.is_trusted(self.session, self.call.phone, self.call.worker_id)
        if (self.is_proven(draft["topic"]) and not late and not settled) or (draft["topic"] == "safety" and trusted):
            who = rules.SOURCES[origin.source] if origin.source in ("ready", "typed") else records.BY_VOICE
            records.save_record(self.session, subject, draft, origin, self.now, who)
            self.forget_older(draft, subject)
            return True
        if not (draft["danger"] and records.waits_to_be_confirmed(self.session, self.call.id)):
            records.hold_for_review(self.session, subject, draft, origin, self.now)
            self.forget_older(draft, subject)
        return False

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
