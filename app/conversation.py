"""One spoken turn at a time: understand, read back, save only after yes."""

from datetime import date, datetime, timedelta
from functools import cached_property
from textwrap import shorten
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import callers, hours, identity, own_records, pins, records, rules, visits
from app import parts as parts_of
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
)
from app.models import (
    Alert,
    Attendance,
    Call,
    DayTimes,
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
from app.repeats import same_problem, text_of
from app.sarvam import Heard, Sarvam, SarvamUnavailable
from app.spoken_numbers import digit_runs, one_by_one, spoken_id
from app.topics import (
    CORRECTED,
    ISSUES,
    LATER,
    PAY,
    SHAPES,
    TOPICS,
    WHO,
    IdentityShape,
    VisitShape,
    in_order,
    instructions,
)

SURE = 0.9
LIKELY = 0.6
# A false alarm costs less than a missed one.
DANGER_LIKELY = 0.5
# A correction is read back again anyway, so a hint of one is enough.
MAY_BE_A_CHANGE = 0.3
MAX_MISSES = 3
STALE_TURN = timedelta(minutes=2)
MAX_SILENCES = 3
# How long a report that was left half done is still offered.
KEPT_FOR = timedelta(days=7)

DANGER_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker report an injury, an accident, or a danger to someone "
    "that needs help now?",
}
REPLY_QUESTION = {
    "type": "choice",
    "instructions": "The worker was asked to confirm a record. What did the worker answer?",
    "criteria": {
        "yes": "Says a clear yes, or that it is right, or to go ahead",
        "no": "Refuses or cancels, without giving a corrected detail",
        "change": "Gives a corrected or added detail, also after a no, such as: no, half day",
        "unclear": "Only a filler sound such as hmm or uh, a question, or no clear answer",
    },
}
# The other request is there already, so the new one can also stand beside it.
CHANGE_REPLY_QUESTION = REPLY_QUESTION | {
    "criteria": REPLY_QUESTION["criteria"]
    | {"separate": "Says that this is another, new or separate request and not a change of the first one"}
}
MORE_THAN_ONE = ("advance", "material")
# A yes here means take it away, which the question above can hear as a no.
CANCEL_REPLY_QUESTION = {
    "type": "choice",
    "instructions": "The worker was asked whether to cancel something already saved. What did the worker answer?",
    "criteria": {
        "yes": "Agrees, says that it is right, or says to cancel it",
        "no": "Wants to keep what is saved, or says not to cancel it",
        "change": "Wants a different thing cancelled, or gives a corrected detail",
        "unclear": REPLY_QUESTION["criteria"]["unclear"],
    },
}


SAFETY_QUESTION = {"type": "noul", "instructions": f"Is this true of the caller: {TOPICS['safety']}?"}
VISITOR_QUESTION = {
    "type": "noul",
    "instructions": "Does the caller say something that shows they came from outside: they brought or will bring a delivery, "
    "supply goods, live next door, are a client or came to visit, or want to give feedback or a complaint about the site? "
    "It is false for a greeting, a yes, a name, a number, or a worker telling about their own work, pay, leave or tools.",
}
WORKER_QUESTION = {
    "type": "noul",
    "instructions": "Does the caller say that they work on this site, give an employee ID, want to register as a worker, "
    "or ask about their own attendance, leave or pay? It is false for only a name, a company, a rating, "
    "or words about a delivery or a visit.",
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
HELP_QUESTION = {"type": "noul", "instructions": f"Is this true of the caller: {TOPICS['help']}?"}
# These are answered at once, and there is nothing to save.
ANSWERED = ("todays_work", "help", "my_records")
CANCEL_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker want to cancel instead of answering the question?",
}


def reply_question(draft: dict) -> dict:
    if draft["topic"] == "cancel":
        return CANCEL_REPLY_QUESTION
    return CHANGE_REPLY_QUESTION if can_be_separate(draft) else REPLY_QUESTION


def can_be_separate(draft: dict) -> bool:
    return draft["topic"] in MORE_THAN_ONE and bool(draft.get("fields", {}).get("replaces"))


def id_after(draft: dict, what: str) -> str:
    """The same every time, so a repeated no never makes a second draft."""
    return str(uuid5(NAMESPACE_URL, f"{draft['id']} {what}"))


def topic_questions() -> dict:
    questions = {
        topic: {"type": "noul", "instructions": f"Is this true of the worker: {meaning}?"}
        for topic, meaning in TOPICS.items()
    }
    questions["finished"] = {
        "type": "noul",
        "instructions": "Is the worker saying they have nothing more to say, or goodbye?",
    }
    return questions | {"for_other": FOR_OTHER_QUESTION}


def as_waiting(draft: dict) -> dict:
    words = "\n".join(draft["said"])
    return {"topic": draft["topic"], "said": words, "danger": draft["danger"], "about": draft["about"]}


def without_wording(fields: dict) -> dict:
    return {key: value for key, value in fields.items() if key not in ("summary", "summary_en", "spoken")}


class TurnInProgress(Exception):
    pass


class CallEnded(Exception):
    pass


def decisions_text(session: Session, call: Call, today: date) -> str:
    """Answers and closed issues, spoken the next time the worker calls."""
    language, spoken = call.language, []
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


def ask_who(session: Session, call: Call) -> str:
    if identity.with_phone(session, call.phone):
        return say(call.language, "ask_id_shared")
    return f"{say(call.language, 'not_registered')} {say(call.language, 'ask_identity')}"


def greet(session: Session, call: Call, worker: Worker | None, now: datetime) -> str:
    """The hello and the welcome come once, before any news."""
    held = callers.held_back(session, call)
    if held:
        return say(call.language, held)
    if worker is None:
        outside = "" if identity.with_phone(session, call.phone) else f" {say(call.language, 'ask_visitor')}"
        return f"{hello(call.language, now)} {ask_who(session, call)}{outside}"
    today = now.date()
    news = decisions_text(session, call, today) if worker.phone == call.phone else ""
    news += news_for(session, call, worker, today)
    unfinished = Conversation(session, None, call, Turn(id="", call_id=call.id), now).pick_up()
    return f"{hello(call.language, now, worker.name)} {news}{unfinished or say(call.language, 'ask_topic')}"


def open_call(session: Session, phone: str, language: str = DEFAULT, **more) -> Call:
    """A phone with one owner names the caller. Any other phone has to be asked."""
    owners = identity.with_phone(session, phone)
    worker = owners[0] if len(owners) == 1 else None
    return Call(
        phone=phone,
        worker_id=worker.id if worker else None,
        language=supported(owners[0].language if owners else language),
        state="listening" if worker else "identity",
        **more,
    )


def start_call(session: Session, phone: str, now: datetime, language: str = DEFAULT) -> tuple[Call, str]:
    call = open_call(session, phone, language, created_at=now)
    session.add(call)
    session.flush()
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    greeting = greet(session, call, worker, now)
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
        if not call.worker_id and heard.text:
            call.language = spoken_now(heard.language, heard.text, call.language)
        turn.said = heard.text
        # Nothing may be half written while a model is thinking, or every other call has to wait.
        with session.no_autoflush:
            turn.reply = Conversation(session, sarvam, call, turn, now).reply()
        turn.done = True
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
    """The words were heard and then something failed. A danger in them still goes on the console."""
    turn.said = said
    conversation = Conversation(session, None, call, turn, now)
    conversation.alert()
    conversation.keep_danger()
    turn.reply, turn.done = conversation.danger_heard(), True
    session.add_all([call, turn])
    session.commit()
    return turn


class Conversation:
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
        self.told_danger = False
        self.is_visitor = False
        self.not_sorted = None
        self.corrected = None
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

    def danger_heard(self) -> str:
        """Nobody is told that the site knows of a danger that a person still has to confirm."""
        trusted = callers.is_trusted(self.session, self.call.phone, self.call.worker_id)
        return self.say("danger" if trusted else "danger_to_check")

    def reply(self) -> str:
        if not self.turn.said:
            return self.hear_silence()
        self.call.silences = 0
        if self.held:
            return self.hear_held_back()
        handler = {
            "identity": self.hear_identity,
            "visiting": self.hear_visit,
            "message": self.hear_message,
            "pin": self.hear_pin,
            "whose": self.hear_whose,
            "listening": self.hear_topics,
            "clarifying": self.hear_missing_detail,
            "confirming": self.hear_confirmation,
        }[self.call.state]
        text = handler()
        return f"{self.danger_heard()} {text}" if self.turn.alerted else text

    @cached_property
    def held(self) -> str:
        return callers.held_back(self.session, self.call)

    def hear_held_back(self) -> str:
        """Only a danger is taken from a blocked number or one that calls too often. Other words are not kept."""
        self.refused = self.held
        try:
            answers = self.sarvam.decide({"worker_said": self.turn.said}, {"danger": DANGER_QUESTION})
            dangerous = answers["danger"] >= DANGER_LIKELY
        except SarvamUnavailable:
            dangerous = False
        if dangerous or names_a_danger(self.turn.said):
            if not self.told_before(self.turn.said):
                self.alert()
            return self.danger_heard()
        self.turn.said = ""
        return self.say(self.held)

    def hear_silence(self) -> str:
        """After a few silences the call ends, and what was half done waits for the next one."""
        self.call.silences += 1
        if self.call.silences < MAX_SILENCES:
            return self.say("not_heard")
        self.call.state = "ended"
        return self.say("silent_end")

    def pick_up(self) -> str:
        """Offers what this worker left half done from this phone. It still needs a yes."""
        if self.call.draft is None:
            since = self.now - KEPT_FOR
            earlier = select(Call).where(
                Call.phone == self.call.phone,
                Call.worker_id == self.call.worker_id,
                Call.id != self.call.id,
                Call.created_at > since,
            )
            for old in self.session.exec(earlier.order_by(Call.created_at.desc())):
                if self.take_over(old):
                    break
        draft = self.call.draft
        return f"{self.say('draft_again')} {draft['read_back']}" if draft else ""

    def take_over(self, old: Call) -> bool:
        """Moves one unfinished report out of an earlier call, so it is never offered in two."""
        days = (self.today - rules.site_day(old.created_at)).days
        for draft in filter(None, [old.draft, *old.given_up]):
            if not self.still_makes_sense(draft, days):
                continue
            if draft == old.draft:
                self.call.waiting = [item for item in old.waiting if not days or item["topic"] not in OF_ONE_DAY]
                old.state, old.draft, old.waiting = "ended", None, []
            else:
                old.given_up = [other for other in old.given_up if other != draft]
            self.call.draft = draft
            self.call.state = {"whose": "whose"}.get(draft["topic"], "confirming" if draft.get("fields") else "clarifying")
            self.refresh()
            self.session.add_all([old, self.call])
            return True
        return False

    def still_makes_sense(self, draft: dict, days: int) -> bool:
        if draft["topic"] in (*WHO, "message") or (days and draft.get("fields", {}).get("old")):
            return False
        if not draft.get("fields"):
            # The phone agent cannot add a detail to words it has not heard.
            return self.call.source == "browser" and (not days or draft["topic"] not in (*OF_ONE_DAY, "whose"))
        if draft["topic"] in ("attendance", "times"):
            return self.today - date.fromisoformat(draft["fields"]["day"]) <= timedelta(days=1)
        if draft["topic"] == "transport":
            return draft["fields"]["day"] == self.shift_day.isoformat()
        return draft["topic"] != "leave" or draft["fields"]["leave_from"] >= self.today.isoformat()

    def refresh(self) -> None:
        """Reads back the same report with the day and the money as they are now."""
        draft = self.call.draft
        if draft["topic"] == "wages":
            self.fill_wages(None)
        elif draft["topic"] == "attendance" and draft["fields"]:
            fields = draft["fields"]
            self.read_attendance(date.fromisoformat(fields["day"]), fields["half_days"], fields["overtime_minutes"])
        elif draft["topic"] == "times" and draft["fields"]:
            fields = draft["fields"]
            self.read_times(date.fromisoformat(fields["day"]), fields["came"], fields["left"])

    def ask(self, questions: dict, asked: str = "") -> dict:
        state = {"worker_said": self.turn.said}
        if asked:
            state["phone_line_asked"] = asked
        answers = self.sarvam.decide(state, {"danger": DANGER_QUESTION, **questions})
        if answers["danger"] >= DANGER_LIKELY and not self.settles_known_danger(answers):
            self.hear_danger()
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

    def hear_danger(self) -> None:
        if not self.told_before(self.turn.said):
            self.alert()
        elif self.has_safety_report():
            return
        self.keep_danger()

    def told_before(self, words: str) -> bool:
        """The phone agent can pass on one danger twice, with two tools. The console then keeps one alert."""
        if self.call.source != "phone":
            return False
        mine = select(Alert).where(
            Alert.call_id == self.call.id, Alert.turn_id != self.turn.id, Alert.handled_at.is_(None)
        )
        alerts = self.session.exec(mine).all()
        if not alerts:
            return False
        same = next((alert for alert in alerts if parts_of.is_within(words, alert.said)), None)
        if same is None:
            found = same_problem(self.sarvam, words, {str(alert.id): alert.said for alert in alerts})
            same = next((alert for alert in alerts if str(alert.id) == found), None)
            if same:
                same.said = f"{same.said} / {words}"
                self.session.add(same)
        return same is not None

    def has_safety_report(self) -> bool:
        """Whether a danger told earlier in this call is already saved or waits for a yes."""
        drafts = [self.call.draft or {}, *self.call.waiting]
        if any(item.get("topic") == "safety" and item["said"] != self.turn.said for item in drafts):
            return True
        saved = select(Report.id).where(Report.call_id == self.call.id, Report.topic == "safety")
        return self.session.exec(saved).first() is not None

    @property
    def phone_owner_id(self) -> int | None:
        """An alert names a worker only when it is known to be them."""
        known = self.worker and (self.worker.phone == self.call.phone or self.gave_pin)
        return self.worker.id if known else None

    def alert(self) -> None:
        records.raise_alert(self.session, self.turn.id, self.call.id, self.call.phone, self.phone_owner_id, self.turn.said)
        self.turn.alerted = True

    def settles_known_danger(self, answers: dict) -> bool:
        """The danger being read back can make any answer to it sound like a new one."""
        if self.call.draft is None or not self.call.draft["danger"]:
            return False
        answer = answers.get("answer", {"yes": 0, "no": 0})
        if max(answer["yes"], answer["no"]) >= SURE:
            return True
        return not names_a_danger(self.turn.said) and self.on_its_own["danger"] < DANGER_LIKELY

    @cached_property
    def on_its_own(self) -> dict:
        """The same words without the question before them. If they cannot be sorted, they count as a danger."""
        try:
            return self.sarvam.decide({"worker_said": self.turn.said}, {"danger": DANGER_QUESTION, "help": HELP_QUESTION})
        except SarvamUnavailable:
            return {"danger": 1.0, "help": 0.0}

    def keep_danger(self) -> None:
        if self.call.draft and self.call.draft["topic"] == "safety":
            self.call.draft = {**self.call.draft, "danger": True}
        else:
            danger = {"topic": "safety", "said": self.turn.said, "danger": True, "about": None}
            self.call.waiting = [danger, *self.call.waiting]

    def hear_safety_first(self) -> str:
        """A safety report is accepted at once, whoever is calling. Returns what the line can do, if they ask that."""
        questions = {"safety": SAFETY_QUESTION, "help": HELP_QUESTION, "visitor": VISITOR_QUESTION}
        if self.call.state == "visiting":
            questions["worker"] = WORKER_QUESTION
        answers = self.ask(questions)
        self.stop_visiting_if_worker(answers)
        if answers["safety"] >= LIKELY and not self.turn.alerted and not self.told_before(self.turn.said):
            self.alert()
        asks = answers["help"] >= LIKELY and not self.turn.alerted and not digit_runs(self.turn.said)
        self.is_visitor = answers["visitor"] >= LIKELY and not self.turn.alerted
        return self.say("help_unknown") if asks else ""

    def hear_identity(self) -> str:
        what_it_does = self.hear_safety_first()
        if self.is_visitor:
            return self.fill_visit([self.turn.said])
        if what_it_does:
            return f"{what_it_does} {ask_who(self.session, self.call)}"
        before = self.call.draft["said"] if self.call.draft else []
        return self.fill_identity([*before, self.turn.said])

    def fill_identity(self, said: list[str]) -> str:
        shape = self.sarvam.extract(
            instructions("identity", self.language_name()), "\n".join(said), IdentityShape
        )
        shape.employee_id = spoken_id(self.turn.said, shape.employee_id)
        return self.identify(shape, said)

    def identify(self, shape: IdentityShape, said: list[str]) -> str:
        """Reads back who this seems to be, or asks for what would settle it."""
        name, site = shape.name.strip()[:80], shape.site.strip()[:80]
        match = identity.recognise(
            self.session, self.call.phone, [name, shape.name_en], site, shape.employee_id
        )
        if match.kind == "found":
            worker = match.worker
            self.start_draft("person", said)
            self.set_fields(
                {"worker_id": worker.id}, {"Name": worker.name, "Employee ID": str(worker.number)}
            )
            return self.read_back("confirm_person", name=worker.name, number=one_by_one(worker.number))
        if match.kind == "new":
            self.start_draft("identity", said)
            self.set_fields({"name": name, "site": site}, {"Name": name, "Site": site})
            return self.read_back("confirm_identity", name=name, site=site)
        question = {
            "incomplete": "ask_identity",
            "shared_phone": "ask_id_shared",
            "name_taken": "ask_id_name",
            "no_such_id": "ask_id_again",
            "which_site": "ask_id_site",
        }[match.kind]
        self.call.misses += 1
        if self.call.misses >= MAX_MISSES:
            self.call.state, self.call.draft = "message", None
            return self.say("ask_message")
        self.call.state = "identity"
        # Only the site is missing here, so what was said stays. Otherwise start clean.
        self.start_draft("identity", said if match.kind == "which_site" else [])
        return self.say(question)

    def hear_visit(self) -> str:
        """Someone from outside answers a question about their visit."""
        if self.stop_visiting_if_worker(self.ask({"worker": WORKER_QUESTION})):
            return self.fill_identity([self.turn.said])
        return self.fill_visit([*self.call.draft["said"], self.turn.said])

    def stop_visiting_if_worker(self, answers: dict) -> bool:
        if self.call.state != "visiting":
            return False
        number = spoken_id(self.turn.said, "")
        gives_id = number and self.session.exec(select(Worker.id).where(Worker.number == int(number))).first()
        if not gives_id and answers["worker"] < LIKELY:
            return False
        self.call.state, self.call.draft, self.call.misses = "identity", None, 0
        return True

    def fill_visit(self, said: list[str]) -> str:
        """Asks only for what is missing, and reads the rest back. A visitor needs no ID and hears nothing about the site."""
        shape = self.sarvam.extract(instructions("visit", self.language_name()), "\n".join(said), VisitShape)
        name, summary = shape.name.strip(" .।,")[:80], shape.summary.strip()[:600]
        self.start_draft("visit", said)
        question = "visit_ask_name" if not name else "visit_ask_words" if not summary else ""
        if question:
            self.call.misses += 1
            if self.call.misses > MAX_MISSES:
                self.call.state, self.call.draft, self.call.misses = "message", None, 0
                return self.say("ask_message")
            self.call.state = "visiting"
            return self.ask_for(question)
        about = "other" if shape.about == "not_said" else shape.about
        rating = shape.rating if 1 <= shape.rating <= 5 else None
        self.set_fields(
            {
                "name": name, "name_en": shape.name_en.strip()[:80], "site": shape.site.strip()[:80], "about": about,
                "rating": rating, "summary": summary, "summary_en": shape.summary_en.strip()[:600],
            },
            {"Name": name, "About": visits.ABOUT[about]} | ({"Rating": f"{rating} of 5"} if rating else {}),
        )
        mark = f" {self.say('visit_rating', rating=rating)}" if rating else ""
        words = shorten(summary, 300, placeholder="").strip(" .।,")
        return self.read_back("confirm_visit", name=name, about=self.say(f"visit_{about}"), summary=words, rating=mark)

    def save_visit(self) -> str:
        visits.keep(self.session, self.call, self.call.draft, self.now)
        self.call.state, self.call.draft, self.call.misses = "identity", None, 0
        if self.call.source == "phone":
            return self.say("visit_saved")
        self.call.state = "ended"
        return f"{self.say('visit_saved')} {self.say('goodbye')}"

    def save_person(self) -> str:
        """The caller has said yes to a name and ID. That names them, but proves nothing."""
        self.worker = self.session.get(Worker, self.call.draft["fields"]["worker_id"])
        self.call.worker_id = self.worker.id
        callers.now_known(self.session, self.call)
        if self.call.source == "phone" and not self.call.switched_language:
            self.call.language = supported(self.worker.language)
        self.clear()
        if self.worker.phone == self.call.phone:
            return self.welcome("")
        if not pins.in_use(self.session, self.worker):
            return self.welcome(self.say("other_phone") + " ")
        if pins.is_locked(self.worker, self.now):
            return self.go_on_without_pin("pin_locked")
        self.call.state = "pin"
        return self.say("ask_pin")

    def hear_pin(self) -> str:
        """Code compares the digits. They are never sent on to a model or kept with the words."""
        given = "".join(digit_runs(self.turn.said))
        words = " ".join(word for word in self.turn.said.split() if not digit_runs(word))
        self.turn.said = words or "•" * pins.LENGTH
        if words and (not given or names_a_danger(words)):
            self.hear_safety_first()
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
        unfinished = "" if self.call.waiting else self.pick_up()
        known = self.say("person_known", name=self.worker.name, notice=notice)
        return f"{known}{unfinished}" if unfinished else self.keep_then(known.strip(), self.go_on)

    def go_on(self) -> str:
        """The phone agent goes on by itself, because it may already have heard the report."""
        if self.call.waiting:
            return self.next_topic()
        return "" if self.call.source == "phone" else self.say("ask_topic")

    def save_identity(self) -> str:
        fields = self.call.draft["fields"]
        self.worker = Worker(
            name=fields["name"],
            stated_site=fields["site"],
            phone=self.call.phone,
            language=self.call.language,
            verified=False,
        )
        self.session.add(self.worker)
        self.session.flush()
        self.call.worker_id = self.worker.id
        self.clear()
        return self.keep_then(self.say("identity_saved", name=self.worker.name), self.go_on)

    def hear_message(self) -> str:
        """The caller or the topic could not be made out, so the words are kept for a supervisor."""
        self.hear_safety_first()
        note = self.sarvam.extract(
            instructions("work_update", self.language_name()), self.turn.said, SHAPES["safety"]
        )
        return self.fill_shape("message", note, [self.turn.said], new_id(), False)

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
        if self.is_told_whose(said):
            return self.next_topic()
        return self.ask_whose(said)

    def ask_whose(self, said: list[str]) -> str:
        self.call.misses += 1
        if self.call.misses >= MAX_MISSES:
            self.forget_the_other()
            return f"{self.say('gave_up')} {self.next_topic()}"
        self.start_draft("whose", said)
        self.call.state = "whose"
        return self.ask_for("ask_other_id")

    def forget_the_other(self) -> None:
        self.call.waiting = [item for item in self.call.waiting if item["about"] != "ask"]

    def hear_whose(self) -> str:
        answers = self.ask({"cancel": CANCEL_QUESTION}, self.call.draft["read_back"])
        if answers["cancel"] >= SURE:
            self.refused = "dropped"
            self.forget_the_other()
            return f"{self.say('dropped')} {self.next_topic()}"
        return self.find_whose([*self.call.draft["said"], self.turn.said])

    def hear_topics(self) -> str:
        questions, offer = topic_questions(), self.offered_more()
        answers = self.ask_or_guess(questions | ({"more": MORE_QUESTION} if offer else {}), offer)
        if answers is None:
            # Splitting names the topics too, and it has a backup model.
            answers = dict.fromkeys(questions, 0.0)
            self.take_parts([])
        elif offer and answers["more"] >= LIKELY and max(answers[topic] for topic in TOPICS if topic != "help") < SURE:
            # "Tell me more" on its own can sound a little like many things.
            more = {"topic": "help", "said": self.turn.said, "danger": False, "about": None}
            self.call.waiting = [*self.call.waiting, more]
        else:
            self.take_found(answers)
        if not self.call.waiting:
            if answers["finished"] >= SURE:
                # The phone agent hangs up by itself, and the caller may still think of something.
                self.call.state = "listening" if self.call.source == "phone" else "ended"
                return self.say("goodbye")
            if self.told_danger:
                return self.next_topic()
            self.refused = "unclear"
            self.call.misses += 1
            if self.call.misses < MAX_MISSES:
                return self.say("unclear")
            self.call.state, self.call.misses = "message", 0
            return self.say("ask_note")
        self.call.misses = 0
        return self.next_topic()

    def take_found(self, answers: dict, asked: dict | None = None) -> list[str]:
        found = sorted((topic for topic in TOPICS if answers[topic] >= LIKELY), key=lambda topic: -answers[topic])
        if found or answers["finished"] < SURE:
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
        elif corrects and self.is_a_correction(parts, sure, asked) and self.takes_correction("safety" in found):
            return ["correction"]
        missing = parts_of.missing_from(parts, sure)
        if missing:
            # Better read back from the whole sentence than passed over in silence.
            parts = [part for part in parts if part.topic != parts_of.NOT_CLEAR]
            parts += [parts_of.PartShape(words=self.turn.said, topic=topic, for_other=False) for topic in missing]
        heard = [part.topic for part in parts]
        if asked:
            parts = [part for part in parts if not self.is_answered(part, asked)]
        if (self.turn.alerted or "safety" in found) and parts and all(part.topic != "safety" for part in parts):
            self.most_dangerous(parts).topic = "safety"
        dangers = [part.words for part in parts if part.topic == "safety"]
        if dangers:
            self.alert_about(dangers)
        for_other = for_other and not any(part.for_other for part in parts)
        rest = [part for part in parts if part.topic in TOPICS and part.topic != "safety"]
        # Taking something back comes before anything new.
        rest.sort(key=lambda part: part.topic != "cancel")
        # Something that was not understood is only worth a question next to something that was.
        unclear = [part for part in parts if part.topic == parts_of.NOT_CLEAR] if rest or dangers or asked else []
        new = [{"topic": part.topic, "said": part.words, "danger": False, "about": None} for part in [*rest, *unclear]]
        for item, part in zip(new, rest, strict=False):
            if part.topic != "cancel" and (part.for_other or for_other):
                item["about"] = "ask"
        # A new list each time, because the database does not see a change inside the old one.
        self.call.waiting = [*self.call.waiting, *new]
        if any(item["about"] == "ask" for item in new):
            self.is_told_whose([self.turn.said])
        return heard

    def is_a_correction(self, parts: list, sure: list[str], asked: dict | None) -> bool:
        """Requests and days are changed by telling them again. An open question gets its own answer first."""
        if len(parts) != 1 or "cancel" in sure or (asked and asked["topic"] in (*ISSUES, "correction", "cancel")):
            return False
        topic = parts[0].topic
        return not asked if topic == parts_of.NOT_CLEAR else topic in ISSUES or topic not in sure

    def takes_correction(self, unsafe: bool) -> bool:
        """New words for an earlier report. If they tell of a danger, they still go on the console at once."""
        danger = unsafe or self.turn.alerted
        if not self.to_correct(danger):
            return False
        if danger and not self.turn.alerted:
            self.alert()
        whole = {"topic": "safety", "said": self.turn.said, "danger": True, "about": None}
        others = [item for item in self.call.waiting if item != whole]
        self.call.waiting = [whole | {"topic": "correction", "danger": danger}, *others]
        return True

    def to_correct(self, danger: bool) -> list[Report]:
        if not self.may_hear_private:
            return []
        told = records.told_today(self.session, self.worker, self.shift_day)
        kinds = ("safety",) if danger else CORRECTED
        return [record for record in told if records.topic_of(record) in kinds]

    def being_corrected(self, said: list[str], danger: bool) -> Report | None:
        told = self.to_correct(danger)
        chosen = (self.call.draft or {}).get("fields", {}).get("replaces")
        if len(told) > 1 and not chosen:
            chosen = same_problem(self.sarvam, " ".join(said), {str(report.id): text_of(report) for report in told})
        return next((report for report in told if str(report.id) == str(chosen)), told[0] if told else None)

    def most_dangerous(self, parts: list):
        """The danger was heard in the whole sentence. This finds the part that it is in."""
        if len(parts) == 1:
            return parts[0]
        asked = {"danger": DANGER_QUESTION}
        return max(parts, key=lambda part: self.sarvam.decide({"worker_said": part.words}, asked)["danger"])

    def alert_about(self, dangers: list[str]) -> None:
        """The whole sentence may already be on the console. Now it holds only the words about the danger."""
        new = [words for words in dangers if not self.told_before(words)]
        if new:
            if not self.turn.alerted:
                self.alert()
            records.narrow_alert(self.session, self.turn.id, ", ".join(new))
        self.told_danger = len(new) < len(dangers)
        whole = {"topic": "safety", "said": self.turn.said, "danger": True, "about": None}
        others = [item for item in self.call.waiting if item != whole]
        kept = new if self.has_safety_report() else dangers
        self.call.waiting = [*(whole | {"said": words} for words in kept), *others]

    def is_answered(self, part, asked: dict) -> bool:
        """The words with a yes or a no can repeat what was just read back."""
        same = part.topic == asked["topic"] and part.topic not in (*ISSUES, "material")
        return same or parts_of.is_within(part.words, f"{asked['read_back']} {' '.join(asked['said'])}")

    def hear_more(self) -> None:
        """A yes can carry something new, such as: yes, and I need an advance."""
        if len(parts_of.words_of(self.turn.said)) > parts_of.WORTH_ASKING and self.call.draft["topic"] not in (*WHO, "visit"):
            self.take_parts([], asked=self.call.draft)

    def next_topic(self) -> str:
        unclear = [item["said"] for item in self.call.waiting if item["topic"] == parts_of.NOT_CLEAR]
        if unclear and len(unclear) == len(self.call.waiting):
            self.clear()
            return self.leave_out()
        if not self.call.waiting:
            self.clear()
            return self.say("anything_else")
        first = next(item for item in self.call.waiting if item["topic"] != parts_of.NOT_CLEAR)
        if first["about"] == "ask":
            self.call.misses = 0
            return self.ask_whose([first["said"]])
        self.call.waiting = [item for item in self.call.waiting if item is not first]
        self.call.misses = 0
        return self.fill(first["topic"], [first["said"]], new_id(), first["danger"], first["about"])

    def leave_out(self) -> str:
        """Asks to hear again what is still in line, so nothing is dropped in silence."""
        words = [item["said"].strip(" .।") for item in self.call.waiting]
        self.call.waiting, self.refused = [], "unclear"
        return self.say("left_out", said=", ".join(words)[:300])

    def fill(self, topic: str, said: list[str], draft_id: str, danger: bool, about: int | None) -> str:
        if topic in ANSWERED:
            self.call.draft = {"topic": topic, "about": about, "said": said, "danger": False}
            text = getattr(self, topic)()
            if topic == "help" and not self.call.waiting:
                self.clear()
                return f"{text} {self.say('ask_topic')}"
            return f"{text} {self.next_topic()}"
        shape = None
        if topic == "correction":
            self.corrected = self.being_corrected(said, danger)
            earlier = self.corrected.summary if self.corrected else ""
            said_so_far = f"Reported earlier: {earlier}\nNow they put it right: {in_order(said)}"
            shape = self.sarvam.extract(instructions(topic, self.language_name()), said_so_far, SHAPES[topic])
        elif topic in SHAPES:
            shape = self.sarvam.extract(
                instructions(topic, self.language_name()), in_order(said), SHAPES[topic]
            )
        return self.fill_shape(topic, shape, said, draft_id, danger, about)

    def fill_shape(
        self, topic: str, shape, said: list[str], draft_id: str, danger: bool, about: int | None = None, question: str = ""
    ) -> str:
        """Works out the record and reads it back, or asks for what is missing."""
        before = self.call.draft or {}
        self.call.draft = {
            "id": draft_id, "topic": topic, "said": said, "danger": danger, "about": about, "fields": {},
            # The caller's own words, so a model can read them again.
            "heard": self.sarvam is not None,
            "separate": before.get("topic") == topic and before.get("separate", False),
        }
        try:
            if question:
                raise rules.Missing(question)
            text = getattr(self, f"fill_{topic}", self.fill_note)(shape)
            if self.told_in_this_call():
                raise rules.NotAllowed("already_saved")
            return text
        except rules.Missing as missing:
            self.call.misses += 1
            if self.call.misses >= MAX_MISSES:
                return self.give_up()
            self.call.state = "clarifying"
            return self.ask_for(missing.question)
        except rules.NotAllowed as refused:
            self.refused = refused.reason
            return f"{refused.words or self.say(refused.reason)} {self.next_topic()}"

    def told_in_this_call(self) -> bool:
        """The phone agent can pass on the same thing with two tools, and it is only saved once."""
        draft = self.call.draft
        if self.call.source != "phone" or self.sarvam is None or draft["topic"] in ("wages", "cancel", "message"):
            return False
        about = draft["about"] or self.worker.id
        of_call = self.call.id, draft["topic"], about
        held = self.session.exec(
            select(Review).where(
                Review.call_id == of_call[0],
                Review.topic == of_call[1],
                Review.worker_id == of_call[2],
                Review.status == "waiting",
            )
        ).all()
        if draft["topic"] not in ISSUES:
            return any(without_wording(review.draft["fields"]) == without_wording(draft["fields"]) for review in held)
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
        if not (self.may_hear_private or self.gave_pin):
            return self.say("private")
        line = self.plan_line()
        return self.say("work", work=self.spoken_task(line)) if line else self.say("no_work")

    def help(self) -> str:
        """Two or three examples that fit the caller. The rest only when they ask for more."""
        own = self.worker.phone == self.call.phone
        if self.offered_more():
            return self.say("help_more_own" if own else "help_more_other")
        return f"{self.what_it_does()} {self.say('help_offer')}"

    def what_it_does(self) -> str:
        own = self.worker is not None and self.worker.phone == self.call.phone
        day = rules.find_attendance(self.session, self.worker.id, self.shift_day) if own else None
        example = self.say("help_try_leave" if day else "help_try_day")
        return f"{self.say('help_own' if own else 'help_other')} {example}"

    def offered_more(self) -> str:
        """The last reply, if it told what the line can do and offered to tell the rest."""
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

    def fill_attendance(self, shape) -> str:
        day = self.day_of(shape.day)
        existing = self.on_register(day)
        half_days, minutes = rules.work_out_attendance(shape, existing)
        if existing and (existing.half_days, existing.overtime_minutes) == (half_days, minutes):
            raise self.already_saved(existing)
        return self.read_attendance(day, half_days, minutes)

    def day_of(self, word: str) -> date:
        """Yesterday and today can be the same shift, for someone who worked through the night."""
        return self.today - timedelta(days=1) if word == "yesterday" else self.shift_day

    def on_register(self, day: date) -> Attendance | None:
        """What is already on the register is not told to another phone."""
        return rules.find_attendance(self.session, self.worker.id, day) if self.may_hear_private else None

    def read_attendance(self, day: date, half_days: int, minutes: int) -> str:
        late = day < self.shift_day
        self.set_fields(
            {"day": day.isoformat(), "half_days": half_days, "overtime_minutes": minutes, "late": late},
            {
                "Day": f"{day:%d %b %Y}",
                "Worked": rules.day_text(half_days),
                "Overtime": rules.hours_text(minutes),
            },
        )
        change = "confirm_attendance_change" if self.on_register(day) else "confirm_attendance"
        return self.read_back(
            "confirm_yesterday" if day < self.today else change,
            day=say_date(self.call.language, day),
            part=self.say("full" if half_days == 2 else "half"),
            overtime=say_overtime(self.call.language, minutes),
        )

    def fill_times(self, shape) -> str:
        if shape.day == "earlier_day":
            raise rules.NotAllowed("too_old")
        if not (shape.came or shape.left):
            raise rules.Missing("ask_times")
        day, old = self.day_of(shape.day), self.told_times(self.day_of(shape.day))
        if day != self.shift_day and "now" in (shape.came, shape.left):
            raise rules.Missing("bad_time")
        start, end = hours.site_hours(self.site) or (None, None)
        came = left = None
        if shape.came:
            came = hours.work_out_time(shape.came, shape.came_part, day, self.now, start)
        if shape.left:
            after = came if came is not None else old and old.came
            left = hours.work_out_time(shape.left, shape.left_part, day, self.now, end, after)
        elif old and old.left is not None and old.left <= came:
            raise rules.Missing("bad_time")
        if old and all(new in (None, saved) for new, saved in ((came, old.came), (left, old.left))):
            raise self.already_saved(old)
        return self.read_times(day, came, left)

    def told_times(self, day: date) -> DayTimes | None:
        """What is already saved is not told to another phone."""
        return hours.find_times(self.session, self.worker.id, day) if self.may_hear_private else None

    def read_times(self, day: date, came: int | None, left: int | None) -> str:
        new, old = DayTimes(came=came, left=left), self.told_times(day)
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
            return self.read_back("confirm_change", old=self.aloud(old), new=self.aloud(new))
        return self.read_back("confirm_times", day=say_date(self.call.language, day), times=self.aloud(new))

    def fill_transport(self, shape) -> str:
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
        return self.read_back("confirm_transport", ride=self.aloud(ride))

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
        if found is None and (self.call.draft or {}).get("separate"):
            return None
        return found or (told[0] if told else None)

    def already_saved(self, record: records.Record) -> rules.NotAllowed:
        """Says what is recorded, so nothing the worker said is passed over in silence."""
        about = self.aloud(record)
        if isinstance(record, Attendance) and record.day == self.today:
            part = self.say("full" if record.half_days == 2 else "half")
            overtime = say_overtime(self.call.language, record.overtime_minutes)
            return rules.NotAllowed("already_saved", self.say("attendance_known", part=part, overtime=overtime))
        return rules.NotAllowed("already_saved", f"{about}. {self.say('already_saved')}")

    def read_change(self, old: Report, new: str, same: bool) -> str:
        if same:
            raise self.already_saved(old)
        fields = {**self.call.draft["fields"], "replaces": old.id, "old": records.describe(old)}
        self.set_fields(fields, self.call.draft["shown"] | {"In place of": records.describe(old)})
        return self.read_back("confirm_change", old=self.aloud(old), new=new)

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
        if record.spoken:
            return record.spoken
        if record.topic == "material":
            return rules.describe_request(record)
        if record.item:
            return rules.with_quantity(record.item, str(record.item_count or ""))
        return shorten(record.summary, 120, placeholder="").strip(" .।,")

    def about_leave(self, start: date, end: date) -> str:
        language = self.call.language
        return self.say("about_leave", start=say_date(language, start), end=say_date(language, end))

    def fill_cancel(self, shape) -> str:
        if not self.may_hear_private:
            raise rules.NotAllowed("private")
        told = records.told_today(self.session, self.worker, self.shift_day)
        if shape.what != "not_said":
            told = [record for record in told if records.topic_of(record) == shape.what]
        if not told:
            raise rules.NotAllowed("nothing_to_cancel")
        if shape.what == "not_said" and len(told) > 1:
            raise rules.Missing("ask_cancel")
        return self.read_cancel(told[0])

    def fill_correction(self, shape) -> str:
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
        return self.read_change(self.corrected, summary, same=False)

    def read_cancel(self, record: records.Record) -> str:
        topic = records.topic_of(record)
        self.call.waiting = [item for item in self.call.waiting if item["danger"] or item["topic"] != topic]
        whole_day = topic in ("attendance", "times")
        where = {"day": self.shift_day.isoformat()} if whole_day else {"replaces": record.id}
        old = records.describe(record)
        self.set_fields({"what": topic, "old": old, **where}, {"Cancel": old})
        return self.read_back("confirm_cancel", old=self.aloud(record))

    def fill_advance(self, shape) -> str:
        amount = rules.check_advance(shape.amount_rupees)
        self.set_fields(
            {"amount_rupees": amount, "summary": shape.summary, "summary_en": shape.summary_en},
            {"Amount": rules.money(amount * 100), "Status": "Request only"},
        )
        old = self.earlier_today("advance", amount_paise=amount * 100)
        if old:
            return self.read_change(old, self.say("about_advance", amount=amount), old.amount_paise == amount * 100)
        return self.read_back("confirm_advance", amount=amount)

    def fill_leave(self, shape) -> str:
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
            same = (old.leave_from, old.leave_to) == (start, end)
            return self.read_change(old, self.about_leave(start, end), same)
        language = self.call.language
        return self.read_back(
            "confirm_leave", start=say_date(language, start), end=say_date(language, end), days=days
        )

    def fill_wages(self, _shape) -> str:
        said = self.call.draft["said"][-1]
        if not self.may_hear_private:
            self.set_fields({"summary": said}, {"Question": "Wages and dues"})
            return self.read_back("wages_other")
        if not self.worker.daily_wage_paise:
            self.set_fields({"summary": said}, {"Question": "Wages and dues"})
            return self.read_back("wages_unknown", pay_day=self.pay_day())
        wages = rules.work_out_wages(self.session, self.worker, self.today)
        self.set_fields(
            {"summary": said},
            {
                "Days this month": rules.days_text(wages["half_days"]),
                "Earned this month": rules.money(wages["earned_paise"]),
                "Balance": rules.money(wages["balance_paise"]),
            },
        )
        return self.read_back(
            "wages",
            days=rules.days_text(wages["half_days"]),
            overtime=say_overtime(self.call.language, wages["overtime_minutes"]),
            earned=rules.rupees(wages["earned_paise"]),
            balance=rules.rupees(wages["balance_paise"]),
            pay_day=self.pay_day(),
        )

    def fill_tools(self, shape) -> str:
        reply = self.fill_note(shape)
        item, count = shape.item.strip()[:80], min(max(shape.count, 0), 10_000)
        shown = {"Item": item, "Count": str(count)} if count else {"Item": item}
        spoken = rules.with_quantity(own_words(item, shape.name_said, shape.summary), str(count or "")) if item else ""
        self.set_fields(
            self.call.draft["fields"] | {"item": item, "item_count": count, "spoken": spoken},
            self.call.draft["shown"] | (shown if item else {}),
        )
        self.turn.record = {"topic": "tools", "shown": self.call.draft["shown"]}
        old = self.earlier_today("tools", item) if item else None
        if old and count:
            return self.read_change(old, spoken, old.item_count == count)
        return reply

    def fill_material(self, shape) -> str:
        material = shape.material.strip()[:60]
        if not material:
            raise rules.Missing("ask_material")
        amount = f"{shape.quantity:.10g} {shape.unit.strip()[:20]}".strip() if shape.quantity > 0 else ""
        name, spoken_amount = own_words(material, shape.name_said, shape.summary), amount
        if amount and name != material:
            spoken_amount = f"{shape.quantity:.10g} {own_words('', shape.unit_said)}".strip()
        spoken = rules.with_quantity(name, spoken_amount)
        self.set_fields(
            {"item": material, "quantity": amount, "spoken": spoken, "summary": shape.summary, "summary_en": shape.summary_en},
            {"Material": material, "How much": amount or "Not said", "Status": "Request only"},
        )
        old = self.earlier_today("material", material, quantity=amount)
        if old:
            return self.read_change(old, spoken, old.quantity == amount)
        return self.read_back("confirm_material", item=spoken)

    def fill_work_update(self, shape) -> str:
        reply = self.fill_note(shape)
        line = self.plan_line() if self.is_proven("work_update") and not shape.blocked else None
        finished = line is not None and line.done_at is None and self.finishes(line, shape)
        self.set_fields(
            self.call.draft["fields"]
            | {"blocked": shape.blocked, "finished_plan_id": line.id if finished else None},
            self.call.draft["shown"]
            | {"Work": "Blocked" if shape.blocked else "Going on"}
            | ({"Today's task": f"Done, {line.text}"} if finished else {}),
        )
        if finished:
            summary = self.call.draft["fields"]["summary"][:600]
            return self.read_back("confirm_task", summary=summary, work=self.spoken_task(line))
        self.turn.record = {"topic": "work_update", "shown": self.call.draft["shown"]}
        return reply

    def finishes(self, line: PlanLine, shape) -> bool:
        """The phone agent says so itself. In the browser the model compares the two."""
        if self.sarvam is None:
            return shape.finished_task
        state = {"task_given_today": line.text, "worker_said": shape.summary_en or shape.summary}
        return self.sarvam.decide(state, {"finished": FINISHED_QUESTION})["finished"] >= SURE

    def fill_note(self, shape) -> str:
        summary = shape.summary.strip(" .।") or self.call.draft["said"][-1]
        self.set_fields(
            {"summary": summary, "summary_en": shape.summary_en}, {"Details": summary}
        )
        return self.read_back("confirm_note", summary=summary[:600])

    def hear_missing_detail(self) -> str:
        draft = self.call.draft
        answers = self.ask({**topic_questions(), "cancel": CANCEL_QUESTION}, draft["read_back"])
        if answers["cancel"] >= SURE:
            return self.drop()
        # An answer to "what shall I cancel?" names a topic without being about it.
        new = [topic for topic in TOPICS if answers[topic] >= SURE and topic not in ("cancel", "correction")]
        if new and draft["topic"] not in ("cancel", "message") and answers[draft["topic"]] < LIKELY:
            open_question = as_waiting(draft)
            self.take_found(answers, asked=draft)
            self.call.waiting = [*self.call.waiting, open_question]
            return self.next_topic()
        return self.refill()

    def hear_confirmation(self) -> str:
        cancelling = self.call.draft["topic"] == "cancel"
        answers = self.ask({"answer": reply_question(self.call.draft)}, self.call.draft["read_back"])
        answer = answers["answer"]
        if answer.get("separate", 0) >= LIKELY:
            return self.ask_separately()
        if answer["yes"] >= SURE:
            self.hear_more()
            return self.save()
        if answer["change"] >= MAY_BE_A_CHANGE:
            return self.refill()
        if answer["no"] >= LIKELY:
            self.hear_more()
            return self.drop()
        if not self.turn.alerted and self.on_its_own["help"] >= LIKELY:
            return f"{self.what_it_does()} {self.call.draft['read_back']}"
        self.call.misses += 1
        if self.call.misses >= MAX_MISSES:
            return self.give_up()
        # "Yes, that is right" can mean the saved record is right, so the whole question is asked again.
        return self.call.draft["read_back"] if cancelling else self.say("yes_or_no")

    def hear_words(self) -> str:
        """Words the phone agent passes on, whatever they are about. Nothing is saved here: the agent brings the yes."""
        self.call.silences = 0
        if self.held:
            return self.hear_held_back()
        if self.worker is None or self.call.state == "ended":
            text = self.hear_stranger()
        else:
            before = self.call.state
            handler = {
                "confirming": self.hear_beside,
                "clarifying": self.hear_missing_detail,
                "whose": self.hear_whose,
                "message": self.hear_message,
            }
            text = handler.get(before, self.hear_topics)()
            if before == "pin" and self.call.state == "listening":
                self.call.state = "pin"
                text = f"{text} {self.say('ask_pin')}"
        return f"{self.danger_heard()} {text}" if self.turn.alerted else text

    def hear_stranger(self) -> str:
        """Before the caller is known, only a danger is taken, and what the line can do is told."""
        what_it_does = ""
        try:
            what_it_does = self.hear_safety_first()
        except SarvamUnavailable:
            if names_a_danger(self.turn.said) and not self.turn.alerted:
                self.hear_danger()
        if self.call.state == "ended":
            self.refused = "dropped"
            return self.say("dropped")
        if self.call.state == "confirming":
            told_visit = self.call.draft["topic"] == "visit" and not self.turn.alerted and not what_it_does
            text = self.refill() if told_visit else self.call.draft["read_back"]
        elif self.call.state == "visiting":
            text = self.fill_visit([*self.call.draft["said"], self.turn.said])
        elif self.is_visitor:
            return self.fill_visit([self.turn.said])
        else:
            text = self.say("ask_message") if self.call.state == "message" else ask_who(self.session, self.call)
        return f"{what_it_does} {text}".strip()

    def hear_beside(self) -> str:
        """Something said while a question is still open: a correction, the same thing again, or something new."""
        draft = self.call.draft
        questions = topic_questions() | {"answer": reply_question(draft)}
        answers = self.ask_or_guess(questions, draft["read_back"])
        if answers is None:
            found, corrected = self.take_parts([], asked=draft), True
        else:
            found = self.take_found(answers, asked=draft)
            corrected = answers["answer"]["change"] >= MAY_BE_A_CHANGE
            if answers["answer"].get("separate", 0) >= LIKELY:
                self.call.waiting = [item for item in self.call.waiting if item["topic"] != draft["topic"]]
                return self.ask_separately()
        if corrected and (draft["topic"] in found or not any(topic in found for topic in TOPICS)):
            if draft["topic"] not in ISSUES:
                self.call.waiting = [item for item in self.call.waiting if item["topic"] != draft["topic"]]
            return self.refill()
        if draft["topic"] == "wages" and self.call.waiting:
            # The answer about wages has been heard. Only the offer to note the question is still open.
            return self.next_topic()
        return self.call.draft["read_back"]

    @property
    def outcome(self) -> str:
        """What the phone agent does after the reply."""
        if self.held:
            return "done"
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
        if not self.refused:
            return "done"
        return {"already_saved": "saved", "unclear": "ask"}.get(self.refused, "not_saved")

    def refill(self) -> str:
        draft = self.call.draft
        said = [*draft["said"], self.turn.said]
        if draft["topic"] in WHO:
            return self.fill_identity(said)
        if draft["topic"] == "visit":
            return self.fill_visit([*draft["said"], f"{LATER}{self.turn.said}"])
        if draft["topic"] == "message":
            return self.hear_message()
        return self.fill(draft["topic"], said, draft["id"], draft["danger"], draft["about"])

    def save(self) -> str:
        draft, subject = self.call.draft, self.subject
        if draft["topic"] in WHO:
            return self.save_person() if draft["topic"] == "person" else self.save_identity()
        if draft["topic"] == "visit":
            return self.save_visit()
        reporter_id = self.worker.id if self.worker and subject is not self.worker else None
        origin = records.Origin(self.call.source, self.call.id, self.call.phone, reporter_id, self.gave_pin)
        if draft["topic"] == "message":
            records.hold_for_review(self.session, self.worker, draft, origin, self.now)
            if self.worker and self.call.source == "phone":
                return self.keep_then(self.say("saved_review"), self.next_topic)
            self.call.state, self.call.draft = "ended", None
            return f"{self.say('saved_review')} {self.say('goodbye')}"
        # A day that has passed changes pay, so a person looks at it first.
        late = draft["fields"].get("late", False)
        old = records.target(self.session, subject, draft["topic"], draft["fields"])
        settled = records.already_settled(self.session, old)
        trusted = callers.is_trusted(self.session, self.call.phone, self.call.worker_id)
        if (self.is_proven(draft["topic"]) and not late and not settled) or (draft["topic"] == "safety" and trusted):
            records.save_record(self.session, subject, draft, origin, self.now)
            return self.keep_then(self.say("cancelled" if draft["topic"] == "cancel" else "saved"), self.next_topic)
        if not (draft["danger"] and records.waits_to_be_confirmed(self.session, self.call.id)):
            records.hold_for_review(self.session, subject, draft, origin, self.now)
        return self.keep_then(self.say("saved_review"), self.next_topic)

    def keep_then(self, done: str, go_on) -> str:
        """In the browser a model may be asked about the next thing, so what is done is written first. If the
        model fails, the next thing waits in the call and what was saved stays saved."""
        if self.sarvam is None or not self.call.waiting:
            return f"{done} {go_on()}".strip()
        self.clear()
        self.turn.reply, self.turn.done = done, True
        self.session.add_all([self.call, self.turn])
        self.session.commit()
        try:
            return f"{done} {go_on()}"
        except SarvamUnavailable:
            self.session.rollback()
            # The phone agent can only pass on what it hears again.
            return f"{done} {self.leave_out() if self.call.source == 'phone' else self.say('anything_else')}"

    def ask_separately(self) -> str:
        """The first request stays, and the new one is offered beside it."""
        draft = self.call.draft
        fields = {key: value for key, value in draft["fields"].items() if key not in ("replaces", "old")}
        shown = {key: value for key, value in draft["shown"].items() if key != "In place of"}
        self.call.draft = draft | {"id": id_after(draft, "separate"), "separate": True, "fields": fields, "shown": shown}
        self.call.misses = 0
        if draft["topic"] == "advance":
            asked = self.read_back("confirm_advance", amount=fields["amount_rupees"])
        else:
            asked = self.read_back("confirm_material", item=fields["spoken"])
        return f"{self.say('first_stays')} {asked}"

    def next_to_cancel(self) -> Report | None:
        """With two of one kind, a no to the newer one can mean the older one."""
        fields = self.call.draft.get("fields") or {}
        if self.call.draft["topic"] != "cancel" or "replaces" not in fields:
            return None
        told = records.told_today(self.session, self.worker, self.shift_day)
        older = (record for record in told if isinstance(record, Report) and record.id < fields["replaces"])
        return next((record for record in older if record.topic == fields["what"]), None)

    def drop(self) -> str:
        if can_be_separate(self.call.draft):
            return self.ask_separately()
        older = self.next_to_cancel()
        if older:
            self.call.draft = self.call.draft | {"id": id_after(self.call.draft, "older")}
            return self.read_cancel(older)
        self.refused = "dropped"
        if self.call.draft["topic"] in WHO:
            self.call.state, self.call.draft = "identity", None
            return ask_who(self.session, self.call)
        if self.call.draft["topic"] == "visit":
            self.start_draft("visit", [])
            self.call.state = "visiting"
            return f"{self.say('dropped')} {self.ask_for('visit_ask_words')}"
        if self.call.draft["topic"] == "message" and not (self.worker and self.call.source == "phone"):
            self.call.state, self.call.draft = "ended", None
            return f"{self.say('dropped')} {self.say('goodbye')}"
        return f"{self.say('dropped')} {self.next_topic()}"

    def drop_on_the_phone(self) -> str:
        """After a no, what waits in line comes next."""
        if not self.call.waiting or self.call.draft["topic"] in (*WHO, "message", "visit"):
            return self.drop()
        try:
            return self.drop()
        except SarvamUnavailable:
            self.session.rollback()
            self.clear()
            return f"{self.say('dropped')} {self.leave_out()}"

    def put_back(self, draft: dict) -> None:
        """Another tool has started on something else, so what was read back is asked again after it."""
        self.call.waiting = [as_waiting(draft), *self.call.waiting]

    def is_the_same(self, draft: dict) -> bool:
        new = self.call.draft or {}
        alike = all(new.get(key) == draft[key] for key in ("topic", "about"))
        return alike and without_wording(new["fields"]) == without_wording(draft["fields"])

    def give_up(self) -> str:
        if self.call.draft["topic"] in (*WHO, "message", "visit"):
            self.call.misses = 0
            return self.drop()
        self.refused = "gave_up"
        self.call.given_up = [*self.call.given_up, self.call.draft]
        return f"{self.say('gave_up')} {self.next_topic()}"

    def start_draft(self, topic: str, said: list[str]) -> None:
        self.call.draft = {"id": new_id(), "topic": topic, "said": said, "danger": False}

    def set_fields(self, fields: dict, shown: dict) -> None:
        self.call.draft = {**self.call.draft, "fields": fields, "shown": shown}

    def read_back(self, key: str, **values) -> str:
        text = self.say(key, **values)
        if self.call.draft.get("about"):
            other = self.subject
            text = f"{self.say('about_other', name=other.name, number=one_by_one(other.number))} {text}"
            self.call.draft = {**self.call.draft, "shown": {"For": other.label} | self.call.draft["shown"]}
        self.call.draft = {**self.call.draft, "read_back": text, "language": self.call.language}
        self.call.state = "confirming"
        self.turn.record = {"topic": self.call.draft["topic"], "shown": self.call.draft["shown"]}
        return text

    def ask_for(self, question: str) -> str:
        text = self.say(question)
        self.call.draft = {**self.call.draft, "read_back": text}
        return text

    def clear(self) -> None:
        self.call.state, self.call.draft, self.call.misses = "listening", None, 0

    def language_name(self) -> str:
        return NAMES[self.call.language]
