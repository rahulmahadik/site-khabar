"""What is told about one day: attendance, the times of coming and leaving, and the ride."""

from datetime import date, timedelta
from types import SimpleNamespace

from app import hours, records, rules
from app.models import Attendance, DayTimes, Ride


class DayReports:
    """The part of a conversation that fills in a day."""

    def fill_attendance(self, shape) -> None:
        day = self.day_of(shape.day)
        if shape.part == "absent":
            self.fill_absence(shape, day)
            return
        existing, noted = self.on_register(day), self.noted_day(day)
        if existing and not noted and shape.part == "not_said" and not shape.overtime_said:
            # Nothing was told about the work, so the day on the register is no answer.
            raise rules.Missing("ask_part" if day == self.today else "say_again")
        known = noted or existing
        if not noted and existing and shape.part == "half" and existing.half_days == 2:
            # A full day on the register that is now told as half. Its overtime was not told in this call.
            known = None
        if noted and existing and shape.part == "full" and (noted.half_days, noted.overtime_minutes, existing.half_days) == (1, 0, 2):
            # Only the half day was wrong, so the day stays as it was on the register.
            known = existing
        half_days, minutes = rules.work_out_attendance(shape, known)
        self.take_out_day(day, "leave")
        if noted:
            part = "full" if half_days == 2 else "half"
            hours, rest = divmod(minutes, 60)
            overtime = {"overtime_said": shape.overtime_said or bool(minutes), "overtime_hours": hours, "overtime_minutes": rest}
            self.call.draft = self.call.draft | {"read": self.call.draft["read"] | {"part": part} | overtime}
        if existing and (existing.half_days, existing.overtime_minutes) == (half_days, minutes):
            self.take_out_day(day, "attendance")
            raise self.already_saved(existing)
        self.read_attendance(day, half_days, minutes)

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
