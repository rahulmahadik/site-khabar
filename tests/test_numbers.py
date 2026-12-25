"""Employee IDs and PINs said one digit at a time."""

import re
from datetime import timedelta
from functools import partial

import pytest
from sqlmodel import select

from app import identity
from app.auth import role_for
from app.config import Settings
from app.languages import LANGUAGES
from app.models import Alert, Attendance, CallEnd, Change, Report, Review, Site, Turn, Worker
from app.spoken_numbers import digit_runs, spoken_id
from tests.conftest import FRIDAY, OTHER_PHONE, person
from tests.test_hooks import RESULT, deliver
from tests.test_worker_line import ADVANCE, FULL, NOTE, TOOLS, rows

ONE_ZERO_ZERO_SEVEN = {
    "bn-IN": "এক শূন্য শূন্য সাত",
    "gu-IN": "એક શૂન્ય શૂન્ય સાત",
    "hi-IN": "एक शून्य शून्य सात",
    "kn-IN": "ಒಂದು ಸೊನ್ನೆ ಸೊನ್ನೆ ಏಳು",
    "mr-IN": "एक शून्य शून्य सात",
    "od-IN": "ଏକ ଶୂନ ଶୂନ ସାତ",
    "ta-IN": "ஒன்று பூஜ்ஜியம் பூஜ்ஜியம் ஏழு",
    "te-IN": "ఒకటి సున్నా సున్నా ఏడు",
    "pa-IN": "ਇੱਕ ਸਿਫ਼ਰ ਸਿਫ਼ਰ ਸੱਤ",
    "ml-IN": "ഒന്ന് പൂജ്യം പൂജ്യം ഏഴ്",
    "en-IN": "one zero zero seven",
}


@pytest.mark.parametrize("code", LANGUAGES)
def test_an_id_is_understood_digit_by_digit_in_every_language(stranger, code):
    reply = stranger.speak(ONE_ZERO_ZERO_SEVEN[code], person(employee_id="17"), language=code)
    assert "Kamla Sahu" in reply and "1 0 0 7" in reply


@pytest.mark.parametrize("code", LANGUAGES)
def test_every_digit_is_known_in_every_language(code):
    words = [same.split()[0] for same in LANGUAGES[code]["digits"]]
    assert digit_runs(" ".join(words)) == ["0123456789"]


@pytest.mark.parametrize(
    ("said", "understood", "expected"),
    [
        ("one double zero seven", "107", "1007"),
        ("आईडी 1 0 0 7 है", "17", "1007"),
        ("१००७", "", "1007"),
        ("एक हज़ार सात", "1007", "1007"),
        ("1007 कमला को 2000 एडवांस", "1007", "1007"),
        ("वन नहीं पता", "", ""),
        ("एक शून्य सात", "107", "107"),
    ],
)
def test_spelled_out_digits_win_over_a_guess(said, understood, expected):
    assert spoken_id(said, understood) == expected


def test_new_ids_have_four_digits_and_old_ones_stay_valid(db, client, stranger):
    old = db.get(Worker, 1)
    old.number = 101
    db.add(old)
    db.commit()
    assert "आप Ramesh Yadav हैं, आईडी 1 0 1" in stranger.speak("एक शून्य एक", person(employee_id="101"))
    site = Site(name="Peepal House")
    db.add(site)
    db.commit()
    assert identity.next_number(db, site.id) == 1001
    db.add(Worker(name="Asha", phone="+15550100001", site_id=site.id, number=108))
    db.commit()
    assert identity.next_number(db, site.id) == 1001


def test_the_guest_pin_stays_at_six_digits():
    settings = Settings(_env_file=None, guest_pin="47291")
    assert role_for(settings, "47291") is None


@pytest.fixture
def pins_on(client, db):
    """PINs are on for the site, and Ramesh has one."""
    client.post("/settings", data={"name": "Neem Tower", "pay_day": "7", "worker_pins": "true"})
    page = client.post("/workers/1", data=form(pin="4729"))
    assert page.status_code == 200
    db.expire_all()


def form(**more):
    given = {"name": "Ramesh Yadav", "language": "hi-IN", "daily_wage": "800", "overtime_hour": "120", "verified": "true"}
    return given | more


def say_who(phone):
    phone.speak("1001", person(employee_id="1001"))
    return phone.yes()


def test_pins_are_off_by_default(stranger, db, client):
    assert "New PIN" not in client.get("/workers/1/edit").text
    assert "पिन" not in say_who(stranger)


def test_a_worker_without_a_pin_is_not_asked(pins_on, stranger):
    stranger.speak("1002", person(employee_id="1002"))
    assert "पिन" not in stranger.yes()


def test_the_own_phone_is_never_asked(pins_on, call):
    assert "पिन" not in call().greeting


def test_the_right_pin_saves_reports_but_never_pay(pins_on, stranger, db, client):
    assert "एक-एक अंक" in say_who(stranger)
    reply = stranger.speak("चार सात दो नौ")
    assert "पिन सही है" in reply and "जाँच लेगा" not in reply
    stranger.speak("हेलमेट चाहिए", TOOLS, topic="tools")
    assert "जाँच" not in stranger.yes()
    [report] = rows(db, Report)
    assert (report.worker_id, report.unproven_phone) == (1, "")
    for topic, record in (("attendance", FULL), ("advance", ADVANCE)):
        stranger.speak("...", record, topic=topic)
        assert "जाँच के बाद" in stranger.yes()
    assert rows(db, Attendance) == [] and len(rows(db, Report)) == 1
    assert [review.topic for review in rows(db, Review)] == ["attendance", "advance"]
    assert "दर्ज फ़ोन पर" in stranger.speak("कितना पैसा", topic="wages")
    stranger.no()
    assert "ईंट" in stranger.speak("आज क्या काम है", topic="todays_work")


def test_the_pin_is_not_kept_anywhere(pins_on, stranger, db, client):
    say_who(stranger)
    stranger.sarvam.calls.clear()
    stranger.speak("मेरा पिन 4729 है")
    assert "decide" not in stranger.sarvam.calls
    assert [turn.said for turn in rows(db, Turn)][-1] == "मेरा पिन है"
    kept = "\n".join(db.connection().connection.iterdump())
    # An id can hold the same digits by chance.
    assert "4729" not in re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|\.\d{6}\b", "", kept)
    assert "4729" not in client.get("/workers/1/edit").text


def test_three_wrong_tries_lock_the_pin_across_calls(pins_on, stranger, call, db, client):
    say_who(stranger)
    assert "पिन सही नहीं" in stranger.speak("1 1 1 2")
    assert "पिन सही नहीं" in stranger.speak("1 1 1 3")
    second = call("unknown")
    say_who(second)
    reply = second.speak("1 1 1 4")
    assert "पिन कुछ देर के लिए बंद है" in reply and "जाँच लेगा" in reply
    second.speak("हेलमेट चाहिए", TOOLS, topic="tools")
    assert "जाँच के बाद" in second.yes()
    third = call("unknown")
    assert "बंद है" in say_who(third)
    assert "Locked the PIN of Ramesh Yadav, ID 1001 after 3 wrong tries" in client.get("/changes").text
    assert "Locked for a while" in client.get("/workers/1").text
    worker = db.get(Worker, 1)
    db.refresh(worker)
    worker.pin_locked_until = FRIDAY - timedelta(minutes=1)
    db.add(worker)
    db.commit()
    fourth = call("unknown")
    say_who(fourth)
    assert "पिन सही है" in fourth.speak("4 7 2 9")


def test_the_right_pin_clears_the_wrong_tries(pins_on, stranger, db):
    say_who(stranger)
    stranger.speak("1 1 1 2")
    stranger.speak("4 7 2 9")
    db.expire_all()
    assert db.get(Worker, 1).pin_failures == 0


def test_someone_who_forgot_goes_on_without_it(pins_on, stranger, db):
    say_who(stranger)
    for _ in range(2):
        assert "एक-एक अंक" in stranger.speak("याद नहीं")
    assert "जाँच लेगा" in stranger.speak("याद नहीं")
    assert db.get(Worker, 1).pin_failures == 0


def test_danger_does_not_wait_for_a_pin(pins_on, stranger, db):
    say_who(stranger)
    reply = stranger.speak("यहाँ आग लग गई है", NOTE, danger=0.9)
    assert "ख़तरे की ख़बर" in reply and "आपने बताया" in reply
    assert len(rows(db, Alert)) == 1


@pytest.mark.parametrize(
    ("pin", "problem"), [("123", "Enter 4 digits."), ("12a4", "Enter 4 digits."), ("7777", "too easy"), ("1234", "too easy"), ("1001", "too easy")]
)
def test_weak_pins_are_refused(pins_on, client, pin, problem):
    page = client.post("/workers/1", data=form(pin=pin))
    assert page.status_code == 422 and problem in page.text


def test_a_pin_can_be_removed(pins_on, client, db):
    client.post("/workers/1", data=form(remove_pin="true"))
    db.expire_all()
    assert db.get(Worker, 1).pin_hash == ""
    assert "Removed the PIN of Ramesh Yadav, ID 1001" in [change.what for change in rows(db, Change)]


@pytest.fixture
def from_another_phone(tool):
    return partial(tool, phone=OTHER_PHONE)


def test_the_agent_checks_the_pin(pins_on, from_another_phone, db):
    draft = from_another_phone("identity", employee_id="1001")
    asked = from_another_phone("confirm", draft_id=draft["draft_id"], answer="yes")
    assert asked == from_another_phone("confirm", draft_id=draft["draft_id"], answer="yes")
    assert asked["status"] == "pin" and "एक-एक अंक" in asked["say"]
    assert from_another_phone("pin", pin="47")["status"] == "pin"
    assert from_another_phone("pin", pin="one one one two")["status"] == "pin"
    right = from_another_phone("pin", pin=4729)
    assert right["status"] == "identified" and "पिन सही है" in right["say"]
    draft = from_another_phone("equipment", summary="हेलमेट", item="Helmet", count=1)
    from_another_phone("confirm", draft_id=draft["draft_id"], answer="yes")
    assert len(rows(db, Report)) == 1
    draft = from_another_phone("attendance", day="today", part="full")
    assert "जाँच के बाद" in from_another_phone("confirm", draft_id=draft["draft_id"], answer="yes")["say"]


def test_the_transcript_of_a_phone_call_does_not_keep_the_pin(pins_on, from_another_phone, client, db, monkeypatch):
    draft = from_another_phone("identity", interaction=RESULT["interaction_id"], employee_id="1001")
    from_another_phone("confirm", interaction=RESULT["interaction_id"], draft_id=draft["draft_id"], answer="yes")
    lines = [{"role": "user", "en_text": "four seven two nine", "indic_text": "चार सात दो नौ"}, {"role": "user", "en_text": "1001"}]
    monkeypatch.setitem(RESULT, "interaction_transcript", lines)
    monkeypatch.setitem(RESULT, "user_phone_number", OTHER_PHONE)
    deliver(client)
    [end] = db.exec(select(CallEnd)).all()
    assert [line["text"] for line in end.transcript] == ["••••", "1001"]
