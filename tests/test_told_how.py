"""The console says truthfully how something was told: spoken, typed, or a ready sentence that was tapped."""

from uuid import uuid4

import pytest

from app import rules
from app.hindi import phrase
from app.models import Attendance, Call, Change, Report, Review, utc_now
from app.noting import end_call
from app.samples import SAYINGS, WithSamples
from tests.test_corrections import FULL, HALF, rows

HI = "hi-IN"
DAY = "/attendance/1/edit?day=2026-12-25"
IN_FULL = {"attendance": 0.95}


def words(key):
    return SAYINGS[key]["words"][HI]


@pytest.fixture
def phone(client, sarvam, call):
    client.app.state.demo, client.app.state.sarvam = True, WithSamples(sarvam)
    return call()


@pytest.fixture
def write(phone, client, sarvam):
    """Words from the typing box or from a ready button. The page sends both in the same way."""
    def send(said, record=None, **answers):
        sarvam.ready, sarvam.script, sarvam.records = bool(answers), {"said": "", **answers}, [record] if record else []
        page = client.post(phone.path, data={"turn_id": str(uuid4()), "words": said})
        assert page.status_code == 200, page.text
        sarvam.ready = True
        return page.text

    return send


def end(write):
    write(words("done"))
    write(words("yes"))


def test_a_tapped_sentence_is_a_ready_sentence(write, db, client):
    write(words("leave"))
    write(words("attendance"))
    end(write)
    assert [row.source for row in [*rows(db, Report), *rows(db, Attendance)]] == ["ready", "ready"]
    assert "Ready sentence" in client.get("/requests").text and "Ready sentence" in client.get(DAY).text
    assert "browser voice" not in client.get("/requests").text + client.get(DAY).text


def test_typed_words_are_typed(write, db, client):
    write("आज मैंने पूरा दिन काम किया", FULL, **IN_FULL)
    end(write)
    assert [row.source for row in rows(db, Attendance)] == ["typed"]
    assert ">Typed<" in client.get(DAY).text


def test_spoken_words_came_by_voice(phone, db, client):
    phone.speak("आज पूरा दिन", FULL, topic="attendance")
    phone.yes()
    assert [row.source for row in rows(db, Attendance)] == ["voice"]
    assert "By browser voice" in client.get(DAY).text


def test_each_thing_of_a_call_says_how_it_was_told(phone, write, db):
    phone.speak("आज पूरा दिन", FULL, topic="attendance")
    write(words("leave"))
    end(write)
    assert [row.source for row in [*rows(db, Attendance), *rows(db, Report)]] == ["voice", "ready"]


def test_partly_spoken_and_partly_tapped_was_told_in_the_browser(phone, write, db):
    phone.speak("मुझे एडवांस चाहिए", {"amount_rupees": 0, "summary": "एडवांस चाहिए", "summary_en": "Needs an advance"}, topic="advance")
    assert phone.state == "clarifying"
    write(words("sum_500"))
    end(write)
    assert [(row.amount_paise, row.source) for row in rows(db, Report)] == [(50_000, "browser")]


def test_a_note_that_was_put_right_in_another_way_too(phone, write, db):
    phone.speak("आज पूरा दिन", FULL, topic="attendance")
    write("नहीं, आधा दिन", HALF, does={"changes": 0.95})
    end(write)
    assert [(row.half_days, row.source) for row in rows(db, Attendance)] == [(1, "browser")]


def test_a_danger_says_how_it_was_told(write, db, client):
    write(words("danger"))
    write(words("yes"))
    assert [(row.topic, row.source) for row in rows(db, Report)] == [("safety", "ready")]
    assert "Ready sentence" in client.get("/issues").text


def test_what_waits_for_a_check_keeps_it_too(write, db):
    write(words("leave"))
    end_call(db, rows(db, Call)[0], utc_now())
    db.commit()
    assert [review.source for review in rows(db, Review)] == ["ready"]


def test_a_typed_change_is_not_by_voice(write, phone, db):
    # Without overtime, because a change of the hours waits for the manager.
    phone.speak("आज पूरा दिन", FULL | {"overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}, topic="attendance")
    phone.yes()
    phone.ring()
    write("आज आधा दिन", HALF, **IN_FULL)
    end(write)
    assert [change.who for change in rows(db, Change)] == ["Typed"]


def test_a_call_only_says_where_it_was(write, client):
    write(words("leave"))
    page = client.get("/calls").text
    assert "In the browser" in page and "browser voice" not in page


@pytest.mark.parametrize("source", ["browser", "voice", "ready", "typed"])
def test_it_is_shown_in_hindi_too(source):
    label = rules.SOURCES[source]
    assert phrase(label) and phrase(f"{label}, Ramesh")


def test_the_words_for_all_of_them_are_there_in_hindi():
    assert phrase(SAYINGS["all_of_it"]["label"])
