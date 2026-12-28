"""The one question that does not wait for the end of the call: shall the alert go out now?"""

from contextlib import suppress
from textwrap import shorten

from sqlmodel import Session, select

from app import alarms, records
from app import parts as parts_of
from app.languages import ENGLISH, names_a_danger
from app.models import Alert
from app.own_records import as_sentence
from app.repeats import same_problem
from app.sarvam import SarvamUnavailable
from app.site_words import IN_AN_ANSWER, plain_no, plain_words, plain_yes, to_you

SURE = 0.8
LIKELY = 0.6
# Asking about a danger that is none costs one short question.
DANGER_LIKELY = 0.5
SURELY_NOT = 0.2
# Something added for nothing does no harm. Something left out could.
TELLS_MORE = 0.3
TRIES = 2
# "The food is bad" has two, without the small words.
WORDS_OF_ITS_OWN = 2
# In an answer about a danger these are the answer or the danger itself, and nothing beside it.
ABOUT_THE_DANGER = ("safety", "wish", "help", "work_update", "cancel", "correction")

DANGER_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker report an injury, an accident, or a danger to someone that is there now? It is false if they "
    "say that it is repaired or over, that there is no danger, if it is a joke or an old story, or if they only ask a question. "
    "Money or leave for medicine, a treatment or an ill relative is no danger by itself.",
}
HURT_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that a person has just fallen, is hurt or trapped right now, or that something is on fire right now? "
    "It is false if someone only could get hurt.",
}
NOW_QUESTION = {
    "type": "choice",
    "instructions": "A worker at a building site speaks on the phone line. Is there a danger or an accident?",
    "criteria": {
        "now": "Someone is hurt, or something is broken, open, loose or unsafe so that a person can be hurt by it now, also "
        "if it began earlier and is still so",
        "over": "It was a danger before, and they say that it is repaired, over, or happened long ago",
        "out_of_order": "A machine, tool, helmet or other gear, power or water is not working, missing or stops the work, and "
        "nobody can be hurt by that",
        "safe": "They say that there is no danger or that all is well, or that it was a joke",
        "none": "They only ask a question, or speak about something else, such as money for medicine or an ill relative",
    },
}
# Two ways to ask the same, in one request. A danger that one of them misses is still heard.
DANGER_QUESTIONS = {"danger": DANGER_QUESTION, "now": NOW_QUESTION, "hurt": HURT_QUESTION}
# Without the danger itself. Its words would make every answer sound like a danger.
ASKED = "Shall I alert the manager about this danger now?"
MORE_QUESTION = {
    "type": "noul",
    "instructions": "Do these words tell something new about the danger itself, such as who is hurt, what happened or where it "
    "is? It is false for only a yes or a no, for asking to send it or to be quick, and for a question.",
}
ANSWER_QUESTION = {
    "type": "choice",
    "instructions": "The phone line asked the worker if it shall alert the manager about a danger now. What did the worker answer?",
    "criteria": {
        "yes": "Says yes, or to send it, or that the danger is real or there now",
        "no": "Says no, that there is no danger, that it was a mistake or a joke, or that it is repaired or over",
        "unclear": "Asks a question, says that they do not know, makes a filler sound, or speaks about something else",
    },
}


def is_danger(answers: dict) -> bool:
    return max(answers["danger"], answers["now"]["now"]) >= DANGER_LIKELY


def is_no_danger(answers: dict) -> bool:
    """Only if all the questions are sure of it. Anything between is asked about."""
    now = answers["now"]
    return max(answers["danger"], now["now"], answers["hurt"]) < SURELY_NOT and sum(now.values()) - now["now"] >= SURE


def words_asked(said: str) -> str:
    """As much of the danger as stands in the question."""
    return shorten(said, 200, placeholder="").strip(" .।,?")


class DangerTalk:
    """The part of a conversation that asks about a danger. The talk stands still behind the question, and goes on from
    the same place after the answer."""

    # The words of the danger that was just answered.
    asked_about = ""
    # A report that was taken for the danger, such as a broken drill.
    taken_for_danger = None

    def danger_heard(self) -> str:
        """What is said right after a danger: the question, or advice for a caller who is not an approved worker."""
        if self.call.danger:
            return self.ask_about_danger()
        alert = self.session.exec(select(Alert).where(Alert.turn_id == self.turn.id)).first()
        return self.say("hurt_to_check" if alert and alert.hurt else "danger_to_check")

    def alert(self, words: str = "", hurt: bool = False) -> None:
        words = as_sentence(words or self.turn.said)
        alert = records.raise_alert(
            self.session, self.turn.id, self.call.id, self.call.phone, self.phone_owner_id, words, self.call.speaks_for, hurt
        )
        self.turn.alerted = True
        if alert.state == alarms.ASKING:
            self.ask_about(alert)

    def ask_about(self, alert: Alert) -> None:
        self.call.danger = {"alert": alert.id, "id": alarms.report_id_of(alert), "said": alert.said, "hurt": alert.hurt, "tries": 0, "source": self.source}

    def alert_about(self, dangers: list[str]) -> None:
        """The whole sentence may already be on the console. Now it holds only the words about the danger."""
        if self.beside:
            # They have just answered about this one.
            return
        new = [words for words in dangers if not self.told_before(words)]
        if not new:
            return
        if not self.turn.alerted:
            self.alert(hurt=sounds_hurt(self.heard, self.turn.said))
        alert = self.session.exec(select(Alert).where(Alert.turn_id == self.turn.id)).one()
        alert.said = as_sentence(", ".join(new))
        self.session.add(alert)
        if self.call.danger:
            self.call.danger = self.call.danger | {"said": alert.said}

    def ask_about_danger(self) -> str:
        """The danger is in the question, so the worker hears whether it was understood."""
        danger = self.call.danger
        said = words_asked(danger["said"])
        said = as_sentence(to_you(said)) if self.call.language == ENGLISH else said
        again = danger["tries"] > 0
        text = self.say("ask_danger_again" if again else "ask_danger", said=said)
        if danger["hurt"] and not again:
            text = f"{self.say('safe_place')} {text}"
        self.call.danger = danger | {"question": text}
        return f"{self.say_112()} {text}".strip()

    def say_112(self) -> str:
        """Once for each accident, as soon as it is heard. The agent calls no help itself, and never says that it did."""
        danger = self.call.danger
        if not danger["hurt"] or danger.get("said_112"):
            return ""
        self.call.danger = danger | {"said_112": True}
        return self.say("call_112")

    @property
    def asked_alert(self) -> Alert:
        return self.session.get(Alert, self.call.danger["alert"])

    def hear_danger_answer(self) -> str:
        """Code knows a plain yes and a plain no, so the alert does not depend on a model that can be reached."""
        said = self.turn.said
        if plain_yes(said):
            return self.send_alert()
        if plain_no(said):
            return self.take_alert_back()
        try:
            state = {"worker_said": said, "phone_line_asked": ASKED}
            questions = {"answer": ANSWER_QUESTION, "hurt": HURT_QUESTION, "more": MORE_QUESTION, "danger": DANGER_QUESTION}
            others = self.topic_questions() if self.call.state == "listening" else {}
            answers = self.sarvam.decide(state, others | questions)
            self.beside = answers if others else None
        except SarvamUnavailable:
            if names_a_danger(said):
                self.add_to_danger(said, hurt=True)
            return self.no_clear_answer()
        # Words with a yes in them always sound like a danger, so there only something new counts.
        another = answers["danger"] >= DANGER_LIKELY and answers["answer"]["yes"] < SURE
        if answers["hurt"] >= LIKELY or ((another or answers["more"] >= TELLS_MORE) and answers["answer"]["no"] < SURE):
            self.add_to_danger(said, answers["hurt"] >= LIKELY)
        if answers["answer"]["yes"] >= SURE:
            return self.send_alert()
        if answers["answer"]["no"] >= SURE:
            return self.take_alert_back()
        if self.beside and self.call.danger["tries"] + 1 < TRIES:
            # "I need a helmet too" is no answer. It stays in line until there is one.
            self.asked_about = self.call.danger["said"]
            self.hear_beside_the_danger(self.call.danger["hurt"])
        return self.no_clear_answer()

    def add_to_danger(self, words: str, hurt: bool) -> None:
        """More about the danger, such as "he is not getting up", or a second one while the first is asked about. All of
        it is in what the manager reads, and one answer settles it."""
        alert = self.asked_alert
        alert.hurt = alert.hurt or hurt
        if not parts_of.is_within(words, alert.said):
            alert.said = f"{alert.said} / {words}"
        self.session.add(alert)
        self.call.danger = self.call.danger | {"hurt": alert.hurt, "said": alert.said}

    def send_alert(self) -> str:
        """The safety report is saved with the same yes, so it is not asked about again at the end."""
        alarms.confirm(self.session, self.asked_alert, self.now).source = self.call.danger.get("source") or self.call.source
        self.turn.record = {"topic": "safety", "shown": {"Details": self.call.danger["said"]}}
        return self.after_danger("danger")

    def take_alert_back(self) -> str:
        alarms.take_back(self.session, self.asked_alert, self.now)
        if other := self.call.danger.get("else"):
            self.call.waiting = [*self.call.waiting, other]
        return self.after_danger("danger_taken_back")

    def no_clear_answer(self) -> str:
        """One more try in other words. Then a person at the site has to look."""
        tries = self.call.danger["tries"] + 1
        self.call.danger = self.call.danger | {"tries": tries}
        if tries < TRIES:
            return self.ask_about_danger()
        alarms.leave_open(self.session, self.asked_alert)
        return self.after_danger("danger_not_confirmed")

    def after_danger(self, line: str) -> str:
        # Someone can say only with the answer that a person is hurt.
        call_112 = "" if line == "danger_taken_back" else self.say_112()
        hurt, self.asked_about, self.call.danger = self.call.danger["hurt"], self.call.danger["said"], None
        # The answer is written before a model is asked about the rest of the sentence.
        self.session.add(self.call)
        self.session.commit()
        if self.beside:
            self.hear_beside_the_danger(hurt)
        return f"{call_112} {self.say(line)} {self.go_on_after_danger()}".strip()

    def hear_beside_the_danger(self, hurt: bool) -> None:
        """'Yes, send it, and I also need a helmet.' The helmet waits until the alert is out. A car for somebody who is hurt
        is no ride to work."""
        answers, known = self.beside, (*ABOUT_THE_DANGER, "transport") if hurt else ABOUT_THE_DANGER
        if max(answers["wish"], answers["trouble"], answers["wronged"]) >= SURE:
            # "Tell the manager" sounds like a wish too, so only one with words of its own is taken.
            answers, known = answers | {"wish": 1.0}, [topic for topic in known if topic != "wish"]
        before = len(self.call.waiting)
        with suppress(SarvamUnavailable):
            self.take_beside(answers, known)
        new = [item for item in self.call.waiting[before:] if item["topic"] != "wish" or self.is_beside_the_danger(item["said"])]
        self.call.waiting = [*self.call.waiting[:before], *new]
        self.session.add(self.call)
        self.session.commit()

    def is_beside_the_danger(self, words: str) -> bool:
        """Whether a part of the answer tells something else than the danger, a yes or a no."""
        said, told = set(plain_words(words)), set(plain_words(self.asked_about))
        return said < set(plain_words(self.turn.said)) and len(said - told - IN_AN_ANSWER) >= WORDS_OF_ITS_OWN

    def told_before(self, words: str) -> bool:
        """The phone agent can pass on one danger twice, with two tools. The console then keeps one report."""
        mine = select(Alert).where(Alert.call_id == self.call.id, Alert.turn_id != self.turn.id, Alert.state.in_((*alarms.OPEN, alarms.TO_CONFIRM)))
        alerts = self.session.exec(mine).all()
        if self.call.source != "phone" or not alerts:
            return False
        if any(parts_of.is_within(words, alert.said) for alert in alerts):
            return True
        found = same_problem(self.sarvam, words, {str(alert.id): alert.said for alert in alerts}) if self.sarvam else None
        same = next((alert for alert in alerts if str(alert.id) == found), None)
        if same:
            same.said = f"{same.said} / {words}"
            # Whoever marked it as handled did not know this yet.
            same.handled_at = None
            self.session.add(same)
        return same is not None

    def was_told(self, turn_id: str) -> bool:
        return self.session.exec(select(Alert.id).where(Alert.turn_id == turn_id)).first() is not None

    @property
    def phone_owner_id(self) -> int | None:
        """An alert names a worker only when it is known to be them."""
        known = self.worker and (self.worker.phone == self.call.phone or self.gave_pin)
        return self.worker.id if known else None


def sounds_hurt(answers: dict | None, said: str) -> bool:
    """The words that plain code knows are nearly all about accidents, so without a model they count as one."""
    return names_a_danger(said) if answers is None else answers.get("hurt", 0) >= LIKELY


def keep_heard(session: Session, turn_id: str, call_id: str, phone: str, worker_id: int | None, said: str, hurt: bool = False) -> None:
    """A danger in the words of a call that is over already. Nobody can be asked, so a person has to look."""
    alert = records.raise_alert(session, turn_id, call_id, phone, worker_id, said, hurt=hurt or names_a_danger(said))
    alarms.leave_open(session, alert)
    session.commit()
