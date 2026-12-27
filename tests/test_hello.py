"""The hello of a call follows the clock of the site, the same on the phone and in the browser."""

from datetime import UTC, datetime
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from sqlmodel import select

from app.config import SITE_TIMEZONE, Settings
from app.deps import site_now
from app.languages import NAMES, hello, say
from app.models import Review, Worker
from tests.conftest import FRIDAY, OTHER_PHONE, PASSWORD, RAMESH, person, sign_in_as
from tests.test_notices import announce, check  # noqa: F401
from tests.test_worker_line import ADVANCE

HOURS = [
    ("00:00", ""), ("03:59", ""), ("04:00", "_morning"), ("11:59", "_morning"), ("12:00", "_afternoon"),
    ("15:59", "_afternoon"), ("16:00", "_evening"), ("20:59", "_evening"), ("21:00", ""), ("23:59", ""),
]
SHARED = "+910000000005"


def at(clock, zone=SITE_TIMEZONE):
    return datetime.fromisoformat(f"2026-12-25T{clock}").replace(tzinfo=zone)


def move_clock(client, now):
    client.app.dependency_overrides[site_now] = lambda: now
    sign_in_as(client, PASSWORD)


@pytest.mark.parametrize("code", NAMES)
@pytest.mark.parametrize(("clock", "part"), HOURS)
def test_the_hello_changes_at_the_right_minute(code, clock, part):
    who = say(code, "to_name", name="Ramesh")
    line = hello(code, at(clock), "Ramesh")
    assert line == f"{say(code, f'hello{part}', who=who)} {say(code, 'welcome')}"
    assert hello(code, at(clock).astimezone(UTC), "Ramesh") == line
    assert line.count("Ramesh") == 1 and "{" not in line and "  " not in line


@pytest.mark.parametrize("code", NAMES)
def test_each_time_of_day_has_its_own_words_and_the_night_has_none(code):
    lines = {hello(code, at(clock)) for clock in ("08:00", "13:00", "18:00", "22:00")}
    # In Hindi people say namaste at any time after the morning.
    assert len(lines) == (2 if code == "hi-IN" else 4)
    assert "संध्या" not in hello("hi-IN", at("18:00"))
    assert "रात्रि" not in hello(code, at("22:00"))


def test_the_words_for_a_known_worker_in_hindi():
    assert hello("hi-IN", at("08:00"), "Ramesh") == "नमस्ते Ramesh जी, सुप्रभात। साइट ख़बर में आपका स्वागत है।"
    assert hello("mr-IN", at("08:00"), "Ramesh").startswith("नमस्कार Ramesh, सुप्रभात.")


def test_a_site_in_another_place_uses_its_own_clock(monkeypatch):
    now = datetime(2026, 12, 25, 2, 0, tzinfo=UTC)
    assert "सुप्रभात" in hello("hi-IN", now)
    monkeypatch.setattr("app.languages.SITE_TIMEZONE", ZoneInfo("Asia/Dubai"))
    assert "सुप्रभात" in hello("hi-IN", now)
    monkeypatch.setattr("app.languages.SITE_TIMEZONE", ZoneInfo("Asia/Tokyo"))
    assert "सुप्रभात" in hello("hi-IN", now) and "Good afternoon" in hello("en-IN", now.replace(hour=3))
    monkeypatch.setattr("app.languages.SITE_TIMEZONE", ZoneInfo("Europe/London"))
    assert hello("hi-IN", now) == "नमस्ते। साइट ख़बर में आपका स्वागत है।"


def test_the_site_is_in_india_unless_it_is_set(monkeypatch):
    monkeypatch.delenv("SITE_TIMEZONE", raising=False)
    assert Settings(_env_file=None).site_timezone == "Asia/Kolkata"


@pytest.mark.parametrize("phone", ["+15550107777", "+6500000000", "+910000000009"])
def test_the_country_of_the_phone_changes_nothing(tool, client, phone):
    move_clock(client, at("08:00"))
    assert tool("caller", phone=phone)["greeting"].startswith("नमस्ते, सुप्रभात। साइट ख़बर में आपका स्वागत है।")


@pytest.mark.parametrize(("clock", "words"), [("08:00", ", सुप्रभात"), ("13:00", ""), ("18:00", "")])
def test_the_phone_and_the_browser_say_the_same(tool, client, call, stranger, clock, words):
    move_clock(client, at(clock))
    known = tool("caller", phone=RAMESH, interaction="1")["greeting"]
    assert known.startswith(f"नमस्ते Ramesh Yadav जी{words}।") and known in unescape(call().greeting)
    shared = tool("caller", phone=SHARED, interaction="2")["greeting"]
    assert shared.startswith(f"नमस्ते{words}।") and shared in unescape(call.by_id(5).greeting)
    unknown = tool("caller", phone=OTHER_PHONE, interaction="3")["greeting"]
    assert unknown.startswith(f"नमस्ते{words}।") and unknown in unescape(call("unknown").greeting)


def said_once(line, code="hi-IN"):
    return line.count(say(code, "welcome")) == 1 and line.count("नमस्ते") == 1


def test_news_follows_one_hello_and_what_was_left_open_waits_for_a_person(tool, call, announce, db):  # noqa: F811
    announce()
    call().speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    news = tool("caller", phone=RAMESH, interaction="other")["greeting"]
    assert "2000" not in news and said_once(news)
    assert [review.topic for review in db.exec(select(Review))] == ["advance"]


def test_an_announcement_follows_one_hello(tool, announce):  # noqa: F811
    announce()
    line = tool("caller")["greeting"]
    assert "Work starts at 8" in line and said_once(line) and line.endswith(say("hi-IN", "ask_topic"))


def test_there_is_no_second_hello_once_the_caller_is_known(tool, call):
    known = tool("identity", phone=SHARED, employee_id="1007")["say"]
    phone = call.by_id(7)
    for line in (known, phone.speak("1007", person(employee_id="1007"))):
        assert "Kamla Sahu" in line and "नमस्ते" not in line and say("hi-IN", "welcome") not in line


@pytest.mark.parametrize("code", NAMES)
def test_every_language_greets_a_known_worker_on_the_phone(tool, db, code):
    worker = db.get(Worker, 1)
    worker.language = code
    db.add(worker)
    db.commit()
    line = tool("caller")["greeting"]
    assert line == f"{hello(code, FRIDAY, 'Ramesh Yadav')} {say(code, 'ask_topic')}"
