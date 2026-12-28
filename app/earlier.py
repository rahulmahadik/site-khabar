"""What was saved earlier today: said once more, changed, put right or cancelled."""

import re
from datetime import date
from textwrap import shorten

from app import overtime, putting_right, records, rules
from app import parts as parts_of
from app.languages import say_date, say_overtime, say_time, with_day
from app.models import Attendance, DayTimes, Report, Ride
from app.own_records import as_sentence
from app.repeats import same_problem, text_of
from app.topics import CORRECTED


def in_place_of(item: dict, old: Report) -> dict:
    was = records.describe(old)
    return item | {
        "fields": item["fields"] | {"replaces": old.id, "old": was},
        "shown": item["shown"] | {"In place of": was},
    }


class Earlier:
    """The part of a conversation about records that are there already."""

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
            # A day they did not come stays when they ask for leave on a day to come.
            and (same or topic != "leave" or record.leave_to >= self.today)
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
        about = as_sentence(self.aloud(record))
        if isinstance(record, Attendance) and record.day == self.today:
            part = self.say("full" if record.half_days == 2 else "half")
            extra = say_overtime(self.call.language, record.overtime_minutes)
            return rules.NotAllowed("already_saved", self.say("attendance_known", part=part, overtime=extra))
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
        said = self.call.draft["said"][-1]
        if putting_right.lets_it_stay(putting_right.plain(said)) or (self.is_about_something_else() and putting_right.only_tells_of_it(self.turn.said)):
            self.call.draft = None
            return
        if shape.what in ("attendance", "not_said") and self.says_overtime_is_wrong():
            self.take_out_overtime()
            return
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

    def says_overtime_is_wrong(self) -> bool:
        """"Take out the overtime" is said about a day of work that is known here."""
        day = self.shift_day
        return overtime.is_named(self.call.draft["said"][-1]) and bool(self.noted_day(day) or self.on_register(day))

    def fill_correction(self, shape) -> None:
        if self.corrected is None:
            raise rules.NotAllowed("nothing_to_cancel")
        earlier, summary, english = self.corrected.summary.strip(" .।"), shape.summary.strip(" .।")[:600], shape.summary_en
        wrong, right = shape.wrong_detail.strip(" .।"), shape.right_detail.strip(" .।")
        # A 2 in 20 is no 2.
        whole = re.compile(rf"(?<!\d)(?<!\d[,.]){re.escape(wrong)}(?!\d|[,.]\d)")
        times = len(whole.findall(earlier)) if wrong else 0
        kept = len(whole.findall(summary)) - len(whole.findall(right)) >= times
        if right and times and (kept or right not in summary):
            # The model names the two details well, and sometimes still keeps the wrong one in the sentence.
            # If it stands there twice, as in 2 masons and 2 helpers, only the caller knows which one is wrong.
            summary, english = whole.sub(lambda _: right, earlier) if times == 1 else "", ""
        if summary in ("", earlier):
            raise rules.Missing("say_again")
        self.set_fields(
            {"what": self.corrected.topic, "summary": summary, "summary_en": english}, {"Details": summary}
        )
        self.in_place_of_old(self.corrected, same=False)
