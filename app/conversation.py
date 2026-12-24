"""One spoken turn at a time: understand, read back, save only after yes."""

from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import rules
from app.languages import DEFAULT, NAMES, say, say_date, say_overtime, supported
from app.models import Call, PlanLine, Site, Turn, Worker, new_id, utc_now
from app.sarvam import Sarvam
from app.topics import SHAPES, TOPICS, IdentityShape, instructions

SURE = 0.9
LIKELY = 0.6
# A false alarm costs less than a missed one.
DANGER_LIKELY = 0.5
MAX_MISSES = 3
STALE_TURN = timedelta(minutes=2)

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
        "change": "Gives a corrected or added detail",
        "unclear": "Only a filler sound such as hmm or uh, a question, or no clear answer",
    },
}


CANCEL_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker want to cancel instead of answering the question?",
}


class TurnInProgress(Exception):
    pass


class CallEnded(Exception):
    pass


def decisions_text(session: Session, call: Call) -> str:
    """The manager's answers, spoken the next time the worker calls."""
    language, spoken = call.language, []
    for report in rules.new_decisions(session, call.worker_id, call.id):
        if report.topic == "advance":
            values = {"amount": rules.rupees(report.amount_paise)}
        else:
            days = report.leave_from, report.leave_to
            values = dict(zip(("start", "end"), (say_date(language, day) for day in days), strict=True))
        spoken.append(say(language, f"{report.topic}_{report.status}", **values) + " ")
    return "".join(spoken)


def greet(session: Session, call: Call, worker: Worker | None) -> str:
    if worker is None:
        return say(call.language, "ask_identity")
    news = decisions_text(session, call)
    return say(call.language, "greeting", name=worker.name, news=news)


def start_call(session: Session, phone: str) -> tuple[Call, str]:
    worker = session.exec(select(Worker).where(Worker.phone == phone)).first()
    if worker:
        call = Call(phone=phone, worker_id=worker.id, language=supported(worker.language))
        greeting = greet(session, call, worker)
    else:
        call = Call(phone=phone, language=DEFAULT, state="identity")
        greeting = greet(session, call, None)
    session.add(call)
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
    session: Session, sarvam: Sarvam, call: Call, turn_id: str, audio: bytes, mime: str, now: datetime
) -> Turn:
    finished = claim_turn(session, call, turn_id)
    if finished:
        return finished
    try:
        if call.state == "ended":
            raise CallEnded
        turn = session.get(Turn, turn_id)
        known = call.language if call.worker_id else "unknown"
        heard = sarvam.transcribe(audio, mime, known)
        if not call.worker_id and heard.text:
            call.language = supported(heard.language)
        turn.said = heard.text
        turn.reply = Conversation(session, sarvam, call, turn, now).reply()
        turn.done = True
        session.add_all([call, turn])
        session.commit()
        return turn
    except Exception:
        session.rollback()
        abandoned = session.get(Turn, turn_id)
        if abandoned and not abandoned.done:
            session.delete(abandoned)
            session.commit()
        raise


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
        self.worker = session.get(Worker, call.worker_id) if call.worker_id else None

    def say(self, key: str, **values) -> str:
        return say(self.call.language, key, **values)

    def reply(self) -> str:
        if not self.turn.said:
            return self.say("not_heard")
        handler = {
            "identity": self.hear_identity,
            "listening": self.hear_topics,
            "clarifying": self.hear_missing_detail,
            "confirming": self.hear_confirmation,
        }[self.call.state]
        text = handler()
        return f"{self.say('danger')} {text}" if self.turn.alerted else text

    def ask(self, questions: dict, asked: str = "") -> dict:
        state = {"worker_said": self.turn.said}
        if asked:
            state["phone_line_asked"] = asked
        answers = self.sarvam.decide(state, {"danger": DANGER_QUESTION, **questions})
        if answers["danger"] >= DANGER_LIKELY and not self.settles_known_danger(answers):
            turn_id, said = self.turn.id, self.turn.said
            rules.raise_alert(self.session, turn_id, self.call.phone, self.call.worker_id, said)
            self.turn.alerted = True
            self.keep_danger()
        return answers

    def settles_known_danger(self, answers: dict) -> bool:
        """A plain yes or no to a danger read-back is not a new danger."""
        answer = answers.get("answer", {"yes": 0, "no": 0})
        known = self.call.draft is not None and self.call.draft["danger"]
        return known and max(answer["yes"], answer["no"]) >= SURE

    def keep_danger(self) -> None:
        if self.call.draft and self.call.draft["topic"] == "safety":
            self.call.draft = {**self.call.draft, "danger": True}
        else:
            danger = {"topic": "safety", "said": self.turn.said, "danger": True}
            self.call.waiting = [danger, *self.call.waiting]

    # Unknown numbers

    def hear_identity(self) -> str:
        self.ask({})
        return self.fill_identity([self.turn.said])

    def fill_identity(self, said: list[str]) -> str:
        shape = self.sarvam.extract(
            instructions("identity", self.language_name()), "\n".join(said), IdentityShape
        )
        name, site = shape.name.strip()[:80], shape.site.strip()[:80]
        if not name or not site:
            self.call.state, self.call.draft = "identity", None
            return self.say("ask_identity")
        return self.read_identity_back(said, name, site)

    def read_identity_back(self, said: list[str], name: str, site: str) -> str:
        self.call.draft = {"id": new_id(), "topic": "identity", "said": said, "danger": False}
        self.set_fields({"name": name, "site": site}, {"Name": name, "Site": site})
        return self.read_back("confirm_identity", name=name, site=site)

    def save_identity(self) -> str:
        fields = self.call.draft["fields"]
        worker = self.session.exec(select(Worker).where(Worker.phone == self.call.phone)).first()
        if worker is None:
            worker = Worker(
                name=fields["name"],
                stated_site=fields["site"],
                phone=self.call.phone,
                language=self.call.language,
                verified=False,
            )
            self.session.add(worker)
            self.session.flush()
        self.call.worker_id = worker.id
        self.worker = worker
        self.clear()
        saved = self.say("identity_saved", name=worker.name)
        return f"{saved} {self.next_topic()}" if self.call.waiting else saved

    # Topics

    def hear_topics(self) -> str:
        questions = {
            topic: {"type": "noul", "instructions": f"Is this true of the worker: {meaning}?"}
            for topic, meaning in TOPICS.items()
        }
        questions["finished"] = {
            "type": "noul",
            "instructions": "Is the worker saying they have nothing more to say, or goodbye?",
        }
        answers = self.ask(questions)
        found = [topic for topic in TOPICS if answers[topic] >= LIKELY]
        found.sort(key=lambda topic: -answers[topic])
        if self.turn.alerted:
            found = [topic for topic in found if topic != "safety"]
        self.call.waiting = [
            *self.call.waiting,
            *({"topic": topic, "said": self.turn.said, "danger": False} for topic in found),
        ]
        if not self.call.waiting:
            if answers["finished"] >= SURE:
                self.call.state = "ended"
                return self.say("goodbye")
            return self.say("unclear")
        return self.next_topic()

    def next_topic(self) -> str:
        if not self.call.waiting:
            self.clear()
            return self.say("anything_else")
        first, *rest = self.call.waiting
        self.call.waiting = rest
        self.call.misses = 0
        return self.fill(first["topic"], [first["said"]], new_id(), first["danger"])

    def fill(self, topic: str, said: list[str], draft_id: str, danger: bool) -> str:
        if topic == "todays_work":
            return f"{self.todays_work()} {self.next_topic()}"
        shape = None
        if topic in SHAPES:
            shape = self.sarvam.extract(
                instructions(topic, self.language_name()), "\n".join(said), SHAPES[topic]
            )
        return self.fill_shape(topic, shape, said, draft_id, danger)

    def fill_shape(self, topic: str, shape, said: list[str], draft_id: str, danger: bool) -> str:
        """Works out the record and reads it back, or asks for what is missing."""
        self.call.draft = {
            "id": draft_id, "topic": topic, "said": said, "danger": danger, "fields": {}
        }  # fmt: skip
        try:
            return getattr(self, f"fill_{topic}", self.fill_note)(shape)
        except rules.Missing as missing:
            self.call.misses += 1
            if self.call.misses >= MAX_MISSES:
                return self.give_up()
            self.call.state = "clarifying"
            return self.say(missing.question)
        except rules.NotAllowed as refused:
            return f"{self.say(refused.reason)} {self.next_topic()}"

    def todays_work(self) -> str:
        line = self.session.exec(
            select(PlanLine).where(PlanLine.worker_id == self.worker.id, PlanLine.day == self.today)
        ).first()
        return self.say("work", work=(line.spoken or line.text).strip(" .।")) if line else self.say("no_work")

    def pay_day(self) -> str:
        site = self.session.get(Site, self.worker.site_id) if self.worker.site_id else None
        day = rules.next_pay_day(site.pay_day, self.today) if site else None
        return self.say("pay_day", day=say_date(self.call.language, day)) + " " if day else ""

    def fill_attendance(self, shape) -> str:
        existing = rules.find_attendance(self.session, self.worker.id, self.today)
        half_days, minutes = rules.work_out_attendance(shape, existing)
        self.set_fields(
            {"day": self.today.isoformat(), "half_days": half_days, "overtime_minutes": minutes},
            {
                "Day": f"{self.today:%d %b %Y}",
                "Worked": rules.day_text(half_days),
                "Overtime": rules.hours_text(minutes),
            },
        )
        return self.read_back(
            "confirm_attendance_change" if existing else "confirm_attendance",
            part=self.say("full" if half_days == 2 else "half"),
            overtime=say_overtime(self.call.language, minutes),
        )

    def fill_advance(self, shape) -> str:
        amount = rules.check_advance(shape.amount_rupees)
        self.set_fields(
            {"amount_rupees": amount, "summary": shape.summary, "summary_en": shape.summary_en},
            {"Amount": rules.money(amount * 100), "Status": "Request only"},
        )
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
        language = self.call.language
        return self.read_back(
            "confirm_leave", start=say_date(language, start), end=say_date(language, end), days=days
        )

    def fill_wages(self, _shape) -> str:
        said = self.call.draft["said"][-1]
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
        self.set_fields(
            self.call.draft["fields"] | {"item": item, "item_count": count},
            self.call.draft["shown"] | (shown if item else {}),
        )
        self.turn.record = {"topic": "tools", "shown": self.call.draft["shown"]}
        return reply

    def fill_work_update(self, shape) -> str:
        reply = self.fill_note(shape)
        self.set_fields(
            self.call.draft["fields"] | {"blocked": shape.blocked},
            self.call.draft["shown"] | {"Work": "Blocked" if shape.blocked else "Going on"},
        )
        self.turn.record = {"topic": "work_update", "shown": self.call.draft["shown"]}
        return reply

    def fill_note(self, shape) -> str:
        summary = shape.summary.strip(" .।") or self.call.draft["said"][-1]
        self.set_fields(
            {"summary": summary, "summary_en": shape.summary_en}, {"Details": summary}
        )
        return self.read_back("confirm_note", summary=summary[:600])

    # Follow-ups

    def hear_missing_detail(self) -> str:
        answers = self.ask({"cancel": CANCEL_QUESTION}, self.last_reply())
        if answers["cancel"] >= SURE:
            return self.drop()
        return self.refill()

    def hear_confirmation(self) -> str:
        answers = self.ask({"answer": REPLY_QUESTION}, self.call.draft["read_back"])
        answer = answers["answer"]
        if answer["yes"] >= SURE:
            return self.save()
        if answer["no"] >= LIKELY:
            return self.drop()
        if answer["change"] >= LIKELY:
            return self.refill()
        self.call.misses += 1
        if self.call.misses >= MAX_MISSES:
            return self.give_up()
        return self.say("yes_or_no")

    def refill(self) -> str:
        draft = self.call.draft
        said = [*draft["said"], self.turn.said]
        if draft["topic"] == "identity":
            return self.fill_identity(said)
        return self.fill(draft["topic"], said, draft["id"], draft["danger"])

    def save(self) -> str:
        if self.call.draft["topic"] == "identity":
            return self.save_identity()
        rules.save_draft(self.session, self.worker, self.call, self.now)
        return f"{self.say('saved')} {self.next_topic()}"

    def drop(self) -> str:
        if self.call.draft["topic"] == "identity":
            self.call.state, self.call.draft = "identity", None
            return self.say("ask_identity")
        return f"{self.say('dropped')} {self.next_topic()}"

    def give_up(self) -> str:
        if self.call.draft["topic"] == "identity":
            self.call.misses = 0
            return self.drop()
        return f"{self.say('gave_up')} {self.next_topic()}"

    # State

    def set_fields(self, fields: dict, shown: dict) -> None:
        self.call.draft = {**self.call.draft, "fields": fields, "shown": shown}

    def read_back(self, key: str, **values) -> str:
        text = self.say(key, **values)
        self.call.draft = {**self.call.draft, "read_back": text}
        self.call.state = "confirming"
        self.turn.record = {"topic": self.call.draft["topic"], "shown": self.call.draft["shown"]}
        return text

    def clear(self) -> None:
        self.call.state, self.call.draft, self.call.misses = "listening", None, 0

    def last_reply(self) -> str:
        previous = self.session.exec(
            select(Turn)
            .where(Turn.call_id == self.call.id, Turn.done)
            .order_by(Turn.started_at.desc())
        ).first()
        return previous.reply if previous else ""

    def language_name(self) -> str:
        return NAMES[self.call.language]
