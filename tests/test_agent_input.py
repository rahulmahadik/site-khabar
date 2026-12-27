"""The phone agent sends every field as text, leaves some empty and some out."""

import json

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, hello, say
from app.models import Alert, Attendance, Call, DayTimes, Report
from app.tools import router
from tests.conftest import BEARER, FRIDAY, RAMESH

DAY = {"day": "today", "part": "full"}
PATHS = [route.path.removeprefix("/tools/") for route in router.routes]


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


@pytest.fixture
def raw(client):
    """Only what is given is sent, as with a value Sarvam does not have."""

    def use(path, body, status=200):
        content = body if isinstance(body, bytes) else json.dumps(body)
        response = client.post(f"/tools/{path}", content=content, headers=BEARER)
        assert response.status_code == status, response.text
        return response.json()

    return use


@pytest.mark.parametrize(
    ("given", "minutes"),
    [
        ({"overtime_said": "true", "overtime_hours": "2", "overtime_minutes": "0"}, 120),
        ({"overtime_said": "True", "overtime_hours": "2.0", "overtime_minutes": ""}, 120),
        ({"overtime_said": " YES ", "overtime_hours": " 2 ", "overtime_minutes": "30.0"}, 150),
        ({"overtime_hours": "2.5"}, 150),
        ({"overtime_said": "False", "overtime_hours": "", "overtime_minutes": ""}, 0),
        ({"overtime_said": "true", "overtime_hours": "0", "overtime_minutes": "0"}, 0),
        ({"overtime_said": "", "overtime_hours": "null"}, 0),
        ({"overtime_hours": "२"}, 120),
        ({}, 0),
    ],
)
def test_clear_text_gets_its_type(tool, db, given, minutes):
    tool("attendance", day=" Today ", part="FULL", **given)
    draft = tool("request", finished=" True ")
    assert tool("confirm", draft_id=f" {draft['draft_id']} ", answer=" Yes ")["status"] == "saved"
    assert [(row.half_days, row.overtime_minutes) for row in rows(db, Attendance)] == [(2, minutes)]


@pytest.mark.parametrize(
    ("path", "fields", "question"),
    [
        ("attendance", {"part": "full"}, "ask_day"),
        ("attendance", {"part": "full", "day": ""}, "ask_day"),
        ("attendance", {"part": "full", "day": "Friday"}, "ask_day"),
        ("attendance", {"day": "today", "part": "most of it"}, "ask_part"),
        ("attendance", DAY | {"overtime_hours": "two"}, "bad_overtime"),
        ("attendance", DAY | {"overtime_hours": "-2"}, "bad_overtime"),
        ("attendance", DAY | {"overtime_said": "true"}, "bad_overtime"),
        ("attendance", DAY | {"overtime_said": "true", "overtime_hours": ""}, "bad_overtime"),
        ("attendance", DAY | {"overtime_said": "maybe"}, "bad_overtime"),
        ("attendance", DAY | {"overtime_hours": "2.5", "overtime_minutes": "30"}, "bad_overtime"),
        ("attendance", DAY | {"for_another_worker": "maybe"}, "ask_other_id"),
        ("attendance", DAY | {"for_another_worker": "True"}, "ask_other_id"),
        ("times", {"came": "8:30"}, "ask_day"),
        ("times", {"day": "today", "came": "8:30", "came_part": "early"}, "ask_part_of_day"),
        ("times", {"day": "today", "came": "half past eight"}, "bad_time"),
        ("transport", {"way": "to_site", "status": "unsure"}, "ask_ride"),
        ("transport", {"way": "somewhere", "status": "late"}, "ask_way"),
        ("advance", {}, "ask_amount"),
        ("advance", {"amount_rupees": ""}, "ask_amount"),
        ("advance", {"amount_rupees": "two thousand"}, "ask_amount"),
        ("advance", {"amount_rupees": "2000 or 3000"}, "ask_amount"),
        ("advance", {"amount_rupees": "2,00"}, "ask_amount"),
        ("advance", {"amount_rupees": "2000.50"}, "ask_amount"),
        ("advance", {"amount_rupees": "nan"}, "ask_amount"),
        ("advance", {"amount_rupees": "9" * 40}, "ask_amount"),
        ("advance", {"amount_rupees": ["2000"]}, "ask_amount"),
        ("advance", {"amount_rupees": True}, "ask_amount"),
        ("leave", {"number_of_days": "3"}, "ask_leave_start"),
        ("leave", {"first_day": "soon", "number_of_days": "3"}, "ask_leave_start"),
        ("leave", {"first_day": "date", "first_date": "the 26th", "number_of_days": "3"}, "ask_leave_start"),
        ("leave", {"first_day": "tomorrow"}, "ask_leave_length"),
        ("leave", {"first_day": "tomorrow", "number_of_days": "a few"}, "ask_leave_length"),
        ("material", {"material": "Cement", "quantity": "a lot"}, "say_again"),
        ("equipment", {"item": "Helmet", "count": "some"}, "say_again"),
        ("work-update", {"summary": "काम चल रहा है", "blocked": "partly"}, "say_again"),
        ("work-update", {"summary": "काम चल रहा है", "finished_task": "nearly"}, "say_again"),
    ],
)
def test_unclear_values_are_asked_for_and_never_guessed(tool, db, path, fields, question):
    asked = tool(path, **fields)
    assert (asked["status"], asked["say"], asked["draft_id"]) == ("ask", say("hi-IN", question), "")
    for table in (Attendance, DayTimes, Report):
        assert rows(db, table) == []


def test_an_unclear_kind_of_cancel_is_asked_for(tool):
    assert "क्या रद्द करना है?" in tool("cancel", what="that thing")["say"]


@pytest.mark.parametrize("amount", ["2000", "2000.0", "2,000", " 2000 ", "२०००", 2000, 2000.0])
def test_a_clear_amount_is_noted(tool, amount):
    assert "2000 रुपये" in tool("advance", amount_rupees=amount)["say"]


def test_an_unclear_correction_leaves_the_note_until_it_is_clear(tool, db, yes):
    tool("advance", amount_rupees="2000")
    assert tool("advance", amount_rupees="more")["status"] == "ask"
    assert tool("advance", amount_rupees="3000")["status"] == "done"
    yes()
    assert [report.amount_paise for report in rows(db, Report)] == [300_000]


def test_an_unclear_value_is_not_taken_for_what_is_saved(tool, yes):
    saved = tool("material", material="Cement")
    yes(saved)
    assert tool("material", material="Cement", quantity="plenty")["status"] == "ask"


def test_other_choices_in_any_letter_case(tool):
    leave = tool("leave", first_day="Day after tomorrow", number_of_days="2.0")
    assert "27 दिसंबर से 28 दिसंबर तक" in leave["say"]
    assert tool("transport", way=" To_Site ", status="Picked Up")["status"] == "done"
    assert "8:30" in tool("times", day="TODAY", came=" 8:30 ", came_part="Morning")["say"]


@pytest.mark.parametrize("danger", [None, "", "maybe", "not sure", "0", 0, "null", [], "true", "True", "missing"])
def test_danger_that_is_not_a_clear_no_is_danger(tool, db, danger):
    fields = {} if danger == "missing" else {"danger": danger}
    asked = tool("safety", summary="रेलिंग टूटी है", summary_en="Railing broken", **fields)
    assert asked["say"] == say("hi-IN", "ask_danger", said="रेलिंग टूटी है")
    assert [row.said for row in rows(db, Alert)] == ["रेलिंग टूटी है"]


@pytest.mark.parametrize("danger", ["false", "False", " FALSE ", "no", False])
def test_a_clear_no_is_not_danger(tool, db, danger):
    assert tool("safety", summary="रेलिंग टूटी है", danger=danger)["status"] == "done"
    assert rows(db, Alert) == []


@pytest.mark.parametrize("body", [{}, b"", b"not json", b"[]", b"null", b"\xff", b"[" * 5000])
def test_danger_is_recorded_from_an_empty_request(raw, db, body):
    assert raw("safety", body)["say"].startswith(say("hi-IN", "danger_to_check"))
    assert [(row.said, row.state) for row in rows(db, Alert)] == [("Danger, no details given", "to_confirm")]


@pytest.mark.parametrize(
    "body",
    [
        {}, b"", b"not json", b"[]", {"phone": RAMESH}, {"interaction_id": "1"}, {"language_name": "Hindi"},
        {"interaction_id": "", "phone": None, "language_name": "null"}, {"interaction_id": {}, "phone": []},
    ],
)
def test_a_call_always_starts_with_a_greeting(raw, body):
    start = raw("caller", body)
    known = isinstance(body, dict) and body.get("phone") == RAMESH
    assert (start["known"], start["draft_id"]) == (known, "")
    name, *asked = ("Ramesh Yadav", "ask_topic") if known else ("", "not_registered", "ask_identity", "ask_visitor")
    assert start["greeting"] == " ".join([hello("hi-IN", FRIDAY, name), *(say("hi-IN", key) for key in asked)])


def test_a_call_starts_even_when_the_app_fails(raw, monkeypatch):
    def broken(*_args, **_more):
        raise RuntimeError

    monkeypatch.setattr("app.tools.greet", broken)
    monkeypatch.setattr("app.tools.site_now", lambda: FRIDAY)
    start = raw("caller", {"language_name": " odia "})
    assert (start["known"], start["draft_id"]) == (False, "")
    assert start["greeting"] == f"{hello('od-IN', FRIDAY)} {say('od-IN', 'ask_identity')}"


@pytest.mark.parametrize("phone", [RAMESH, "910000000001.0", 910000000001.0, " +91 00000 00001 "])
def test_a_phone_number_sent_as_a_number_is_known(raw, phone):
    assert raw("caller", {"phone": phone})["known"] is True


def test_a_whole_call_without_an_interaction_id(raw, db):
    raw("caller", {"phone": RAMESH})
    raw("advance", {"phone": RAMESH, "amount_rupees": "2000"})
    asked = raw("request", {"phone": RAMESH, "finished": "true"})
    yes = {"draft_id": asked["draft_id"], "answer": "yes"}
    saved = raw("confirm", yes)
    assert saved["status"] == "saved" and raw("confirm", yes) == saved
    assert len(rows(db, Call)) == len(rows(db, Report)) == 1


def test_later_requests_find_the_call_by_phone(raw, db):
    raw("caller", {"interaction_id": "with-id", "phone": RAMESH})
    raw("advance", {"phone": RAMESH, "amount_rupees": "2000"})
    asked = raw("request", {"phone": RAMESH, "finished": "true"})
    assert [call.id for call in rows(db, Call)] == ["with-id"]
    body = {"interaction_id": "with-id", "draft_id": asked["draft_id"], "answer": "yes"}
    assert raw("confirm", body)["status"] == "saved"


def test_a_new_call_without_an_id_never_joins_the_last_one(raw):
    shared = {"phone": "+910000000005"}
    raw("caller", shared)
    assert raw("identity", shared | {"employee_id": "1005.0"})["status"] == "identified"
    assert raw("caller", shared)["known"] is False
    assert raw("advance", shared | {"amount_rupees": "500"})["status"] == "ask"


def test_requests_without_id_and_phone_do_not_meet(raw, db):
    raw("advance", {"amount_rupees": "2000"})
    raw("advance", {"amount_rupees": "2000"})
    assert len({call.phone for call in rows(db, Call)}) == 2


def test_another_phone_cannot_confirm_by_draft(raw, db):
    raw("advance", {"interaction_id": "1", "phone": RAMESH, "amount_rupees": "2000"})
    asked = raw("request", {"interaction_id": "1", "phone": RAMESH, "finished": "true"})
    yes = {"phone": "+910000000002", "draft_id": asked["draft_id"], "answer": "yes"}
    assert raw("confirm", yes)["status"] == "not_saved"
    assert rows(db, Report) == []


@pytest.mark.parametrize(
    "fields", [{"answer": "yes"}, {"draft_id": "", "answer": "yes"}, {"draft_id": "same"}, {"draft_id": "same", "answer": "hmm"}]
)
def test_an_unclear_answer_is_asked_once_more_in_other_words(tool, db, fields):
    tool("advance", amount_rupees="2000")
    asked = tool("request", finished=True)
    fields = {key: asked["draft_id"] if value == "same" else value for key, value in fields.items()}
    again = tool("confirm", **fields)
    assert (again["status"], again["draft_id"]) == ("confirm", asked["draft_id"]) and again["say"] == say("hi-IN", "say_yes")
    assert rows(db, Report) == []
    assert tool("confirm", draft_id=asked["draft_id"], answer="YES")["status"] == "saved"


def test_an_alert_answer_without_its_call_saves_nothing(raw):
    assert raw("alert-answer", {"answer": "safe"})["status"] == "failed"


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("value", ["", "xyz", "True", "2.0", "-1", "9" * 30, "x" * 3000, None, [], {"a": 1}, 1e30])
def test_no_value_in_any_field_breaks_an_endpoint(client, raw, db, path, value):
    route = next(route for route in router.routes if route.path == f"/tools/{path}")
    shape = route.endpoint.__annotations__["body"].__origin__
    for name in shape.model_fields:
        reply = raw(path, {"interaction_id": "1", "phone": RAMESH} | {name: value}, 404 if (
            name in ("emergency_call_id", "call_back_id") and value not in ("", None, [], {"a": 1})
        ) else 200)
        assert reply.get("say") or reply.get("greeting") or reply["detail"].startswith("No such")
        assert reply.get("status") != "failed" or path in ("alert-answer", "call-back-answer", "sales")
    assert rows(db, Attendance) == rows(db, Report) == []


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_new_questions_exist_in_every_language(tool, code):
    name = LANGUAGES[code]["name"].upper()
    call = {"phone": "", "interaction": code}
    tool("caller", **call, language_name=f" {name} ")
    assert say(code, "ask_day") != say(code, "say_again")
    asked = tool("identity", **call)
    assert asked["status"] == "ask" and asked["say"]
