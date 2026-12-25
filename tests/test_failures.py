"""Calls that drop, silence, noise, and a voice service or an app that does not answer."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlmodel import select

from app.deps import site_now
from app.languages import LANGUAGES, names_a_danger, say
from app.models import Alert, Attendance, Call, Report, Review
from tests.conftest import BEARER, FRIDAY, PASSWORD, person, sign_in_as
from tests.test_hooks import RESULT, deliver
from tests.test_worker_line import ADVANCE, FULL, HALF, NOTE, ONLY_OVERTIME

RAMESH = "+910000000001"
AGAIN = "पिछली बार यह बात पूरी नहीं हुई थी"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


@pytest.fixture
def tool(client):
    def use(path, /, interaction=RESULT["interaction_id"], phone=RAMESH, **fields):
        body = {"interaction_id": interaction, "phone": phone, **fields}
        return client.post(f"/tools/{path}", json=body, headers=BEARER).json()

    return use


def later(client, **more):
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(**more)
    sign_in_as(client, PASSWORD)


def test_a_half_done_report_is_offered_on_the_next_call(call, db):
    call().speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    phone = call()
    assert AGAIN in phone.greeting and "2000 रुपये एडवांस" in phone.greeting
    assert rows(db, Report) == []
    phone.yes()
    assert len(rows(db, Report)) == 1
    assert AGAIN not in call().greeting


def test_a_no_to_the_offer_drops_it(call, db):
    call().speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    assert "दर्ज नहीं किया" in call().no()
    assert AGAIN not in call().greeting
    assert rows(db, Report) == []


def test_a_missing_detail_is_asked_for_again(call, db):
    call().speak("एक घंटा ओवरटाइम", ONLY_OVERTIME, topic="attendance")
    phone = call()
    assert AGAIN in phone.greeting and "आधा दिन?" in phone.greeting
    phone.speak("पूरा", {**FULL, "overtime_hours": 1, "overtime_minutes": 0})
    assert phone.sarvam.said_to_extract == "एक घंटा ओवरटाइम\nपूरा"
    phone.yes()
    assert rows(db, Attendance)[0].overtime_minutes == 60


def test_the_second_thing_said_before_the_drop_is_not_lost(call, db):
    call().speak("आधा दिन किया, हेलमेट चाहिए", HALF, attendance=0.95, material=0.9)
    phone = call()
    phone.sarvam.records = []
    material = {"material": "Cement", "quantity": 2, "unit": "bags", "summary": "x", "summary_en": "x"}
    assert "Cement, 2 bags" in phone.speak("हाँ", material, answer={"yes": 0.97})


def test_the_old_call_cannot_save_what_was_moved(call, db):
    old = call()
    old.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    call().yes()
    old.sarvam.script = {"said": "हाँ", "answer": {"yes": 0.97}}
    assert old.send().status_code == 409
    assert len(rows(db, Report)) == 1


def test_yesterdays_half_done_day_is_offered_as_yesterday(call, db, client):
    call().speak("आधा दिन", HALF, topic="attendance")
    later(client, hours=14)
    phone = call()
    assert "बीते कल, 25 दिसंबर की हाज़िरी: आधा दिन" in phone.greeting
    phone.yes()
    assert rows(db, Attendance) == []
    assert rows(db, Review)[0].draft["fields"]["day"] == "2026-12-25"


@pytest.mark.parametrize(("record", "topic", "days"), [(HALF, "attendance", 2), (ONLY_OVERTIME, "attendance", 1), (ADVANCE, "advance", 8)])
def test_an_offer_that_no_longer_makes_sense_is_not_made(call, client, record, topic, days):
    call().speak("...", record, topic=topic)
    later(client, days=days)
    assert AGAIN not in call().greeting


def test_only_the_same_worker_on_the_same_phone_gets_the_offer(call, db):
    phone = call.by_id(7)
    phone.speak("107", person(employee_id="107"))
    phone.yes()
    phone.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    assert "2000" not in call().greeting
    other = call.by_id(5)
    assert "2000" not in other.greeting
    other.speak("105", person(employee_id="105"))
    assert "2000" not in other.yes()
    again = call.by_id(7)
    again.speak("107", person(employee_id="107"))
    assert "2000 रुपये एडवांस" in again.yes()


def test_a_dropped_phone_call_is_offered_by_the_agent(tool, client, db):
    first = tool("advance", amount_rupees=500)
    deliver(client)
    found = tool("caller", interaction="next")
    assert found == tool("caller", interaction="next")
    assert found["draft_id"] == first["draft_id"] and "500 रुपये एडवांस" in found["greeting"]
    saved = tool("confirm", interaction="next", draft_id=found["draft_id"], answer="yes")
    assert saved == tool("confirm", interaction="next", draft_id=found["draft_id"], answer="yes")
    assert saved["status"] == "saved" and len(rows(db, Report)) == 1


def test_the_agent_gets_the_draft_once_the_caller_is_known(tool, client):
    shared = {"phone": "+910000000005"}
    known = tool("identity", employee_id="107", **shared)
    tool("confirm", draft_id=known["draft_id"], answer="yes", **shared)
    first = tool("advance", amount_rupees=500, **shared)
    known = tool("identity", interaction="next", employee_id="107", **shared)
    saved = tool("confirm", interaction="next", draft_id=known["draft_id"], answer="yes", **shared)
    assert saved["next_draft_id"] == first["draft_id"] and "500 रुपये" in saved["say"]


def test_three_silences_end_the_call_and_keep_the_draft(call, db):
    phone = call()
    phone.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    for _ in range(2):
        assert "आवाज़ नहीं आई" in phone.speak("")
    last = phone.speak("")
    assert "अभी दर्ज नहीं है" in last and "data-ended" in last
    assert rows(db, Report) == []
    assert "2000 रुपये एडवांस" in call().greeting


def test_a_word_between_silences_starts_the_count_again(call):
    phone = call()
    phone.speak("")
    phone.speak("")
    phone.speak("हम्म")
    assert "data-ended" not in phone.speak("")


def test_noise_never_saves_and_the_report_is_offered_later(call, db):
    phone = call()
    phone.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    for _ in range(3):
        reply = phone.speak("श्श्श")
    assert "दर्ज नहीं किया" in reply and rows(db, Report) == []
    assert "2000 रुपये एडवांस" in call().greeting


@pytest.mark.parametrize("step", ["transcribe", "decide", "extract"])
def test_a_failed_step_never_says_saved_or_loses_the_draft(call, db, sarvam, step):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    sarvam.fail_on = {step}
    sarvam.script = {"said": "नहीं, पूरा दिन", "answer": {"change": 0.9}}
    turn_id = str(uuid4())
    failed = phone.send(turn_id)
    assert failed.status_code == 503 and "दर्ज" not in failed.text
    sarvam.fail_on, sarvam.records = set(), [FULL]
    assert "पूरा दिन" in phone.send(turn_id).text
    assert rows(db, Attendance) == []


def test_danger_is_kept_when_the_words_cannot_be_sorted(call, db, sarvam, client):
    phone = call()
    sarvam.script, sarvam.fail_on = {"said": "यहाँ आग लग गई है"}, {"decide"}
    assert "साइट कंसोल पर दर्ज" in phone.send().text
    assert "यहाँ आग लग गई है" in client.get("/").text
    sarvam.fail_on = set()
    assert "आपने बताया" in phone.speak("जल्दी आओ", NOTE)


def test_danger_shows_even_if_the_call_drops(tool, client, db):
    tool("safety", summary="रेलिंग टूटी है")
    deliver(client)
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


def test_a_call_that_was_cut_short_is_marked(call, db, client):
    call().speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    [row] = rows(db, Call)
    assert "Advance not confirmed" in client.get("/calls").text
    assert "Advance was read back but never confirmed" in client.get(f"/calls/{row.id}").text
