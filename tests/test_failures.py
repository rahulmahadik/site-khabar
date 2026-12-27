"""Calls that drop, silence, noise, and a voice service or an app that does not answer."""

import sqlite3
from contextlib import closing
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, names_a_danger, say
from app.models import Alert, Attendance, Call, Report, Review
from app.watch import look
from tests.conftest import OTHER_PHONE
from tests.test_hooks import send
from tests.test_worker_line import ADVANCE, FULL, HALF, ONLY_OVERTIME


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def test_what_a_dropped_call_told_waits_for_a_person_and_is_not_asked_again(call, db, client):
    call().speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    phone = call()
    assert "2000" not in phone.greeting
    [review] = rows(db, Review)
    assert (review.topic, review.worker_id, rows(db, Report)) == ("advance", 1, [])
    assert "Call ended before the last yes" in client.get("/review").text


def test_a_question_that_was_open_when_the_call_dropped_is_kept_in_their_words(call, db):
    call().speak("एक घंटा ओवरटाइम", ONLY_OVERTIME, topic="attendance")
    call()
    [review] = rows(db, Review)
    assert review.topic == "message" and review.draft["fields"]["summary"] == "एक घंटा ओवरटाइम"


def test_everything_said_before_the_drop_is_kept(call, db):
    material = {"material": "Cement", "name_said": "", "quantity": 2, "unit": "bags", "unit_said": "", "summary": "x", "summary_en": "x"}
    parts = [("attendance", "आधा दिन किया"), ("material", "सीमेंट चाहिए")]
    call().speak("आधा दिन किया, सीमेंट चाहिए", HALF, material, attendance=0.95, material=0.9, parts=parts)
    call()
    assert [review.topic for review in rows(db, Review)] == ["attendance", "material"]


def test_a_call_ends_when_the_same_phone_calls_again(call, db):
    old = call()
    old.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    call()
    old.sarvam.script = {"said": "हाँ", "answer": {"yes": 0.97}}
    assert old.send().status_code == 409
    assert rows(db, Report) == [] and len(rows(db, Review)) == 1


def test_a_dropped_phone_call_is_kept_once(tool, client, db):
    tool("advance", amount_rupees=500)
    send(client, interaction_id="20261225/abc-10:00:00")
    send(client, interaction_id="20261225/abc-10:00:00")
    found = tool("caller", interaction="next")
    assert found["draft_id"] == "" and "500" not in found["greeting"]
    assert [review.topic for review in rows(db, Review)] == ["advance"]


def test_three_silences_end_the_call_and_keep_the_notes(call, db):
    phone = call()
    phone.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    assert say("hi-IN", "not_heard") in phone.speak("")
    assert "2000 रुपये का एडवांस। सब सही है?" in phone.speak("")
    last = phone.speak("")
    assert "सुपरवाइज़र के लिए रख दी हैं" in last and "data-ended" in last
    assert rows(db, Report) == [] and len(rows(db, Review)) == 1


def test_a_word_between_silences_starts_the_count_again(call):
    phone = call()
    phone.speak("")
    phone.speak("हम्म")
    assert "data-ended" not in phone.speak("")


def test_noise_never_saves_and_is_kept_nowhere(call, db):
    phone = call()
    phone.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    for _ in range(3):
        phone.speak("श्श्श")
    call()
    assert rows(db, Report) == []
    assert {review.topic for review in rows(db, Review)} == {"advance"}


@pytest.mark.parametrize("step", ["transcribe", "extract"])
def test_a_failed_step_never_says_saved_or_loses_the_draft(call, db, sarvam, step):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    sarvam.fail_on = {step}
    sarvam.script = {"said": "नहीं, पूरा दिन", "does": {"changes": 0.9}}
    turn_id = str(uuid4())
    failed = phone.send(turn_id)
    assert failed.status_code == 503 and "दर्ज" not in failed.text
    sarvam.fail_on, sarvam.records = set(), [FULL]
    assert "पूरा दिन" in phone.send(turn_id).text
    assert rows(db, Attendance) == []


def test_danger_is_kept_when_the_words_cannot_be_sorted(call, db, sarvam, client):
    phone = call()
    sarvam.script, sarvam.fail_on = {"said": "यहाँ आग लग गई है"}, {"decide"}
    assert "अलर्ट भेज दूँ?" in phone.send().text
    assert "यहाँ आग लग गई है" in client.get("/").text
    sarvam.fail_on = set()
    phone.yes()
    assert rows(db, Alert)[0].state == "live"


def test_danger_shows_even_if_the_call_drops(tool, client, db):
    tool("safety", summary="रेलिंग टूटी है")
    send(client, interaction_id="20261225/abc-10:00:00")
    assert len(rows(db, Alert)) == 1 and rows(db, Report) == []
    assert "रेलिंग टूटी है" in client.get("/").text


@pytest.mark.parametrize(
    "said",
    ["ছাদ থেকে পড়ে গেছে", "અહીં આગ લાગી છે", "ಬೆಂಕಿ ಹತ್ತಿದೆ", "तो वरून पडला", "ନିଆଁ ଲାଗିଛି", "ஒருவர் கீழே விழுந்துவிட்டார்", "ఇక్కడ మంటలు ఉన్నాయి", "There is a Fire here"],
)
def test_danger_words_are_known_in_every_language(said):
    assert names_a_danger(said)
    assert not names_a_danger("आज पूरा दिन काम किया, आगे ईंट चाहिए")


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_agent_always_gets_a_line_to_say(tool, client, monkeypatch, code):
    def broken(*_):
        raise RuntimeError

    monkeypatch.setattr("app.tools.prepare", broken)
    answer = tool("advance", amount_rupees=500, language_name=LANGUAGES[code]["name"])
    assert (answer["status"], answer["say"]) == ("failed", say(code, "try_again"))


def test_a_record_that_cannot_be_saved_leaves_no_words_in_the_log(tool, engine, caplog):
    tool("caller", phone=OTHER_PHONE)
    with closing(sqlite3.connect(engine.url.database)) as busy:
        busy.execute("BEGIN IMMEDIATE")
        answer = tool("safety", phone=OTHER_PHONE, summary="मेरी बेटी बीमार है, रेलिंग टूटी है")
    assert answer["status"] == "failed" and "database is locked" in caplog.text
    assert "बेटी" not in caplog.text and OTHER_PHONE not in caplog.text


def test_a_call_that_was_cut_short_is_marked(call, db, client):
    call().speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    call()
    row = rows(db, Call)[0]
    assert "Ended before the last yes" in client.get("/calls").text
    assert "Advance" in client.get(f"/calls/{row.id}").text


def test_a_call_in_which_nothing_was_said_yet_is_not_over(call, client, db):
    phone = call()
    look(client.app.state, 1)
    waited = rows(db, Call)[0]
    waited.created_at -= timedelta(hours=1)
    db.add(waited)
    db.commit()
    look(client.app.state, 1)
    assert phone.state == "listening" and "2000" in phone.speak("दो हज़ार चाहिए", ADVANCE, topic="advance")
