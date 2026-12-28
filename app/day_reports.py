"""What is told about one day: attendance, the times of coming and leaving, and the ride."""

from contextlib import suppress
from datetime import date, timedelta
from types import SimpleNamespace

from sqlmodel import select

from app import hours, overtime, records, rules
from app.clock_words import HOUR_QUESTION, JUST_NOW_QUESTION, ROUGHLY_QUESTION, SURELY_NOW, WHEN, surely_said, was_said
from app.languages import LANGUAGES, say, say_date
from app.models import Attendance, DayTimes, Review, Ride, Worker
from app.noting import LIKELY
from app.own_records import in_check
from app.putting_right import FULL, has, plain
from app.sarvam import SarvamUnavailable
from app.site_words import A_SENTENCE, is_only_a_number, plain_words
from app.topics import AttendanceShape

# As the button and the question say it, in every language.
HALF = {plain(say(language, "half")) for language in LANGUAGES}
FULL_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that they worked the whole day, in any words, such as all day, the full day, eight hours, or from the morning until "
    "the evening? It is false if they only say that they worked or came, that they came late or left early, or that they worked until noon.",
}
HALF_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that they worked half a day, in any words, such as half the day, only in the morning, only until noon, or only after noon "
    "as all of their work? It is false if they only tell when they came or left, such as came after noon, came at half past one, came late or left early.",
}
NOT_ALL_DAY_QUESTION = {"type": "noul", "instructions": "Does the worker say that they came late or left early?"}


class DayReports:
    """The part of a conversation that fills in a day."""

    # What the phone agent passed on beside the details, and whether this turn told of overtime that is still to come.
    words_beside, to_come = "", False
    # Whether only the words of this turn are judged, as they change a day that is noted.
    only_new_words = False
    # Whether the overtime was taken out by plain words, whatever a model reads.
    no_more = False
    # For what the phone agent filled in, a model is only asked whether the words say it.
    checks_with = None

    def fill_attendance(self, shape, is_settled: bool = False) -> None:
        day = self.day_of(shape.day)
        if shape.part == "absent" and overtime.only_the_overtime(" , ".join(self.own_words())):
            shape = shape.model_copy(update={"part": "not_said"})
            self.call.draft = self.call.draft | {"read": self.call.draft["read"] | {"part": "not_said"}}
        if shape.part == "absent":
            self.fill_absence(shape, day)
            return
        existing, noted = self.on_register(day), self.noted_day(day)
        if not is_settled:
            shape = self.settle_overtime(shape, bool(noted or existing))
        if self.to_come and not self.told_again and self.tells_nothing_else(shape, noted or existing):
            self.call.draft = None
            return
        if existing and not noted and shape.part == "not_said" and not shape.overtime_said:
            # Nothing was told about the work, so the day on the register is no answer.
            raise self.full_or_half(day)
        known = noted or existing
        if not noted and existing and shape.part == "half" and existing.half_days == 2:
            # A full day on the register that is now told as half. Its overtime was not told in this call.
            known = None
        if noted and existing and shape.part == "full" and (noted.half_days, noted.overtime_minutes, existing.half_days) == (1, 0, 2):
            # Only the half day was wrong, so the day stays as it was on the register.
            known = existing
        if not known and (shape.part == "not_said" or self.was_not_said(shape.part, day)):
            self.call.draft = self.call.draft | {"part_open": True}
            raise self.full_or_half(day)
        half_days, minutes = rules.work_out_attendance(shape, known)
        self.take_out_day(day, "leave")
        if noted:
            part = "full" if half_days == 2 else "half"
            hours, rest = divmod(minutes, 60)
            told = {"overtime_said": shape.overtime_said or bool(minutes), "overtime_hours": hours, "overtime_minutes": rest}
            self.call.draft = self.call.draft | {"read": self.call.draft["read"] | {"part": part} | told}
        waiting = self.waiting_day(day) if existing else None
        if waiting and (waiting.half_days, waiting.overtime_minutes) == (half_days, minutes):
            self.take_out_day(day, "attendance")
            raise rules.NotAllowed("already_saved", in_check(self, [waiting.review]))
        if existing and (existing.half_days, existing.overtime_minutes) == (half_days, minutes):
            self.take_out_day(day, "attendance")
            if not (waiting and shape.overtime_said):
                raise self.nothing_new(shape, existing, waiting)
            # Back to what the register says. That takes back the correction that still waits.
            self.read_attendance(day, half_days, minutes)
            fields, shown = ({key: value for key, value in self.call.draft[part].items() if key not in ("old", "In place of")} for part in ("fields", "shown"))
            self.set_fields(fields | {"taken_back": True}, shown)
            return
        self.read_attendance(day, half_days, minutes)

    def full_or_half(self, day: date) -> rules.Missing:
        """After midnight "today" is still the day of the shift."""
        return rules.Missing("ask_part") if day in (self.today, self.shift_day) else rules.Missing("ask_part_on", day=say_date(self.call.language, day))

    def was_not_said(self, part: str, day: date) -> bool:
        """Whoever came late or left early was there too, but nobody has told how much of the day it was. That changes pay, so it has to be said."""
        words = " / ".join(self.own_words())
        if has(plain(words), FULL if part == "full" else HALF):
            return False
        if (self.heard or {}).get("times", 0) >= LIKELY or self.noted_day(day, "times") or self.call.draft.get("part_open", False):
            answers = self.asked_of(words, {part: FULL_QUESTION if part == "full" else HALF_QUESTION})
            return answers.get(part, float(part == "half")) < LIKELY
        if part == "half" or self.sarvam or not self.is_a_sentence(self.words_beside):
            return False
        answers = self.asked_of(words, {"full": FULL_QUESTION, "not_all_day": NOT_ALL_DAY_QUESTION})
        return answers.get("not_all_day", 0) >= LIKELY > answers["full"]

    def asked_of(self, words: str, questions: dict) -> dict:
        """What the words say, one question at a time. Nothing without a model."""
        model = self.sarvam or self.checks_with
        with suppress(SarvamUnavailable):
            return model.decide({"worker_said": words}, questions) if model else {}
        return {}

    @staticmethod
    def is_a_sentence(words: str) -> bool:
        """An answer such as "yes, in the morning" tells nothing of what was said before it."""
        return len(plain_words(words)) >= A_SENTENCE

    def nothing_new(self, shape, existing: Attendance, waiting: SimpleNamespace | None) -> Exception:
        """The day is as it was. Hours that were named and found no place are asked about."""
        if waiting:
            return rules.NotAllowed("already_saved", in_check(self, [waiting.review]))
        if not shape.overtime_said and any(map(overtime.names_hours, self.own_words())):
            return rules.Missing("bad_overtime")
        return self.already_saved(existing)

    @staticmethod
    def tells_nothing_else(shape, known) -> bool:
        return shape.part == "not_said" or bool(known and known.half_days == (2 if shape.part == "full" else 1))

    def own_words(self) -> list[str]:
        """What they said about this day, one after the other. A phone tool only has the name of its topic there."""
        said = [self.turn.said] if self.only_new_words else self.call.draft["said"]
        said = [words for words in said if words != "attendance"]
        return said or [self.words_beside]

    def settle_overtime(self, shape, marked: bool):
        """Overtime counts only once it was worked, and it is never passed over because a model did not see it."""
        if self.no_more:
            return self.with_overtime(shape, True, 0)
        said, answers = self.own_words(), self.call.state == "clarifying"
        if not shape.overtime_said:
            said = [words for words in said if not overtime.is_about_its_pay(words)] or [""]
        about = [words for words in said if overtime.is_named(words) or overtime.names_hours(words)]
        words = said[-1] if answers and (is_only_a_number(said[-1]) or overtime.says_none(said[-1])) else about[-1] if about else ""
        named = any(map(overtime.is_named, said))
        if self.to_come or not (shape.overtime_said or shape.overtime_later or named or (marked and words)):
            return shape
        last = overtime.last_told(self.whole_turn(words))
        if last == overtime.NO_MORE and overtime.when(words) != overtime.LATER:
            return self.with_overtime(shape, True, 0)
        when = (overtime.when(said[-1]) if answers else "") or overtime.when(words)
        none, minutes = overtime.says_none(words), shape.overtime_hours * 60 + shape.overtime_minutes if shape.overtime_said else 0
        if when == overtime.BOTH or (when == overtime.WORKED and shape.overtime_later and not answers):
            raise rules.Missing("ask_overtime_done")
        if when == overtime.LATER or (shape.overtime_later and when != overtime.WORKED):
            if minutes or overtime.hours_in(words) or not none:
                self.to_come = True
                self.answers.append(self.say("overtime_later"))
            return self.with_overtime(shape, False, 0)
        if last and last * 60 != minutes:
            return self.with_overtime(shape, True, int(last * 60))
        if not named or minutes:
            return self.with_overtime(shape, shape.overtime_said, minutes)
        hours = overtime.hours_in(words)
        if bool(hours) == none:
            # No number, or a number next to a no.
            raise rules.Missing("bad_overtime")
        return self.with_overtime(shape, True, int(hours * 60))

    def whole_turn(self, words: str) -> str:
        """What comes last in the whole sentence counts, also if only a part of it is read here."""
        return self.turn.said if words.strip(" .।,") in self.turn.said else words

    def with_last_words(self, new: dict) -> dict:
        """A change of a day that is noted. In "two hours, no, no overtime" a model can take the two."""
        last = overtime.NO_MORE if self.no_more else overtime.last_told(self.turn.said)
        if new["part"] == "absent" and (self.no_more or overtime.only_the_overtime(self.turn.said)):
            new = new | {"part": "not_said"}
        if self.no_more and new["part"] == "full" and not has(plain(self.turn.said), FULL):
            # "Take out the hours, I left at one" tells of no full day.
            new = new | {"part": "not_said"}
        if last == overtime.NO_MORE and (self.no_more or overtime.when(self.turn.said) != overtime.LATER):
            return new | {"overtime_said": True, "overtime_hours": 0, "overtime_minutes": 0, "overtime_later": False}
        if last and new["overtime_said"]:
            hours, minutes = divmod(int(last * 60), 60)
            return new | {"overtime_hours": hours, "overtime_minutes": minutes}
        return new

    def with_overtime(self, shape, said: bool, minutes: int):
        hours, rest = divmod(minutes, 60)
        told = {"overtime_said": said, "overtime_hours": hours, "overtime_minutes": rest, "overtime_later": False}
        self.call.draft = self.call.draft | {"read": self.call.draft["read"] | told}
        return shape.model_copy(update=told)

    def without_what_is_to_come(self, new: dict) -> dict:
        """The change of a day that is noted. What was worked already stays, and only the rest is left out."""
        later = overtime.when(self.turn.said) == overtime.LATER or new["overtime_later"]
        about = new["overtime_said"] or overtime.is_named(self.turn.said) or overtime.names_hours(self.turn.said)
        if not (later and about) or overtime.says_none(self.turn.said):
            return new
        self.to_come = True
        self.answers.append(self.say("overtime_later"))
        return new | {"overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0, "overtime_later": False}

    def own_checks(self, day: str) -> list[Review]:
        """What this phone has told about its own day and nobody has checked yet, the newest first."""
        held = select(Review).where(
            Review.worker_id == self.worker.id, Review.reporter_id.is_(None), Review.phone == self.call.phone,
            Review.topic == "attendance", Review.status == "waiting",
        )
        return [review for review in self.session.exec(held.order_by(Review.id.desc())) if review.draft["fields"]["day"] == day]

    def waiting_day(self, day: date) -> SimpleNamespace | None:
        """A day that was confirmed with a yes and waits for the manager."""
        for review in self.own_checks(day.isoformat()) if self.may_hear_private else []:
            fields = review.draft["fields"]
            if not fields.get("unconfirmed"):
                return SimpleNamespace(half_days=fields["half_days"], overtime_minutes=fields["overtime_minutes"], review=review)
        return None

    def take_out_overtime(self) -> None:
        """"Take out the overtime" leaves the day of work as it is."""
        told = {"day": "today", "part": "not_said", "overtime_said": True, "overtime_hours": 0, "overtime_minutes": 0}
        self.call.draft = self.call.draft | {"topic": "attendance", "read": told | {"overtime_later": False}}
        self.fill_attendance(AttendanceShape(**told), is_settled=True)

    def forget_older(self, note: dict, subject: Worker) -> None:
        """The last words about a day count, so the manager gets one correction and not two."""
        if note["topic"] == "attendance" and subject is self.worker:
            for review in self.own_checks(note["fields"]["day"]):
                if review.draft_id != note["id"]:
                    self.session.delete(review)

    def fill_absence(self, shape, day: date) -> None:
        """A day they did not come is a leave of one day. The manager sees it, and the register stays as it is."""
        if shape.day == "earlier_day":
            raise rules.NotAllowed("too_old")
        self.take_out_day(day, "attendance")
        about = self.call.draft["about"]
        for note in self.call.noted:
            if (note["topic"], note["about"]) == ("leave", about) and note["fields"]["leave_from"] <= day.isoformat() <= note["fields"]["leave_to"]:
                # The leave they told of holds this day already.
                self.changed.append(note)
                self.call.draft = None
                return
        # A phone tool can come without the words themselves.
        said = " / ".join(words for words in self.call.draft["said"] if words != "attendance")
        self.call.draft = {key: value for key, value in self.call.draft.items() if key != "read"} | {"topic": "leave", "absent": day.isoformat()}
        self.set_fields(
            {"leave_from": day.isoformat(), "leave_to": day.isoformat(), "summary": said, "summary_en": ""},
            {"From": f"{day:%d %b %Y}", "To": f"{day:%d %b %Y}", "Days": "1", "Status": "Request only"},
        )
        old = self.earlier_today("leave", leave_from=day, leave_to=day)
        if old and old.leave_from <= day <= old.leave_to:
            raise self.already_saved(old)

    def take_out_day(self, day: date, topic: str) -> None:
        """A day was worked or not, and the newer words count."""
        kind = self.call.draft["about"], topic, day.isoformat()
        self.take_out([
            note for note in self.call.noted if (note["about"], note["topic"], note["fields"].get("day") or note.get("absent")) == kind
        ])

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
        old = self.on_register(day)
        if old:
            before = records.describe(old)
            self.set_fields(self.call.draft["fields"] | {"old": before}, self.call.draft["shown"] | {"In place of": before})

    def fill_times(self, shape) -> None:
        if shape.day == "earlier_day":
            raise rules.NotAllowed("too_old")
        unsaid = self.not_said({key: getattr(shape, key) for key in ("came", "left") if getattr(shape, key)}, "times")
        shape = shape.model_copy(update=dict.fromkeys(unsaid, ""))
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

    def not_said(self, times: dict[str, str], topic: str) -> list[str]:
        """The times that nobody said. "After noon" and "late" are no clock times, and nobody guesses one."""
        words = [one for one in self.call.draft["said"] if one != topic]
        said = " / ".join(words)
        if not said:
            # From the phone agent, which has asked for the time itself. Its last words can be only a yes.
            rough = self.is_a_sentence(self.words_beside) and self.asked_of(self.words_beside, {"roughly": ROUGHLY_QUESTION}).get("roughly", 0) >= SURELY_NOW
            return [key for key, time in times.items() if rough and not surely_said(time, self.words_beside)]
        questions = {}
        for key, time in times.items():
            if time.strip().lower() == "now":
                questions[key] = JUST_NOW_QUESTION
            elif not surely_said(time, said) and not (is_only_a_number(words[-1]) and was_said(time, words[-1])):
                questions[key] = {"type": "noul", "instructions": HOUR_QUESTION.format(when=WHEN[key])}
        if not questions:
            return []
        without_a_model = {key: float(was_said(times[key], said)) for key in questions}
        answers = without_a_model | self.asked_of(said, questions)
        return [key for key in questions if answers[key] < (SURELY_NOW if questions[key] is JUST_NOW_QUESTION else LIKELY)]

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
            # The hour of the call does not tell it: the ride of the morning is often told in the evening.
            raise rules.Missing("ask_way")
        said_at = None
        if shape.at not in ("", "now") and not self.not_said({"at": shape.at}, "transport"):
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
