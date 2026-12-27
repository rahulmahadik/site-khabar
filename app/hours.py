"""Site hours, and the times workers tell.

A time is kept as whole minutes after midnight of the day the shift began, so half past one at the end
of a night shift is 1530. Nothing here changes pay.
"""

import re
from datetime import date, datetime, time, timedelta

from sqlmodel import Session, select

from app.config import SITE_TIMEZONE
from app.models import DayTimes, Ride, Site
from app.rules import Missing

DAY = 24 * 60
# Someone who says eight o'clock two minutes before eight is not wrong.
SLACK = 10
# Someone who was there for less than this has most likely not had the break.
LONG_ENOUGH_FOR_A_BREAK = 5 * 60
# Two at night is as near to eight as two in the afternoon. A time in the night, this far from the usual one, is asked about.
END_OF_NIGHT, FAR_FROM_USUAL = 5 * 60, 3 * 60
# Until then a worker who is still awake speaks of the day before.
NEW_DAY, BEFORE_WORK = 4 * 60, 2 * 60
SPOKEN = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?")

FROM_A_FORM = r"^(([01]\d|2[0-3]):[0-5]\d)?$"

WAYS = {"to_site": "To the site", "from_site": "From the site"}
RIDES = {
    "picked_up": "Picked up",
    "waiting": "Still waiting",
    "missed": "Missed",
    "late": "Vehicle late",
    "dropped": "Dropped",
}


def minutes_into(day: date, moment: datetime) -> int:
    return int((moment - datetime.combine(day, time(), SITE_TIMEZONE)).total_seconds() // 60)


def clock(minutes: int) -> str:
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def site_hours(site: Site | None) -> tuple[int, int] | None:
    """When work starts and ends. A night shift ends after 1440."""
    if site is None or site.starts_at is None or site.ends_at is None:
        return None
    return site.starts_at, site.ends_at + (DAY if site.ends_at <= site.starts_at else 0)


def shift_day(site: Site | None, now: datetime) -> date:
    """A night shift belongs to the day it began, until halfway to the start of the next one."""
    today, hours = now.date(), site_hours(site)
    if hours and hours[1] >= DAY and minutes_into(today, now) < (hours[1] - DAY + hours[0]) // 2:
        return today - timedelta(days=1)
    return today


def told_day(site: Site | None, now: datetime) -> date:
    """The day a worker means with "today". At twenty past midnight it is the one that has just ended, on any site. If
    work begins early, the new day begins well before it."""
    today, hours = now.date(), site_hours(site)
    if hours and hours[1] >= DAY:
        return shift_day(site, now)
    new_day = min(NEW_DAY, hours[0] - BEFORE_WORK) if hours else NEW_DAY
    return today - timedelta(days=1) if minutes_into(today, now) < new_day else today


def on_the_clock(hour: int, part: str) -> list[int]:
    """The hours of the day that a spoken hour can mean."""
    if hour > 12 or hour == 0:
        return [hour]
    early = hour % 12
    if part == "not_said":
        return [early, early + 12]
    is_early = {"morning": True, "afternoon": early > 6, "evening": False, "night": early < 6}[part]
    return [early if is_early else early + 12]


def work_out_time(
    said: str, part: str, day: date, now: datetime, usual: int | None, after: int | None = None
) -> int:
    """Places a spoken time on the day of the shift, never in the future. Asks when two would fit."""
    latest = minutes_into(day, now)
    said = said.strip().lower()
    if said == "now":
        if shift_too_old(latest) or (after is not None and latest <= after):
            raise Missing("bad_time")
        return latest
    spoken = SPOKEN.fullmatch(said)
    if not spoken or int(spoken[1]) > 23 or int(spoken[2] or 0) > 59:
        raise Missing("bad_time")
    part = {"am": "morning", "pm": "evening"}.get(spoken[3], part)
    first, last = (0, 2 * DAY) if after is None else (after + 1, after + DAY)
    fits = [
        found
        for later in (0, DAY)
        for hour in on_the_clock(int(spoken[1]), part)
        if first <= (found := hour * 60 + int(spoken[2] or 0) + later) <= min(last, latest + SLACK)
    ]
    if usual is not None and fits:
        nearest = min(fits, key=lambda found: abs(found - usual))
        if part == "not_said" and len(fits) > 1 and nearest < END_OF_NIGHT and usual - nearest > FAR_FROM_USUAL:
            raise Missing("ask_part_of_day")
        return nearest
    if after is None:
        fits = [found for found in fits if found < DAY]
    if not fits:
        raise Missing("bad_time")
    if len(fits) > 1:
        raise Missing("ask_part_of_day")
    return fits[0]


def part_that_fits(
    came: str, left: str, left_part: str, day: date, now: datetime, start: int | None, end: int | None
) -> str:
    """When they came, if only one part of the day goes with the time they left."""
    fits = []
    for part in ("morning", "evening"):
        try:
            work_out_time(left, left_part, day, now, end, work_out_time(came, part, day, now, start))
        except Missing as missing:
            if missing.question == "ask_part_of_day":
                return "not_said"
        else:
            fits.append(part)
    return fits[0] if len(fits) == 1 else "not_said"


def from_console(said: str) -> int | None:
    """A time from a form, such as 08:30, or nothing if it was left empty."""
    return int(said[:2]) * 60 + int(said[3:]) if said else None


def on_shift(site: Site | None, came: int | None, left: int | None) -> tuple[int | None, int | None]:
    """Clock times typed for one shift. After midnight they belong to the shift before. Without site hours, a leaving time alone stays on its day."""
    start, end = site_hours(site) or (0, 0)
    if came is not None:
        came = min(came, came + DAY, key=lambda at: abs(at - start))
    if left is not None and came is None:
        left = min(left, left + DAY, key=lambda at: abs(at - end))
    elif left is not None:
        left += DAY * ((came - left) // DAY + 1)
    return came, left


def shift_too_old(latest: int) -> bool:
    """Now cannot be a time of a shift that began two midnights ago."""
    return latest >= 2 * DAY


def find_times(session: Session, worker_id: int, day: date) -> DayTimes | None:
    return session.exec(select(DayTimes).where(DayTimes.worker_id == worker_id, DayTimes.day == day)).first()


def compare(site: Site | None, times: DayTimes) -> dict[str, int]:
    """Minutes late, minutes left early, and minutes on site without the break, as far as they are known."""
    hours, found = site_hours(site), {}
    if hours and times.came is not None and times.came > hours[0]:
        found["late"] = times.came - hours[0]
    if hours and times.left is not None and times.left < hours[1]:
        found["early"] = hours[1] - times.left
    if times.came is not None and times.left is not None:
        there = times.left - times.came
        rested = site.break_minutes if site and there > LONG_ENOUGH_FOR_A_BREAK else 0
        found["on_site"] = there - rested
    return found


def describe_times(times: DayTimes) -> str:
    came = f"came at {clock(times.came)}" if times.came is not None else ""
    left = f"left at {clock(times.left)}" if times.left is not None else ""
    return ", ".join(filter(None, [came, left]))


def describe_ride(ride: Ride) -> str:
    at = f" at {clock(ride.said_at)}" if ride.said_at is not None else ""
    return f"{WAYS[ride.way]}, {RIDES[ride.status].lower()}{at}"


def newest_rides(session: Session, day: date) -> dict[tuple[int, str], Ride]:
    """The last thing each worker said about each way."""
    rides = session.exec(select(Ride).where(Ride.day == day).order_by(Ride.id))
    return {(ride.worker_id, ride.way): ride for ride in rides}


def rides_to_look_at(session: Session, site: Site, day: date) -> list[dict]:
    """Pick-ups and drops that are waiting, late or missed, and people picked up after work began."""
    hours, found = site_hours(site), []
    here = {times.worker_id for times in day_times(session, day) if times.came is not None}
    for ride in newest_rides(session, day).values():
        at = ride.said_at if ride.said_at is not None else minutes_into(day, ride.created_at)
        came_anyway = ride.status == "waiting" and ride.way == "to_site" and ride.worker_id in here
        after_start = ride.way == "to_site" and ride.status == "picked_up" and hours and at > hours[0]
        if after_start or (ride.status in ("waiting", "late", "missed") and not came_anyway):
            found.append({"ride": ride, "label": "Picked up late" if after_start else RIDES[ride.status]})
    return sorted(found, key=lambda row: row["ride"].id, reverse=True)


def day_times(session: Session, day: date) -> list[DayTimes]:
    return session.exec(select(DayTimes).where(DayTimes.day == day)).all()
