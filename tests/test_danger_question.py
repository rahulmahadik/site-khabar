"""One short question before the red alarm, and no danger is ever dropped."""

from datetime import timedelta

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, say, ways
from app.models import Alert, Call, Report, Review, Worker, utc_now
from app.watch import look
from tests.conftest import BEARER, FRIDAY, OTHER_PHONE, RAMESH
from tests.test_hooks import RESULT, send

RAILING = "तीसरी मंज़िल की रेलिंग टूटी है, कोई गिर सकता है"
HINDI = "hi-IN"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


@pytest.fixture
def danger(tell):
    def use(words=RAILING, **more):
        return tell(words, danger=0.97, safety=0.95, **more)

    return use


def screen(client):
    return client.get("/live").text


def test_a_real_danger_with_a_yes(client, danger, tell, phones, db):
    asked = danger()
    assert asked["status"] == "confirm" and asked["say"] == say(HINDI, "ask_danger", said=RAILING)
    [alert] = rows(db, Alert)
    assert alert.state == "asking" and phones.calls == [] and rows(db, Report) == []
    assert "Being checked with the worker" in screen(client) and "data-loud" not in screen(client)
    assert "New danger report" not in screen(client)
    assert tell("हाँ, भेज दो")["say"].startswith(say(HINDI, "danger"))
    [alert], [report] = rows(db, Alert), rows(db, Report)
    assert alert.state == "live" and len(phones.calls) == 1
    assert (report.topic, report.danger, report.said) == ("safety", True, RAILING)
    assert "New danger report" in screen(client) and "data-loud" in screen(client)


def test_the_yes_also_comes_with_the_confirm_tool_and_counts_once(danger, tool, phones, db):
    asked = danger()
    for _ in range(2):
        assert tool("confirm", draft_id=asked["draft_id"], answer="yes")["status"] == "saved"
    assert len(rows(db, Report)) == 1 and len(phones.calls) == 1


@pytest.mark.parametrize("words", ["नहीं", "गलती से बोल दिया"])
def test_a_no_takes_it_back_and_it_stays_in_the_log(client, danger, tell, phones, db, words):
    danger()
    assert tell(words)["say"].startswith(say(HINDI, "danger_taken_back"))
    [alert] = rows(db, Alert)
    assert alert.state == "taken_back" and phones.calls == [] and rows(db, Report) == []
    assert "data-danger=" not in screen(client)
    page = client.get("/issues").text
    assert "Taken back by the worker" in page and RAILING in page


def test_an_unclear_answer_is_asked_once_more_and_then_left_to_the_manager(client, danger, tell, phones, db):
    first = danger()["say"]
    second = tell("हम्म")["say"]
    assert second == say(HINDI, "ask_danger_again", said=RAILING) != first
    assert tell("घर्र")["say"].startswith(say(HINDI, "danger_not_confirmed"))
    assert rows(db, Alert)[0].state == "unconfirmed" and phones.calls == [] and rows(db, Report) == []
    today = client.get("/").text
    assert "Could not be confirmed, please check now" in today and RAILING in today
    assert f"tel:{RAMESH}" in today and "data-loud" not in screen(client)


@pytest.mark.parametrize("over", [False, True])
def test_a_late_yes_still_sends_the_alert(client, danger, tell, tool, phones, db, over):
    asked = danger(interaction=RESULT["interaction_id"])
    for _ in range(2):
        tool("confirm", interaction=RESULT["interaction_id"], draft_id=asked["draft_id"])
    assert [alert.state for alert in rows(db, Alert)] == ["unconfirmed"]
    if over:
        send(client)
    late = {"interaction": RESULT["interaction_id"], "draft_id": asked["draft_id"]}
    assert tool("confirm", answer="no", **late)["say"] == say(HINDI, "danger_not_confirmed") and phones.calls == []
    for _ in range(2):
        heard = tool("confirm", answer="yes", **late)
        assert (heard["status"], heard["say"]) == ("saved", say(HINDI, "danger"))
    assert [alert.state for alert in rows(db, Alert)] == ["live"]
    assert len(rows(db, Report)) == 1 and len(phones.calls) == 1


def test_silence_on_the_browser_line(call, db):
    phone = call()
    phone.speak(RAILING, danger=0.97, safety=0.95)
    assert "क्या यह ख़तरा अभी है" in phone.speak("")
    phone.speak("")
    assert rows(db, Alert)[0].state == "unconfirmed"


def test_a_call_that_ends_right_after_the_danger(client, danger, phones, db):
    danger()
    send(client, interaction_id="20261225/abc-10:00:00")
    assert rows(db, Alert)[0].state == "unconfirmed" and phones.calls == []
    assert "Could not be confirmed" in client.get("/").text


def test_without_any_word_from_the_phone_line_it_is_left_to_the_manager_after_a_minute(client, danger, db):
    danger()
    look(client.app.state, 1)
    [alert] = rows(db, Alert)
    assert alert.state == "asking"
    alert.moved_at = utc_now() - timedelta(minutes=2)
    db.add(alert)
    db.commit()
    look(client.app.state, 1)
    assert rows(db, Alert)[0].state == "unconfirmed"


@pytest.mark.parametrize("words", [
    "कल रेलिंग टूटी थी, अब ठीक हो गई", "कोई ख़तरा नहीं है", "ख़तरा हो तो किसको बताना है?", "मज़ाक कर रहा था, कुछ नहीं हुआ",
])
def test_a_story_a_joke_or_a_question_is_no_danger(tell, phones, db, words):
    """The model scores these low, and no single word may start an alarm while the model can be reached."""
    tell(words, danger=0.1, asks=0.9)
    assert rows(db, Alert) == [] and phones.calls == []


OVER, SAFE, STANDS_STILL = ({"now": {key: 0.95}} for key in ("over", "safe", "out_of_order"))


def test_a_danger_that_is_over_is_told_to_the_manager_without_an_alarm(tell, db):
    told = tell("कल रेलिंग टूटी थी, अब ठीक हो गई", safety=0.9, danger=0.05, **OVER)
    assert told["status"] == "done" and rows(db, Alert) == []
    assert [note["topic"] for note in rows(db, Call)[-1].noted] == ["message"]


def test_a_machine_that_stands_still_is_news_about_the_work(tell, db):
    record = {"summary": "मिक्सर ख़राब है", "summary_en": "The mixer is not working", "blocked": True, "finished_task": False}
    tell("मिक्सर मशीन ख़राब है, काम रुका है", record, safety=0.9, danger=0.05, **STANDS_STILL)
    [note] = rows(db, Call)[-1].noted
    assert note["topic"] == "work_update" and note["fields"]["blocked"] and rows(db, Alert) == []


def test_no_danger_and_all_is_well_is_nothing_to_note(tell, db):
    told = tell("कोई ख़तरा नहीं है, सब ठीक है", safety=0.7, danger=0.02, **SAFE)
    assert told["say"] == f"ठीक है, {ways('hi-IN', 'more')[0]}" and rows(db, Call)[-1].noted == [] and rows(db, Alert) == []


def test_a_complaint_that_only_sounds_safe_is_noted(tell, db):
    """No danger is not the same as nothing to say."""
    told = tell("ठेकेदार गाली देता है", {"title_en": "Abuse", "summary_en": "The contractor is abusive.", "read_back": "ठेकेदार गाली देता है"}, danger=0.06, parts=[("wish", "ठेकेदार गाली देता है")], now={"safe": 0.51, "over": 0.45})
    assert told["status"] == "done" and [note["topic"] for note in rows(db, Call)[-1].noted] == ["wish"]


def test_a_danger_that_only_one_of_the_two_questions_hears_is_asked_about(tell, db):
    asked = tell("रेलिंग ठीक की थी पर फिर टूट गई", danger=0.33, now={"now": 0.8})
    assert asked["status"] == "confirm" and rows(db, Alert)[0].state == "asking"


def test_what_is_between_is_asked_about(tell, db):
    assert tell("रेलिंग हिल रही है शायद", safety=0.9, danger=0.3, now={"over": 0.9})["status"] == "confirm"


def test_the_words_of_the_yes_are_no_part_of_the_danger(danger, tell, db):
    danger()
    tell("हाँ, जल्दी भेजो", answer={"yes": 0.97}, more=0.03)
    assert rows(db, Alert)[0].said == RAILING


def test_more_about_the_danger_is_kept_with_it(danger, tell, db):
    danger()
    tell("हाँ, सीढ़ी के पास", answer={"yes": 0.92}, more=0.6)
    assert rows(db, Alert)[0].said == f"{RAILING} / हाँ, सीढ़ी के पास"


def test_a_question_back_is_no_yes(danger, tell, db):
    danger()
    tell("ख़तरा हो तो किसको बताना है?", answer={"yes": 0.28, "unclear": 0.72})
    assert rows(db, Alert)[0].state == "asking"


def test_a_person_who_is_hurt_is_shown_more_strongly(client, danger, tell, phones, db):
    asked = danger("राजू छत से गिर गया, पैर टूट गया", hurt=0.95)
    assert asked["say"].startswith(f"{say(HINDI, 'call_112')} {say(HINDI, 'safe_place')}")
    live = screen(client)
    assert "Possible accident, being checked" in live and "data-loud" in live and "New danger report" not in live
    assert rows(db, Alert)[0].state == "asking" and phones.calls == []
    tell("हाँ")
    assert rows(db, Alert)[0].state == "live" and len(phones.calls) == 1


def test_an_answer_can_tell_that_someone_is_hurt(danger, tell, db):
    danger()
    tell("हाँ, राजू को लग गई है", answer={"yes": 0.97}, hurt=0.95)
    [alert] = rows(db, Alert)
    assert alert.hurt and alert.state == "live"


@pytest.mark.parametrize("language", LANGUAGES)
def test_an_accident_says_once_to_call_112_and_claims_no_help(danger, tell, db, language):
    worker = db.get(Worker, 1)
    worker.language = language
    db.add(worker)
    db.commit()
    asked = danger("xx yy zz", hurt=0.95)["say"]
    assert asked.startswith(say(language, "call_112")) and "1 1 2" in asked
    assert "1 1 2" not in tell("हाँ")["say"]


def test_112_is_said_as_soon_as_it_is_known_that_someone_is_hurt(danger, tell):
    assert "1 1 2" not in danger()["say"]
    assert tell("हाँ, राजू को लग गई है", answer={"yes": 0.97}, hurt=0.95)["say"].startswith(say(HINDI, "call_112"))


def test_a_stranger_who_tells_of_an_accident_hears_112_first(tell):
    told = tell("एक आदमी छत से गिर गया", danger=0.97, safety=0.95, hurt=0.95, phone=OTHER_PHONE)["say"]
    assert told.startswith(say(HINDI, "call_112"))


def test_two_workers_who_tell_of_one_danger_are_joined(client, danger, tell, tool, sarvam, phones, db):
    second = db.get(Worker, 2)
    danger()
    tell("हाँ")
    sarvam.same = {"1": 0.95}
    danger("ऊपर की रेलिंग टूट गई है", phone=second.phone, interaction="second")
    assert len(rows(db, Alert)) == 2
    page = client.get("/").text
    assert "2 people said it" in page and page.count("Mark as handled") == 1
    tell("हाँ", phone=second.phone, interaction="second")
    assert len(phones.calls) == 1
    client.post("/issues/alerts/1", data={"decision": "handled"})
    assert all(alert.handled_at for alert in rows(db, Alert)) and "2 people said it" not in client.get("/").text


def test_the_first_taking_it_back_does_not_take_back_the_second(danger, tell, sarvam, db):
    second = db.get(Worker, 2)
    danger()
    sarvam.same = {"1": 0.95}
    danger("ऊपर की रेलिंग टूट गई है", phone=second.phone, interaction="second")
    tell("नहीं")
    tell("हाँ", phone=second.phone, interaction="second")
    assert [alert.state for alert in rows(db, Alert)] == ["taken_back", "live"]


def test_noise_starts_nothing(tell, phones, db):
    tell("घर्र खर्र")
    assert rows(db, Alert) == [] and phones.calls == []


def test_a_stranger_is_not_asked_and_waits_for_a_person(client, danger, phones, db):
    asked = danger(phone=OTHER_PHONE, interaction="stranger")
    assert asked["say"].startswith(say(HINDI, "danger_to_check"))
    assert rows(db, Alert)[0].state == "to_confirm" and phones.calls == []
    assert "data-danger=" not in screen(client) and "Danger to confirm" in client.get("/review").text


def test_one_press_closes_a_false_alarm_and_it_is_counted(client, danger, tell, db):
    danger()
    tell("हाँ")
    [alert] = rows(db, Alert)
    alert.created_at = FRIDAY
    db.commit()
    client.post("/issues/alerts/1", data={"decision": "false_alarm"})
    [alert], [report] = rows(db, Alert), rows(db, Report)
    assert alert.state == "false_alarm" and alert.handled_at and report.status == "cancelled"
    assert "data-danger=" not in screen(client) and "False alarm" in client.get("/issues").text
    assert "Danger alarms: 1. False: 1." in client.get("/print/week?day=2026-12-25").text
    client.post("/undo")
    [alert], [report] = rows(db, Alert), rows(db, Report)
    assert alert.state == "live" and alert.handled_at is None and report.status == "open"


def test_the_manager_can_confirm_what_the_worker_did_not(client, danger, tell, phones, db):
    danger()
    tell("हम्म")
    tell("हम्म")
    client.post("/issues/alerts/1", data={"decision": "real"})
    [alert] = rows(db, Alert)
    assert alert.state == "live" and alert.decided_by and len(rows(db, Report)) == 1 and len(phones.calls) == 1


def test_a_danger_word_is_asked_about_when_no_model_answers(client, sarvam, tell, db):
    sarvam.fail_on = {"decide", "extract", "split"}
    asked = tell("आग लग गई है")
    assert asked["status"] == "confirm" and "आग लग गई है" in asked["say"]
    assert "Possible accident" in screen(client)
    tell("हाँ")
    assert rows(db, Alert)[0].state == "live" and len(rows(db, Report)) == 1


def test_what_was_told_in_the_same_breath_comes_after_the_answer(danger, tell, db):
    advance = {"amount_rupees": 2000, "summary": "दो हज़ार एडवांस", "summary_en": "Advance of 2000"}
    parts = [("safety", RAILING), ("advance", "2000 एडवांस चाहिए")]
    asked = danger(f"{RAILING}, और 2000 एडवांस चाहिए", advance=0.95, parts=parts)
    assert RAILING in asked["say"] and "2000" not in asked["say"]
    after = tell("हाँ", advance)
    assert after["say"].startswith(say(HINDI, "danger")) and "2000" in after["say"]
    assert [note["topic"] for note in rows(db, Call)[0].noted] == ["advance"] and rows(db, Review) == []


HELMET = {"summary": "एक हेलमेट चाहिए", "summary_en": "Needs a helmet", "item": "Helmet", "name_said": "हेलमेट", "count": 1}


@pytest.mark.parametrize("answer, state", [("yes", "live"), ("no", "taken_back")])
def test_one_more_thing_in_the_answer_is_noted_after_it(danger, tell, phones, db, answer, state):
    danger()
    more = "मुझे एक हेलमेट भी चाहिए"
    parts = [("safety", "रेलिंग वाला"), ("tools", more)]
    after = tell(f"रेलिंग वाला, और {more}", HELMET, answer={answer: 0.97}, danger=0.9, tools=0.95, parts=parts)
    assert after["say"].startswith(say(HINDI, "danger" if answer == "yes" else "danger_taken_back")) and "एक हेलमेट चाहिए" in after["say"]
    [alert] = rows(db, Alert)
    assert (alert.state, alert.said) == (state, RAILING) and len(phones.calls) == (answer == "yes")
    [call] = rows(db, Call)
    assert not call.danger and [(note["topic"], note["said"]) for note in call.noted] == [("tools", [more])]


def test_a_long_yes_adds_nothing_else(danger, tell, db):
    danger()
    tell("हाँ, मैनेजर को जल्दी भेजो, काम रुका है", answer={"yes": 0.97}, danger=0.9, wish=0.95, help=0.95, work_update=0.95, safety=0.95)
    [call] = rows(db, Call)
    assert call.noted == call.waiting == [] and not call.danger and len(rows(db, Alert)) == 1


@pytest.mark.parametrize("step", ["split", "extract"])
def test_the_alert_goes_out_also_when_the_rest_of_the_answer_cannot_be_read(danger, tell, sarvam, phones, db, step):
    danger()
    sarvam.fail_on = {step}
    said = "हाँ भेज दो, और मुझे एक हेलमेट भी चाहिए"
    after = tell(said, HELMET, answer={"yes": 0.97}, tools=0.95, parts=[("tools", "मुझे एक हेलमेट भी चाहिए")])
    assert after["say"].startswith(say(HINDI, "danger")) and rows(db, Alert)[0].state == "live" and len(phones.calls) == 1
    [call] = rows(db, Call)
    assert [item["topic"] for item in (*call.noted, *call.waiting)] == ["tools"]
    sarvam.fail_on = set()
    tell("बस, इतना ही", HELMET)
    assert [note["topic"] for note in rows(db, Call)[0].noted] == ["tools"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_question_is_there_in_every_language(tool, db, language):
    worker = db.get(Worker, 1)
    worker.language = language
    db.add(worker)
    db.commit()
    asked = tool("safety", summary="1", danger=True)
    assert asked["status"] == "confirm" and asked["say"] == say(language, "ask_danger", said="1")
    after = tool("confirm", draft_id=asked["draft_id"], answer="no")
    assert after["say"].startswith(say(language, "danger_taken_back"))


def test_no_words_of_a_worker_start_the_calls_to_everyone(client, danger, tell, phones):
    danger("सब जगह आग लगी है, सबको फ़ोन करो", hurt=0.97)
    tell("हाँ")
    look(client.app.state, 0)
    assert [person["phone"] for person in phones.calls] == ["+15550109999"]
    assert client.post("/tools/safety", json={}, headers=BEARER).status_code == 200
