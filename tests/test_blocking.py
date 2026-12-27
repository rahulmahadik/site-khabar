import json
from datetime import timedelta

import pytest

from app.languages import LANGUAGES, say
from app.models import Alert, Attendance, Blocked, Call, CallEnd, Change, Report, Review, Site, Turn
from tests.conftest import BEARER, FRIDAY, OTHER_PHONE, RAMESH, SUPERVISOR, sign_in_as
from tests.test_hooks import sign
from tests.test_tools import rows

BLOCKED, TOO_MANY = say("hi-IN", "blocked"), say("hi-IN", "too_many_calls")
FULL = {"day": "today", "part": "full"}


@pytest.fixture
def block(client, db):
    def add(phone=OTHER_PHONE):
        db.add(Blocked(phone=phone, blocked_by="Manager"))
        db.commit()

    return add


@pytest.fixture
def few(db):
    db.get(Site, 1).unknown_calls = 2
    db.commit()


def call_from(tool, interaction, phone=OTHER_PHONE):
    return tool("caller", phone=phone, interaction=interaction)["greeting"]


def test_a_number_is_blocked_from_a_call_and_unblocked_in_settings(client, tool, db):
    call_from(tool, "a b/c")
    asked = client.get("/calls/a b/c").text
    assert "/blocked/new?seen_in=call&record=a%20b/c" in asked
    page = client.get("/blocked/new", params={"seen_in": "call", "record": "a b/c"}).text
    assert "•••••• 7777" in page and OTHER_PHONE not in page and "is_a_worker" not in page
    settings = client.post("/blocked", data={"seen_in": "call", "record": "a b/c"}).text
    assert "•••••• 7777" in settings and "Blocked by Manager" in settings and OTHER_PHONE not in settings
    assert call_from(tool, "b") == BLOCKED
    client.post("/blocked", data={"seen_in": "call", "record": "a b/c"})
    [blocked] = rows(db, Blocked)
    assert "No number is blocked" in client.post(f"/blocked/{blocked.id}/remove").text
    assert client.post(f"/blocked/{blocked.id}/remove").status_code == 200
    assert call_from(tool, "c") != BLOCKED
    said = [change.what for change in rows(db, Change)]
    assert said == ["Blocked the number •••••• 7777", "Unblocked the number •••••• 7777"]


def test_a_number_is_blocked_from_a_danger_and_from_a_report(client, tool, db):
    tool("safety", phone=OTHER_PHONE, summary="Wire is open")
    assert "/blocked/new?seen_in=danger&amp;record=1" in client.get("/review").text.replace("&record", "&amp;record")
    assert client.post("/blocked", data={"seen_in": "danger", "record": "1"}).status_code == 200
    assert "blocked number" in client.get("/review").text
    db.add(Review(draft_id="r", topic="attendance", draft={}, phone="+15550107778", source="phone"))
    db.commit()
    client.post("/blocked", data={"seen_in": "report", "record": "1"})
    assert [row.phone for row in rows(db, Blocked)] == [OTHER_PHONE, "+15550107778"]


def test_a_workers_own_number_needs_a_second_yes(client, tool, db):
    call_from(tool, "a", RAMESH)
    form = {"seen_in": "call", "record": "a"}
    assert "Ramesh Yadav, ID 1001" in client.get("/blocked/new", params=form).text
    assert client.post("/blocked", data=form).status_code == 422 and rows(db, Blocked) == []
    client.post("/blocked", data=form | {"is_a_worker": "true"})
    assert len(rows(db, Blocked)) == 1
    start = tool("caller", phone=RAMESH, interaction="b")
    assert (start["known"], start["name"], start["greeting"]) == (False, "", BLOCKED)


@pytest.mark.parametrize("phone", ["", "anonymous", "hidden"])
def test_hidden_numbers_cannot_be_blocked_together(client, tool, db, phone):
    call_from(tool, "a", phone)
    form = {"seen_in": "call", "record": "a"}
    assert "/blocked/new" not in client.get("/calls/a").text
    assert client.post("/blocked", data=form).status_code == 409 and rows(db, Blocked) == []


@pytest.mark.parametrize("form", [{"seen_in": "call", "record": "x"}, {"seen_in": "danger", "record": "x"}, {"seen_in": "report", "record": "9"}])
def test_only_a_record_that_exists_can_be_used(client, form):
    assert client.post("/blocked", data=form).status_code == 404


def test_only_the_manager_blocks(client, tool, block, db):
    call_from(tool, "a")
    block()
    sign_in_as(client, SUPERVISOR)
    assert client.post("/blocked", data={"seen_in": "call", "record": "a"}).status_code == 403
    assert client.post("/blocked/1/remove").status_code == 403
    assert "Blocked numbers" not in client.get("/settings").text and "/blocked/new" not in client.get("/calls/a").text


def test_nothing_a_blocked_caller_says_is_kept(client, tool, block, sarvam, db):
    block(RAMESH)
    call_from(tool, "a", RAMESH)
    sarvam.script = {"attendance": 0.95}
    replies = [
        tool("attendance", interaction="a", **FULL),
        tool("identity", interaction="a", employee_id="1001"),
        tool("request", interaction="a", words="आज पूरा दिन काम किया"),
        tool("todays-work", interaction="a"),
        tool("safety", interaction="a", summary="सब ठीक है", danger="false"),
        tool("message", interaction="a", summary="सुनो"),
        tool("confirm", interaction="a", draft_id="x", answer="yes"),
    ]
    assert {(reply["status"], reply["say"]) for reply in replies} == {("done", BLOCKED)}
    assert rows(db, Attendance) == rows(db, Review) == rows(db, Report) == rows(db, Alert) == []
    assert [turn.said for turn in rows(db, Turn)] == [""]
    lines = [{"role": "user", "en_text": "I worked", "indic_text": "काम किया"}]
    body = {"interaction_id": "a", "user_phone_number": RAMESH, "duration": 9, "interaction_transcript": lines}
    raw = json.dumps(body).encode()
    assert client.post("/hooks/call-end", content=raw, headers=BEARER | sign(raw)).status_code == 200
    assert rows(db, CallEnd)[0].transcript == [] and rows(db, Review) == []


@pytest.mark.parametrize("path", ["safety", "request", "attendance", "identity", "message"])
def test_a_danger_from_a_blocked_number_is_taken_and_marked(client, tool, block, sarvam, phones, db, path):
    block(RAMESH)
    sarvam.script = {"danger": 0.9}
    said = {"summary": "आग लगी है"} if path in ("safety", "message") else {"words": "आग लगी है"}
    reply = tool(path, interaction="a", **said)
    assert (reply["status"], reply["say"]) == ("done", say("hi-IN", "hurt_to_check" if path == "safety" else "danger_to_check"))
    [alert] = rows(db, Alert)
    assert (alert.state, alert.said) == ("to_confirm", "आग लगी है") and phones.calls == []
    assert "blocked number" in client.get("/review").text


def test_a_blocked_number_in_the_browser_line(call, block, db):
    block(RAMESH)
    phone = call()
    assert BLOCKED in phone.greeting
    assert BLOCKED in phone.speak("आज पूरा दिन", topic="attendance")
    assert say("hi-IN", "danger_to_check") in phone.speak("आग लगी है", danger=0.9)
    assert [turn.said for turn in rows(db, Turn)] == ["", "आग लगी है"]


def test_an_unknown_number_can_call_only_so_often_in_a_day(tool, few, db):
    assert TOO_MANY not in [call_from(tool, name) for name in "ab"]
    assert tool("identity", phone=OTHER_PHONE, interaction="b", employee_id="1001")["status"] == "identified"
    assert call_from(tool, "c") == TOO_MANY
    assert tool("identity", phone=OTHER_PHONE, interaction="c", employee_id="1001")["say"] == TOO_MANY
    assert call_from(tool, "other", "+15550107778") != TOO_MANY
    danger = tool("safety", phone=OTHER_PHONE, interaction="c", summary="Fire")
    assert danger["say"] == say("hi-IN", "hurt_to_check") and len(rows(db, Alert)) == 1


def test_a_worker_on_their_own_phone_has_no_limit(tool, few):
    assert TOO_MANY not in [call_from(tool, name, RAMESH) for name in "abcde"]


def test_callers_who_hide_their_number_are_not_counted_together(tool, few):
    assert TOO_MANY not in [call_from(tool, name, "") for name in "abcde"]


def test_yesterdays_calls_do_not_count(tool, few, db):
    for name in "ab":
        db.add(Call(id=name, phone=OTHER_PHONE, source="phone", created_at=FRIDAY - timedelta(days=1)))
    db.commit()
    assert call_from(tool, "c") != TOO_MANY


def test_too_many_reports_in_one_call_are_stopped(tool, few, db):
    call_from(tool, "a")
    for number in range(2):
        db.add(Review(draft_id=f"r{number}", topic="tools", draft={}, phone=OTHER_PHONE, source="phone", created_at=FRIDAY))
    db.commit()
    assert tool("attendance", phone=OTHER_PHONE, interaction="a", **FULL)["say"] == TOO_MANY


def test_the_limit_is_set_in_settings(client, db):
    form = {"name": "Neem Tower", "pay_day": "7"}
    assert 'name="unknown_calls" value="25"' in client.post("/settings", data=form | {"unknown_calls": "25"}).text
    assert "An unknown number may now call 25 times a day" in client.get("/changes").text
    assert client.post("/settings", data=form | {"unknown_calls": "0"}).status_code == 422


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_lines_are_in_every_language(language):
    assert say(language, "blocked") != say(language, "too_many_calls")
