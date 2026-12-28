from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.config import Settings
from app.deps import site_now
from app.languages import say
from app.main import create_app
from app.models import Alert, Attendance, Call, Report, Site, Worker
from app.passwords import hash_password
from tests.conftest import BEARER, FRIDAY, OTHER_PHONE, RAMESH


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
    assert say("hi-IN", "greet_unknown") in other["greeting"]


def test_repeated_lookup_makes_one_call(tool, db):
    assert tool("caller") == tool("caller")
    assert len(rows(db, Call)) == 1


def test_hidden_numbers_do_not_share_a_caller(tool, db):
    assert not tool("caller", phone="", interaction="1")["known"]
    assert not tool("caller", phone="anonymous", interaction="2")["known"]
    assert len({call.phone for call in rows(db, Call)}) == 2


def test_attendance_is_saved_only_after_the_yes_at_the_end(tool, db, yes):
    noted = tool("attendance", day="today", part="full", overtime_hours="2", overtime_minutes="30")
    assert (noted["status"], noted["draft_id"]) == ("done", "")
    assert "आज पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट" in noted["say"]
    end = tool("request", finished=True)
    assert end["status"] == "confirm" and "आज पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट" in end["say"]
    assert rows(db, Attendance) == []
    assert yes(end)["status"] == "saved"
    [row] = rows(db, Attendance)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 25), 2, 150)
    assert tool("caller")["attendance_today"] is True


def test_attendance_can_go_back_and_forth_in_one_call(tool, db, client, yes):
    for minute, (part, half_days) in enumerate([("full", 2), ("half", 1), ("full", 2), ("half", 1)]):
        client.app.dependency_overrides[site_now] = lambda minute=minute: FRIDAY.replace(minute=minute)
        draft = tool("attendance", day="today", part=part)
        yes(draft)
        assert [row.half_days for row in rows(db, Attendance)] == [half_days]


def test_retried_requests_never_duplicate(tool, db):
    for _ in range(2):
        assert tool("advance", amount_rupees=2000)["status"] == "done"
        assert [note["topic"] for note in rows(db, Call)[0].noted] == ["advance"]
    end = tool("request", finished=True)
    saved = tool("confirm", draft_id=end["draft_id"], answer="yes")
    assert tool("confirm", draft_id=end["draft_id"], answer="yes") == saved
    assert tool("advance", amount_rupees=2000)["status"] == "saved"
    [report] = rows(db, Report)
    assert (report.amount_paise, report.routed_to, report.status) == (200_000, "manager", "open")


def test_late_retry_does_not_confirm_the_next_request(tool, db):
    tool("advance", amount_rupees=2000)
    end = tool("request", finished=True)
    tool("confirm", draft_id=end["draft_id"], answer="yes")
    tool("equipment", summary="दो हेलमेट चाहिए", summary_en="Needs two helmets")
    tool("confirm", draft_id=end["draft_id"], answer="yes")
    assert [report.topic for report in rows(db, Report)] == ["advance"]


def test_no_or_an_unknown_draft_saves_nothing(tool, db):
    tool("advance", amount_rupees=2000)
    end = tool("request", finished=True)
    assert tool("confirm", draft_id="unknown", answer="yes")["status"] == "not_saved"
    asked = tool("confirm", draft_id=end["draft_id"], answer="no")
    assert asked["status"] == "confirm" and asked["say"] == "क्या बदलना है?"
    assert rows(db, Report) == []


def test_one_call_cannot_confirm_for_another(tool, db):
    tool("advance", amount_rupees=2000)
    end = tool("request", finished=True)
    for _ in range(2):
        other = tool("confirm", phone="+910000000002", interaction="2", draft_id=end["draft_id"], answer="yes")
        assert other["status"] == "not_saved" and rows(db, Report) == []
    saved = tool("confirm", draft_id=end["draft_id"], answer="yes")
    assert saved["status"] == "saved"
    # Nor does the other call hear what was said to the first one.
    late = tool("confirm", phone="+910000000002", interaction="2", draft_id=end["draft_id"], answer="yes")
    assert late["status"] == "not_saved" and late["say"] != saved["say"]


@pytest.mark.parametrize(
    ("name", "question"),
    [("attendance", "आज की बात है"), ("advance", "कितने रुपये"), ("leave", "किस दिन से")],
)
def test_missing_details_are_asked_for(tool, name, question):
    result = tool(name)
    assert result["status"] == "ask" and question in result["say"]


def test_leave_days_are_worked_out_here(tool, db, yes):
    draft = tool("leave", first_day="tomorrow", number_of_days="3", summary_en="I am going home")
    assert "26 दिसंबर से 28 दिसंबर तक की छुट्टी" in draft["say"]
    yes(draft)
    [report] = rows(db, Report)
    assert (report.leave_from, report.leave_to) == (date(2026, 12, 26), date(2026, 12, 28))


@pytest.mark.parametrize(
    ("name", "topic", "route"),
    [
        ("equipment", "tools", "supervisor"),
        ("work-update", "work_update", "supervisor"),
    ],
)
def test_other_topics_are_routed(tool, db, name, topic, route, yes):
    draft = tool(name, summary="बात", summary_en="Something")
    yes(draft)
    [report] = rows(db, Report)
    assert (report.topic, report.routed_to, report.summary) == (topic, route, "बात")


def test_todays_work_saves_nothing(tool, db):
    result = tool("todays-work")
    assert result["status"] == "done" and "ईंट की चिनाई" in result["say"]
    assert rows(db, Report) == []


def test_a_question_about_pay_is_answered_and_saves_nothing(tool, db):
    told = tool("wages", summary="मेरे कितने पैसे बने", summary_en="Asks about pay")
    assert told["status"] == "done" and "रुपये बाकी हैं" in told["say"] and "लिख लिया" not in told["say"]
    assert rows(db, Call)[0].noted == [] and rows(db, Report) == []


def test_a_danger_is_asked_about_before_anything_else(tool, db, client):
    first = tool("safety", summary="रेलिंग टूटी है", summary_en="Railing is broken")
    assert first["status"] == "confirm" and "रेलिंग टूटी है। अभी मैनेजर को अलर्ट भेज दूँ?" == first["say"]
    assert tool("safety", summary="रेलिंग टूटी है", summary_en="Railing is broken") == first
    [alert] = rows(db, Alert)
    assert alert.state == "asking" and rows(db, Report) == []
    assert "रेलिंग टूटी है" in client.get("/").text
    tool("confirm", draft_id=first["draft_id"], answer="yes")
    [report] = rows(db, Report)
    assert report.danger and report.routed_to == "manager"


def test_what_the_agent_sends_together_with_a_danger_is_noted(tool, db):
    asked = tool("safety", summary="रेलिंग टूटी है", summary_en="Railing is broken")
    also = tool("advance", amount_rupees=2000)
    assert (also["status"], also["draft_id"], also["say"]) == ("confirm", asked["draft_id"], asked["say"])
    tool("confirm", draft_id=asked["draft_id"], answer="yes")
    assert "2000" in tool("request", finished=True)["say"]


FELL = "राजू छत से गिर गया है, बहुत खून बह रहा है"


@pytest.mark.parametrize("phone", [RAMESH, OTHER_PHONE])
@pytest.mark.parametrize(
    ("name", "fields"),
    [
        ("attendance", {"words": FELL, "day": "today", "part": "full"}),
        ("times", {"words": FELL, "day": "today", "came": "8", "came_part": "morning"}),
        ("transport", {"words": FELL, "way": "to_site", "status": "waiting"}),
        ("advance", {"summary": FELL, "amount_rupees": 2000}),
        ("advance", {"summary": FELL, "amount_rupees": 2000, "for_employee_id": "9999"}),
        ("leave", {"summary": FELL, "first_day": "tomorrow", "number_of_days": 1}),
        ("material", {"summary": FELL, "material": "Cement", "quantity": 5, "unit": "bags"}),
        ("equipment", {"summary": FELL, "item": "Helmet", "count": 1}),
        ("work-update", {"summary": FELL}),
        ("wages", {"summary": FELL}),
        ("identity", {"words": FELL, "employee_id": "9999"}),
        ("message", {"summary": FELL}),
    ],
)
def test_a_danger_is_heard_whichever_tool_the_agent_takes(tool, sarvam, db, name, fields, phone):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    heard = tool(name, phone=phone, **fields)
    [alert] = rows(db, Alert)
    assert (alert.said, alert.hurt) == (FELL, True)
    if phone == RAMESH:
        assert alert.state == "asking" and heard["status"] == "confirm" and heard["draft_id"]
        assert heard["say"].startswith(say("hi-IN", "call_112")) and heard["say"].endswith(say("hi-IN", "ask_danger", said=FELL))
    else:
        assert alert.state == "to_confirm" and heard["say"].startswith(say("hi-IN", "hurt_to_check"))
    tool(name, phone=phone, **fields)
    assert len(rows(db, Alert)) == 1


def test_a_danger_told_with_an_id_and_a_pin_is_asked_about_first(tool, sarvam, db):
    db.get(Worker, 1).pin_hash, db.get(Site, 1).worker_pins = hash_password("4729"), True
    db.commit()
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    heard = tool("identity", phone=OTHER_PHONE, words=FELL, employee_id="1001")
    assert heard["status"] == "confirm" and heard["say"].endswith(say("hi-IN", "ask_danger", said=FELL))
    after = tool("confirm", phone=OTHER_PHONE, draft_id=heard["draft_id"], answer="yes")
    assert after["say"].endswith(say("hi-IN", "ask_pin")) and [alert.state for alert in rows(db, Alert)] == ["live"]


def test_two_callers_who_tell_a_danger_with_their_id_are_two_alerts(tool, sarvam, db):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    for at, (number, words) in enumerate([("1001", FELL), ("1002", "यहाँ आग लग गई है")]):
        asked = tool("identity", phone=f"+1555010777{at}", interaction=f"{at}", words=words, employee_id=number)
        assert asked["status"] == "confirm" and words in asked["say"]
    assert [alert.said for alert in rows(db, Alert)] == [FELL, "यहाँ आग लग गई है"]


def test_a_danger_told_in_english_words_only_is_kept_when_nothing_can_be_sorted(tool, sarvam, db):
    sarvam.fail_on = {"decide"}
    tool("work-update", summary="राजू ऊपर से नीचे आ गया", summary_en="Raju fell down from the roof")
    assert [alert.said for alert in rows(db, Alert)] == ["राजू ऊपर से नीचे आ गया"]


def test_an_old_injury_in_the_words_is_no_danger(tool, sarvam, db):
    sarvam.script = {"danger": 0.05, "now": {"over": 0.95}}
    assert tool("advance", summary="पिछले महीने मैं गिर गया था, दवा के लिए पैसे चाहिए", amount_rupees=2000)["status"] == "done"
    assert rows(db, Alert) == [] and [note["topic"] for note in rows(db, Call)[0].noted] == ["advance"]


def test_the_same_danger_with_another_tool_is_no_answer_to_the_question(tool, sarvam, db):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    asked = tool("safety", summary=FELL)
    for _ in range(2):
        also = tool("attendance", words=FELL, day="today", part="full")
        assert (also["status"], also["draft_id"]) == ("confirm", asked["draft_id"])
    assert [(alert.state, alert.said) for alert in rows(db, Alert)] == [("asking", FELL)]
    assert [note["topic"] for note in rows(db, Call)[0].noted] == ["attendance"]


def test_safety_without_danger_raises_no_alert(tool, db, yes):
    draft = tool("safety", summary="रास्ता गंदा है", danger="false")
    yes(draft)
    assert rows(db, Alert) == []
    assert rows(db, Report)[0].routed_to == "supervisor"


def test_an_accident_is_asked_about_even_if_the_agent_says_it_is_no_danger(tool, sarvam, db):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    assert tool("safety", summary=FELL, danger="false")["status"] == "confirm"
    assert [alert.said for alert in rows(db, Alert)] == [FELL]


def test_a_danger_told_as_a_question_about_pay_is_kept_when_nothing_can_be_sorted(tool, sarvam, db):
    sarvam.fail_on = {"decide"}
    assert tool("wages", summary=FELL)["status"] == "confirm"
    assert [alert.said for alert in rows(db, Alert)] == [FELL]


def test_a_new_worker_hears_what_to_do_in_a_danger(tool, sarvam, db):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    db.get(Worker, 1).verified = False
    db.commit()
    assert "1 1 2" in tool("identity", employee_id="1001", words=FELL, phone="+910000099999", interaction="9")["say"]
    assert [alert.said for alert in rows(db, Alert)] == [FELL]


def test_unknown_caller_registers_then_reports(tool, db):
    stranger = {"phone": "+910000099999", "interaction": "9"}
    assert say("hi-IN", "ask_identity") in tool("advance", amount_rupees=500, **stranger)["say"]
    assert tool("identity", name="रतन", **stranger)["status"] == "ask"
    for _ in range(2):
        signed_up = tool("identity", name="रतन", site="नीम टावर", **stranger)
        assert signed_up["status"] == "identified"
        assert len(rows(db, Worker)) == 9
    assert tool("caller", **{**stranger, "interaction": "10"})["verified"] is False
    assert tool("advance", amount_rupees=500, **stranger)["status"] == "done"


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
        post("attendance", day="today", part="full", overtime_hours=number)
        asked = post("request", finished=True)
        return post("confirm", draft_id=asked["draft_id"], answer="yes")["status"]

    phones = {worker.id: worker.phone for worker in db.exec(select(Worker)) if worker.id not in (5, 7)}
    with ThreadPoolExecutor(len(phones)) as callers:
        assert set(callers.map(whole_call, phones)) == {"saved"}
    db.expire_all()
    marked = {row.worker_id: row.overtime_minutes // 60 for row in db.exec(select(Attendance))}
    assert marked == {number: number for number in phones}


def test_three_reports_in_one_breath_are_saved_with_one_yes(tool, db, yes):
    ladder = {"summary": "दूसरी मंज़िल की सीढ़ी टूटी है", "summary_en": "The ladder on the second floor is broken"}
    asked = tool("safety", **ladder)
    assert ladder["summary"] in asked["say"]
    assert yes(asked)["status"] == "saved"
    for name, fields in {
        "attendance": {"day": "today", "part": "half"},
        "advance": {"amount_rupees": 2000, "summary": "दवा के लिए", "summary_en": "For medicine"},
    }.items():
        noted = tool(name, **fields)
        assert noted["status"] == "done" and ladder["summary"] not in noted["say"]
    assert yes()["status"] == "saved"
    assert [report.topic for report in rows(db, Report)] == ["safety", "advance"]
    assert len(rows(db, Attendance)) == len(rows(db, Alert)) == 1


def test_a_day_that_is_already_recorded_is_told_and_a_different_one_is_noted(tool, db, yes):
    yes(tool("attendance", day="today", part="full"))
    again = tool("attendance", day="today", part="full", interaction="2")
    assert again["status"] == "saved" and again["draft_id"] == ""
    assert again["say"].startswith("आज की हाज़िरी पहले से दर्ज है: पूरा दिन, ओवरटाइम नहीं।")
    other = tool("attendance", day="today", part="half", interaction="2")
    assert other["status"] == "done" and "आज आधा दिन" in other["say"]
    yes(other, interaction="2")
    assert [row.half_days for row in rows(db, Attendance)] == [1]


def test_material_is_noted_in_the_callers_words(tool, db, yes):
    words = {"material": "Cement", "quantity": "5", "unit": "bags", "summary": "सीमेंट चाहिए"}
    assert "लिख लिया: सीमेंट, 5 बोरी।" in tool("material", name_said="सीमेंट", unit_said="बोरी", **words)["say"]
    draft = tool("material", interaction="2", **words)
    assert "लिख लिया: सीमेंट चाहिए, 5।" in draft["say"]
    yes(draft, interaction="2")
    [report] = rows(db, Report)
    assert (report.item, report.quantity, report.spoken) == ("Cement", "5 bags", "सीमेंट चाहिए, 5")
