import json
import re
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select, text

from app.config import Settings
from app.db import make_engine
from app.demo import blank_settings
from app.deps import site_now
from app.languages import say
from app.main import create_app
from app.models import Attendance, Emergency, EmergencyAttempt, EmergencyCall, Worker
from app.outbound import CallsNotSent, Outbound, TooManyCalls
from app.same_numbers import in_their_language
from app.watch import look
from tests.conftest import BEARER, FRIDAY, PIN, sign_in_as
from tests.test_tools import rows


@pytest.fixture
def crew(db):
    """Three workers with numbers that could be called, one of whom has not agreed."""
    for number, (name, language, agreed) in enumerate(
        [("Asha", "hi-IN", True), ("Bimal", "bn-IN", True), ("Chandan", "od-IN", False)]
    ):
        db.add(Worker(name=name, language=language, agreed_to_calls=agreed, verified=True, phone=f"+1555010{number:04d}"))
    db.commit()


@pytest.fixture
def alert(client, db, crew):
    client.post("/emergency", data={"text": "Leave building B now.", "language": "en-IN"})
    return db.exec(select(Emergency)).one()


def press(client, alert, button):
    response = client.post(f"/emergency/{alert.id}/{button}", follow_redirects=False)
    assert response.status_code == 303, response.text


def call_of(db, name):
    db.expire_all()
    return db.exec(select(EmergencyCall).join(Worker).where(Worker.name == name)).one()


def result(client, call, attempt, status, proof=None):
    body = {
        "attempt_id": attempt, "status": status, "duration": None, "interaction_transcript": None,
        "webhook_config": {"url": "x", "metadata": {"emergency_call_id": call.id, "proof": proof or call.proof}},
    }
    return client.post("/hooks/alert-call", json=body).status_code


def says(client, call, answer):
    body = {"emergency_call_id": call.id, "answer": answer}
    return client.post("/tools/alert-answer", json=body, headers=BEARER)


def later(client, minutes, monkeypatch):
    """The time goes on, and the app looks around."""
    then = FRIDAY + timedelta(minutes=minutes)
    client.app.dependency_overrides[site_now] = lambda: then
    monkeypatch.setattr("app.watch.utc_now", lambda: then)
    look(client.app.state, 1)


def called(phones):
    return [call["phone"] for call in phones.calls]


ASHA, BIMAL = "+15550100000", "+15550100001"


def test_writing_an_alert_calls_no_one(client, alert, phones):
    page = client.get("/emergency").text
    assert phones.calls == []
    assert "Call 2 workers now" in page
    assert "[hi-IN] Leave building B now." in page and "[bn-IN] Leave building B now." in page


def test_an_alert_of_only_spaces_is_not_written(client, db, crew):
    assert client.post("/emergency", data={"text": "   ", "language": "en-IN"}).status_code == 422
    assert rows(db, Emergency) == []
    client.post("/emergency", data={"text": "  Leave building B  ", "language": "en-IN"})
    assert [alert.text for alert in rows(db, Emergency)] == ["Leave building B"]


def test_confirming_calls_each_worker_in_their_language(client, alert, phones, db):
    press(client, alert, "call")
    asha, bimal = phones.calls
    assert called(phones) == [ASHA, BIMAL]
    assert (asha["language"], bimal["language"]) == ("Hindi", "Bengali")
    assert "[hi-IN] Leave building B now।" in asha["message"]
    assert asha["variables"]["emergency_call_id"] == asha["proof"]["emergency_call_id"] == call_of(db, "Asha").id
    assert call_of(db, "Asha").status == "calling"


@pytest.mark.parametrize("wrong", ["বিল্ডিং ছেড়ে চলে যান", "৫টার মধ্যে বিল্ডিং ২ ছেড়ে যান", "বিল্ডিং ৩ ছেড়ে ৪টার মধ্যে আসুন", ""])
def test_an_alert_with_another_number_is_told_in_the_managers_own_words(client, db, crew, phones, sarvam, wrong):
    text = "Leave building 2 by 4 pm"
    right = {"hi-IN": "शाम चार बजे तक बिल्डिंग 2 छोड़ दें", "bn-IN": wrong}
    sarvam.translate = lambda words, source, target: sarvam.calls.append(target) or right.get(target, words)
    client.post("/emergency", data={"text": text, "language": "en-IN"})
    alert = db.exec(select(Emergency)).one()
    assert (alert.texts["bn-IN"], alert.untranslated) == (text, ["bn-IN"])
    assert client.get("/emergency").text.count("Not translated") == 1
    press(client, alert, "call")
    asha, bimal = phones.calls
    assert asha["message"] == say("hi-IN", "alert_call", alert=right["hi-IN"])
    assert bimal["message"] == say("bn-IN", "alert_call", alert=text)
    # Asked once for each language, so nobody waits longer than without the check.
    assert len(sarvam.calls) == len(set(sarvam.calls))


@pytest.mark.parametrize(
    "words, spoken",
    [
        ("Leave building 2 by 4 pm", "शाम चार बजे तक बिल्डिंग दो छोड़ दें"),
        ("Fire on the 3rd floor", "மூன்றாவது மாடியில் தீ"),
        ("Fire on the 3rd floor", "তৃতীয় তলায় আগুন"),
        ("Meet at gate 3 at 9:30", "साढ़े नौ बजे गेट 3 पर मिलें"),
        ("Meet at 9:00", "9 बजे मिलें"),
        ("Bring 1,500 bags", "1500 बोरी लाओ"),
        ("कल काम ८ बजे शुरू होगा", "Work starts at 8 tomorrow"),
        ("Leave building B now", "अभी बिल्डिंग बी छोड़ दें"),
        ("Leave the first floor before 4 pm", "शाम 4 बजे से पहले पहली मंज़िल छोड़ दें"),
        ("तीसरी मंज़िल पर आग", "மூன்றாவது மாடியில் தீ"),
        ("Fire on the top floor", "सबसे ऊपर की मंज़िल पर आग"),
        ("Storm at 4:30 pm", "மாலை 4.30 மணிக்கு புயல்"),
        ("Storm at 4:30 pm", "বিকেল ৪.৩০টায় ঝড়"),
        ("Storm at 4.30 pm", "शाम साढ़े चार बजे तूफ़ान"),
        ("Meet at 10.15", "10:15 बजे मिलें"),
    ],
)
def test_the_same_number_can_be_written_in_another_way(sarvam, words, spoken):
    sarvam.translate = lambda *given: spoken
    assert in_their_language(sarvam, words, "en-IN", "hi-IN") == spoken


@pytest.mark.parametrize(
    "words, spoken",
    [
        ("Fire on the third floor", "चौथी मंज़िल पर आग"),
        ("Fire on the third floor", "நான்காவது மாடியில் தீ"),
        ("Fire on the third floor", "इमारत में आग"),
        ("तीसरी मंज़िल पर आग", "Fire on the fourth floor"),
        ("तीसरी मंज़िल पर आग", "চার তলায় আগুন"),
        ("மூன்றாவது மாடியில் தீ", "चौथी मंज़िल पर आग"),
        ("Storm at 4.30 pm", "शाम 5:30 बजे तूफ़ान"),
    ],
)
def test_another_floor_or_time_is_not_told(sarvam, words, spoken):
    sarvam.translate = lambda *given: spoken
    assert in_their_language(sarvam, words, "en-IN", "hi-IN") == ""


def test_who_is_here_today_is_called_first(client, db, crew, phones):
    bimal = db.exec(select(Worker).where(Worker.name == "Bimal")).one()
    db.add(Attendance(worker_id=bimal.id, day=FRIDAY.date(), half_days=2))
    db.commit()
    client.post("/emergency", data={"text": "Leave", "language": "en-IN"})
    assert client.get("/emergency").text.count("On site today") == 1
    press(client, db.exec(select(Emergency)).one(), "call")
    assert called(phones) == [BIMAL, ASHA]


def test_only_approved_workers_of_this_site_are_called(client, db, crew, phones):
    client.post("/settings/sites", data={"new_name": "Blue Hill"})
    db.add(Worker(name="New", phone="+15550100077", agreed_to_calls=True, verified=False))
    db.add(Worker(name="Other", phone="+15550100078", agreed_to_calls=True, verified=True, site_id=2))
    db.commit()
    client.post("/site", data={"site_id": "1"})
    client.post("/emergency", data={"text": "Leave", "language": "en-IN"})
    press(client, db.exec(select(Emergency)).one(), "call")
    assert "+15550100077" not in called(phones) and "+15550100078" not in called(phones) and ASHA in called(phones)


def test_someone_who_is_no_longer_approved_is_left_out(client, alert, phones, db):
    asha = db.exec(select(Worker).where(Worker.name == "Asha")).one()
    asha.agreed_to_calls = False
    db.add(asha)
    db.commit()
    press(client, alert, "call")
    assert called(phones) == [BIMAL]


def test_sample_numbers_and_people_who_did_not_agree_are_shown_not_called(client, alert, phones):
    press(client, alert, "call")
    page = client.get(f"/emergency/{alert.id}").text
    assert "Not called, has not agreed to calls" in page
    assert page.count("Not called, sample number") == 8


def test_double_tap_calls_once(client, alert, phones, db):
    client.post("/emergency", data={"text": "Again", "language": "en-IN"})
    assert len(rows(db, Emergency)) == 1
    for button in ("call", "call", "again"):
        press(client, alert, button)
    assert called(phones) == [ASHA, BIMAL]


def test_results_and_answers_are_shown(client, alert, db):
    press(client, alert, "call")
    asha, bimal = call_of(db, "Asha"), call_of(db, "Bimal")
    assert says(client, asha, "safe").json()["say"] == "दर्ज हो गया कि आप सुरक्षित हैं।"
    assert result(client, asha, "a1", "connected") == 200
    result(client, bimal, "b1", "no_answer")
    page = client.get(f"/emergency/{alert.id}").text
    assert ">Safe</span>" in page and "No answer" in page


def test_whoever_is_not_safe_is_called_once_more_and_no_more(client, alert, phones, db, monkeypatch):
    press(client, alert, "call")
    says(client, call_of(db, "Asha"), "safe")
    result(client, call_of(db, "Asha"), "a1", "connected")
    result(client, call_of(db, "Bimal"), "b1", "busy")
    assert called(phones) == [ASHA, BIMAL]
    later(client, 2, monkeypatch)
    assert called(phones) == [ASHA, BIMAL, BIMAL]
    result(client, call_of(db, "Bimal"), "b2", "no_answer")
    for minutes in (4, 10, 60):
        later(client, minutes, monkeypatch)
    assert called(phones) == [ASHA, BIMAL, BIMAL]
    assert "2 tries" in client.get(f"/emergency/{alert.id}").text


def test_a_call_without_a_result_is_not_doubled_while_it_may_be_ringing(client, alert, phones, monkeypatch):
    press(client, alert, "call")
    later(client, 4, monkeypatch)
    assert len(phones.calls) == 2
    phones.ready = False
    later(client, 6, monkeypatch)
    assert "No result yet" in client.get(f"/emergency/{alert.id}").text
    phones.ready = True
    later(client, 7, monkeypatch)
    assert called(phones) == [ASHA, BIMAL, ASHA, BIMAL]


def test_calls_wait_until_the_plan_has_room(client, alert, phones, db):
    phones.at_once = 1
    press(client, alert, "call")
    assert called(phones) == [ASHA]
    result(client, call_of(db, "Asha"), "a1", "no_answer")
    assert called(phones) == [ASHA, BIMAL]


def test_no_more_than_the_plan_allows_in_a_minute(client, alert, phones, db, monkeypatch):
    phones.a_minute = 1
    press(client, alert, "call")
    result(client, call_of(db, "Asha"), "a1", "no_answer")
    assert called(phones) == [ASHA]
    later(client, 2, monkeypatch)
    assert called(phones) == [ASHA, BIMAL]


def test_a_full_plan_puts_the_call_back_in_the_queue(client, alert, phones, db, monkeypatch):
    monkeypatch.setattr(phones, "call", lambda *_: (_ for _ in ()).throw(TooManyCalls))
    press(client, alert, "call")
    assert (call_of(db, "Asha").status, call_of(db, "Asha").sends) == ("waiting", 0)
    monkeypatch.undo()
    look(client.app.state, 1)
    assert called(phones) == [ASHA, BIMAL]


def test_an_alert_never_makes_more_calls_than_its_limit(client, alert, phones, db, monkeypatch):
    phones.most_for_an_alert = 1
    press(client, alert, "call")
    result(client, call_of(db, "Asha"), "a1", "no_answer")
    later(client, 30, monkeypatch)
    assert called(phones) == [ASHA]
    page = client.get(f"/emergency/{alert.id}").text
    assert "The limit of 1 calls for one alert is reached" in page and "Not called, the limit is reached" in page


def test_the_test_list_beats_everything_on_the_page(client, db, crew, phones):
    phones.test_numbers = frozenset([BIMAL])
    client.post("/emergency", data={"text": "Leave", "language": "en-IN"})
    alert = db.exec(select(Emergency)).one()
    page = client.get("/emergency").text
    assert "Test mode, calls only 1 number." in page and "Call 1 worker now" in page
    assert page.count("Would be called in real use") == 1
    press(client, alert, "call")
    press(client, alert, "again")
    assert called(phones) == [BIMAL]
    press(client, alert, "end")
    assert "This was a test." in client.get(f"/emergency/{alert.id}").text


def test_a_list_made_shorter_later_counts_at_once(client, alert, phones):
    phones.test_numbers = frozenset()
    press(client, alert, "call")
    assert phones.calls == []


def test_each_try_counts_once_and_a_late_miss_does_not_hide_an_answer(client, alert, db):
    press(client, alert, "call")
    asha = call_of(db, "Asha")
    for attempt, status in [("a1", "busy"), ("a1", "busy"), ("a2", "connected"), ("a3", None)]:
        result(client, asha, attempt, status)
    assert call_of(db, "Asha").status == "answered" and len(rows(db, EmergencyAttempt)) == 3


def test_a_result_without_the_right_proof_is_refused(client, alert, db):
    press(client, alert, "call")
    asha = call_of(db, "Asha")
    assert result(client, asha, "a1", "connected", proof="x" * 32) == 401
    assert client.post("/hooks/alert-call", json={"attempt_id": "a"}).status_code == 422
    assert call_of(db, "Asha").status == "calling"


def test_a_call_for_help_stays(client, alert, db):
    press(client, alert, "call")
    asha = call_of(db, "Asha")
    says(client, asha, "needs_help")
    says(client, asha, "safe")
    assert call_of(db, "Asha").answer == "needs_help"
    assert "Needs help" in client.get(f"/emergency/{alert.id}").text


def test_failed_sending_is_shown_and_can_be_tried_again(client, alert, phones):
    phones.broken = True
    press(client, alert, "call")
    page = client.get(f"/emergency/{alert.id}").text
    assert "Call not sent" in page and "Try 2 calls again" in page
    phones.broken = False
    press(client, alert, "again")
    assert called(phones) == [ASHA, BIMAL]


def test_stopping_leaves_everyone_waiting_uncalled(client, alert, phones, db, monkeypatch):
    phones.at_once = 1
    press(client, alert, "call")
    press(client, alert, "end")
    result(client, call_of(db, "Asha"), "a1", "no_answer")
    press(client, alert, "again")
    later(client, 30, monkeypatch)
    assert called(phones) == [ASHA]
    assert "Not called, the alert was stopped" in client.get(f"/emergency/{alert.id}").text


def test_cancel_and_end(client, alert, phones, db):
    press(client, alert, "end")
    press(client, alert, "call")
    assert phones.calls == []
    client.post("/emergency", data={"text": "Fire", "language": "en-IN"})
    fire = db.exec(select(Emergency).where(Emergency.text == "Fire")).one()
    press(client, fire, "call")
    assert "Emergency alert is on" in client.get("/").text
    press(client, fire, "end")
    assert "Emergency alert is on" not in client.get("/").text
    assert "Fire" in client.get("/emergency").text


def test_a_danger_report_never_starts_an_alert(client, crew, phones, db):
    body = {"interaction_id": "d", "phone": ASHA, "summary": "आग लगी है", "danger": "true"}
    client.post("/tools/safety", json=body, headers=BEARER)
    client.post("/tools/request", json=body | {"words": "हाँ"}, headers=BEARER)
    assert rows(db, Emergency) == [] and called(phones) == ["+15550109999"]


def test_the_demo_calls_nobody_and_says_so(engine, sarvam, phones):
    with TestClient(create_app(blank_settings(), engine=engine, sarvam=sarvam, outbound=phones, demo=True)) as visitor:
        visitor.post("/demo")
        page = visitor.post("/emergency", data={"text": "Leave", "language": "en-IN"}).text
        assert "Start the demo calls" in page and "Nobody is called" in page
        page = visitor.post(re.search(r'action="(/emergency/[^"]+/call)"', page)[1]).text
        assert "This is the demo with sample data. Nobody is called." in page and "Calling" not in page.split("Workers</h2>")[1] and "Will be called" in page
    assert phones.calls == []


def test_untranslated_message_is_marked(client, crew, sarvam):
    sarvam.fail_on = {"translate"}
    client.post("/emergency", data={"text": "Leave now", "language": "en-IN"})
    assert client.get("/emergency").text.count("Not translated") == 4


def test_nothing_is_called_when_calling_is_off(client, alert, phones):
    phones.ready = False
    assert "cannot be sent" in client.get("/emergency").text
    assert client.post(f"/emergency/{alert.id}/call").status_code == 409
    assert phones.calls == []


def test_guests_can_look_but_not_call(client, alert, phones):
    sign_in_as(client, PIN)
    assert "Call 2 workers now" not in client.get("/emergency").text
    for path in ("", f"/{alert.id}/call", f"/{alert.id}/again", f"/{alert.id}/end"):
        response = client.post(f"/emergency{path}", data={"text": "x", "language": "en-IN"})
        assert response.status_code == 403
    assert phones.calls == []


@pytest.mark.parametrize("unclear", [{}, {"answer": ""}, {"answer": "fine I think"}])
def test_an_unclear_answer_is_asked_again_and_never_safe(client, alert, phones, db, unclear):
    press(client, alert, "call")
    call = call_of(db, "Ramesh Yadav")
    body = {"emergency_call_id": call.id}
    asked = client.post("/tools/alert-answer", json=body | unclear, headers=BEARER).json()
    assert (asked["status"], asked["say"]) == ("ask", say("hi-IN", "alert_again"))
    assert not call_of(db, "Ramesh Yadav").answer
    assert says(client, call, " Needs Help ").json()["status"] == "saved"
    assert call_of(db, "Ramesh Yadav").answer == "needs_help"


def test_unknown_call_answer_is_refused(client):
    body = {"emergency_call_id": "nobody", "answer": "safe"}
    assert client.post("/tools/alert-answer", json=body, headers=BEARER).status_code == 404


REAL = {
    "outbound_calls": "on",
    "sarvam_voice_agents_api_key": "va-key",
    "voice_agents_org_id": "org",
    "voice_agents_workspace_id": "space",
    "outbound_app_id": "alert-agent",
    "outbound_app_version": "3",
    "outbound_connection_id": "line-1",
    "outbound_number": "+15550108888",
    "public_address": "https://khabar.example.com/",
}


def outbound(answer=200, **changes):
    seen = []

    def server(request):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json={"attempt_id": "a1"})

    client = httpx.Client(transport=httpx.MockTransport(server))
    return Outbound(Settings(_env_file=None, **(REAL | changes)), client), seen


def ring(caller, phone=ASHA):
    caller.call(phone, "Hindi", "नमस्ते", {"emergency_call_id": "c1"}, {"emergency_call_id": "c1", "proof": "p"})


def test_request_to_sarvam():
    caller, seen = outbound()
    ring(caller)
    assert seen[0].url == "https://apps.sarvam.ai/api/outbounds/v1/orgs/org/workspaces/space/outbounds"
    assert seen[0].headers["X-API-Key"] == "va-key"
    assert json.loads(seen[0].content) == {
        "app_config": {
            "app_id": "alert-agent",
            "app_version": 3,
            "connection_config": {"connection_id": "line-1", "agent_phone_number": "+15550108888"},
            "agent_variables": {"emergency_call_id": "c1"},
            "app_overrides": {"initial_language_name": "Hindi", "initial_bot_message": "नमस्ते"},
        },
        "user_config": {"user_phone_number": ASHA},
        "webhook_config": {
            "url": "https://khabar.example.com/hooks/alert-call",
            "metadata": {"emergency_call_id": "c1", "proof": "p"},
        },
    }


@pytest.mark.parametrize("missing", [*({name: ""} for name in REAL), {"outbound_app_version": "new"}, {"public_address": "http://a.b"}])
def test_no_request_unless_everything_is_set(missing):
    caller, seen = outbound(**missing)
    with pytest.raises(CallsNotSent):
        ring(caller)
    assert seen == [] and not caller.ready


def test_nothing_is_on_by_default():
    settings = Settings(_env_file=None)
    assert not Outbound(settings).ready and settings.outbound_calls == "off"


@pytest.mark.parametrize(("listed", "allowed"), [("", [ASHA, BIMAL]), (f"{BIMAL}, +1 555 010 0009", [BIMAL]), ("mistyped", []), (" , ", [ASHA, BIMAL])])
def test_only_numbers_on_the_test_list_reach_sarvam(listed, allowed):
    caller, seen = outbound(outbound_test_numbers=listed)
    for phone in (ASHA, BIMAL):
        try:
            ring(caller, phone)
        except CallsNotSent:
            pass
    assert [json.loads(request.content)["user_config"]["user_phone_number"] for request in seen] == allowed


@pytest.mark.parametrize(
    ("answer", "raised"),
    [(422, CallsNotSent), (429, TooManyCalls), (httpx.ConnectError("no"), CallsNotSent), (httpx.ReadTimeout("slow"), None), (500, None)],
)
def test_a_call_that_may_be_ringing_is_not_taken_for_one_that_was_not_sent(answer, raised, caplog):
    caller, _ = outbound(answer)
    if raised:
        with pytest.raises(raised):
            ring(caller)
    else:
        ring(caller)
    assert "va-key" not in caplog.text and ASHA not in caplog.text


def test_an_older_database_gets_the_new_columns(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = make_engine(url)
    with Session(engine) as session:
        session.add(Worker(name="Old", phone="+15550100000", agreed_to_calls=True, verified=True))
        session.commit()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE worker DROP COLUMN agreed_to_calls"))
        connection.execute(text("ALTER TABLE worker ADD COLUMN gone VARCHAR NOT NULL DEFAULT ''"))
        connection.execute(text("CREATE INDEX ix_worker_gone ON worker (gone)"))
    with Session(make_engine(url)) as session:
        assert session.exec(select(Worker)).one().agreed_to_calls is False
        session.add(Worker(name="New", phone="+15550100001"))
        session.commit()


def test_changes_show_who_started_and_ended_an_alert(client, alert, phones):
    phones.broken = True
    press(client, alert, "call")
    press(client, alert, "call")
    press(client, alert, "again")
    press(client, alert, "end")
    changes = client.get("/changes").text
    for what in ("Started the emergency alert", "Called again for the emergency alert", "Ended the emergency alert"):
        assert changes.count(f"{what}: Leave building B now.") == 1
    assert changes.count("Manager</span></td>") == 3
