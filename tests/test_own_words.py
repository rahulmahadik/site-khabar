"""The one phone tool that takes anything in the caller's own words."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from sqlmodel import select

from app import own_words
from app import sarvam as client_of
from app.languages import say
from app.models import Alert, Attendance, Call, DayTimes, Report, Review, Ride, Turn, Worker
from app.sarvam import SarvamUnavailable
from app.site_words import ALL, NO, YES, nothing_more, plain_no, plain_yes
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
    ],
)
def test_every_kind_of_report_is_noted_and_saved_with_the_last_yes(tell, tool, yes, db, topic, record, heard, table):
    noted = tell("साढ़े आठ बजे आया" if topic == "times" else "मेरी बात", record, topic=topic)
    assert (noted["status"], noted["draft_id"]) == ("done", "") and heard in noted["say"]
    end = tool("request", finished=True)
    assert end["status"] == "confirm" and heard in end["say"] and end["draft_id"]
    assert rows(db, table) == []
    done = yes(end)
    assert (done["status"], done["next_draft_id"]) == ("saved", "")
    assert len(rows(db, table)) == 1


def test_several_things_in_one_sentence_are_noted_together(tell, yes, db):
    parts = [("attendance", "आज पूरा दिन"), ("material", "बीस बोरी सीमेंट"), ("leave", "कल छुट्टी")]
    scores = {"attendance": 0.9, "material": 0.9, "leave": 0.9}
    noted = tell("आज पूरा दिन, बीस बोरी सीमेंट और कल छुट्टी", FULL, CEMENT, LEAVE, parts=parts, **scores)
    assert noted["status"] == "done" and all(word in noted["say"] for word in ("पूरा दिन", "सीमेंट, 20 बोरी", "छुट्टी"))
    yes()
    assert len(rows(db, Attendance)) == 1
    assert [report.topic for report in rows(db, Report)] == ["material", "leave"]


def test_a_missing_detail_is_given_with_the_same_tool(tell, yes, db):
    asked = tell("एडवांस चाहिए", ADVANCE | {"amount_rupees": 0}, topic="advance")
    assert asked["status"] == "ask" and "कितने रुपये" in asked["say"] and asked["draft_id"] == ""
    noted = tell("दो हज़ार", ADVANCE)
    assert noted["status"] == "done" and "2000" in noted["say"]
    yes()
    assert [report.amount_paise for report in rows(db, Report)] == [200_000]


def test_a_correction_changes_what_was_noted(tell, yes, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    changed = tell("नहीं, आधा दिन", HALF, topic="attendance", does={"changes": 0.9})
    assert changed["status"] == "done" and "अब यह लिखा है: आज आधा दिन" in changed["say"]
    yes()
    assert [row.half_days for row in rows(db, Attendance)] == [1]


def test_a_yes_before_the_summary_saves_nothing(tell, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    again = tell("हाँ, आज पूरा दिन काम किया", FULL, topic="attendance")
    assert again["status"] == "done"
    assert rows(db, Attendance) == [] and len(rows(db, Call)[0].noted) == 1


def test_the_same_request_twice_gives_the_same_answer(tell, yes, sarvam, db):
    first = tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    sarvam.calls.clear()
    assert tell("आज पूरा दिन काम किया", topic="attendance") == first
    assert sarvam.calls == []
    yes()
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
    assert first == second and first["status"] == "done"
    assert sarvam.calls.count("extract") == 1


@pytest.mark.parametrize("request_first", [True, False])
def test_attendance_from_two_tools_is_saved_once(tool, tell, yes, db, request_first):
    def by_request():
        parts = [("attendance", "आज पूरा दिन"), ("material", "बीस बोरी सीमेंट")]
        return tell("आज पूरा दिन और बीस बोरी सीमेंट", FULL, CEMENT, parts=parts, attendance=0.9, material=0.9)

    def by_attendance():
        return tool("attendance", day="today", part="full")

    for send in (by_request, by_attendance) if request_first else (by_attendance, by_request):
        assert send()["status"] == "done"
    yes()
    assert len(rows(db, Attendance)) == 1
    assert [report.topic for report in rows(db, Report)] == ["material"]


def test_attendance_told_twice_from_another_phone_waits_once(tool, tell, yes, sarvam, db):
    known(tool)
    yes(tool("attendance", phone=OTHER_PHONE, day="today", part="full"), phone=OTHER_PHONE)
    after = tell("आज पूरा दिन काम किया", FULL, topic="attendance", phone=OTHER_PHONE)
    assert after["status"] == "saved"
    assert len(rows(db, Review)) == 1 and rows(db, Attendance) == []


def test_another_tool_does_not_push_out_what_was_noted(tool, tell, yes, db):
    tell("बीस बोरी सीमेंट चाहिए", CEMENT, topic="material")
    assert "सीमेंट" not in tool("attendance", day="today", part="full")["say"]
    yes()
    assert len(rows(db, Attendance)) == 1 and len(rows(db, Report)) == 1


def test_a_danger_is_on_the_console_before_any_yes_and_nobody_is_called(tell, yes, db, phones):
    draft = tell("चौथी मंज़िल पर तार खुला है", danger=0.9, safety=0.9)
    assert draft["status"] == "confirm" and draft["say"] == say("hi-IN", "ask_danger", said="चौथी मंज़िल पर तार खुला है")
    [alert] = rows(db, Alert)
    assert (alert.said, alert.worker_id, alert.state) == ("चौथी मंज़िल पर तार खुला है", 1, "asking")
    assert phones.calls == []
    yes(draft)
    [report] = rows(db, Report)
    assert report.danger and report.routed_to == "manager" and len(phones.calls) == 1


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
        second()
    else:
        again = second()
        assert again["draft_id"] == draft["draft_id"]
        yes(again)
    [alert] = rows(db, Alert)
    assert " / " in alert.said and len(phones.calls) == 1
    assert len(rows(db, Report)) == 1


def test_a_second_danger_during_the_question_is_in_what_the_manager_reads(tool, tell, sarvam, yes, db):
    tool("safety", danger="true", summary="तार खुला है", summary_en="Open wire")
    sarvam.same = {"none": 0.9}
    both = tell("नीचे आग लग गई है", danger=0.9, safety=0.9)
    assert both["status"] == "confirm" and "तार खुला है" in both["say"] and "नीचे आग लग गई है" in both["say"]
    yes(both)
    [alert] = rows(db, Alert)
    assert alert.said == "तार खुला है / नीचे आग लग गई है" and alert.state == "live"


def test_a_second_danger_after_the_first_has_its_answer_is_its_own_alert(tell, sarvam, yes, db, phones):
    yes(tell("तार खुला है", danger=0.9, safety=0.9))
    sarvam.same = {"none": 0.9}
    yes(tell("नीचे आग लग गई है", danger=0.9, safety=0.9))
    assert [alert.said for alert in rows(db, Alert)] == ["तार खुला है", "नीचे आग लग गई है"]
    assert len(phones.calls) == 2


def test_two_dangers_from_two_tools_are_both_kept_when_no_model_can_compare(tool, tell, sarvam, db):
    tell("तार खुला है", danger=0.9, safety=0.9)
    sarvam.fail_on = {"decide"}
    asked = tool("safety", danger="true", summary="नीचे आग लगी है", summary_en="Fire below")
    assert "तार खुला है / नीचे आग लगी है" in asked["say"]


def known(tool, phone=OTHER_PHONE, number="1001"):
    return tool("identity", phone=phone, employee_id=number)


def test_an_unknown_caller_is_asked_who_they_are(tell, sarvam, db):
    answer = tell("आज पूरा दिन काम किया", phone=OTHER_PHONE, topic="attendance")
    assert answer["status"] == "ask" and "कर्मचारी आईडी" in answer["say"]
    assert sarvam.calls == ["decide", "extract"] and rows(db, Report) == rows(db, Review) == []


def test_a_danger_from_an_unknown_caller_is_kept_and_asked_about_once(tool, tell, yes, db):
    words = "चौथी मंज़िल पर तार खुला है"
    first = tell(words, phone=OTHER_PHONE, danger=0.9, safety=0.9)
    assert first["say"].startswith(say("hi-IN", "danger_to_check")) and "कर्मचारी आईडी" in first["say"]
    [alert] = rows(db, Alert)
    assert (alert.worker_id, alert.state) == (None, "to_confirm")
    named = known(tool)
    assert "तार खुला" in named["say"] and named["draft_id"] + named["next_draft_id"]
    yes(named["draft_id"] or named["next_draft_id"], phone=OTHER_PHONE)
    assert len(rows(db, Alert)) == len(rows(db, Report)) == 1
    assert rows(db, Alert)[0].state == "live"


def test_another_phone_is_told_nothing_private_and_waits_for_a_check(tool, tell, yes, db):
    known(tool)
    wages = tell("मेरा पैसा कितना बाकी है", topic="wages", phone=OTHER_PHONE)
    assert "दर्ज फ़ोन" in wages["say"] and "बाकी हैं" not in wages["say"]
    assert "दर्ज फ़ोन" in tell("मेरा एडवांस रद्द करो", {"what": "advance"}, topic="cancel", phone=OTHER_PHONE)["say"]
    tell("आज पूरा दिन काम किया", FULL, topic="attendance", phone=OTHER_PHONE)
    assert say("hi-IN", "checked_later") in yes(phone=OTHER_PHONE)["say"]
    assert rows(db, Attendance) == [] and {review.topic for review in rows(db, Review)} == {"wages", "attendance"}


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
    assert draft["status"] == "done" and "के लिए" in draft["say"]
    yes(draft)
    assert rows(db, Attendance) == [] and rows(db, Review)[0].worker_id == 2


def test_todays_work_and_cancelling(tell, yes, db):
    assert tell("आज क्या काम है", topic="todays_work")["status"] == "done"
    yes(tell("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance"))
    draft = tell("एडवांस रद्द करो", {"what": "advance"}, topic="cancel")
    assert "2000 रुपये का एडवांस रद्द" in draft["say"] and draft["status"] == "done"
    yes(draft)
    assert [report.status for report in rows(db, Report)] == ["cancelled"]
    assert tell("एडवांस रद्द करो वापस", {"what": "advance"}, topic="cancel")["status"] == "not_saved"


def test_a_cancellation_that_waits_for_a_check_says_what_it_is(tell, tool, yes, db):
    yes(tell("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance", interaction="1"), interaction="1")
    tell("एडवांस रद्द करो", {"what": "advance"}, topic="cancel", interaction="2")
    # The next call takes the one before it as over.
    tool("caller", interaction="3")
    told = tell("आज मैंने क्या बताया?", {"what": "everything", "day": "today"}, topic="my_records", interaction="3")
    assert [review.topic for review in rows(db, Review)] == ["cancel"]
    assert "2000 रुपये का एडवांस रद्द। सुपरवाइज़र" in told["say"]


def test_goodbye_does_not_close_the_line(tell):
    assert tell("बस इतना ही", finished=0.99)["status"] == "done"
    assert tell("आज पूरा दिन काम किया", FULL, topic="attendance")["status"] == "done"


def test_what_is_never_understood_becomes_a_message_only_after_a_yes(tell, yes, db):
    first, second = tell("अ"), tell("ब")
    assert first["status"] == second["status"] == "ask" and second["say"] == say("hi-IN", "pass_on")
    assert tell("हाँ")["status"] == "done"
    assert tell("आज पूरा दिन काम किया", FULL, topic="attendance")["status"] == "done"
    assert yes()["status"] == "saved"
    [review] = rows(db, Review)
    assert review.topic == "message" and review.draft["fields"]["summary"] == "अ / ब"
    assert len(rows(db, Attendance)) == 1


def test_without_words_it_asks_again(tool):
    assert tool("request")["status"] == "ask"
    assert tool("request", words={"a": 1})["status"] == "ask"


def test_sorting_goes_on_when_the_first_model_is_down(tell, sarvam):
    sarvam.fail_on = {"decide"}
    draft = tell("आज पूरा दिन काम किया", FULL, parts=[("attendance", "आज पूरा दिन काम किया")])
    assert draft["status"] == "done" and "पूरा दिन" in draft["say"]
    changed = tell("नहीं आधा दिन", HALF, parts=[("attendance", "नहीं आधा दिन")])
    assert "आधा दिन" in changed["say"]


def test_when_every_model_is_down_nothing_is_called_saved(tell, sarvam, client, db):
    sarvam.fail_on = {"decide", "split", "extract"}
    first = tell("आज पूरा दिन काम किया", FULL)
    assert first["status"] == "failed" and "फिर से बोलिए" in first["say"]
    assert "दर्ज नहीं हुई" in tell("आज पूरा दिन काम किया", FULL)["say"]
    assert client.app.state.health.phone_trouble is None
    danger = tell("यहाँ आग लग गई है")
    assert "यहाँ आग लग गई है" in danger["say"] and len(rows(db, Alert)) == 1
    sarvam.fail_on = set()
    assert tell("हाँ")["status"] == "done"
    assert tell("आज पूरा दिन काम किया", FULL, topic="attendance")["status"] == "done"


def test_the_same_sentence_can_be_sent_again_when_a_model_fails(tell, sarvam, db):
    said = "आज पूरा दिन और बीस बोरी सीमेंट", FULL, CEMENT
    scores = {"parts": [("attendance", "आज पूरा दिन"), ("material", "बीस बोरी सीमेंट")], "attendance": 0.9, "material": 0.9}
    sarvam.fail_on = {"extract"}
    assert tell(*said, **scores)["status"] == "failed"
    assert rows(db, Call)[0].noted == []
    sarvam.fail_on = set()
    assert tell(*said, **scores)["status"] == "done"
    assert [note["topic"] for note in rows(db, Call)[0].noted] == ["attendance", "material"]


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
    first = tell("तार खुला है और आज पूरा दिन", parts=parts, danger=0.9, safety=0.9, attendance=0.9)
    assert "पूरा दिन" in yes(first, FULL)["say"]
    assert tell("एडवांस चाहिए", ADVANCE | {"amount_rupees": 0}, topic="advance")["status"] == "ask"
    assert tell("दो हज़ार", ADVANCE)["status"] == "done"
    assert {"decide", "extract"} <= set(checked)


def test_a_new_question_is_answered_and_the_missing_detail_asked_again(tell, yes, db):
    first = tell("एडवांस चाहिए", ADVANCE | {"amount_rupees": 0}, topic="advance")
    wages = tell("मेरा कितना पैसा बाकी है", ADVANCE | {"amount_rupees": 0}, topic="wages")
    assert "रुपये बाकी हैं" in wages["say"] and wages["status"] == "ask"
    assert first["say"] not in wages["say"]
    tell("दो हज़ार", ADVANCE)
    yes()
    assert [report.topic for report in rows(db, Report)] == ["advance"]


@pytest.mark.parametrize(
    "typed", ["bas itna hi", "Bas evdhach", "ar kichu na", "etiki", "podhum", "anthe", "saaku", "bas inna hi", "etlu j", "mathi", "nahi, bas"]
)
def test_the_end_can_be_typed_in_latin_letters(typed):
    assert nothing_more(typed)


@pytest.mark.parametrize("typed", ["ho", "Haan", "ha", "ji", "yes", "OK", "Ok.", "okay", "haan ji", "ho barobar"])
def test_a_yes_in_latin_letters_counts(typed):
    assert plain_yes(typed) and not plain_no(typed)


@pytest.mark.parametrize("typed", ["nahi", "Nako", "no", "No.", "na", "ji nahi"])
def test_a_no_in_latin_letters_counts(typed):
    assert plain_no(typed) and not plain_yes(typed)


@pytest.mark.parametrize(
    "typed", ["ho pan 3000", "haan lekin aadha din", "yes but tomorrow", "ok not today", "ji 2 bori", "no 3000", "nahi 3 hazaar", "nako cement, waalu", "haan nahi", "yes no"]
)
def test_a_yes_or_no_with_more_in_it_is_not_a_plain_one(typed):
    assert not plain_yes(typed) and not plain_no(typed)


def test_no_answer_means_two_things():
    assert not (YES & NO or YES & ALL or NO & ALL)
    assert plain_yes("haan ji") and plain_no("nahin") and not nothing_more("bas chahiye")
