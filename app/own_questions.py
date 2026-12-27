"""What a worker asks about themselves, answered at once: pay, today's work, their records, and what the line can do."""

from sqlmodel import select

from app import callers, own_records, pins, rules
from app import parts as parts_of
from app.languages import say_date, say_overtime
from app.models import PlanLine, Report, Review, Turn
from app.noting import LIKELY, SURE
from app.sarvam import SarvamUnavailable
from app.site_words import amounts_in, asks_about_pay
from app.sorting import topic_questions
from app.topics import SHAPES, OwnNumbersShape, in_order, instructions


class OwnQuestions:
    """The part of a conversation that answers a worker. Money is told only on their own phone."""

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
        elif rules.work_out_wages(self.session, self.worker, self.today)["balance_paise"] < 0:
            # The answer names what is left. Who was paid too much talks about it with the manager.
            self.answers.append(self.say("wages_noted"))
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
        # Only English says "1 day" and "2 days".
        self.answers.append(text.strip().replace(" 1 days ", " 1 day "))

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
