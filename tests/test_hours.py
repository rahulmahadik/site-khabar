"""When workers came and left, and their ride to and from the site."""

import csv
import io
from datetime import date, datetime

import pytest
from sqlmodel import select

from app import hours
from app.config import SITE_TIMEZONE
from app.deps import site_now
from app.languages import LANGUAGES, say_time
from app.models import Attendance, Change, DayTimes, Review, Ride, Site, Worker
from app.pins import set_pin
from app.rules import Missing
from tests.conftest import OTHER_PHONE, PIN, person, sign_in_as
from tests.test_worker_line import FULL, rows

TODAY, YESTERDAY = date(2026, 12, 25), date(2026, 12, 24)
DAY_SITE, NIGHT_SITE = Site(name="Day", starts_at=480, ends_at=1020), Site(name="Night", starts_at=1200, ends_at=300)
NO_HOURS = Site(name="New")


def at(hour, minute=0, day=TODAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=SITE_TIMEZONE)


def told(came="", left="", **more):
    return {"day": "today", "came": came, "came_part": "not_said", "left": left, "left_part": "not_said"} | more


def ride(status, way="to_site", at="", at_part="not_said"):
    return {"way": way, "status": status, "at": at, "at_part": at_part}


def set_hours(db, starts_at=480, ends_at=1020):
    site = db.get(Site, 1)
    site.starts_at, site.ends_at = starts_at, ends_at
    db.commit()


@pytest.fixture
def day_shift(db):
    set_hours(db)


@pytest.fixture
def clock(client):
    def move(moment):
        client.app.dependency_overrides[site_now] = lambda: moment

    return move


@pytest.mark.parametrize(
    ("site", "now", "expected"),
    [
        (DAY_SITE, at(0, 10), TODAY),
        (NO_HOURS, at(3), TODAY),
        (NIGHT_SITE, at(3), YESTERDAY),
        (NIGHT_SITE, at(12, 29), YESTERDAY),
        (NIGHT_SITE, at(12, 30), TODAY),
        (NIGHT_SITE, at(23), TODAY),
        (Site(name="Till midnight", starts_at=960, ends_at=0), at(0, 5), YESTERDAY),
    ],
)
def test_a_night_shift_belongs_to_the_day_it_began(site, now, expected):
    assert hours.shift_day(site, now) == expected


@pytest.mark.parametrize(
    ("site", "said", "part", "after", "now", "expected"),
    [
        (DAY_SITE, "8:05", "not_said", None, at(18), "came 08:05"),
        (DAY_SITE, "5:30", "not_said", 485, at(18), "left 17:30"),
        (DAY_SITE, "6", "not_said", None, at(18), "left 18:00"),
        (DAY_SITE, "८:१५", "morning", None, at(18), "came 08:15"),
        (DAY_SITE, "1", "afternoon", 485, at(18), "left 13:00"),
        (DAY_SITE, "11", "afternoon", 485, at(18), "left 11:00"),
        (DAY_SITE, "17:10", "not_said", 485, at(18), "left 17:10"),
        (DAY_SITE, "5:10 PM", "not_said", 485, at(18), "left 17:10"),
        (DAY_SITE, "now", "not_said", 485, at(17, 58), "left 17:58"),
        (DAY_SITE, "8", "not_said", None, at(7, 55), "came 08:00"),
        (DAY_SITE, "12", "not_said", None, at(18), "came 12:00"),
        (DAY_SITE, "1", "not_said", None, at(18), "came 13:00"),
        (DAY_SITE, "5", "not_said", None, at(18), "came 05:00"),
        (DAY_SITE, "2", "night", None, at(18), "came 02:00"),
    ],
)
def test_a_spoken_time_is_placed_on_the_day(site, said, part, after, now, expected):
    start, end = hours.site_hours(site)
    kind, clock = expected.split()
    found = hours.work_out_time(said, part, TODAY, now, start if kind == "came" else end, after)
    assert hours.clock(found) == clock and found < hours.DAY


def test_times_of_a_night_shift_run_past_midnight():
    start, end = hours.site_hours(NIGHT_SITE)
    now = at(5, 40)
    came = hours.work_out_time("8:20", "not_said", YESTERDAY, now, start)
    left = hours.work_out_time("4:30", "not_said", YESTERDAY, now, end, came)
    assert (came, left) == (20 * 60 + 20, 28 * 60 + 30)
    assert hours.compare(NIGHT_SITE, DayTimes(came=came, left=left)) == {"late": 20, "early": 30, "on_site": 490}
    after_midnight = hours.work_out_time("12:30", "night", YESTERDAY, now, start)
    assert hours.compare(NIGHT_SITE, DayTimes(came=after_midnight)) == {"late": 270}


@pytest.mark.parametrize(
    ("said", "part", "after", "question"),
    [
        ("6", "not_said", None, "ask_part_of_day"),
        ("10", "not_said", 540, "bad_time"),
        ("7", "evening", None, "bad_time"),
        ("25", "not_said", None, "bad_time"),
        ("8:75", "not_said", None, "bad_time"),
        ("soon", "not_said", None, "bad_time"),
    ],
)
def test_a_time_that_does_not_fit_is_asked_again(said, part, after, question):
    now = at(9, 30) if after else at(18)
    with pytest.raises(Missing) as missing:
        hours.work_out_time(said, part, TODAY, now, None, after)
    assert missing.value.question == question


@pytest.mark.parametrize("said", ["2", "2:30", "3", "4"])
def test_a_time_that_would_be_at_night_is_asked(said):
    with pytest.raises(Missing) as missing:
        hours.work_out_time(said, "not_said", TODAY, at(18), hours.site_hours(DAY_SITE)[0])
    assert missing.value.question == "ask_part_of_day"


@pytest.mark.parametrize(("left", "on_site"), [(480 + 540, 480), (480 + 300, 300), (480 + 301, 241)])
def test_a_break_is_taken_off_a_long_day(left, on_site):
    site = Site(name="x", break_minutes=60)
    assert hours.compare(site, DayTimes(came=480, left=left)) == {"on_site": on_site}


@pytest.mark.parametrize(
    ("site", "came", "left", "expected"),
    [
        (NO_HOURS, None, 660, (None, 660)),
        (NO_HOURS, 1200, 300, (1200, 1740)),
        (DAY_SITE, None, 660, (None, 660)),
        (NIGHT_SITE, None, 300, (None, 1740)),
    ],
)
def test_a_typed_leaving_time_goes_to_the_next_day_only_in_a_night_shift(site, came, left, expected):
    assert hours.on_shift(site, came, left) == expected


def test_without_site_hours_nothing_is_late():
    assert hours.compare(NO_HOURS, DayTimes(came=700, left=800)) == {"on_site": 100}


@pytest.mark.parametrize("code", LANGUAGES)
def test_every_part_of_the_day_sounds_different(code):
    spoken = {say_time(code, hour * 60 + 5) for hour in (8, 13, 17, 22)}
    assert len(spoken) == 4 and all(":05" in text for text in spoken)
    assert "8" in say_time(code, 8 * 60).split() and "12:30" in say_time(code, 24 * 60 + 30).split()


def test_times_are_noted_and_kept_apart_from_the_time_of_the_call(day_shift, call, db, client):
    phone = call()
    reply = phone.speak("साढ़े आठ बजे आया, पाँच बजे निकला", told("8:30", "5"), topic="times")
    assert "लिख लिया: आने का समय सुबह 8:30, जाने का समय शाम 5।" in reply
    assert rows(db, DayTimes) == []
    phone.yes()
    [row] = rows(db, DayTimes)
    assert (row.came, row.left, row.came_told_at) == (510, 1020, at(18))
    page = client.get("/attendance").text
    assert "30 min late" in page and "8 h 30 min" in page and "Told 25 Dec, 18:00" in page


def test_the_time_they_left_does_not_take_the_place_of_when_they_came(day_shift, call, db, clock):
    """The model can write the second time in both fields when the sentence arrives in two parts."""
    clock(at(23))
    phone = call()
    parts = [("times", "सवेरे साढ़े आठ पहुँचा था"), ("times", "शाम को सात बजे छूटा")]
    phone.speak("सवेरे साढ़े आठ पहुँचा था, शाम को सात बजे छूटा", told("8:30", came_part="morning"), told("7", "7", left_part="evening"), topic="times", came=0.95, parts=parts)
    phone.yes()
    [row] = rows(db, DayTimes)
    assert (row.came, row.left) == (510, 1140)


def test_times_never_change_pay(day_shift, call, db):
    phone = call()
    phone.speak("पूरा दिन", FULL, topic="attendance")
    phone.yes()
    before = rows(db, Attendance)[0].model_dump()
    phone.speak("ग्यारह बजे आया, दो बजे निकला", told("11", "2"), topic="times")
    phone.yes()
    assert rows(db, Attendance)[0].model_dump() == before


def test_coming_and_leaving_can_be_told_in_two_calls(day_shift, call, db, clock):
    clock(at(8, 10))
    first = call()
    first.speak("मैं पहुँच गया", told("now"), topic="times", came=0.9)
    first.yes()
    clock(at(17, 5))
    second = call()
    second.speak("अब निकल रहा हूँ", told(left="now"), topic="times", left=0.9)
    second.yes()
    [row] = rows(db, DayTimes)
    assert (row.came, row.left) == (490, 1025)
    assert (row.came_told_at, row.left_told_at) == (at(8, 10), at(17, 5))
    assert rows(db, Change) == []


def test_a_changed_time_keeps_the_old_one_in_the_log(day_shift, call, db):
    phone = call()
    phone.speak("आठ बजे आया", told("8"), topic="times")
    phone.yes()
    assert "पहले से दर्ज है" in phone.speak("आठ बजे आया", told("8"), topic="times")
    reply = phone.speak("नौ बजे आया था", told("9"), topic="times")
    assert "आने का समय सुबह 9" in reply
    phone.yes()
    assert rows(db, DayTimes)[0].came == 540
    assert rows(db, Change)[0].what == (
        "Changed the times of Ramesh Yadav, ID 1001 on 25 Dec: came at 08:00. Now: came at 09:00"
    )
    phone.speak("समय रद्द करो", {"what": "times"}, topic="cancel")
    phone.yes()
    assert rows(db, DayTimes) == []


def test_a_missing_or_doubtful_time_is_asked(call, db):
    phone = call()
    assert "कितने बजे आए" in phone.speak("समय लिखो", told(), topic="times")
    assert "सुबह का था या शाम का" in phone.speak("छह बजे", told(left="6"))
    assert "जाने का समय शाम 6" in phone.speak("शाम", told(left="6", left_part="evening"))
    phone.yes()
    assert rows(db, DayTimes)[0].left == 1080


def test_who_came_at_two_is_asked_which_two(day_shift, call, db, clock):
    clock(at(18))
    phone = call()
    assert "सुबह का था या शाम का" in phone.speak("दो बजे आया, पाँच बजे गया", told("2", "5"), topic="times")
    phone.speak("दोपहर का", told("2", "5", came_part="afternoon"))
    phone.yes()
    assert [(times.came, times.left) for times in rows(db, DayTimes)] == [(14 * 60, 17 * 60)]


def test_yesterday_and_times_set_in_the_console_wait_for_a_check(day_shift, call, db, client):
    phone = call()
    phone.speak("कल नौ बजे आया", told("9", day="yesterday"), topic="times")
    assert "देखकर पक्की करेंगे" in phone.yes()
    client.post("/attendance/1/times", data={"came": "08:00", "left": ""})
    phone.speak("नौ बजे आया", told("9"), topic="times")
    assert "देखकर पक्की करेंगे" in phone.yes()
    page = client.get("/review").text
    assert "Came at 09:00 on 24 Dec" in page and "Told a day late" in page
    assert "Set by hand" in page and "in place of came at 08:00" in page
    first, second = rows(db, Review)
    client.post(f"/review/{second.id}", data={"decision": "approved"})
    client.post(f"/review/{first.id}", data={"decision": "approved"})
    assert {(row.day, row.came) for row in rows(db, DayTimes)} == {(TODAY, 540), (YESTERDAY, 540)}
    assert all(row.came_told_at == at(18) for row in db.exec(select(DayTimes)))


def test_another_phone_waits_and_hears_nothing_saved(day_shift, client, db, stranger):
    client.post("/attendance/1/times", data={"came": "08:00", "left": ""})
    stranger.speak("1001", person(employee_id="1001"))
    reply = stranger.speak("नौ बजे आया", told("9"), topic="times")
    assert "सुबह 9" in reply and "सुबह 8" not in reply
    stranger.yes()
    assert rows(db, DayTimes)[0].came == 480


def test_the_console_sets_and_clears_times(day_shift, client, db):
    client.post("/attendance/1/times", data={"came": "08:20", "left": "16:00"})
    [row] = rows(db, DayTimes)
    assert (row.came, row.left, row.source, row.edited_by) == (500, 960, "console", "Manager")
    assert "to came at 08:20, left at 16:00" in rows(db, Change)[-1].what
    dialog = client.get("/attendance/1/edit?day=2026-12-25").text
    assert 'value="08:20"' in dialog and "never" not in dialog
    assert client.post("/attendance/1/times", data={"came": "23:00", "left": ""}).status_code == 422
    assert client.post("/attendance/1/times", data={"came": "8", "left": ""}).status_code == 422
    client.post("/attendance/1/times", data={"came": "", "left": ""})
    assert rows(db, DayTimes) == []


def test_a_guest_can_see_times_but_not_set_them(day_shift, client, db):
    client.post("/attendance/1/times", data={"came": "08:20", "left": ""})
    sign_in_as(client, PIN)
    assert "20 min late" in client.get("/attendance").text
    assert client.post("/attendance/1/times", data={"came": "08:00", "left": ""}).status_code == 403


def test_a_night_shift_told_after_midnight(tool, clock, db, client, yes):
    set_hours(db, 1200, 300)
    clock(at(5, 10))
    asked = tool("attendance", day="today", part="full")
    assert "24 दिसंबर" in asked["say"]
    assert yes(asked)["status"] == "saved"
    assert rows(db, Attendance)[0].day == YESTERDAY
    assert rows(db, Review) == []
    assert tool("caller", interaction="next")["attendance_today"] is True
    asked = tool("times", day="today", came="8:15", left="now")
    assert "आने का समय रात 8:15, जाने का समय सुबह 5:10" in asked["say"]
    yes(asked)
    [row] = rows(db, DayTimes)
    assert (row.day, row.came, row.left) == (YESTERDAY, 1215, 1750)


def test_a_missed_ride_shows_on_today_until_there_is_news(day_shift, call, client, db):
    phone = call()
    reply = phone.speak("सात बीस की गाड़ी नहीं आई", ride("missed", at="7:20"), topic="transport", at=0.95)
    assert "लिख लिया: साइट आने की गाड़ी, नहीं मिली, सुबह 7:20।" in reply
    assert "Pick-up and drop" not in client.get("/").text
    phone.yes()
    page = client.get("/").text
    assert "Pick-up and drop" in page and "To the site, missed at 07:20" in page
    assert "पहले से दर्ज है" in phone.speak("सात बीस की गाड़ी नहीं आई", ride("missed", at="7:20"), topic="transport", at=0.95)
    phone.speak("सात पचास पर मिल गई", ride("picked_up", at="7:50"), topic="transport", at=0.95)
    phone.yes()
    assert "Pick-up and drop" not in client.get("/").text
    assert [row.status for row in rows(db, Ride)] == ["missed", "picked_up"]


def test_a_ride_after_work_began_is_late(day_shift, call, client):
    phone = call()
    phone.speak("साढ़े आठ बजे गाड़ी मिली", ride("picked_up", at="8:30"), topic="transport")
    phone.yes()
    assert "Picked up late" in client.get("/").text


def test_waiting_ends_once_the_worker_has_come(day_shift, call, client):
    phone = call()
    phone.speak("गाड़ी का इंतज़ार है", ride("waiting"), topic="transport")
    phone.yes()
    assert "Still waiting" in client.get("/").text
    phone.speak("आठ बजे पहुँचा", told("8"), topic="times")
    phone.yes()
    assert "Still waiting" not in client.get("/").text


def test_the_way_is_asked_and_never_comes_from_the_hour(call, db):
    phone = call()
    assert "घर जाने की" in phone.speak("गाड़ी नहीं आई", ride("missed", way="not_said"), topic="transport")
    assert "साइट आने की गाड़ी" in phone.speak("साइट वाली", ride("missed"))
    set_hours(db)
    assert "साइट आने की गाड़ी या घर जाने की?" in call().speak("गाड़ी नहीं आई", ride("missed", way="not_said"), topic="transport")
    assert "मिल गई, इंतज़ार" in call().speak("गाड़ी", ride("not_said"), topic="transport")


def test_a_cancelled_ride_is_gone(day_shift, tool, db, yes):
    def tell(path, **fields):
        asked = tool(path, **fields)
        return yes(asked)

    for _ in range(2):
        assert tell("transport", way="to_site", status="missed")["status"] == "saved"
        assert tell("cancel", what="transport")["status"] == "saved"
        assert rows(db, Ride) == []
    assert "Cancelled for Ramesh Yadav, ID 1001: To the site, missed" in rows(db, Change)[-1].what


def test_a_pin_is_enough_for_times_and_transport_but_not_attendance(day_shift, tool, db, client, yes):
    db.get(Site, 1).worker_pins = True
    set_pin(db.get(Worker, 1), "4729")
    db.commit()
    assert tool("identity", phone=OTHER_PHONE, employee_id="1001")["status"] == "pin"
    tool("pin", phone=OTHER_PHONE, pin="4729")
    for path, fields in [("times", {"day": "today", "came": 8}), ("transport", ride("dropped")), ("attendance", {"day": "today", "part": "full"})]:
        asked = tool(path, phone=OTHER_PHONE, **fields)
        yes(asked, phone=OTHER_PHONE)
    assert (len(rows(db, DayTimes)), len(rows(db, Ride)), len(rows(db, Attendance))) == (1, 1, 0)
    assert [review.topic for review in rows(db, Review)] == ["attendance"]


def test_site_hours_are_set_together(client, db):
    form = {"name": "Neem Tower", "pay_day": "7"}
    client.post("/settings", data=form | {"starts_at": "20:00", "ends_at": "05:00"})
    db.expire_all()
    assert hours.site_hours(db.get(Site, 1)) == (1200, 1740)
    assert "work from 20:00 to 05:00" in rows(db, Change)[-1].what
    for wrong in ({"starts_at": "08:00", "ends_at": ""}, {"starts_at": "08:00", "ends_at": "08:00"}, {"starts_at": "8am"}):
        assert client.post("/settings", data=form | wrong).status_code == 422
    client.post("/settings", data=form)
    db.expire_all()
    assert hours.site_hours(db.get(Site, 1)) is None


def test_the_download_and_the_worker_page_have_the_times(day_shift, client):
    client.post("/attendance/1/times", data={"came": "08:20", "left": "16:00"})
    text = client.get("/attendance/export.csv?start=2026-12-25&end=2026-12-25").text
    [_, line] = csv.reader(io.StringIO(text.removeprefix("\ufeff")))
    assert line[1:4] + line[8:] == ["Ramesh Yadav", "1001", "Mason", "08:20", "16:00", "20", "60", "7.67"]
    page = client.get("/workers/1?kind=attendance").text
    assert "Came at 08:20, left at 16:00" in page and "20 min late, 1 h early, 7 h 40 min on site" in page


def test_an_unfinished_time_waits_for_a_check(day_shift, call, db):
    call().speak("आठ बजे आया", told("8"), topic="times")
    call()
    assert rows(db, DayTimes) == [] and [review.topic for review in rows(db, Review)] == ["times"]


@pytest.mark.parametrize(
    ("came", "left", "left_part", "now", "expected"),
    [
        ("8:15", "6:30", "not_said", at(21), "morning"),
        ("9", "5", "evening", at(21), "morning"),
        ("2", "6", "not_said", at(21), "not_said"),
        ("8", "9", "evening", at(21, 30), "not_said"),
        ("9", "8", "morning", at(21), "not_said"),
    ],
)
def test_the_time_they_left_can_tell_when_they_came(came, left, left_part, now, expected):
    assert hours.part_that_fits(came, left, left_part, TODAY, now, None, None) == expected
