"""The safety roll-call: are you safe? Nobody counts as safe without a clear yes, and a call for help always counts."""

import re
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.demo import blank_settings
from app.deps import site_now
from app.languages import NAMES, say
from app.main import create_app
from app.models import EmergencyCall, Worker
from app.roll_call import NEEDS_HELP, PLAY, SAFE, WORDS, at_second, judge
from app.samples import SAYINGS, WithSamples
from app.site_words import is_one_of
from tests.conftest import BEARER, FRIDAY, FakeSarvam, Phone, TapSarvam
from tests.test_emergency import ASHA, alert, call_of, crew, later, press, result  # noqa: F401

CLEAR = {"safe": {"safe": 0.95}}
HELP = {"safe": {"needs_help": 0.9}}
WHO = "Asha"


@pytest.fixture
def ringing(client, db, alert):  # noqa: F811
    press(client, alert, "call")
    return call_of(db, WHO)


def tell(client, call, words, **more):
    body = {"emergency_call_id": call.id, "words": words} | more
    response = client.post("/tools/alert-answer", json=body, headers=BEARER)
    assert response.status_code == 200, response.text
    return response.json()


def line(client, path, **body):
    response = client.post(f"/tools/{path}", json={"interaction_id": "back-1"} | body, headers=BEARER)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("language", NAMES)
@pytest.mark.parametrize("answer", [SAFE, NEEDS_HELP])
def test_a_short_clear_answer_needs_no_model(language, answer):
    sarvam = FakeSarvam()
    sarvam.fail_on = {"decide"}
    for words in WORDS[answer][language]:
        assert judge(sarvam, words)[0] == answer, words
    assert sarvam.calls == []


def test_no_word_means_both():
    for lines in WORDS[SAFE].values():
        assert not [words for words in lines if judge(FakeSarvam(), words)[0] != SAFE]


@pytest.mark.parametrize(("found", "answer"), [
    (CLEAR, SAFE),
    ({"safe": {"safe": 0.79}}, ""),
    ({"safe": {"unclear": 0.9}}, ""),
    ({}, ""),
    (HELP, NEEDS_HELP),
    ({"safe": {"safe": 0.45, "needs_help": 0.5}}, NEEDS_HELP),
    (CLEAR | {"hurt": 0.7}, NEEDS_HELP),
])
def test_only_a_sure_yes_is_safe(found, answer):
    sarvam = FakeSarvam()
    sarvam.script = found
    assert judge(sarvam, "एक लंबा जवाब जो सादा नहीं है") == (answer, "")


@pytest.mark.parametrize(("words", "answer"), [
    ("जल्दी आओ मदद चाहिए यहाँ", NEEDS_HELP),
    ("मेरा दोस्त गिर गया है", NEEDS_HELP),
    ("we are stuck in the lift", NEEDS_HELP),
    ("मैं नीचे आ गया हूँ सब लोग साथ में", ""),
])
def test_without_a_model_a_cry_counts_and_a_long_yes_does_not(words, answer):
    sarvam = FakeSarvam()
    sarvam.fail_on = {"decide"}
    assert judge(sarvam, words) == (answer, "")


def test_yes_but_my_friend_is_hurt(client, db, ringing, sarvam):
    sarvam.script = {"safe": {"safe": 0.6, "needs_help": 0.35}, "hurt": 0.95, "floor": {"Second floor": 0.95}}
    said = "हाँ, पर मेरे साथी को चोट लगी है, दूसरी मंज़िल"
    # The agent heard only the yes.
    reply = tell(client, ringing, said, answer="safe")
    assert (reply["status"], reply["say"]) == ("saved", say("hi-IN", "alert_needs_help"))
    call = call_of(db, WHO)
    assert (call.answer, call.said, call.floor) == ("needs_help", said, "Second floor")
    page = client.get("/emergency").text
    people = page.split("Workers</h2>")[1]
    assert said in people and "Second floor" in people
    assert people.index(said) < people.index("Bimal")


def test_a_floor_that_is_only_guessed_is_not_shown(client, db, ringing, sarvam):
    sarvam.script = HELP | {"floor": {"Second floor": 0.6}}
    tell(client, ringing, "यहाँ ऊपर कोई फँसा हुआ है")
    assert call_of(db, WHO).floor == ""


def test_two_answers_from_one_worker(client, db, ringing, sarvam):
    assert tell(client, ringing, "हाँ")["say"] == say("hi-IN", "alert_safe")
    sarvam.script = HELP
    tell(client, ringing, "नहीं रुको, दीवार गिरी है")
    assert call_of(db, WHO).answer == "needs_help"
    # Saying yes afterwards does not take the call for help away.
    assert tell(client, ringing, "हाँ")["say"] == say("hi-IN", "alert_needs_help")
    call = call_of(db, WHO)
    assert (call.answer, call.said) == ("needs_help", "हाँ / नहीं रुको, दीवार गिरी है")


def test_the_agent_alone_can_call_for_help_but_not_say_safe(client, db, ringing, sarvam):
    sarvam.script = {"safe": {"unclear": 0.9}}
    assert tell(client, ringing, "कौन बोल रहा है भाई", answer="safe")["status"] == "ask"
    assert call_of(db, WHO).answer == ""
    tell(client, ringing, "कौन बोल रहा है भाई", answer="needs_help")
    assert call_of(db, WHO).answer == "needs_help"


def test_an_unclear_answer_is_asked_once_more_and_then_left_to_a_person(client, db, ringing, sarvam, monkeypatch):
    sarvam.script = {"safe": {"unclear": 0.9}}
    first = tell(client, ringing, "अरे क्या हुआ है वहाँ")
    assert (first["status"], first["say"]) == ("ask", say("hi-IN", "alert_again"))
    second = tell(client, ringing, "पता नहीं देखता हूँ अभी")
    assert (second["status"], second["say"]) == ("saved", say("hi-IN", "alert_unclear"))
    result(client, ringing, "a1", "connected")
    page = client.get("/emergency").text
    assert "Answer not clear" in page and "अरे क्या हुआ है वहाँ / पता नहीं देखता हूँ अभी" in page
    later(client, 3, monkeypatch)
    assert call_of(db, WHO).sends == 2


def test_silence_is_never_safe(client, db, ringing, phones, monkeypatch):
    assert tell(client, ringing, "")["status"] == "ask"
    result(client, ringing, "a1", "connected")
    assert (call_of(db, WHO).answer, call_of(db, WHO).status) == ("", "answered")
    later(client, 3, monkeypatch)
    assert call_of(db, WHO).sends == 2
    later(client, 30, monkeypatch)
    assert call_of(db, WHO).sends == 2


def test_an_answer_in_another_language_counts_and_is_answered_in_it(client, db, ringing, sarvam):
    sarvam.script = CLEAR
    said = "ஆமாம், நாங்கள் எல்லோரும் வெளியே வந்துவிட்டோம்"
    assert tell(client, ringing, said)["say"] == say("ta-IN", "alert_safe")
    call = call_of(db, WHO)
    assert (call.answer, call.said, call.language) == ("safe", said, "hi-IN")


def broken_off(client, call, *lines):
    body = {
        "attempt_id": str(uuid4()), "status": "connected",
        "interaction_transcript": [{"role": role, "en_text": "x", "indic_text": text} for role, text in lines],
        "webhook_config": {"metadata": {"emergency_call_id": call.id, "proof": call.proof}},
    }
    assert client.post("/hooks/alert-call", json=body).status_code == 200


def test_a_call_that_breaks_off_can_call_for_help(client, db, ringing, sarvam):
    sarvam.script = HELP
    broken_off(client, ringing, ("agent", "क्या आप सुरक्षित हैं?"), ("user", "जल्दी आओ, पैर फँसा है"))
    call = call_of(db, WHO)
    assert (call.answer, call.said) == ("needs_help", "जल्दी आओ, पैर फँसा है")


def test_a_call_that_breaks_off_never_makes_anyone_safe(client, db, ringing, monkeypatch):
    broken_off(client, ringing, ("user", "हाँ"))
    call = call_of(db, WHO)
    assert (call.answer, call.said) == ("", "हाँ")
    assert "Answer not clear" in client.get("/emergency").text
    later(client, 3, monkeypatch)
    assert call_of(db, WHO).sends == 2


@pytest.mark.parametrize("odd", ["text", [1, None], [{"role": "user"}], {"a": 1}, [{"role": "user", "indic_text": 5}]])
def test_a_transcript_in_another_shape_does_not_cost_the_result(client, db, ringing, odd):
    body = {
        "attempt_id": "odd", "status": "connected", "interaction_transcript": odd,
        "webhook_config": {"metadata": {"emergency_call_id": ringing.id, "proof": ringing.proof}},
    }
    assert client.post("/hooks/alert-call", json=body).status_code == 200
    call = call_of(db, WHO)
    assert (call.status, call.answer) == ("answered", "")


def missed_the_call(client, db):
    result(client, call_of(db, WHO), "a1", "no_answer")
    return ASHA


def test_who_missed_the_call_rings_back_and_answers(client, db, ringing, sarvam):
    phone = missed_the_call(client, db)
    start = line(client, "caller", phone=phone)
    assert start["greeting"] == say("hi-IN", "alert_on_site", alert="[hi-IN] Leave building B now")
    assert not start["draft_id"]
    # A yes sent as the answer to a question of the app is asked for in words.
    assert line(client, "confirm", answer="yes", draft_id="x")["say"] == say("hi-IN", "alert_again")
    assert line(client, "request")["say"] == say("hi-IN", "alert_again")
    assert not call_of(db, WHO).answer
    reply = line(client, "request", words="हाँ")
    assert reply["say"].startswith(say("hi-IN", "alert_safe")) and reply["status"] == "done"
    call = call_of(db, WHO)
    assert (call.answer, call.said, call.rang_back) == ("safe", "हाँ", "back-1")
    assert "Rang back" in client.get("/emergency").text
    # The next call is an ordinary one.
    again = client.post("/tools/caller", json={"interaction_id": "back-2", "phone": phone}, headers=BEARER).json()
    assert say("hi-IN", "ask_topic") in again["greeting"]


def test_someone_hurt_told_after_the_yes_takes_the_safe_back(client, db, ringing, sarvam):
    line(client, "caller", phone=missed_the_call(client, db))
    line(client, "request", words="हाँ")
    assert call_of(db, WHO).answer == "safe"
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    said = "हाँ पर मेरे साथी को चोट लगी है"
    line(client, "request", words=said)
    call = call_of(db, WHO)
    assert (call.answer, call.said) == ("needs_help", f"हाँ / {said}")


def test_a_danger_without_anyone_hurt_leaves_the_safe(client, db, ringing, sarvam):
    line(client, "caller", phone=missed_the_call(client, db))
    line(client, "request", words="हाँ")
    sarvam.script = {"danger": 0.95}
    line(client, "request", words="चौथी मंज़िल की रेलिंग ढीली है")
    assert call_of(db, WHO).answer == "safe"


def test_a_danger_told_while_ringing_back_is_a_call_for_help(client, db, ringing, sarvam):
    line(client, "caller", phone=missed_the_call(client, db))
    line(client, "safety", summary="मेरा साथी दबा हुआ है", danger=True, hurt=True)
    call = call_of(db, WHO)
    assert (call.answer, call.said, call.rang_back) == ("needs_help", "मेरा साथी दबा हुआ है", "back-1")


def test_another_phone_is_not_asked(client, db, ringing):
    """Not even with the ID of the worker who missed the call."""
    missed_the_call(client, db)
    asha = db.get(Worker, ringing.worker_id)
    asha.number = 1077
    db.commit()
    asked = [say("hi-IN", "alert_on_site", alert="[hi-IN] Leave building B now"), say("hi-IN", "alert_again")]
    heard = [line(client, "caller", phone="+15550107777")["greeting"], line(client, "identity", employee_id="1077")["say"]]
    heard.append(line(client, "request", words="हाँ")["say"])
    assert not [words for words in heard for question in asked if question in words]
    assert not call_of(db, WHO).answer


def test_after_the_alert_the_line_is_ordinary_again(client, db, alert, ringing):  # noqa: F811
    phone = missed_the_call(client, db)
    press(client, alert, "end")
    assert say("hi-IN", "ask_topic") in line(client, "caller", phone=phone)["greeting"]


def test_the_browser_line_asks_too_and_silence_changes_nothing(client, db, ringing, sarvam):
    worker = Phone(client, sarvam, ringing.worker_id)
    assert say("hi-IN", "alert_again") in worker.greeting
    assert say("hi-IN", "alert_again") in worker.speak("")
    worker.speak("")
    assert worker.state == "ended"
    assert not call_of(db, WHO).answer


@pytest.fixture
def demo(engine, phones):
    app = create_app(blank_settings(), engine=engine, sarvam=WithSamples(TapSarvam()), outbound=phones, demo=True)
    app.dependency_overrides[site_now] = lambda: FRIDAY
    with TestClient(app) as visitor:
        yield visitor
    assert phones.calls == []


def start_in(demo):
    demo.get("/today")
    page = demo.post("/emergency", data={"text": "Leave", "language": "en-IN"}).text
    demo.post(re.search(r'action="(/emergency/[^"]+/call)"', page)[1])


def board(demo, seconds):
    demo.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(seconds=seconds)
    demo.get("/emergency")
    with Session(demo.app.state.engine) as session:
        return {call.language: call for call in session.exec(select(EmergencyCall))}


def test_the_demo_board_fills_by_itself(demo):
    start_in(demo)
    calls = board(demo, 0)
    assert calls and {call.status for call in calls.values()} == {"waiting"}
    assert board(demo, 4)["bn-IN"].status == "calling"
    assert board(demo, 9)["bn-IN"].answer == "safe"
    calls = board(demo, 60)
    assert (calls["hi-IN"].status, calls["hi-IN"].sends, calls["hi-IN"].answer) == ("no_answer", 2, "")
    page = demo.get("/emergency").text
    assert PLAY["bn-IN"]["english"] in page and PLAY["bn-IN"]["said"] in page
    assert "Nobody is called" in page and "Answer as" in page


@pytest.mark.parametrize(("key", "answer"), [("safe", "safe"), ("friend_hurt", "needs_help"), ("need_help", "needs_help")])
def test_a_visitor_plays_one_worker(demo, key, answer):
    start_in(demo)
    board(demo, 20)
    page = demo.get("/try?language=hi-IN").text
    said = SAYINGS[key]["words"]["hi-IN"]
    assert said in page and "are you safe?" in page
    call_id = re.search(r'name="call_id" value="([^"]+)"', page)[1]
    page = demo.post("/try", data={"call_id": call_id, "words": said}).text
    assert say("hi-IN", f"alert_{answer}") in page and 'href="/emergency"' in page
    assert f"Roll-call: {answer.replace('_', ' ')}" in page
    # The sample calls go on and leave the visitor's answer alone.
    call = board(demo, 60)["hi-IN"]
    assert (call.answer, call.said, call.rang_back) == (answer, said, call_id)
    assert call.floor == ("Second floor" if key == "friend_hurt" else "")


def test_every_language_has_a_made_up_call_that_ends():
    assert set(PLAY) == set(NAMES)
    for part in PLAY.values():
        last = at_second(part, 45)
        assert last["status"] in ("answered", "no_answer") and last["sends"] <= 2
    assert not is_one_of("", {"x"})
