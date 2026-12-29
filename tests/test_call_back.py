"""The call that tells a worker what the manager answered. Every phone here is a sample, and nothing is ever called."""

import re
from datetime import date, datetime, timedelta
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.call_back import MOST_TRIES
from app.config import SITE_TIMEZONE, Settings
from app.demo import make_demo
from app.deps import site_now
from app.languages import LANGUAGES, NAMES, say
from app.models import Alert, Answer, Attendance, Change, Emergency, Report, Review, Site, Worker
from app.outbound import Outbound
from app.phone_app import from_the_manager
from app.pins import set_pin
from app.samples import SAYINGS
from app.watch import look
from tests.conftest import BEARER, FRIDAY, PASSWORD, PIN, SUPERVISOR, sign_in_as, without_chance

ASHA = "+15550100000"
WORDS = "Come to the office on Monday"
QUESTION = "How much do you need this week?"
SITE = "Neem Tower"


@pytest.fixture(autouse=True)
def on(phones):
    phones.calls_back = True


class Desk:
    """The manager at the console, and one worker who asked for something."""

    def __init__(self, client, db, sarvam, phones, monkeypatch):
        self.client, self.db, self.sarvam, self.phones, self.monkeypatch = client, db, sarvam, phones, monkeypatch
        self.now = FRIDAY

    def asks(self, language="hi-IN", topic="advance", phone=ASHA, agreed=True, number=2001, **fields):
        fields = {"amount_paise": 200_000} if topic == "advance" and not fields else fields
        worker = Worker(name="Asha", number=number, language=language, phone=phone, agreed_to_calls=agreed, verified=True, site_id=1)
        self.db.add(worker)
        self.db.flush()
        report = Report(draft_id=f"r{number}", worker_id=worker.id, topic=topic, routed_to="manager", said="x", compared=True, **fields)
        self.db.add(report)
        self.db.commit()
        self.worker, self.path = worker, f"/answers/report/{report.id}"
        self.report = report.id
        return self

    def decides(self, decision="approved", words=""):
        page = self.client.post(self.path, data={"decision": decision, "words": words})
        assert page.status_code == 200, page.text
        return unescape(page.text)

    def presses(self):
        return self.client.post(f"{self.path}/call", follow_redirects=False)

    @property
    def page(self):
        return unescape(self.client.get(self.path).text)

    @property
    def answer(self):
        self.db.expire_all()
        return self.db.exec(select(Answer).order_by(Answer.id.desc())).first()

    def says(self, words, **script):
        self.sarvam.script = script
        body = {"call_back_id": str(self.answer.id), "language_name": "", "words": words}
        heard = self.client.post("/tools/call-back-answer", json=body, headers=BEARER)
        assert heard.status_code == 200, heard.text
        return heard.json()["status"], heard.json()["say"]

    def ends(self, status, proof=None):
        given = {"call_back_id": self.answer.id, "proof": proof or self.answer.proof}
        body = {"attempt_id": "a", "status": status, "webhook_config": {"url": "x", "metadata": given}}
        return self.client.post("/hooks/call-back", json=body).status_code

    def wait_until(self, then):
        self.now = then
        self.client.app.dependency_overrides[site_now] = lambda: then
        self.monkeypatch.setattr("app.watch.utc_now", lambda: then)
        # A sign-in does not last until the next morning.
        self.client.post("/login", data={"password": PASSWORD})
        look(self.client.app.state, 1)

    def wait(self, minutes):
        self.wait_until(self.now + timedelta(minutes=minutes))

    def rings_the_line(self, interaction, phone=ASHA, **script):
        self.sarvam.script = script
        body = {"interaction_id": interaction, "phone": phone}
        return self.client.post("/tools/caller", json=body, headers=BEARER).json()["greeting"]

    @property
    def rung(self):
        return [call["phone"] for call in self.phones.calls]


@pytest.fixture
def desk(client, db, sarvam, phones, monkeypatch):
    return Desk(client, db, sarvam, phones, monkeypatch)


def on_day(hour, minute=0, day=25):
    return datetime(2026, 12, day, hour, minute, tzinfo=SITE_TIMEZONE)


# Nobody is called without a press


def test_an_answer_alone_calls_nobody(desk):
    page = desk.asks().decides("approved", WORDS)
    desk.wait(1)
    assert desk.phones.calls == []
    assert "Call and tell the worker" in page and WORDS in page and f"[hi-IN] {WORDS}" in page


def test_a_request_without_an_answer_has_no_button_and_no_call(desk):
    assert "Call and tell the worker" not in desk.asks().page
    assert desk.presses().status_code == 409
    assert desk.phones.calls == []


def test_one_press_places_one_call(desk):
    desk.asks().decides("approved")
    for _ in range(3):
        assert desk.presses().status_code == 303
    desk.wait(1)
    assert desk.rung == [ASHA]
    assert "Calling" in desk.page


def test_an_answer_given_on_the_list_can_be_called_too(desk):
    desk.asks()
    desk.client.post(f"/requests/{desk.report}", data={"decision": "approved"})
    assert "Call the worker" in desk.client.get("/requests?show=approved").text
    desk.presses()
    assert desk.rung == [ASHA]


def test_only_the_manager_answers_and_calls(desk):
    desk.asks().decides("approved")
    for password in (SUPERVISOR, PIN):
        sign_in_as(desk.client, password)
        assert desk.client.get(desk.path).status_code == 403
        assert desk.client.post(desk.path, data={"decision": "refused"}).status_code == 403
        assert desk.presses().status_code == 403
    assert desk.phones.calls == []


# What is said


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_first_words_name_the_agent_and_not_the_matter(desk, language):
    desk.asks(language).decides("refused", WORDS)
    desk.presses()
    sent = desk.phones.calls[0]
    assert sent["message"] == say(language, "back_hello", site=SITE, name="Asha")
    assert (sent["language"], sent["results"]) == (NAMES[language], "call-back")
    assert "2000" not in sent["message"] and WORDS not in str(sent)
    assert sent["variables"] == {"emergency_call_id": "", "call_back_id": str(desk.answer.id)}
    assert sent["proof"] == {"call_back_id": desk.answer.id, "proof": desk.answer.proof}


@pytest.mark.parametrize("decision", ["approved", "refused"])
@pytest.mark.parametrize("language", LANGUAGES)
def test_the_answer_is_told_once_in_the_language_of_the_worker(desk, language, decision):
    desk.asks(language).decides(decision, WORDS)
    desk.presses()
    status, line = desk.says("2 0 0 1")
    spoken = WORDS if language == "en-IN" else f"[{language}] {WORDS}"
    reason = say(language, "back_reason", words=spoken)
    assert status == "done" and line.endswith(reason) and "2000" in line
    desk.ends("connected")
    assert desk.answer.status == "told" and "Heard the answer" in desk.page
    greeting = desk.rings_the_line("after")
    assert "2000" not in greeting and WORDS not in greeting


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_question_is_asked_and_the_answer_comes_back_to_the_request(desk, language):
    desk.asks(language).decides("question", QUESTION)
    desk.presses()
    status, line = desk.says("2001")
    assert status == "ask" and QUESTION in line and "2000" in line
    said = SAYINGS["advance"]["words"][language]
    assert desk.says(said) == ("done", say(language, "back_noted"))
    desk.ends("connected")
    assert (desk.answer.status, desk.answer.said) == ("answered", said)
    assert said in desk.page and said in unescape(desk.client.get("/requests").text)
    # The worker's answer decides nothing.
    assert desk.db.get(Report, desk.report).status == "open"
    assert QUESTION not in desk.rings_the_line("after")


def test_the_answer_of_the_worker_is_read_in_the_language_of_the_manager(desk):
    desk.asks("bn-IN").decides("question", QUESTION)
    desk.presses()
    desk.says("2001")
    desk.says("আমার দুই হাজার লাগবে")
    desk.client.get(desk.path)
    page = desk.page
    assert "[en-IN] আমার দুই হাজার লাগবে" in page and "আমার দুই হাজার লাগবে" in page


def test_a_question_is_said_again_once(desk):
    desk.asks().decides("question", QUESTION)
    desk.presses()
    desk.says("7")
    asked = desk.says("2001")
    assert desk.says("फिर से बोलिए", again=0.95) == asked
    assert desk.says("")[0] == "done"
    assert desk.answer.status == "asked" and "Heard the question, no answer yet" in desk.page


def test_an_id_sent_twice_is_not_the_answer(desk):
    desk.asks().decides("question", QUESTION)
    desk.presses()
    asked = desk.says("2001")
    assert desk.says("2 0 0 1") == asked and (desk.answer.status, desk.answer.said) == ("asked", "")
    desk.says("पाँच सौ")
    assert (desk.answer.status, desk.answer.said) == ("answered", "पाँच सौ")


def test_words_that_cannot_be_translated_are_said_as_written(desk):
    desk.sarvam.fail_on = {"translate"}
    assert "could not be translated" in desk.asks("ta-IN").decides("approved", WORDS)
    desk.presses()
    assert WORDS in desk.says("2001")[1]


@pytest.mark.parametrize(
    ("words", "translated", "is_used"),
    [
        ("Come to the office at 9, you get 1,500", "9 बजे ऑफ़िस आना, 1500 मिलेंगे", True),
        ("Come at nine to the second floor", "9 बजे 2री मंज़िल पर आना", True),
        ("Come at 9", "नौ बजे आना", True),
        ("Come at 9.5", "9:30 बजे आना", True),
        ("Come at 9.5", "9:45 बजे आना", False),
        ("Come to the office at 9, you get 1,500", "10 बजे ऑफ़िस आना, 500 मिलेंगे", False),
    ],
)
def test_a_translation_with_another_number_is_not_told(desk, words, translated, is_used):
    desk.monkeypatch.setattr(desk.sarvam, "translate", lambda *_: translated)
    assert ("could not be translated" in desk.asks().decides("approved", words)) != is_used
    desk.presses()
    assert (translated if is_used else words) in desk.says("2001")[1]


def test_a_question_needs_words(desk):
    desk.asks()
    assert desk.client.post(desk.path, data={"decision": "question", "words": "  "}).status_code == 422


# Who picks up


@pytest.mark.parametrize("language", LANGUAGES)
def test_somebody_else_hears_only_that_the_worker_should_call(desk, language):
    desk.asks(language).decides("approved", WORDS)
    desk.presses()
    other = SAYINGS["other_person"]["words"][language]
    assert desk.says(other, other_person=0.95) == ("done", say(language, "back_other", name="Asha"))
    # Also when they guess an ID.
    assert desk.says("2001") == ("done", say(language, "back_other", name="Asha"))
    desk.ends("connected")
    desk.wait(30)
    assert desk.rung == [ASHA] and "Someone else picked up" in desk.page
    assert "2000" in desk.rings_the_line("own") and "2000" not in desk.rings_the_line("own again")


@pytest.mark.parametrize(("topic", "is_enough"), [("material", True), ("tools", True), ("advance", False), ("leave", False), ("wish", False)])
def test_a_yes_is_enough_only_for_material_and_tools(desk, topic, is_enough):
    fields = {"leave": {"leave_from": date(2026, 12, 28), "leave_to": date(2026, 12, 29)}, "advance": {"amount_paise": 200_000}}
    desk.asks(topic=topic, **fields.get(topic, {"item": "Pipe"})).decides("approved", WORDS)
    assert ("after telling their employee ID" in desk.page) != is_enough
    desk.presses()
    assert desk.phones.calls[-1]["message"] == say("hi-IN", "back_name" if is_enough else "back_hello", site=SITE, name="Asha")
    assert (WORDS in desk.says("हाँ, मैं ही हूँ")[1]) == is_enough


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_wrong_id_tells_nothing(desk, language):
    desk.asks(language).decides("approved", WORDS)
    desk.presses()
    assert desk.says("1001") == ("ask", say(language, "back_who", name="Asha"))
    assert desk.says("1001") == ("done", say(language, "back_other", name="Asha"))
    assert desk.answer.status == "not_proven" and desk.answer.told_in_call == ""


@pytest.mark.parametrize("language", LANGUAGES)
def test_with_pins_on_the_pin_is_needed_too(desk, language):
    desk.asks(language)
    set_pin(desk.worker, "4729")
    desk.db.add(desk.worker)
    desk.db.commit()
    desk.db.get(Site, 1).worker_pins = True
    desk.db.commit()
    desk.decides("approved", WORDS)
    desk.presses()
    assert desk.says("2001") == ("ask", say(language, "ask_pin"))
    assert desk.says("1111") == ("ask", say(language, "pin_wrong"))
    status, line = desk.says("4 7 2 9")
    assert status == "done" and "2000" in line
    assert desk.says("4 7 2 9") == (status, line) and desk.answer.said == ""
    assert "4729" not in without_chance(desk.answer.model_dump_json(exclude={"proof"}))


def test_a_wrong_pin_tells_nothing_and_counts(desk):
    desk.asks()
    set_pin(desk.worker, "4729")
    desk.db.get(Site, 1).worker_pins = True
    desk.db.commit()
    desk.decides("approved")
    desk.presses()
    desk.says("2001")
    desk.says("1111")
    assert desk.says("2222") == ("done", say("hi-IN", "back_other", name="Asha"))
    desk.db.expire_all()
    assert desk.db.get(Worker, desk.worker.id).pin_failures == 2


def test_a_danger_said_in_such_a_call_is_not_lost(desk):
    desk.asks().decides("approved")
    desk.presses()
    status, line = desk.says("यहाँ आग लग गई है")
    assert (status, line) == ("done", say("hi-IN", "danger_to_check"))
    assert [alert.said for alert in desk.db.exec(select(Alert))] == ["यहाँ आग लग गई है"]


def test_a_danger_that_only_the_model_knows_is_not_lost(desk):
    desk.asks().decides("approved")
    desk.presses()
    assert desk.says("मज़दूर मचान से लटका हुआ है", danger=0.97, hurt=0.97) == ("done", say("hi-IN", "hurt_to_check"))
    alert = desk.db.exec(select(Alert)).one()
    assert (alert.state, alert.hurt) == ("unconfirmed", True)


# Nobody picks up


@pytest.mark.parametrize("result", ["no_answer", "busy", "failed"])
@pytest.mark.parametrize("language", LANGUAGES)
def test_two_tries_with_a_pause_and_then_it_waits_for_their_call(desk, language, result):
    desk.asks(language).decides("approved", WORDS)
    desk.presses()
    desk.ends(result)
    assert "Will be called once more" in desk.page
    desk.wait(9)
    assert len(desk.rung) == 1
    desk.wait(1)
    assert len(desk.rung) == MOST_TRIES == 2
    desk.ends(result)
    for _ in range(3):
        desk.wait(60)
    assert len(desk.rung) == 2 and desk.answer.status == result
    assert {"no_answer": "No answer", "busy": "Busy", "failed": "Call failed"}[result] in desk.page
    assert "The worker hears it on their next call" in desk.page
    first = desk.rings_the_line("own")
    assert "2000" in first and desk.rings_the_line("own") == first
    assert "2000" not in desk.rings_the_line("later")
    assert "Heard it on their own call" in desk.page


def test_whoever_hangs_up_is_not_called_again(desk):
    desk.asks().decides("approved")
    desk.presses()
    desk.ends("connected")
    desk.wait(60)
    assert len(desk.rung) == 1 and "Hung up before hearing it" in desk.page
    assert "2000" in desk.rings_the_line("own")


def test_a_call_without_a_result_does_not_hold_the_line_for_ever(desk):
    desk.asks().decides("approved")
    desk.presses()
    desk.wait(4)
    assert desk.answer.status == "calling"
    desk.wait(2)
    assert desk.answer.status == "waiting" and len(desk.rung) == 1


def test_a_worker_who_calls_first_is_not_called_any_more(desk):
    desk.asks().decides("approved", WORDS)
    desk.presses()
    desk.ends("no_answer")
    assert WORDS in desk.rings_the_line("own")
    desk.wait(30)
    assert len(desk.rung) == 1 and "Call and tell the worker" not in desk.page


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_question_waits_for_their_own_call_and_is_answered_there(desk, language, tool):
    desk.asks(language).decides("question", QUESTION)
    assert QUESTION in desk.rings_the_line("own")
    said = SAYINGS["advance"]["words"][language]
    desk.sarvam.script = {}
    reply = tool("request", phone=ASHA, interaction="own", words=said)
    assert say(language, "back_noted") in reply["say"]
    assert (desk.answer.status, desk.answer.said) == ("answered", said)


@pytest.mark.parametrize("given", ["yes", "no"])
def test_a_yes_or_no_that_the_agent_sends_on_its_own_answers_the_question(desk, given, tool):
    desk.asks().decides("question", QUESTION)
    desk.rings_the_line("own")
    reply = tool("confirm", phone=ASHA, interaction="own", draft_id="", answer=given)
    assert reply["status"] == "done" and say("hi-IN", "back_noted") in reply["say"]
    assert (desk.answer.status, desk.answer.said) == ("answered", {"yes": "हाँ", "no": "नहीं"}[given])
    assert desk.db.exec(select(Attendance)).all() == []


@pytest.mark.parametrize("fails", [set(), {"decide"}])
def test_a_danger_comes_before_the_question_of_the_manager(desk, fails, tool):
    """Also when no model answers. The question then waits for the next call."""
    desk.asks().decides("question", QUESTION)
    desk.rings_the_line("own")
    desk.sarvam.script, desk.sarvam.fail_on = {"safety": 0.95, "danger": 0.97, "now": {"now": 0.97}}, fails
    reply = tool("request", phone=ASHA, interaction="own", words="आग लग गई है")
    assert say("hi-IN", "back_noted") not in reply["say"] and desk.answer.said == ""
    assert len(desk.db.exec(select(Alert)).all()) == 1
    desk.sarvam.fail_on = set()
    assert QUESTION in desk.rings_the_line("later")


def test_the_same_result_twice_counts_once_and_a_wrong_key_never(desk):
    desk.asks().decides("approved")
    desk.presses()
    assert desk.ends("busy", proof="x" * 32) == 401
    assert desk.answer.status == "calling"
    assert desk.ends("busy") == desk.ends("no_answer") == 200
    assert [one["result"] for one in desk.answer.tries] == ["busy"]


def test_the_key_of_the_first_try_does_not_end_the_second(desk):
    desk.asks().decides("approved")
    desk.presses()
    old = desk.answer.proof
    desk.ends("busy")
    desk.wait(10)
    assert desk.answer.proof != old and desk.ends("busy", proof=old) == 401


# When it is not allowed


@pytest.mark.parametrize("pressed", [on_day(21), on_day(23, 59), on_day(0, 1, 26), on_day(6, 59, 26)])
def test_nobody_is_called_at_night(desk, pressed):
    desk.asks().decides("approved")
    desk.wait_until(pressed)
    desk.presses()
    assert desk.phones.calls == [] and "Will be called after 7 in the morning" in desk.page
    desk.wait_until(on_day(6, 59, 26))
    assert desk.phones.calls == []
    desk.wait_until(on_day(7, 0, 26))
    assert desk.rung == [ASHA]


def test_the_second_try_does_not_fall_into_the_night_either(desk):
    desk.asks().decides("approved")
    desk.wait_until(on_day(20, 55))
    desk.presses()
    desk.ends("busy")
    desk.wait_until(on_day(21, 6))
    assert len(desk.rung) == 1
    desk.wait_until(on_day(7, 0, 26))
    assert len(desk.rung) == 2


@pytest.mark.parametrize(
    ("worker", "why"),
    [({"agreed": False}, "has not agreed to calls"), ({"phone": "+910000000077"}, "sample number")],
)
def test_who_did_not_agree_is_never_called(desk, worker, why):
    desk.asks(**worker).decides("approved")
    assert why in desk.page and "Call and tell the worker" not in desk.page
    assert desk.presses().status_code == 409
    assert desk.phones.calls == []


def test_the_test_list_holds_here_too(desk):
    desk.phones.test_numbers = frozenset({"+15550100005"})
    desk.asks().decides("approved")
    assert "Test mode" in desk.page and desk.presses().status_code == 409
    desk.phones.test_numbers = frozenset({ASHA})
    desk.presses()
    assert desk.rung == [ASHA]


def test_a_consent_taken_back_stops_a_waiting_call(desk):
    desk.asks().decides("approved")
    desk.wait_until(on_day(22))
    desk.presses()
    desk.worker.agreed_to_calls = False
    desk.db.add(desk.worker)
    desk.db.commit()
    desk.wait_until(on_day(7, 0, 26))
    assert desk.phones.calls == [] and desk.answer.status == "no_consent"


def test_calling_back_is_off_unless_it_is_switched_on(desk):
    desk.phones.calls_back = False
    desk.asks().decides("approved")
    assert "Calling back is not set up" in desk.page
    assert desk.presses().status_code == 409
    desk.wait(1)
    assert desk.phones.calls == []


@pytest.mark.parametrize(
    ("calls", "back", "allowed"), [("", "on", False), ("on", "", False), ("on", "off", False), ("on", "yes", False), ("on", "on", True)]
)
def test_both_switches_are_needed(calls, back, allowed):
    settings = Settings(
        _env_file=None, sarvam_voice_agents_api_key="k", voice_agents_org_id="o", voice_agents_workspace_id="w", outbound_app_id="a",
        outbound_app_version="1", outbound_connection_id="c", outbound_number="+15550100009", public_address="https://example.com",
        outbound_calls=calls, **({"call_backs": back} if back else {}),
    )
    assert Outbound(settings).calls_back is allowed


def test_the_daily_limit_counts_every_try(desk):
    desk.phones.most_a_day = 2
    desk.asks().decides("approved")
    desk.presses()
    desk.ends("busy")
    desk.wait(10)
    desk.ends("busy")
    desk.asks(number=2002, phone="+15550100001").decides("approved")
    desk.wait(5)
    desk.presses()
    assert len(desk.rung) == 2 and "limit for today is reached" in desk.page
    desk.wait_until(on_day(8, 0, 26))
    desk.presses()
    assert desk.rung[-1] == "+15550100001"


def test_an_emergency_alert_has_the_line_first(desk):
    desk.asks().decides("approved")
    alert = Emergency(text="Leave", texts={}, state="calling")
    desk.db.add(alert)
    desk.db.commit()
    desk.presses()
    assert desk.phones.calls == []
    alert.state = "stopped"
    desk.db.add(alert)
    desk.db.commit()
    desk.wait(1)
    assert desk.rung == [ASHA]


def test_two_workers_are_called_one_after_the_other(desk):
    desk.asks().decides("approved")
    desk.presses()
    first = desk.answer
    ended = {"call_back_id": first.id, "proof": first.proof}
    desk.asks(number=2002, phone="+15550100001").decides("approved")
    desk.presses()
    assert desk.rung == [ASHA]
    desk.client.post("/hooks/call-back", json={"attempt_id": "a", "status": "connected", "webhook_config": {"metadata": ended}})
    assert desk.rung == [ASHA, "+15550100001"]


def test_a_call_that_could_not_be_sent_can_be_pressed_again(desk):
    desk.phones.broken = True
    desk.asks().decides("approved")
    desk.presses()
    assert "Call not sent" in desk.page and desk.answer.tries == []
    desk.phones.broken = False
    desk.presses()
    assert desk.rung == [ASHA]


# The answer changes


def test_a_changed_decision_stops_the_waiting_call(desk):
    desk.asks().decides("approved", WORDS)
    desk.wait_until(on_day(22))
    desk.presses()
    desk.decides("refused")
    desk.wait_until(on_day(7, 0, 26))
    assert desk.phones.calls == []
    assert [one.status for one in desk.db.exec(select(Answer).order_by(Answer.id))] == ["stopped", ""]
    greeting = desk.rings_the_line("own")
    assert "मंज़ूर नहीं हुआ" in greeting and WORDS not in greeting


def test_a_decision_that_changes_while_it_rings_is_not_told(desk):
    desk.asks().decides("approved")
    desk.presses()
    first = desk.answer.id
    desk.decides("refused")
    body = {"call_back_id": str(first), "words": "2001"}
    heard = desk.client.post("/tools/call-back-answer", json=body, headers=BEARER).json()
    assert (heard["status"], heard["say"]) == ("done", say("hi-IN", "back_changed"))


def test_an_undone_answer_is_not_called(desk):
    desk.asks().decides("approved")
    desk.wait_until(on_day(22))
    desk.presses()
    desk.client.post(f"{desk.path}", data={"decision": "refused"})
    assert desk.client.post("/undo").status_code == 200
    desk.wait_until(on_day(7, 0, 26))
    assert desk.db.get(Report, desk.report).status == "approved"
    assert "नहीं हुआ" not in desk.rings_the_line("own")


def test_what_the_worker_has_heard_stays(desk):
    desk.asks().decides("approved")
    desk.presses()
    desk.says("2001")
    assert desk.client.post(desk.path, data={"decision": "refused"}).status_code == 409


# Every kind of request


@pytest.mark.parametrize(
    ("topic", "fields", "named"),
    [
        ("leave", {"leave_from": date(2026, 12, 28), "leave_to": date(2026, 12, 29)}, "28"),
        ("material", {"item": "Cement", "quantity": "20 bags"}, "Cement"),
        ("tools", {"item": "Helmet", "item_count": 2, "spoken": "दो हेलमेट", "summary": "दो हेलमेट चाहिए"}, "हेलमेट"),
    ],
)
@pytest.mark.parametrize("decision", ["approved", "refused", "question"])
def test_each_request_is_named_in_the_call(desk, topic, fields, named, decision):
    desk.asks(topic=topic, **fields).decides(decision, WORDS)
    desk.presses()
    line = desk.says("2001")[1]
    assert named in line and WORDS in line


@pytest.mark.parametrize("decision", ["approved", "refused"])
def test_a_correction_is_answered_and_told(desk, decision):
    desk.asks()
    draft = {"id": "held", "topic": "attendance", "said": ["x"], "danger": False,
             "fields": {"day": FRIDAY.date().isoformat(), "half_days": 1, "overtime_minutes": 0}}
    desk.db.add(Review(id=9, draft_id="held", topic="attendance", draft=draft, worker_id=desk.worker.id, phone=ASHA, source="phone"))
    desk.db.commit()
    desk.path = "/answers/review/9"
    desk.decides(decision, WORDS)
    desk.presses()
    line = desk.says("2001")[1]
    start = say("hi-IN", f"checked_{decision}", about="@").split("@")[0]
    assert line.startswith(start) and WORDS in line
    marked = desk.db.exec(select(Attendance).where(Attendance.worker_id == desk.worker.id)).all()
    assert len(marked) == (decision == "approved")


def test_every_step_is_in_the_change_log(desk):
    desk.asks().decides("approved", WORDS)
    desk.presses()
    desk.ends("no_answer")
    desk.wait(10)
    desk.says("2001")
    desk.ends("connected")
    log = " | ".join(desk.db.exec(select(Change.what).order_by(Change.id)))
    for part in ("Approved Asha", "Asked the voice agent to call Asha", "Called Asha", "nobody picked up", "they heard the answer"):
        assert part in log, part
    assert log.count("Called Asha") == 2 and ASHA not in log


# In the app


@pytest.fixture
def boss(client):
    app = TestClient(client.app)
    token = app.post("/api/session", json={"password": PASSWORD}).json()["token"]
    app.headers["Authorization"] = f"Bearer {token}"
    return app


def test_the_app_answers_and_calls_in_two_steps(desk, boss):
    desk.asks()
    path = f"/api/requests/{desk.report}"
    assert boss.get(path).json()["answer"] is None
    assert boss.post(path, json={"decision": "question", "words": ""}).status_code == 422
    assert boss.post(path, json={"decision": "question", "words": QUESTION}).json() == {"ok": True, "changed": True}
    answer = boss.get(path).json()["answer"]
    assert answer["can_call"] and QUESTION in answer["will_hear"] and not answer["pretended"]
    assert desk.phones.calls == []
    assert boss.post(f"{path}/call").json() == {"ok": True, "play": ""}
    assert desk.rung == [ASHA]
    desk.says("2001")
    desk.says("दो हज़ार")
    boss.get(path)
    answer = boss.get(path).json()["answer"]
    assert answer["call"] == "Answered" and answer["said"]["original"] == "दो हज़ार" and not answer["can_call"]


# The demo


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTBOUND_CALLS", "on")
    monkeypatch.setenv("CALL_BACKS", "on")
    monkeypatch.setenv("SARVAM_API_KEY", "")
    with TestClient(make_demo(tmp_path)) as client:
        client.get("/today")
        yield client


def play(demo, path, **act):
    return unescape(demo.post(path, data=act).text)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_visitor_plays_the_worker_in_the_demo(demo, language):
    with Session(demo.app.state.engine) as session:
        worker = Worker(name="Asha", number=2001, language=language, phone="+910000000088", verified=True, site_id=1)
        session.add(worker)
        session.flush()
        session.add(Report(id=900, draft_id="p", worker_id=worker.id, topic="advance", amount_paise=200_000, routed_to="manager", said="x"))
        session.commit()
    page = unescape(demo.post("/answers/report/900", data={"decision": "approved"}).text)
    assert "This is a demo call. No phone rings" in page
    started = demo.post("/answers/report/900/call")
    path = started.url.path
    assert "This is a demo call." in started.text and "No phone rings" in started.text
    assert say(language, "back_hello", site=SITE, name="Asha") in play(demo, path, act="pick_up")
    assert "2000" in re.sub(r"<title>.*?</title>", "", play(demo, path, act="say", words="2001"))
    assert "Heard the answer" in unescape(demo.get("/answers/report/900").text)


def test_the_demo_plays_no_answer_twice_and_never_uses_the_line(demo):
    with Session(demo.app.state.engine) as session:
        session.add(Report(id=900, draft_id="p", worker_id=1, topic="advance", amount_paise=200_000, routed_to="manager", said="x"))
        session.commit()
    demo.post("/answers/report/900", data={"decision": "approved"})
    path = demo.post("/answers/report/900/call").url.path
    assert "The second try" in play(demo, path, act="no_answer")
    assert "No answer" in play(demo, path, act="no_answer")
    assert not demo.app.state.outbound.calls_back


def test_the_pretended_call_is_only_in_the_demo(desk):
    desk.asks().decides("approved")
    desk.presses()
    assert desk.client.get(f"/answers/{desk.answer.id}/play").status_code == 404


def test_a_worker_sees_the_reason_in_the_app(desk, client, sarvam):
    desk.asks("ta-IN")
    report = desk.db.get(Report, desk.report)
    assert from_the_manager(desk.db, report) == {"reason": "", "question": ""}
    desk.decides("question", QUESTION)
    desk.db.expire_all()
    assert from_the_manager(desk.db, report) == {"reason": "", "question": f"[ta-IN] {QUESTION}"}
    desk.decides("refused", WORDS)
    desk.db.expire_all()
    assert from_the_manager(desk.db, report) == {"reason": f"[ta-IN] {WORDS}", "question": ""}
    assert WORDS in desk.rings_the_line("own")
