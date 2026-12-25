import json
from datetime import timedelta

import httpx
import pytest
from sqlmodel import Session, select, text

from app.config import Settings
from app.db import make_engine
from app.deps import site_now
from app.languages import say
from app.models import Emergency, EmergencyCall, Worker
from app.outbound import CallsNotSent, Outbound
from tests.conftest import BEARER, CAMPAIGN_SECRET, FRIDAY, PIN, sign_in_as
from tests.test_hooks import sign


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


def result(client, call, attempt, connectivity):
    body = {"attempt_id": attempt, "user_identifier": call.id, "connectivity_status": connectivity}
    raw = json.dumps(body).encode()
    headers = BEARER | sign(raw, secret=CAMPAIGN_SECRET)
    assert client.post("/hooks/emergency-call", content=raw, headers=headers).status_code == 200


def says(client, call, answer):
    body = {"emergency_call_id": call.id, "answer": answer}
    return client.post("/tools/alert-answer", json=body, headers=BEARER)


def later(client, minutes):
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(minutes=minutes)


def test_writing_an_alert_calls_no_one(client, alert, phones):
    page = client.get("/emergency").text
    assert phones.batches == []
    assert "Call 2 workers now" in page
    assert "[hi-IN] Leave building B now." in page and "[bn-IN] Leave building B now." in page


def test_confirming_calls_each_worker_in_their_language(client, alert, phones, db):
    press(client, alert, "call")
    [people] = phones.batches
    assert [person["user_phone_number"] for person in people] == ["+15550100000", "+15550100001"]
    asha, bimal = people
    assert asha["user_identifier"] == asha["app_variables"]["emergency_call_id"]
    assert asha["app_overrides"]["initial_language_name"] == "Hindi"
    assert "[hi-IN] Leave building B now।" in asha["app_overrides"]["initial_bot_message"]
    assert bimal["app_overrides"]["initial_language_name"] == "Bengali"
    assert call_of(db, "Asha").status == "calling"


def test_sample_numbers_and_people_who_did_not_agree_are_shown_not_called(client, alert, phones):
    press(client, alert, "call")
    page = client.get(f"/emergency/{alert.id}").text
    assert "Not called, has not agreed to calls" in page
    assert page.count("Not called, sample number") == 8


def test_double_tap_calls_once(client, alert, phones):
    press(client, alert, "call")
    press(client, alert, "call")
    press(client, alert, "again")
    assert len(phones.batches) == 1


def test_results_and_answers_are_shown(client, alert, db):
    press(client, alert, "call")
    asha, bimal = call_of(db, "Asha"), call_of(db, "Bimal")
    result(client, asha, "a1", "connected")
    assert says(client, asha, "safe").json()["say"] == "दर्ज हो गया कि आप सुरक्षित हैं।"
    result(client, bimal, "b1", "no_answer")
    page = client.get(f"/emergency/{alert.id}").text
    assert ">Safe</span>" in page and "No answer" in page
    assert "Call 1 not confirmed again" in page


def test_calling_again_leaves_out_the_safe_and_the_ringing(client, alert, phones, db):
    press(client, alert, "call")
    result(client, call_of(db, "Bimal"), "b1", "busy")
    press(client, alert, "again")
    assert [person["user_phone_number"] for person in phones.batches[1]] == ["+15550100001"]
    says(client, call_of(db, "Bimal"), "safe")
    later(client, 6)
    assert "No result yet" in client.get(f"/emergency/{alert.id}").text
    press(client, alert, "again")
    assert [person["user_phone_number"] for person in phones.batches[2]] == ["+15550100000"]


def test_each_try_counts_once_and_a_late_miss_does_not_hide_an_answer(client, alert, db):
    press(client, alert, "call")
    asha = call_of(db, "Asha")
    for attempt, connectivity in [("a1", "busy"), ("a1", "busy"), ("a2", "connected"), ("a3", None)]:
        result(client, asha, attempt, connectivity)
    assert call_of(db, "Asha").status == "answered"
    assert "3 tries" in client.get(f"/emergency/{alert.id}").text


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
    assert "Call not sent" in client.get(f"/emergency/{alert.id}").text
    phones.broken = False
    press(client, alert, "again")
    assert len(phones.batches[0]) == 2


def test_cancel_and_end(client, alert, phones, db):
    press(client, alert, "end")
    press(client, alert, "call")
    assert phones.batches == []
    client.post("/emergency", data={"text": "Fire", "language": "en-IN"})
    fire = db.exec(select(Emergency).where(Emergency.text == "Fire")).one()
    press(client, fire, "call")
    assert "Emergency alert is on" in client.get("/").text
    press(client, fire, "end")
    press(client, fire, "again")
    assert len(phones.batches) == 1
    assert "Emergency alert is on" not in client.get("/").text
    assert "Fire" in client.get("/emergency").text


def test_untranslated_message_is_marked(client, crew, sarvam):
    sarvam.fail_on = {"translate"}
    client.post("/emergency", data={"text": "Leave now", "language": "en-IN"})
    assert client.get("/emergency").text.count("Not translated") == 4


def test_nothing_is_called_when_calling_is_off(client, alert, phones):
    phones.ready = False
    assert "cannot be sent" in client.get("/emergency").text
    assert client.post(f"/emergency/{alert.id}/call").status_code == 409
    assert phones.batches == []


def test_guests_can_look_but_not_call(client, alert, phones):
    sign_in_as(client, PIN)
    assert "Call 2 workers now" not in client.get("/emergency").text
    for path in ("", f"/{alert.id}/call", f"/{alert.id}/again", f"/{alert.id}/end"):
        response = client.post(f"/emergency{path}", data={"text": "x", "language": "en-IN"})
        assert response.status_code == 403
    assert phones.batches == []


@pytest.mark.parametrize("unclear", [{}, {"answer": ""}, {"answer": "fine I think"}])
def test_an_unclear_answer_is_asked_again_and_never_safe(client, alert, phones, db, unclear):
    press(client, alert, "call")
    call = call_of(db, "Ramesh Yadav")
    body = {"emergency_call_id": call.id}
    asked = client.post("/tools/alert-answer", json=body | unclear, headers=BEARER).json()
    assert (asked["status"], asked["say"]) == ("ask", say("hi-IN", "say_again"))
    assert not call_of(db, "Ramesh Yadav").answer
    assert says(client, call, " Needs Help ").json()["status"] == "saved"
    assert call_of(db, "Ramesh Yadav").answer == "needs_help"


def test_unknown_call_answer_is_refused(client):
    body = {"emergency_call_id": "nobody", "answer": "safe"}
    assert client.post("/tools/alert-answer", json=body, headers=BEARER).status_code == 404


def outbound(status=200, **changes):
    values = {
        "outbound_calls": "on",
        "sarvam_voice_agents_api_key": "va-key",
        "voice_agents_org_id": "org",
        "voice_agents_workspace_id": "space",
        "emergency_campaign_id": "camp",
    }
    seen = []

    def server(request):
        seen.append(request)
        return httpx.Response(status, json={})

    client = httpx.Client(transport=httpx.MockTransport(server))
    return Outbound(Settings(_env_file=None, **(values | changes)), client), seen


def test_request_to_sarvam():
    caller, seen = outbound()
    caller.call("Alert 1", [{"user_phone_number": "+15550100000"}] * 1001)
    assert seen[0].url == (
        "https://apps.sarvam.ai/api/scheduling/v1/orgs/org/workspaces/space/campaigns/camp/cohorts/stream"
    )
    assert seen[0].headers["X-API-Key"] == "va-key"
    assert [len(json.loads(request.content)["users"]) for request in seen] == [1000, 1]


@pytest.mark.parametrize(
    "missing", [{"outbound_calls": "off"}, {"emergency_campaign_id": ""}, {"sarvam_voice_agents_api_key": ""}]
)
def test_no_request_unless_everything_is_set(missing):
    caller, seen = outbound(**missing)
    with pytest.raises(CallsNotSent):
        caller.call("Alert 1", [{"user_phone_number": "+15550100000"}])
    assert seen == []


def test_refused_request_does_not_log_the_key(caplog):
    caller, _ = outbound(status=422)
    with pytest.raises(CallsNotSent):
        caller.call("Alert 1", [{"user_phone_number": "+15550100000"}])
    assert "422" in caplog.text and "va-key" not in caplog.text


def test_an_older_database_gets_the_new_columns(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = make_engine(url)
    with Session(engine) as session:
        session.add(Worker(name="Old", phone="+15550100000", agreed_to_calls=True, verified=True))
        session.commit()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE worker DROP COLUMN agreed_to_calls"))
        connection.execute(text("ALTER TABLE worker ADD COLUMN gone VARCHAR NOT NULL DEFAULT ''"))
    with Session(make_engine(url)) as session:
        assert session.exec(select(Worker)).one().agreed_to_calls is False
        session.add(Worker(name="New", phone="+15550100001"))
        session.commit()


def test_changes_show_who_started_and_ended_an_alert(client, alert):
    press(client, alert, "call")
    press(client, alert, "call")
    press(client, alert, "again")
    press(client, alert, "end")
    changes = client.get("/changes").text
    for what in ("Started the emergency alert", "Called again for the emergency alert", "Ended the emergency alert"):
        assert changes.count(f"{what}: Leave building B now.") == 1
    assert changes.count("Manager</span></td>") == 3
