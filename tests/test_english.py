"""A worker who speaks English from the first word to the last."""

import re
from html import unescape

import pytest

from app.languages import LANGUAGES, say, say_overtime, spoken_now
from app.models import Alert, Attendance, Report, Worker
from app.samples import SAYINGS, WithSamples
from tests.conftest import person
from tests.test_worker_line import FULL, NOTE, rows


@pytest.fixture
def phone(call, db):
    worker = db.get(Worker, 1)
    worker.language = "en-IN"
    db.add(worker)
    db.commit()
    return call()


def words_of(page):
    return re.sub(r"<[^>]+>|data-[\w-]+='[^']*'", " ", page)


def test_attendance_yes_and_no_in_english(phone, db):
    assert "Good evening Ramesh Yadav. Welcome to Site Khabar." in phone.greeting
    asked = unescape(phone.speak("I worked the full day today", FULL, topic="attendance"))
    assert "Today's attendance: full day, overtime 2 hours 30 minutes. Is that right? Say yes or no." in asked
    assert "All right, I did not save it." in phone.no() and rows(db, Attendance) == []
    phone.speak("I worked the full day today", FULL, topic="attendance")
    saved = phone.yes()
    assert "It is saved on the site console." in saved and len(rows(db, Attendance)) == 1
    for page in (phone.greeting, asked, saved):
        assert not re.search(r"[\u0900-\u0d7f]", words_of(page).replace("हाँ", "")) and 'lang="en"' in page


def test_a_danger_in_english_is_alerted_at_once(phone, db, sarvam):
    reply = phone.speak("The railing on the third floor is broken", NOTE, topic="safety", danger=0.95)
    assert say("en-IN", "danger") in reply and len(rows(db, Alert)) == 1 and rows(db, Report) == []
    phone.yes()
    assert [report.danger for report in rows(db, Report)] == [True]


def test_an_english_danger_is_kept_when_the_models_fail(phone, db, sarvam):
    sarvam.fail_on = {"decide"}
    assert say("en-IN", "danger") in phone.speak("Someone has fallen, he is hurt")
    assert len(rows(db, Alert)) == 1


def test_an_unknown_caller_who_speaks_english_is_answered_in_english(stranger):
    reply = stranger.speak("My employee ID is one zero zero one", person(employee_id="1001"), language="en-IN")
    assert "Is that right? Say yes or no." in reply


@pytest.mark.parametrize(
    ("heard", "words", "after"),
    [("en-IN", "ok", "ta-IN"), ("en-IN", "Yes yes", "ta-IN"), ("en-IN", "I need two days off", "en-IN"), ("hi-IN", "हाँ", "hi-IN"), (None, "", "hi-IN")],
)
def test_a_word_of_english_does_not_change_the_language(heard, words, after):
    assert spoken_now(heard, words, "ta-IN") == after


def test_the_ready_sentences_are_there_in_english():
    ready = WithSamples(None)
    for key, saying in SAYINGS.items():
        assert saying["words"]["en-IN"] == saying["english"], key
    answers = ready.decide({"worker_said": SAYINGS["danger"]["english"]}, {"danger": {}, "wages": {}})
    assert answers == {"danger": 1.0, "wages": 0.0}


def test_one_hour_is_not_one_hours():
    assert [say_overtime("en-IN", minutes) for minutes in (0, 60, 61, 120)] == [
        "no overtime", "overtime 1 hour", "overtime 1 hour 1 minute", "overtime 2 hours"
    ]


def test_no_english_line_holds_another_script():
    assert all(line.isascii() for line in LANGUAGES["en-IN"]["say"].values())
