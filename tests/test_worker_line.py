from datetime import date
from uuid import uuid4

import pytest
from sqlmodel import select

from app.languages import say
from app.models import Alert, Attendance, Call, Payment, Report, Review, Turn, Worker
from app.sarvam import Heard, SarvamUnavailable
from tests.conftest import person

FULL = {"day": "today", "part": "full", "overtime_said": True, "overtime_hours": 2, "overtime_minutes": 30}
HALF = {"day": "today", "part": "half", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
ONLY_OVERTIME = {**FULL, "part": "not_said", "overtime_hours": 1, "overtime_minutes": 0}
ABSENT = {**HALF, "day": "yesterday", "part": "absent"}
VILLAGE = {
    "first_day": "wednesday", "first_date": 0, "first_month": 0, "last_day": "not_said", "last_date": 0,
    "last_month": 0, "number_of_days": 4, "summary": "गाँव जाना है", "summary_en": "I am going to my village",
}
TOOLS = {"summary": "दो हेलमेट चाहिए", "summary_en": "Needs two helmets", "item": "Helmet", "name_said": "हेलमेट", "count": 2}
ADVANCE = {"amount_rupees": 2000, "summary": "घर भेजना है", "summary_en": "I want to send it home"}


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def test_attendance_is_noted_and_saved_only_after_the_yes_at_the_end(call, db):
    phone = call()
    reply = phone.speak("पूरा दिन और ढाई घंटे ओवरटाइम", FULL, topic="attendance")
    assert "लिख लिया: आज पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट।" in reply and "सही है" not in reply
    assert "Noted so far" in reply
    assert "आज पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट। सब सही है?" in phone.that_is_all()
    assert rows(db, Attendance) == []

    assert say("hi-IN", "all_saved") in phone.yes()
    [row] = rows(db, Attendance)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 25), 2, 150)


def test_no_saves_nothing(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.that_is_all()
    assert "क्या बदलूँ, दिन या ओवरटाइम?" in phone.no()
    assert rows(db, Attendance) == []


@pytest.mark.parametrize("answer", [{"yes": 0.7, "unclear": 0.3}, {"unclear": 1.0}])
def test_a_doubtful_yes_is_asked_again(call, db, answer):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.that_is_all()
    assert "हाँ बोलिए" in phone.speak("हम्म", answer=answer)
    assert rows(db, Attendance) == []


def test_without_a_clear_yes_a_person_looks_at_the_notes(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.that_is_all()
    phone.speak("हम्म")
    assert "वे देखकर पक्की करेंगे" in phone.speak("हम्म")
    assert rows(db, Attendance) == [] and [review.topic for review in rows(db, Review)] == ["attendance"]


def test_words_the_line_cannot_sort_are_kept_for_the_manager(call, db, client):
    phone = call()
    first, second = phone.speak("मेरा खाता नंबर बदल गया"), phone.speak("खाता नंबर बदल गया")
    assert say("hi-IN", "unclear", said="मेरा खाता नंबर बदल गया") in first and say("hi-IN", "pass_on") in second
    assert "लिख लिया: आपकी बात मैनेजर के लिए" in phone.speak("हाँ")
    assert say("hi-IN", "all_saved") in phone.yes()
    [review] = rows(db, Review)
    assert (review.worker_id, review.topic) == (1, "message")
    assert review.draft["fields"]["summary"] == "मेरा खाता नंबर बदल गया / खाता नंबर बदल गया"
    assert "could not tell what it is about" in client.get("/review").text
    path = f"/review/{review.id}"
    assert client.post(path, data={"decision": "approved"}).status_code == 422
    client.post(path, data={"decision": "approved", "topic": "wages"})
    [report] = rows(db, Report)
    assert (report.worker_id, report.topic, report.status) == (1, "wages", "open")


def test_a_correction_tells_only_the_new_value(call, db, sarvam):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    reply = phone.speak("नहीं, पूरा दिन और ढाई घंटे", FULL, does={"changes": 0.9})
    assert "अब यह लिखा है: आज पूरा दिन" in reply and "आधा दिन" not in reply
    assert sarvam.said_to_extract == "नहीं, पूरा दिन और ढाई घंटे"
    assert rows(db, Attendance) == []
    phone.yes()
    assert rows(db, Attendance)[0].half_days == 2


def test_overtime_in_a_second_report_waits_and_changes_the_same_row(call, db, client):
    first = call()
    first.speak("आधा दिन", HALF, topic="attendance")
    first.yes()
    second = call()
    reply = second.speak("एक घंटा ओवरटाइम", ONLY_OVERTIME, topic="attendance")
    assert "आज आधा दिन, ओवरटाइम 1 घंटे" in reply
    second.yes()
    [row] = rows(db, Attendance)
    assert (row.half_days, row.overtime_minutes) == (1, 0)
    client.post(f"/review/{rows(db, Review)[0].id}", data={"decision": "approved"})
    db.expire_all()
    [row] = rows(db, Attendance)
    assert (row.half_days, row.overtime_minutes) == (1, 60)


def test_missing_detail_is_asked_for(call, db):
    phone = call()
    assert "आधा दिन?" in phone.speak("एक घंटा ओवरटाइम", ONLY_OVERTIME, topic="attendance")
    phone.speak("पूरा", FULL)
    phone.yes()
    assert rows(db, Attendance)[0].half_days == 2


def test_yesterday_told_late_waits_for_a_check(call, db, client):
    phone = call()
    reply = phone.speak("कल पूरा दिन और ढाई घंटे", {**FULL, "day": "yesterday"}, topic="attendance")
    assert "24 दिसंबर: पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट" in reply
    assert "सुपरवाइज़र आपकी बातें देखकर पक्की करेंगे" in phone.yes()
    assert rows(db, Attendance) == []
    [review] = rows(db, Review)
    page = client.get("/review").text
    assert "Full day on 24 Dec, 2 h 30 min overtime" in page and "Told a day late" in page
    client.post(f"/review/{review.id}", data={"decision": "approved"})
    [row] = rows(db, Attendance)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 24), 2, 150)


def on_the_register(db, half_days=2, minutes=0, day=date(2026, 12, 24)):
    db.add(Attendance(worker_id=1, day=day, half_days=half_days, overtime_minutes=minutes))
    db.commit()


@pytest.mark.parametrize("is_on_the_register", [True, False])
def test_a_day_they_did_not_come_goes_to_the_manager_as_leave(call, db, is_on_the_register):
    if is_on_the_register:
        on_the_register(db)
    phone = call()
    reply = phone.speak(
        "कल नहीं आया था, तबियत ख़राब थी। आज आधा दिन किया।", ABSENT, HALF, topic="attendance",
        parts=[("attendance", "कल नहीं आया था, तबियत ख़राब थी"), ("attendance", "आज आधा दिन किया")],
    )
    assert "24 दिसंबर की छुट्टी; आज आधा दिन" in reply and "पहले से दर्ज" not in reply
    assert "24 दिसंबर की छुट्टी" in phone.that_is_all()
    phone.yes()
    assert [(row.day.day, row.half_days) for row in rows(db, Attendance)] == [(24, 2)] * is_on_the_register + [(25, 1)]
    [report] = rows(db, Report)
    assert (report.topic, report.status, report.routed_to) == ("leave", "open", "manager")
    assert report.leave_from == report.leave_to == date(2026, 12, 24)
    assert report.summary == "कल नहीं आया था, तबियत ख़राब थी"
    assert "24 दिसंबर की छुट्टी. यह पहले से दर्ज है।" in call().speak("कल नहीं आया था", ABSENT, topic="attendance")


@pytest.mark.parametrize("leave_comes_first", [True, False])
def test_a_day_they_did_not_come_leaves_the_other_leave_alone(call, db, leave_comes_first):
    told = [("कल नहीं आया था", ABSENT, "attendance"), ("बुधवार से चार दिन", VILLAGE, "leave")]
    for words, record, topic in reversed(told) if leave_comes_first else told:
        phone = call()
        assert "की जगह" not in phone.speak(words, record, topic=topic)
        phone.yes()
    assert {(report.leave_from.day, report.leave_to.day) for report in rows(db, Report)} == {(30, 2), (24, 24)}


def test_a_leave_that_holds_the_day_they_did_not_come_keeps_all_its_days(call, db):
    phone = call()
    phone.speak("आज से चार दिन छुट्टी", {**VILLAGE, "first_day": "today"}, topic="leave")
    assert "अब यह लिखा है: 25 दिसंबर से 28 दिसंबर तक" in phone.speak("आज नहीं आया", {**ABSENT, "day": "today"}, topic="attendance")
    phone.yes()
    assert "28 दिसंबर तक की छुट्टी. यह पहले से दर्ज है।" in call().speak("आज नहीं आया", {**ABSENT, "day": "today"}, topic="attendance")
    [report] = rows(db, Report)
    assert (report.leave_from.day, report.leave_to.day) == (25, 28)


def test_a_day_is_worked_or_not_and_the_newer_words_count(call, db):
    phone = call()
    phone.speak("कल पूरा दिन", {**HALF, "day": "yesterday", "part": "full"}, topic="attendance")
    assert "हटा दिया: 24 दिसंबर: पूरा दिन" in phone.speak("कल तो आया ही नहीं था", ABSENT, topic="attendance")
    assert "हटा दिया: 24 दिसंबर की छुट्टी" in phone.speak("कल आधा दिन किया", {**HALF, "day": "yesterday"}, topic="attendance")
    phone.speak("नहीं, कल नहीं आया", {**ABSENT, "day": "not_said"}, does={"changes": 0.95})
    end = phone.that_is_all()
    assert "24 दिसंबर की छुट्टी" in end and "आधा दिन" not in end.split("Noted so far")[0]
    assert "सिर्फ़ आज" in phone.speak("परसों नहीं आया", {**ABSENT, "day": "earlier_day"}, topic="attendance")


def test_what_waits_for_a_check_stands_beside_what_is_saved(call, db, client):
    def box(page):
        return page.split("Saved from this call" if "Saved from this call" in page else "इस कॉल से सेव हुआ")[1]

    phone = call()
    assert "To check" not in box(phone.speak("कल आधा दिन", {**HALF, "day": "yesterday"}, topic="attendance"))
    phone.speak("दो हेलमेट चाहिए", TOOLS, topic="tools")
    phone.that_is_all()
    more = {"answer": {"yes": 0.97}, "beside_yes": 0.9}
    page = box(phone.speak("हाँ, सही है, और दो हज़ार एडवांस भी चाहिए", ADVANCE, topic="advance", **more))
    assert page.count("To check") == 1 and "Half day on 24 Dec" in page and "Tools and gear" in page
    client.post("/language", data={"language": "hi"})
    assert box(phone.speak("ज़रा रुको", turn={"wait": 0.95})).count("जाँच बाक़ी") == 1
    client.post("/language", data={"language": "en"})
    client.post(f"/review/{rows(db, Review)[0].id}", data={"decision": "approved"})
    page = box(phone.speak("ज़रा रुको", turn={"wait": 0.95}))
    assert "To check" not in page and page.count("Attendance") == 1 and "Half day, overtime none" in page


def test_a_day_without_a_word_about_the_work_is_not_already_saved(call, db):
    on_the_register(db)
    reply = call().speak("कल का तो ऐसा था", {**HALF, "day": "yesterday", "part": "not_said"}, topic="attendance")
    assert "पहले से दर्ज" not in reply and say("hi-IN", "say_again").split("।")[0] in reply
    on_the_register(db, day=date(2026, 12, 25))
    reply = call().speak("आज का तो ऐसा था", {**HALF, "part": "not_said"}, topic="attendance")
    assert "पहले से दर्ज" not in reply and say("hi-IN", "ask_part") in reply


def test_the_phone_can_pass_on_a_day_they_did_not_come(tool, yes, db):
    on_the_register(db)
    told = tool("attendance", day="yesterday", part="absent", words="कल नहीं आया था, बुखार था")
    assert told["status"] == "done" and "24 दिसंबर की छुट्टी" in told["say"]
    yes()
    [report] = rows(db, Report)
    assert (report.topic, report.leave_from, report.summary) == ("leave", date(2026, 12, 24), "कल नहीं आया था, बुखार था")
    assert [row.half_days for row in rows(db, Attendance)] == [2]


def test_older_attendance_is_not_taken(call, db):
    reply = call().speak("कल पूरा दिन", {**FULL, "day": "earlier_day"}, topic="attendance")
    assert "सिर्फ़ आज" in reply
    assert rows(db, Attendance) == []


def test_retried_turn_is_not_handled_twice(call, db, sarvam):
    phone = call()
    phone.speak("एडवांस चाहिए", ADVANCE, topic="advance")
    turn_id = str(uuid4())
    first = phone.yes(turn_id=turn_id)
    sarvam.calls.clear()
    again = phone.send(turn_id)
    assert again.text == first
    assert sarvam.calls == ["speak"]
    assert len(rows(db, Report)) == 1


def test_failed_turn_can_be_sent_again(call, db, sarvam):
    phone = call()
    phone.speak("एडवांस चाहिए", ADVANCE, topic="advance")
    phone.that_is_all()
    turn_id = str(uuid4())
    sarvam.script, sarvam.fail_on = {"said": "हाँ जी, ऐसा ही रहने दो"}, {"decide"}
    assert phone.send(turn_id).status_code == 503
    assert rows(db, Report) == []
    sarvam.fail_on = set()
    phone.speak("हाँ जी, ऐसा ही रहने दो", answer={"yes": 0.97}, turn_id=turn_id)
    assert len(rows(db, Report)) == 1


def test_a_failed_voice_does_not_undo_a_save(call, db, sarvam):
    phone = call()
    phone.speak("एडवांस चाहिए", ADVANCE, topic="advance")
    sarvam.fail_on = {"speak"}
    phone.that_is_all()
    assert say("hi-IN", "all_saved") in phone.yes()
    assert len(rows(db, Report)) == 1


def test_advance_is_routed_and_never_approved(call, db):
    phone = call()
    reply = phone.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    assert "2000 रुपये" in reply
    assert say("hi-IN", "sent") in phone.yes()
    [report] = rows(db, Report)
    assert (report.amount_paise, report.routed_to, report.status) == (200_000, "manager", "open")


NO_SUM = {**ADVANCE, "amount_rupees": 0}


@pytest.mark.parametrize(
    ("words", "amount"),
    [
        ("पाँच हज़ार एडवांस चाहिए, नहीं नहीं तीन हज़ार", 3000),
        ("5000 एडवांस चाहिए, नहीं नहीं 3,000 रुपये", 3000),
        ("I need 5000 as an advance, no, fifteen hundred", 1500),
        ("I need 5000 as an advance, no, only 3000", 3000),
        ("पाँच हज़ार एडवांस चाहिए, नहीं, सिर्फ़ तीन हज़ार", 3000),
        ("एडवांस चाहिए, नहीं नहीं साढ़े तीन हज़ार", None),
        ("पाँच हज़ार एडवांस चाहिए, नहीं नहीं तीन हज़ार या चार हज़ार", None),
        ("एडवांस चाहिए, आज नहीं, 15 तारीख को", None),
        ("पाँच हज़ार एडवांस चाहिए, तीन हज़ार नहीं", None),
        ("मेरे पास पैसे नहीं हैं, कमरे का किराया 4000 है, एडवांस चाहिए", None),
        ("I have no money, my rent is 5000, I need an advance", None),
        ("My employee no 1001, I need an advance", None),
        ("पगार नहीं मिली, 15 हज़ार बाक़ी है, थोड़ा एडवांस चाहिए", None),
        ("किराया 5000 है, पैसे नहीं हैं, दवा के 3000 लगे, एडवांस चाहिए", None),
    ],
)
def test_the_one_sum_after_a_no_is_not_asked_for_again(call, db, words, amount):
    phone = call()
    phone.speak(words, NO_SUM, topic="advance")
    notes = [note["fields"]["amount_rupees"] for note in rows(db, Call)[-1].noted]
    assert (notes, phone.state) == (([amount], "listening") if amount else ([], "clarifying"))


@pytest.mark.parametrize("heard", [ADVANCE | {"amount_rupees": 3000, "wants_money_now": False}, NO_SUM])
def test_a_new_sum_in_a_part_of_its_own_is_about_the_same_advance(call, db, heard):
    phone = call()
    first, second = "पाँच हज़ार एडवांस चाहिए", "नहीं नहीं तीन हज़ार"
    phone.speak(f"{first}, {second}", {**ADVANCE, "amount_rupees": 5000}, heard, topic="advance", parts=[("advance", first), ("advance", second)])
    assert [(note["topic"], note["fields"]["amount_rupees"]) for note in rows(db, Call)[-1].noted] == [("advance", 3000)]


def test_leave_behind_an_open_question_is_noted_after_the_answer(call, db):
    phone = call()
    parts = [("advance", "एडवांस चाहिए"), ("leave", "बुधवार से चार दिन गाँव जाना है")]
    reply = phone.speak("एडवांस चाहिए, और बुधवार से चार दिन गाँव जाना है", NO_SUM, advance=0.95, leave=0.95, parts=parts)
    assert say("hi-IN", "ask_amount") in reply and "छुट्टी" not in reply
    reply = phone.speak("तीन हज़ार", {**ADVANCE, "amount_rupees": 3000}, VILLAGE)
    assert "3000 रुपये का एडवांस; 30 दिसंबर से 2 जनवरी तक की छुट्टी" in reply


def test_leave_dates_are_worked_out_in_code(call, db):
    leave = {
        "first_day": "tomorrow", "first_date": 0, "first_month": 0,
        "last_day": "not_said", "last_date": 0, "last_month": 0,
        "number_of_days": 7, "summary": "घर जाना है", "summary_en": "I am going home",
    }
    phone = call()
    reply = phone.speak("कल से सात दिन छुट्टी", leave, topic="leave")
    assert "26 दिसंबर से 1 जनवरी तक की छुट्टी" in reply
    phone.yes()
    [report] = rows(db, Report)
    assert (report.leave_from, report.leave_to) == (date(2026, 12, 26), date(2027, 1, 1))
    assert (report.routed_to, report.status) == ("manager", "open")


def test_wages_count_unpaid_months_too(call, db):
    db.add_all(
        [
            Attendance(worker_id=1, day=date(2026, 12, 1), half_days=2, overtime_minutes=90, earned_paise=98_000),
            Attendance(worker_id=1, day=date(2026, 12, 2), half_days=1, earned_paise=40_000),
            Attendance(worker_id=1, day=date(2026, 11, 30), half_days=2, earned_paise=80_000),
            Payment(worker_id=1, day=date(2026, 12, 3), amount_paise=50_000),
        ]
    )
    db.commit()
    phone = call()
    reply = phone.speak("मेरे कितने पैसे बने", topic="wages")
    assert "1.5 दिन" in reply
    assert "कमाई 1380 रुपये" in reply and "1680 रुपये बाकी" in reply
    assert "अगली तनख़्वाह 7 जनवरी को है" in reply
    phone.that_is_all()
    assert rows(db, Report) == rows(db, Review) == []


def test_todays_work_is_answered_without_saving(call, db):
    assert "ईंट की चिनाई" in call().speak("आज क्या काम है", topic="todays_work")
    assert rows(db, Report) == []


def test_a_danger_is_on_the_console_before_the_yes_without_an_alarm(call, db, client):
    phone = call()
    reply = phone.speak("कोई गिर गया है", danger=0.6, hurt=0.9)
    assert "अभी मैनेजर को अलर्ट भेज दूँ?" in reply and "being checked with the worker" in reply
    [alert] = rows(db, Alert)
    assert (alert.routed_to, alert.state) == ("manager", "asking") and rows(db, Report) == []
    assert "Possible accident, being checked" in client.get("/").text
    phone.yes()
    [report] = rows(db, Report)
    assert report.danger and report.routed_to == "manager"


def test_a_danger_survives_a_later_failure_and_is_not_repeated(call, db, sarvam):
    phone = call()
    turn_id = str(uuid4())
    sarvam.script = {"said": "आग लगी है", "danger": 0.99}
    sarvam.fail_on = {"split", "extract"}
    first = phone.send(turn_id)
    assert "आग लगी है। अभी मैनेजर को अलर्ट भेज दूँ?" in first.text
    sarvam.fail_on = set()
    assert phone.send(turn_id).text == first.text
    [alert] = rows(db, Alert)
    assert alert.said == "आग लगी है"
    phone.yes()
    assert rows(db, Report)[0].danger


def test_yes_to_the_danger_question_is_not_a_second_alert(call, db):
    phone = call()
    phone.speak("कोई गिर गया है", danger=0.97)
    phone.yes(danger=0.9)
    assert len(rows(db, Alert)) == len(rows(db, Report)) == 1


def test_a_danger_in_the_last_yes_is_asked_about_and_the_rest_is_saved(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.that_is_all()
    reply = phone.speak("हाँ, और यहाँ आग लगी है", answer={"yes": 0.95}, danger=0.99)
    assert "अभी मैनेजर को अलर्ट भेज दूँ?" in reply
    assert len(rows(db, Attendance)) == 1
    phone.yes()
    assert rows(db, Report)[0].danger


def test_two_topics_in_one_breath_need_one_yes(call, db):
    phone = call()
    parts = [("attendance", "आधा दिन किया"), ("tools", "हेलमेट चाहिए")]
    reply = phone.speak("आधा दिन किया, हेलमेट चाहिए", HALF, TOOLS, attendance=0.95, tools=0.9, parts=parts)
    assert "लिख लिया: आज आधा दिन; दो हेलमेट चाहिए।" in reply
    assert rows(db, Report) == []
    phone.yes()
    [report] = rows(db, Report)
    assert (report.topic, report.item, report.item_count) == ("tools", "Helmet", 2)
    assert len(rows(db, Attendance)) == 1


def test_what_waited_behind_an_open_question_is_noted_when_that_was_all(call, db):
    phone = call()
    parts = [("advance", "एडवांस चाहिए"), ("tools", "दो हेलमेट चाहिए")]
    asked = phone.speak("एडवांस चाहिए और दो हेलमेट चाहिए", ADVANCE | {"amount_rupees": 0}, parts=parts, advance=0.95, tools=0.95)
    assert "कितने रुपये" in asked
    assert "दो हेलमेट चाहिए" in phone.speak("बस, इतना ही", TOOLS)
    phone.yes()
    assert [report.topic for report in rows(db, Report)] == ["tools"]
    assert [review.draft["fields"]["summary"] for review in rows(db, Review)] == ["एडवांस चाहिए"]


TRUCK = "सीमेंट की गाड़ी कब आएगी?"


def test_a_yes_with_a_question_saves_and_keeps_the_question(call, db):
    phone = call()
    phone.speak("दो हेलमेट चाहिए", TOOLS, topic="tools")
    phone.that_is_all()
    said = f"हाँ सब सही है, और {TRUCK}"
    reply = phone.speak(said, answer={"yes": 0.95}, beside_yes=0.95, asks=0.95)
    assert say("hi-IN", "all_saved") in reply and say("hi-IN", "ask_the_manager") in reply
    assert [report.topic for report in rows(db, Report)] == ["tools"]
    phone.yes()
    assert [(review.topic, review.draft["fields"]["summary"]) for review in rows(db, Review)] == [("message", said)]


def test_a_yes_that_only_sounds_a_little_like_a_question_ends_the_call(call, db):
    phone = call()
    phone.speak("दो हेलमेट चाहिए", TOOLS, topic="tools")
    phone.that_is_all()
    phone.speak("हाँ सब सही है ना", answer={"yes": 0.95}, beside_yes=0.1, asks=0.7)
    assert phone.state == "ended" and rows(db, Review) == []


def test_a_question_instead_of_the_last_yes_is_kept(call, db):
    phone = call()
    phone.speak("दो हेलमेट चाहिए", TOOLS, topic="tools")
    phone.that_is_all()
    assert say("hi-IN", "ask_the_manager") in phone.speak(TRUCK, answer={"unclear": 0.95}, asks=0.95)
    assert rows(db, Report) == []
    phone.yes()
    assert [report.topic for report in rows(db, Report)] == ["tools"]
    assert [(review.topic, review.draft["fields"]["summary"]) for review in rows(db, Review)] == [("message", TRUCK)]


def test_unknown_number_is_asked_then_saved_as_unverified(call, db, sarvam):
    phone = call("unknown")
    assert say("hi-IN", "greet_unknown") in phone.greeting
    phone.speak("मैं", person())
    reply = phone.speak("আমি রতন, নিম টাওয়ার", person("রতন", "নিম টাওয়ার"), language="bn-IN")
    assert sarvam.language_sent == "unknown"
    assert say("bn-IN", "identity_saved", name="রতন") in reply and "?" in reply
    worker = db.exec(select(Worker).where(Worker.name == "রতন")).one()
    assert (worker.verified, worker.stated_site, worker.language) == (False, "নিম টাওয়ার", "bn-IN")


def test_unsupported_language_falls_back_to_hindi(call, sarvam):
    phone = call("unknown")
    phone.speak("میں", person(), language="ur-IN")
    assert sarvam.spoken[1] == "hi-IN"


@pytest.mark.parametrize(
    ("name", "language", "word"),
    [("Bikash Mondal", "bn-IN", "আধা দিন"), ("Prakash Behera", "od-IN", "ଅଧା ଦିନ"), ("Ganesh Pawar", "mr-IN", "अर्धा दिवस")],
)
def test_replies_in_the_workers_language(call, sarvam, name, language, word):
    phone = call(name)
    assert word in phone.speak("half", HALF, topic="attendance")
    assert sarvam.spoken[1] == sarvam.language_sent == language


def test_silence_costs_nothing_more(call, sarvam):
    phone = call()
    sarvam.calls.clear()
    assert say("hi-IN", "not_heard") in phone.speak("")
    assert sarvam.calls == ["transcribe", "speak"]


def test_call_ends_when_the_worker_is_finished(call):
    phone = call()
    assert "data-ended" in phone.speak("बस, धन्यवाद", finished=0.95)
    assert phone.send().status_code == 409


def test_phone_numbers_are_masked(client, call, db):
    phone = call()
    pages = phone.greeting + client.get("/").text + client.get("/voice").text
    for worker in rows(db, Worker):
        assert worker.phone not in pages
        assert worker.phone[-10:] not in pages


def test_bad_requests(client, call):
    phone = call()
    assert client.post("/voice/calls", data={"caller": "999"}).status_code == 404
    empty = client.post(phone.path, data={"turn_id": str(uuid4())}, files={"audio": ("a", b"")})
    assert empty.status_code == 422
    big = client.post(
        phone.path, data={"turn_id": str(uuid4())}, files={"audio": ("a", b"0" * (5 * 1024 * 1024 + 1))}
    )
    assert big.status_code == 413


def send_parts(client, phone, count):
    files = [("audio", ("speech", f"part {number}".encode(), "audio/webm")) for number in range(count)]
    return client.post(phone.path, data={"turn_id": str(uuid4())}, files=files)


def test_the_parts_of_a_long_recording_are_joined(client, call, db, sarvam, monkeypatch):
    phone = call()
    said = {b"part 0": "मुझे दो", b"part 1": "", b"part 2": "दस्ताने चाहिए"}
    monkeypatch.setattr(sarvam, "transcribe", lambda audio, mime, language: Heard(said[audio], "hi-IN"))
    sarvam.script = {"tools": 0.95}
    sarvam.records = [
        {"item": "Gloves", "name_said": "दस्ताने", "count": 2, "summary": "दस्ताने चाहिए", "summary_en": "Gloves are needed"}
    ]
    assert send_parts(client, phone, 3).status_code == 200
    assert rows(db, Turn)[-1].said == "मुझे दो दस्ताने चाहिए"
    assert send_parts(client, phone, 7).status_code == 413


def test_a_danger_in_the_first_part_is_kept_when_a_later_part_fails(client, call, db, sarvam, monkeypatch):
    phone = call()

    def hear(audio, mime, language):
        if audio == b"part 1":
            raise SarvamUnavailable("speech to text")
        return Heard("यहाँ आग लगी है", "hi-IN")

    monkeypatch.setattr(sarvam, "transcribe", hear)
    assert send_parts(client, phone, 2).status_code == 200
    assert rows(db, Alert)


def test_danger_from_an_unknown_number_is_not_held_up(call, db):
    phone = call("unknown")
    phone.speak("यहाँ आग लगी है", person(), danger=0.99)
    assert len(rows(db, Alert)) == 1
    phone.speak("रतन, नीम टावर", person("रतन", "नीम टावर"))
    assert [alert.state for alert in rows(db, Alert)] == ["to_confirm"]
    assert rows(db, Report) == rows(db, Review) == []


def test_a_turn_still_being_handled_is_refused(call, db):
    phone = call()
    turn_id = str(uuid4())
    db.add(Turn(id=turn_id, call_id=phone.path.split("/")[3]))
    db.commit()
    assert phone.send(turn_id).status_code == 409


@pytest.mark.parametrize(
    ("language", "word"), [("kn-IN", "ಹೆಸರು"), ("ta-IN", "பெயரை"), ("te-IN", "పేరు"), ("gu-IN", "નામ")]
)
def test_new_callers_are_answered_in_four_more_languages(call, sarvam, language, word):
    reply = call("unknown").speak("...", person(), language=language)
    assert word in reply and sarvam.spoken[1] == language


@pytest.mark.parametrize(("blocked", "status"), [(True, "open"), (False, "noted")])
def test_spoken_work_update_knows_if_it_is_blocked(call, db, blocked, status):
    phone = call()
    note = {"summary": "दीवार पूरी हुई", "summary_en": "The wall is finished", "blocked": blocked, "finished_task": False}
    reply = phone.speak("दीवार पूरी हुई", note, topic="work_update")
    assert ("Blocked" if blocked else "Going on") in reply
    phone.yes()
    assert rows(db, Report)[0].status == status


def test_more_about_the_danger_is_added_to_what_the_manager_reads(call, db, client):
    phone = call()
    phone.speak("राजू सीढ़ी से फिसल गया", danger=0.95)
    phone.speak("वह उठ नहीं रहा", hurt=0.9, danger=0.9)
    [alert] = rows(db, Alert)
    assert alert.said == "राजू सीढ़ी से फिसल गया / वह उठ नहीं रहा" and alert.hurt
    assert "Possible accident" in client.get("/").text
