"""The one phone tool that takes anything in the caller's own words."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from sqlmodel import select

from app import own_words
from app import sarvam as client_of
from app.models import Alert, Attendance, Call, DayTimes, Report, Review, Ride, Turn, Worker
from app.sarvam import SarvamUnavailable
from tests.conftest import BEARER, OTHER_PHONE, RAMESH
from tests.test_tools import rows

FULL = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
HALF = FULL | {"part": "half"}
ADVANCE = {"amount_rupees": 2000, "summary": "दो हज़ार एडवांस चाहिए", "summary_en": "Needs 2000 in advance"}
CEMENT = {
    "material": "Cement", "name_said": "सीमेंट", "quantity": 20, "unit": "bags", "unit_said": "बोरी",
    "summary": "बीस बोरी सीमेंट चाहिए", "summary_en": "20 bags of cement are needed",
}
WIRE = {"summary": "चौथी मंज़िल पर तार खुला है", "summary_en": "A wire is open on the fourth floor"}
LEAVE = {
    "first_day": "tomorrow", "first_date": 0, "first_month": 0, "last_day": "not_said", "last_date": 0,
    "last_month": 0, "number_of_days": 1, "summary": "कल छुट्टी चाहिए", "summary_en": "Leave tomorrow",
}
TIMES = {"day": "today", "came": "8:30", "came_part": "morning", "left": "", "left_part": "not_said"}
RIDE = {"way": "to_site", "status": "missed", "at": "", "at_part": "not_said"}
HELMET = {
    "item": "Helmet", "name_said": "हेलमेट", "count": 2, "summary": "दो हेलमेट चाहिए",
    "summary_en": "Two helmets are needed",
}
STUCK = {
    "blocked": True, "finished_task": False, "summary": "पानी नहीं है", "summary_en": "There is no water",
}


@pytest.fixture
def tell(tool, sarvam):
    def use(words, *records, topic=None, **script):
        more = {key: script.pop(key) for key in ("phone", "interaction") if key in script}
        if topic:
            script[topic] = 0.95
        sarvam.script, sarvam.records = script, list(records)
        return tool("request", words=words, **more)

    return use


@pytest.fixture
def yes(tool, sarvam):
    def use(draft, *records, **more):
        sarvam.script, sarvam.records = {}, list(records)
        return tool("confirm", draft_id=draft["draft_id"] if isinstance(draft, dict) else draft, answer="yes", **more)

    return use


@pytest.mark.parametrize(
    ("topic", "record", "heard", "table"),
    [
        ("attendance", FULL, "पूरा दिन", Attendance),
        ("times", TIMES, "8:30", DayTimes),
        ("transport", RIDE, "नहीं मिली", Ride),
        ("advance", ADVANCE, "2000 रुपये", Report),
        ("leave", LEAVE, "26 दिसंबर", Report),
        ("material", CEMENT, "सीमेंट, 20 बोरी", Report),
        ("tools", HELMET, "दो हेलमेट", Report),
        ("work_update", STUCK, "पानी नहीं है", Report),
        ("wages", None, "मज़दूरी", Report),
    ],
)
def test_every_kind_of_report_is_read_back_and_saved_after_yes(tell, yes, db, topic, record, heard, table):
    draft = tell("मेरी बात", *filter(None, [record]), topic=topic)
    assert draft["status"] == "confirm" and heard in draft["say"] and draft["draft_id"]
    assert rows(db, table) == []
    done = yes(draft)
    assert (done["status"], done["next_draft_id"]) == ("saved", "")
    assert len(rows(db, table)) == 1


def test_several_things_come_one_after_another(tell, yes, db):
    parts = [("attendance", "आज पूरा दिन"), ("material", "बीस बोरी सीमेंट"), ("leave", "कल छुट्टी")]
    first = tell("आज पूरा दिन, बीस बोरी सीमेंट और कल छुट्टी", FULL, parts=parts, attendance=0.9, material=0.9, leave=0.9)
    assert "पूरा दिन" in first["say"]
    second = yes(first, CEMENT)
    assert second["status"] == "saved" and "सीमेंट" in second["say"]
    assert second["next_draft_id"] not in ("", first["draft_id"])
    third = yes(second["next_draft_id"], LEAVE)
    assert "छुट्टी" in third["say"]
    last = yes(third["next_draft_id"])
    assert last["next_draft_id"] == ""
    assert len(rows(db, Attendance)) == 1
    assert [report.topic for report in rows(db, Report)] == ["material", "leave"]


def test_after_a_no_the_next_thing_still_comes(tool, tell, sarvam, db):
    parts = [("attendance", "आज पूरा दिन"), ("material", "बीस बोरी सीमेंट")]
    first = tell("आज पूरा दिन और बीस बोरी सीमेंट", FULL, parts=parts, attendance=0.9, material=0.9)
    sarvam.records = [CEMENT]
    after = tool("confirm", draft_id=first["draft_id"], answer="no")
    assert after["status"] == "not_saved" and "सीमेंट" in after["say"] and after["next_draft_id"]
    assert rows(db, Attendance) == []


def test_a_missing_detail_is_given_with_the_same_tool(tell, yes, db):
    asked = tell("एडवांस चाहिए", ADVANCE | {"amount_rupees": 0}, topic="advance")
    assert asked["status"] == "ask" and "कितने रुपये" in asked["say"] and asked["draft_id"] == ""
    draft = tell("दो हज़ार", ADVANCE)
    assert draft["status"] == "confirm"
    yes(draft)
    assert [report.amount_paise for report in rows(db, Report)] == [200_000]


def test_a_correction_changes_what_was_read_back(tell, yes, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    changed = tell("नहीं, आधा दिन", HALF, topic="attendance", answer={"change": 0.9})
    assert changed["status"] == "confirm" and "आधा दिन" in changed["say"]
    yes(changed)
    assert [row.half_days for row in rows(db, Attendance)] == [1]


def test_a_yes_in_words_saves_nothing_by_itself(tell, db):
    draft = tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    again = tell("हाँ, आज पूरा दिन काम किया", answer={"yes": 0.99}, topic="attendance")
    assert (again["status"], again["draft_id"]) == ("confirm", draft["draft_id"])
    assert rows(db, Attendance) == []


def test_the_same_request_twice_gives_the_same_answer(tell, yes, sarvam, db):
    first = tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    sarvam.calls.clear()
    assert tell("आज पूरा दिन काम किया", topic="attendance") == first
    assert sarvam.calls == []
    yes(first)
    after = tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    assert after["status"] == "saved" and "पहले से दर्ज है" in after["say"]
    assert len(rows(db, Attendance)) == 1


def test_a_retry_waits_for_the_first_answer(client, sarvam, db, monkeypatch):
    sarvam.script, sarvam.records = {"attendance": 0.95}, [FULL]
    slow = type(sarvam).decide

    def decide(self, state, questions):
        own_words.time.sleep(0.4)
        return slow(self, state, questions)

    monkeypatch.setattr(type(sarvam), "decide", decide)
    client.post("/tools/caller", json={"interaction_id": "1", "phone": RAMESH}, headers=BEARER)

    def send(_):
        body = {"interaction_id": "1", "phone": RAMESH, "words": "आज पूरा दिन काम किया"}
        return client.post("/tools/request", json=body, headers=BEARER).json()

    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(send, range(2))
    assert first == second and first["status"] == "confirm"
    assert sarvam.calls.count("extract") == 1


@pytest.mark.parametrize("request_first", [True, False])
def test_attendance_from_two_tools_is_saved_once(tool, tell, yes, db, request_first):
    parts = [("attendance", "आज पूरा दिन"), ("material", "बीस बोरी सीमेंट")]
    said = {"parts": parts, "attendance": 0.9, "material": 0.9}
    if request_first:
        draft = tell("आज पूरा दिन और बीस बोरी सीमेंट", FULL, **said)
        same = tool("attendance", day="today", part="full")
    else:
        same = tool("attendance", day="today", part="full")
        draft = tell("आज पूरा दिन और बीस बोरी सीमेंट", FULL, **said)
    assert same["draft_id"] == draft["draft_id"]
    after = yes(draft, CEMENT)
    assert len(rows(db, Attendance)) == 1 and "सीमेंट" in after["say"]
    yes(after["next_draft_id"])
    assert [report.topic for report in rows(db, Report)] == ["material"]


def test_attendance_told_twice_from_another_phone_waits_once(tool, tell, yes, sarvam, db):
    known(tool)
    yes(tool("attendance", phone=OTHER_PHONE, day="today", part="full"), phone=OTHER_PHONE)
    after = tell("आज पूरा दिन काम किया", FULL, topic="attendance", phone=OTHER_PHONE)
    assert after["status"] == "saved"
    assert len(rows(db, Review)) == 1 and rows(db, Attendance) == []


def test_another_tool_does_not_push_out_what_was_read_back(tool, tell, yes, db):
    cement = tell("बीस बोरी सीमेंट चाहिए", CEMENT, topic="material")
    full = tool("attendance", day="today", part="full")
    assert full["draft_id"] != cement["draft_id"]
    after = yes(full, CEMENT)
    assert "सीमेंट" in after["say"]
    yes(after["next_draft_id"])
    assert len(rows(db, Attendance)) == 1 and len(rows(db, Report)) == 1


def test_a_danger_is_on_the_console_before_any_yes(tell, yes, db, phones):
    draft = tell("चौथी मंज़िल पर तार खुला है", WIRE, danger=0.9, safety=0.9)
    assert draft["status"] == "confirm" and draft["say"].startswith("ख़तरे की ख़बर")
    [alert] = rows(db, Alert)
    assert (alert.said, alert.worker_id) == ("चौथी मंज़िल पर तार खुला है", 1)
    assert len(phones.batches) == 1
    yes(draft)
    [report] = rows(db, Report)
    assert report.danger and report.routed_to == "manager"


@pytest.mark.parametrize("saved_between", [True, False])
@pytest.mark.parametrize("request_first", [True, False])
def test_a_danger_from_two_tools_is_one_alert_and_one_report(tool, tell, yes, sarvam, db, phones, request_first, saved_between):
    said = {"danger": 0.9, "safety": 0.9}

    def by_request():
        return tell("चौथी मंज़िल पर तार खुला है", WIRE, **said)

    def by_safety():
        return tool("safety", danger="true", summary="चौथी मंज़िल पर बिजली का तार खुला", summary_en="Open wire, floor 4")

    first, second = (by_request, by_safety) if request_first else (by_safety, by_request)
    draft = first()
    sarvam.same = {"1": 0.95}
    if saved_between:
        yes(draft)
        assert second()["draft_id"] == ""
    else:
        again = second()
        assert again["draft_id"] == draft["draft_id"]
        yes(again)
    [alert] = rows(db, Alert)
    assert " / " in alert.said and len(phones.batches) == 1
    assert len(rows(db, Report)) == 1


def test_a_second_danger_in_the_same_call_is_its_own_alert(tool, tell, sarvam, db):
    tool("safety", danger="true", summary="तार खुला है", summary_en="Open wire")
    sarvam.same = {"none": 0.9}
    tell("नीचे आग लग गई है", danger=0.9, safety=0.9)
    assert {alert.said for alert in rows(db, Alert)} == {"तार खुला है", "नीचे आग लग गई है"}


def test_two_dangers_count_as_two_when_no_model_can_compare(tool, tell, sarvam, db):
    tell("तार खुला है", WIRE, danger=0.9, safety=0.9)
    sarvam.fail_on = {"decide"}
    tool("safety", danger="true", summary="नीचे आग लगी है", summary_en="Fire below")
    assert len(rows(db, Alert)) == 2


def known(tool, phone=OTHER_PHONE, number="1001"):
    who = tool("identity", phone=phone, employee_id=number)
    return tool("confirm", phone=phone, draft_id=who["draft_id"], answer="yes")


def test_an_unknown_caller_is_asked_who_they_are(tell, sarvam, db):
    answer = tell("आज पूरा दिन काम किया", phone=OTHER_PHONE, topic="attendance")
    assert answer["status"] == "ask" and "कर्मचारी आईडी" in answer["say"]
    assert sarvam.calls == ["decide"] and rows(db, Report) == rows(db, Review) == []


def test_a_danger_from_an_unknown_caller_is_kept_and_asked_about_once(tool, tell, sarvam, yes, db):
    words = "चौथी मंज़िल पर तार खुला है"
    first = tell(words, phone=OTHER_PHONE, danger=0.9, safety=0.9)
    assert first["say"].startswith("ख़तरे की ख़बर") and "कर्मचारी आईडी" in first["say"]
    [alert] = rows(db, Alert)
    assert alert.worker_id is None
    sarvam.records = [WIRE]
    named = known(tool)
    assert named["status"] == "identified" and "तार खुला" in named["say"] and named["next_draft_id"]
    again = tell(words, phone=OTHER_PHONE, danger=0.9, safety=0.9)
    assert again["draft_id"] == named["next_draft_id"]
    yes(again, phone=OTHER_PHONE)
    assert len(rows(db, Alert)) == len(rows(db, Report)) == 1


def test_another_phone_is_told_nothing_private_and_waits_for_a_check(tool, tell, yes, db):
    known(tool)
    wages = tell("मेरा पैसा कितना बाकी है", topic="wages", phone=OTHER_PHONE)
    assert "दर्ज फ़ोन" in wages["say"] and "बाकी" not in wages["say"]
    assert "दर्ज फ़ोन" in tell("मेरा एडवांस रद्द करो", {"what": "advance"}, topic="cancel", phone=OTHER_PHONE)["say"]
    draft = tell("आज पूरा दिन काम किया", FULL, topic="attendance", phone=OTHER_PHONE)
    assert "जाँच" in yes(draft, phone=OTHER_PHONE)["say"]
    assert rows(db, Attendance) == [] and len(rows(db, Review)) == 1


def test_a_waiting_pin_is_still_asked_for(tool, tell, db):
    worker = db.get(Worker, 1)
    call_id = "20261225/abc-10:00:00"
    known(tool)
    call = db.get(Call, call_id)
    call.state = "pin"
    db.add_all([worker, call])
    db.commit()
    asked = tell("आज मेरा क्या काम है", topic="todays_work", phone=OTHER_PHONE)
    assert asked["status"] == "pin" and "पिन" in asked["say"]


def test_a_report_for_a_coworker(tell, yes, db):
    whose = {"name": "", "name_en": "", "site": "", "employee_id": "1002"}
    parts = [("attendance", "1002 ने आज पूरा दिन काम किया", True)]
    draft = tell("1002 ने आज पूरा दिन काम किया", whose, FULL, parts=parts, attendance=0.9)
    assert draft["status"] == "confirm" and "के लिए" in draft["say"]
    yes(draft)
    assert rows(db, Attendance) == [] and rows(db, Review)[0].worker_id == 2


def test_todays_work_and_cancelling(tell, yes, db):
    assert tell("आज क्या काम है", topic="todays_work")["status"] == "done"
    yes(tell("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance"))
    draft = tell("एडवांस रद्द करो", {"what": "advance"}, topic="cancel")
    assert "रद्द कर दूँ" in draft["say"]
    yes(draft)
    assert [report.status for report in rows(db, Report)] == ["cancelled"]
    assert tell("एडवांस रद्द करो वापस", {"what": "advance"}, topic="cancel")["status"] == "not_saved"


def test_goodbye_does_not_close_the_line(tell):
    assert tell("बस इतना ही", finished=0.99)["status"] == "done"
    assert tell("आज पूरा दिन काम किया", FULL, topic="attendance")["status"] == "confirm"


def test_what_is_never_understood_becomes_a_message(tell, yes, db):
    for words in ("अ", "ब"):
        assert tell(words)["status"] == "ask"
    assert "पूरी बात" in tell("स")["say"]
    draft = tell("मेरी पूरी बात", WIRE)
    assert draft["status"] == "confirm"
    assert yes(draft)["status"] == "saved"
    assert rows(db, Review)[0].topic == "message"
    assert tell("आज पूरा दिन काम किया", FULL, topic="attendance")["status"] == "confirm"


def test_without_words_it_asks_again(tool):
    assert tool("request")["status"] == "ask"
    assert tool("request", words={"a": 1})["status"] == "ask"


def test_sorting_goes_on_when_the_first_model_is_down(tell, sarvam):
    sarvam.fail_on = {"decide"}
    draft = tell("आज पूरा दिन काम किया", FULL, parts=[("attendance", "आज पूरा दिन काम किया")])
    assert draft["status"] == "confirm" and "पूरा दिन" in draft["say"]
    changed = tell("नहीं आधा दिन", HALF, parts=[("attendance", "नहीं आधा दिन")])
    assert "आधा दिन" in changed["say"]


def test_when_every_model_is_down_nothing_is_called_saved(tell, sarvam, client, db):
    sarvam.fail_on = {"decide", "split", "extract"}
    first = tell("आज पूरा दिन काम किया", FULL)
    assert first["status"] == "failed" and "फिर से बोलिए" in first["say"]
    assert "दर्ज नहीं हुई" in tell("आज पूरा दिन काम किया", FULL)["say"]
    assert client.app.state.health.phone_trouble is None
    danger = tell("यहाँ आग लग गई है")
    assert danger["say"].startswith("ख़तरे की ख़बर") and len(rows(db, Alert)) == 1
    sarvam.fail_on = set()
    back = tell("आज पूरा दिन काम किया", WIRE, topic="attendance")
    assert back["status"] == "confirm" and "तार खुला" in back["say"]


def test_what_waits_is_asked_for_again_when_a_model_fails_after_yes(tell, tool, sarvam, db):
    parts = [("attendance", "आज पूरा दिन"), ("material", "बीस बोरी सीमेंट")]
    draft = tell("आज पूरा दिन और बीस बोरी सीमेंट", FULL, parts=parts, attendance=0.9, material=0.9)
    sarvam.fail_on = {"extract"}
    after = tool("confirm", draft_id=draft["draft_id"], answer="yes")
    assert after["status"] == "saved" and "बीस बोरी सीमेंट" in after["say"] and after["next_draft_id"] == ""
    assert len(rows(db, Attendance)) == 1
    assert tool("confirm", draft_id=draft["draft_id"], answer="yes") == after


def test_the_words_are_on_the_page_of_the_call(tell, client, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    [turn] = db.exec(select(Turn)).all()
    assert "आज पूरा दिन काम किया" in client.get(f"/calls/{turn.call_id}").text


def test_all_requests_to_sarvam_share_one_time_limit(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(client_of.time, "monotonic", lambda: clock[0])
    allowed = []

    def method(request_options):
        allowed.append(request_options["timeout_in_seconds"])
        clock[0] += 3
        return "answer"

    service = client_of.Sarvam("key")
    with client_of.within(8.5):
        for _ in range(3):
            if client_of.time_left() < client_of.TOO_LATE:
                break
            service._call("chat", method)
        assert allowed == [8, 5.5, 2.5]
        with pytest.raises(SarvamUnavailable):
            service._call("chat", method)
    service._call("chat", method)
    assert allowed[-1] == client_of.QUICK


def test_the_day_is_the_one_of_the_site(tell, yes, db):
    yes(tell("आज पूरा दिन काम किया", FULL, topic="attendance"))
    assert rows(db, Attendance)[0].day == date(2026, 12, 25)


def test_nobody_waits_for_the_database_while_a_model_thinks(tell, yes, engine, sarvam, monkeypatch):
    checked = []

    def free(name, normal):
        def step(*given, **more):
            with engine.connect() as other:
                other.exec_driver_sql("PRAGMA busy_timeout=0")
                other.exec_driver_sql("BEGIN IMMEDIATE")
                other.rollback()
            checked.append(name)
            return normal(*given, **more)

        return step

    for name in ("decide", "extract"):
        monkeypatch.setattr(sarvam, name, free(name, getattr(sarvam, name)))
    parts = [("safety", "तार खुला है"), ("attendance", "आज पूरा दिन")]
    first = tell("तार खुला है और आज पूरा दिन", WIRE, parts=parts, danger=0.9, safety=0.9, attendance=0.9)
    second = yes(first, FULL)
    assert second["next_draft_id"]
    yes(second["next_draft_id"])
    assert tell("एडवांस चाहिए", ADVANCE | {"amount_rupees": 0}, topic="advance")["status"] == "ask"
    assert tell("दो हज़ार", ADVANCE)["status"] == "confirm"
    assert {"decide", "extract"} <= set(checked)


def test_a_new_question_is_not_taken_for_the_missing_detail(tell, yes, db):
    tell("एडवांस चाहिए", ADVANCE | {"amount_rupees": 0}, topic="advance")
    wages = tell("मेरा कितना पैसा बाकी है", topic="wages")
    assert wages["status"] == "confirm" and "मज़दूरी" in wages["say"]
    back = yes(wages, ADVANCE | {"amount_rupees": 0})
    assert "कितने रुपये" in back["say"]
    yes(tell("दो हज़ार", ADVANCE))
    assert [report.topic for report in rows(db, Report)] == ["wages", "advance"]
