"""Makes one record out of what was told, or asks for what is missing."""

from datetime import date

from sqlmodel import select

from app import overtime, records, rules, two_days
from app import parts as parts_of
from app.amounts import amounts, has_a_half, numbers
from app.earlier import in_place_of
from app.leave_answers import ONE_LEAVE_QUESTION, leave_of_both, names_a_day, read_answer, without_its_end
from app.models import PlanLine, Report, Review
from app.noting import LIKELY, SURE, UNCLEAR_TWICE, one_source, without_wording
from app.repeats import same_problem, text_of
from app.sarvam import SarvamUnavailable
from app.site_words import (
    NO,
    count_said,
    is_only_a_number,
    item_named,
    names_more_than_a_day,
    numbers_in,
    plain_words,
    says_one,
    tells_of_a_past_advance,
    without_ending,
)
from app.topics import CHANGES, IN_WORDS, LISTS, SHAPES, LeaveShape, Material, Tool, in_order, instructions

FINISHED_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that the task given today is completely finished? "
    "A different task, or part of it, is not enough.",
}
# These are answered at once, and there is nothing to save.
ANSWERED = ("todays_work", "help", "my_records")
# A smaller number next to an advance is a day or a count.
A_SUM = 100
# Words: "two days from tomorrow".
A_FEW = 4
NO_DAYS = {"first_day": "not_said", "first_date": 0, "first_month": 0, "last_day": "not_said", "last_date": 0, "last_month": 0, "number_of_days": 0}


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


def own_words(name: str, *said: str) -> str:
    """The first of these that is not in English. The name in English is for the console."""
    spoken = (words.strip(" .।,") for words in said)
    return next((words for words in spoken if words and not words.isascii()), name)


def one_day(shape: LeaveShape, said: str) -> LeaveShape:
    """"Tomorrow I will not come" is one day. "From tomorrow" is not."""
    only_the_first = shape.first_day != "not_said" and shape.last_day == "not_said" and not shape.number_of_days
    # A phone tool can come without the words themselves. Then there is nothing to judge by, and the agent asks.
    if not only_the_first or said in ("", "leave") or names_more_than_a_day(said):
        return shape
    return shape.model_copy(update={"last_day": shape.first_day, "last_date": shape.first_date, "last_month": shape.first_month})


BESIDE_A_SUM = set(plain_words("only just make it sorry rs rupees सिर्फ सिर्फ़ केवल बस जी रुपये फक्त"))


def sum_after_a_no(said: str, noted: bool = False) -> int:
    """The one sum in "five thousand, no no, three thousand" that counts. Nothing if it is not clear."""
    words = plain_words(said)
    last = max((at for at, word in enumerate(words) if word in NO), default=len(words))
    before, rest = " ".join(words[:last]), " ".join(words[last + 1 :])
    found = amounts(rest)
    # "I have no money, my rent is 4000" puts no sum right. It takes one sum before the no, or one that is noted, and the other right behind it.
    behind = next((word for word in words[last + 1 :] if word not in BESIDE_A_SUM), "")
    is_put_right = (noted or max(amounts(before), default=0) >= A_SUM) and numbers(behind)
    return min(found) if is_put_right and len(found) == 1 and min(found) >= A_SUM and not has_a_half(rest) else 0


class Filling:
    """The part of a conversation that fills in requests and reports. A method fill_<topic> does it for its topic."""

    def fill(self, topic: str, said: list[str], draft_id: str, danger: bool, about: int | None, shape=None, day: str = "") -> str:
        """Notes or answers one thing. Returns a question if something is missing."""
        if isinstance(shape, SarvamUnavailable):
            raise shape
        if topic == "message":
            self.note_words(said, about)
            self.clear()
            return ""
        if topic == "my_records" and overtime.is_told(said[-1]):
            # "I did two hours of overtime" is no question about the register.
            topic = "attendance"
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
        elif topic == "leave" and shape is None and len(said) == 1 and self.leave_noted(about) and len(plain_words(said[0])) <= A_FEW:
            # "Till Friday", right after the leave from tomorrow, is about that leave.
            shape = LeaveShape(**read_answer(self.sarvam, said[0]))
        elif topic in SHAPES and shape is None:
            shape = two_days.of_day(self.sarvam.extract(instructions(topic, self.language_name()) + two_days.only(day, in_order(said)), in_order(said), SHAPES[topic]), day)
        if topic == "wish" and not self.trouble and not shape.summary_en.strip() and ((self.heard or {}).get("wish", 0) < LIKELY or self.asked_what_it_was):
            # Anything sounds like a wish after "shall I tell the manager?", or only one of two models took it for one. A sure wish
            # goes on in their own words.
            self.clear()
            self.call.waiting = [*self.call.waiting, {"topic": parts_of.NOT_CLEAR, "said": " / ".join(said), "danger": False, "about": None}]
            return ""
        return self.fill_shape(topic, shape, said, draft_id, danger, about, day=day)

    def fill_shape(
        self, topic: str, shape, said: list[str], draft_id: str, danger: bool, about: int | None = None, question: str = "", day: str = ""
    ) -> str:
        """Works out the record and notes it, or asks for what is missing."""
        asked, separate = self.call.draft or {}, self.separate
        source = one_source(self.source, asked.get("source") if asked.get("id") == draft_id else None)
        self.call.draft = {
            "id": draft_id, "of": draft_id, "topic": topic, "said": said, "danger": danger, "about": about, "fields": {}, "source": source,
        } | ({key: asked[key] for key in ("day", "part_open") if key in asked} if asked.get("id") == draft_id else {}) | ({"day": day} if day else {})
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
            if missing.question == "bad_overtime" and "bad_overtime 0" in self.call.told and "take_out_it 0" not in self.call.told:
                return self.offer_to_take_out("overtime", self.call.draft)
            return self.ask_in_words(self.question(missing.question, **missing.values))
        except rules.NotAllowed as refused:
            self.refused = refused.reason
            self.answers.append(refused.words or self.say(refused.reason))
            self.clear()
            return ""
        finally:
            self.separate = separate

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

    def fill_advance(self, shape) -> None:
        # New words for one that is noted are about the same money, also if they only name the sum.
        draft = self.call.draft
        noted = any((note["topic"], note["about"]) == ("advance", draft["about"]) for note in self.call.noted)
        told_again = self.told_again or (noted and is_only_a_number(draft["said"][-1]))
        if not told_again and (not shape.wants_money_now or tells_of_a_past_advance(" ".join(draft["said"]))):
            self.ask_about_it()
            return
        amount = rules.check_advance(shape.amount_rupees or sum_after_a_no(draft["said"][-1], noted))
        self.set_fields(
            {"amount_rupees": amount, "summary": shape.summary, "summary_en": shape.summary_en},
            {"Amount": rules.money(amount * 100), "Status": "Request only"},
        )
        old = self.earlier_today("advance", amount_paise=amount * 100)
        if old:
            self.in_place_of_old(old, old.amount_paise == amount * 100)

    def leave_noted(self, about: int | None) -> dict | None:
        return next((note["read"] for note in reversed(self.call.noted) if (note["topic"], note["about"]) == ("leave", about) and note.get("read")), None)

    def belongs_to(self, leave: dict, before: str, more: LeaveShape, said: str) -> bool:
        """Whether new words are about this leave. "Ten days of leave next month" is another one, although no field holds that month."""
        if leave["first_day"] != "not_said" and more.first_day != "not_said":
            return False
        if more.first_day != "not_said" and not leave["number_of_days"]:
            # The day of a leave that had none yet.
            return True
        question = ONE_LEAVE_QUESTION | {"instructions": ONE_LEAVE_QUESTION["instructions"].format(before=before, said=said)}
        likely = self.asked_of(f"{before}, {said}", {"one_leave": question}).get("one_leave")
        if likely is None:
            return not self.separate and (not more.number_of_days or len(plain_words(said)) <= A_FEW)
        return likely >= LIKELY

    def with_the_noted_leave(self, shape: LeaveShape, about: int | None, said: str) -> LeaveShape:
        """The reason, or "for two days", after a leave that is noted already belongs to that leave. Its day is never asked for again."""
        noted = self.leave_noted(about)
        # A model likes to call "two days of leave" another one, so the question about both decides.
        if not noted or not self.belongs_to(noted, noted["summary"], shape, said):
            return shape
        self.separate = False
        return leave_of_both(noted, shape.model_dump())

    def leaves_in_one(self, shapes: dict[int, object]) -> dict[int, object]:
        """One leave can come in pieces, such as the day and the reason. Another one begins only where another first day is named."""
        leaves = [item for item in self.call.waiting if item["topic"] == "leave"]
        if len(leaves) < 2 or self.sarvam is None:
            return shapes
        read = [shapes.get(id(item)) or self.sarvam.extract(instructions("leave", self.language_name()), item["said"], LeaveShape) for item in leaves]
        if any(isinstance(shape, SarvamUnavailable) for shape in read):
            return shapes
        whole = []
        for item, shape in zip(leaves, read, strict=True):
            shape = one_day(shape, item["said"])
            last = next((one for one in reversed(whole) if one[0]["about"] == item["about"] or item.get("why")), None)
            if item.get("why"):
                # "My brother marries on Friday" is no day of leave.
                shape = LeaveShape(**NO_DAYS, summary=item["said"], summary_en=shape.summary_en)
            if last and (item.get("why") or last[0].get("why") or self.belongs_to(last[1].model_dump(), last[0]["said"], shape, item["said"])):
                kept = item if last[0].get("why") else last[0]
                last[:] = kept | {"said": f"{last[0]['said']}, {item['said']}"}, leave_of_both(last[1].model_dump(), shape.model_dump())
            else:
                whole.append([item, shape])
        at = next(place for place, item in enumerate(self.call.waiting) if item["topic"] == "leave")
        others = [item for item in self.call.waiting if item["topic"] != "leave"]
        self.call.waiting = [*others[:at], *(item for item, _shape in whole), *others[at:]]
        return shapes | {id(item): shape for item, shape in whole}

    def read_answer(self, draft: dict):
        """A short answer about a leave, such as "only tomorrow", is read together with the question and added to what is known."""
        if draft["topic"] != "leave" or not draft.get("read"):
            return None
        said = self.turn.said
        answer = read_answer(self.sarvam, said)
        if not names_a_day(answer):
            answer = one_day(self.sarvam.extract(instructions("leave", self.language_name()), said, LeaveShape), said).model_dump()
        return leave_of_both(without_its_end(draft["read"], answer), answer)

    def fill_leave(self, shape) -> None:
        said = self.call.draft["said"]
        # With more words it is a change, or the answer to a question about this leave.
        shape = self.with_the_noted_leave(shape, self.call.draft["about"], said[0]) if len(said) == 1 else shape
        shape = one_day(shape, " ".join(said))
        self.call.draft["read"] = shape.model_dump()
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
