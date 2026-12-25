from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.config import Settings
from app.deps import site_now
from app.main import create_app
from app.models import Alert, Attendance, Call, Report, Worker
from tests.conftest import BEARER, FRIDAY, RAMESH


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic x"}])
def test_tools_need_the_secret(client, headers):
    body = {"interaction_id": "1", "phone": RAMESH}
    assert client.post("/tools/caller", json=body, headers=headers).status_code == 401


def test_tools_stay_closed_when_no_secret_is_set(engine, sarvam):
    app = create_app(Settings(_env_file=None, morning_summary="off"), engine=engine, sarvam=sarvam)
    with TestClient(app) as client:
        body = {"interaction_id": "1"}
        response = client.post("/tools/caller", json=body, headers={"Authorization": "Bearer "})
    assert response.status_code == 503


@pytest.mark.parametrize("phone", [RAMESH, "910000000001", "0000000001", "+91 00000-00001"])
def test_known_caller_is_found_by_number(tool, phone):
    found = tool("caller", phone=phone)
    assert (found["known"], found["verified"], found["name"]) == (True, True, "Ramesh Yadav")
    assert (found["site"], found["language_name"]) == ("Neem Tower", "Hindi")
    assert found["attendance_today"] is False
    assert found["greeting"].startswith("नमस्ते Ramesh Yadav")
    assert not any("0000000001" in str(value) for value in found.values())


def test_unknown_caller_keeps_the_agents_language(tool):
    assert tool("caller", phone="+910000099999", language_name="Odia")["language"] == "od-IN"
    other = tool("caller", phone="+910000099999", language_name="Assamese", interaction="2")
    assert (other["known"], other["language"]) == (False, "hi-IN")
    assert "नाम और साइट" in other["greeting"]


def test_repeated_lookup_makes_one_call(tool, db):
    assert tool("caller") == tool("caller")
    assert len(rows(db, Call)) == 1


def test_hidden_numbers_do_not_share_a_caller(tool, db):
    assert not tool("caller", phone="", interaction="1")["known"]
    assert not tool("caller", phone="anonymous", interaction="2")["known"]
    assert len({call.phone for call in rows(db, Call)}) == 2


def test_attendance_is_saved_only_after_confirm(tool, db):
    draft = tool("attendance", day="today", part="full", overtime_hours="2", overtime_minutes="30")
    assert draft["status"] == "confirm"
    assert "पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट" in draft["say"]
    assert rows(db, Attendance) == []
    assert tool("confirm", draft_id=draft["draft_id"], answer="yes")["status"] == "saved"
    [row] = rows(db, Attendance)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 25), 2, 150)
    assert tool("caller")["attendance_today"] is True


def test_attendance_can_go_back_and_forth_in_one_call(tool, db, client):
    for minute, (part, half_days) in enumerate([("full", 2), ("half", 1), ("full", 2), ("half", 1)]):
        client.app.dependency_overrides[site_now] = lambda minute=minute: FRIDAY.replace(minute=minute)
        draft = tool("attendance", day="today", part=part)
        tool("confirm", draft_id=draft["draft_id"], answer="yes")
        assert [row.half_days for row in rows(db, Attendance)] == [half_days]


def test_retried_requests_never_duplicate(tool, db):
    first = tool("advance", amount_rupees=2000)
    assert tool("advance", amount_rupees=2000) == first
    saved = tool("confirm", draft_id=first["draft_id"], answer="yes")
    assert tool("confirm", draft_id=first["draft_id"], answer="yes") == saved
    assert tool("advance", amount_rupees=2000) == saved
    [report] = rows(db, Report)
    assert (report.amount_paise, report.routed_to, report.status) == (200_000, "manager", "open")


def test_late_retry_does_not_confirm_the_next_request(tool, db):
    advance = tool("advance", amount_rupees=2000)
    tool("confirm", draft_id=advance["draft_id"], answer="yes")
    tool("equipment", summary="दो हेलमेट चाहिए", summary_en="Needs two helmets")
    tool("confirm", draft_id=advance["draft_id"], answer="yes")
    assert [report.topic for report in rows(db, Report)] == ["advance"]


def test_no_or_an_unknown_draft_saves_nothing(tool, db):
    draft = tool("advance", amount_rupees=2000)
    assert tool("confirm", draft_id="made-up", answer="yes")["status"] == "not_saved"
    assert tool("confirm", draft_id=draft["draft_id"], answer="no")["status"] == "not_saved"
    assert tool("confirm", draft_id=draft["draft_id"], answer="yes")["status"] == "not_saved"
    assert rows(db, Report) == []


def test_one_call_cannot_confirm_for_another(tool, db):
    draft = tool("advance", amount_rupees=2000)
    tool("confirm", draft_id=draft["draft_id"], answer="yes")
    other = tool("confirm", phone="+910000000002", interaction="2", draft_id=draft["draft_id"], answer="yes")
    assert other["status"] == "not_saved"
    assert len(rows(db, Report)) == 1


@pytest.mark.parametrize(
    ("name", "question"),
    [("attendance", "आज की बात है"), ("advance", "कितने रुपये"), ("leave", "किस दिन से")],
)
def test_missing_details_are_asked_for(tool, name, question):
    result = tool(name)
    assert result["status"] == "ask" and question in result["say"]


def test_leave_days_are_worked_out_here(tool, db):
    draft = tool("leave", first_day="tomorrow", number_of_days="3", summary_en="Going home")
    assert "26 दिसंबर से 28 दिसंबर तक, 3 दिन" in draft["say"]
    tool("confirm", draft_id=draft["draft_id"], answer="yes")
    [report] = rows(db, Report)
    assert (report.leave_from, report.leave_to) == (date(2026, 12, 26), date(2026, 12, 28))


@pytest.mark.parametrize(
    ("name", "topic", "route"),
    [
        ("wages", "wages", "manager"),
        ("equipment", "tools", "supervisor"),
        ("work-update", "work_update", "supervisor"),
    ],
)
def test_other_topics_are_routed(tool, db, name, topic, route):
    draft = tool(name, summary="बात", summary_en="Something")
    tool("confirm", draft_id=draft["draft_id"], answer="yes")
    [report] = rows(db, Report)
    assert (report.topic, report.routed_to, report.summary) == (topic, route, "बात")


def test_todays_work_saves_nothing(tool, db):
    result = tool("todays-work")
    assert result["status"] == "done" and "ईंट की चिनाई" in result["say"]
    assert rows(db, Report) == []


def test_danger_is_on_the_console_before_confirm(tool, db, client):
    first = tool("safety", summary="रेलिंग टूटी है", summary_en="Railing is broken")
    assert "सुपरवाइज़र को अभी" in first["say"] and first["status"] == "confirm"
    tool("safety", summary="रेलिंग टूटी है", summary_en="Railing is broken")
    assert len(rows(db, Alert)) == 1
    assert rows(db, Report) == []
    assert "रेलिंग टूटी है" in client.get("/").text
    tool("confirm", draft_id=first["draft_id"], answer="yes")
    [report] = rows(db, Report)
    assert report.danger and report.routed_to == "manager"


def test_safety_without_danger_raises_no_alert(tool, db):
    draft = tool("safety", summary="रास्ता गंदा है", danger="false")
    tool("confirm", draft_id=draft["draft_id"], answer="yes")
    assert rows(db, Alert) == []
    assert rows(db, Report)[0].routed_to == "supervisor"


def test_unknown_caller_registers_then_reports(tool, db):
    stranger = {"phone": "+910000099999", "interaction": "9"}
    assert "नाम और साइट" in tool("advance", amount_rupees=500, **stranger)["say"]
    assert tool("identity", name="रतन", **stranger)["status"] == "ask"
    draft = tool("identity", name="रतन", site="नीम टावर", **stranger)
    assert len(rows(db, Worker)) == 8
    tool("confirm", draft_id=draft["draft_id"], answer="yes", **stranger)
    tool("confirm", draft_id=draft["draft_id"], answer="yes", **stranger)
    assert len(rows(db, Worker)) == 9
    assert tool("caller", **{**stranger, "interaction": "10"})["verified"] is False
    assert tool("advance", amount_rupees=500, **stranger)["status"] == "confirm"


def test_danger_from_a_hidden_number_is_recorded(tool, db):
    result = tool("safety", phone="", summary="आग लगी है")
    assert result["status"] == "ask"
    assert len(rows(db, Alert)) == 1


def test_replies_use_the_workers_language(tool):
    assert "আধা দিন" in tool("attendance", day="today", phone="+910000000004", part="half")["say"]


def test_calls_at_the_same_moment_do_not_mix(client, db):
    """Six workers call at once, and each one only gets their own day."""

    def whole_call(number):
        def post(path, **fields):
            body = {"interaction_id": f"call-{number}", "phone": phones[number], **fields}
            return client.post(f"/tools/{path}", json=body, headers=BEARER).json()

        post("caller")
        asked = post("attendance", day="today", part="full", overtime_hours=number)
        return post("confirm", draft_id=asked["draft_id"], answer="yes")["status"]

    phones = {worker.id: worker.phone for worker in db.exec(select(Worker)) if worker.id not in (5, 7)}
    with ThreadPoolExecutor(len(phones)) as callers:
        assert set(callers.map(whole_call, phones)) == {"saved"}
    db.expire_all()
    marked = {row.worker_id: row.overtime_minutes // 60 for row in db.exec(select(Attendance))}
    assert marked == {number: number for number in phones}


def test_three_reports_in_one_breath_are_saved_one_after_another(tool, db):
    ladder = {"summary": "दूसरी मंज़िल की सीढ़ी टूटी है", "summary_en": "The ladder on the second floor is broken"}
    drafts = [tool("safety", **ladder)]
    assert ladder["summary"] in drafts[0]["say"]
    assert tool("confirm", draft_id=drafts[0]["draft_id"], answer="yes")["status"] == "saved"
    for name, fields in {
        "attendance": {"day": "today", "part": "half"},
        "advance": {"amount_rupees": 2000, "summary": "दवा के लिए", "summary_en": "For medicine"},
    }.items():
        drafts.append(tool(name, **fields))
        assert ladder["summary"] not in drafts[-1]["say"]
        assert tool("confirm", draft_id=drafts[-1]["draft_id"], answer="yes")["status"] == "saved"
    assert len({draft["draft_id"] for draft in drafts}) == 3
    assert [report.topic for report in rows(db, Report)] == ["safety", "advance"]
    assert len(rows(db, Attendance)) == len(rows(db, Alert)) == 1


def test_a_day_that_is_already_recorded_is_told_and_a_different_one_is_offered(tool, db):
    draft = tool("attendance", day="today", part="full")
    tool("confirm", draft_id=draft["draft_id"], answer="yes")
    again = tool("attendance", day="today", part="full", interaction="2")
    assert again["status"] == "saved" and again["draft_id"] == ""
    assert again["say"].startswith("आज की हाज़िरी पहले से दर्ज है: पूरा दिन, ओवरटाइम नहीं।")
    other = tool("attendance", day="today", part="half", interaction="2")
    assert other["status"] == "confirm" and "अब यह होगी: आधा दिन" in other["say"]


def test_material_is_read_back_in_the_callers_words(tool, db):
    words = {"material": "Cement", "quantity": "5", "unit": "bags", "summary": "सीमेंट चाहिए"}
    assert "सीमेंट, 5 बोरी।" in tool("material", name_said="सीमेंट", unit_said="बोरी", **words)["say"]
    draft = tool("material", interaction="2", **words)
    assert "सीमेंट चाहिए, 5।" in draft["say"]
    tool("confirm", draft_id=draft["draft_id"], answer="yes", interaction="2")
    [report] = rows(db, Report)
    assert (report.item, report.quantity, report.spoken) == ("Cement", "5 bags", "सीमेंट चाहिए, 5")
