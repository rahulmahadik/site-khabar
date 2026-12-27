"""A caller changes or takes back what they said today. What is settled waits for a person."""

import re
from datetime import timedelta

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, say
from app.models import Alert, Attendance, Change, Payment, PlanLine, Report, Review, Worker
from tests.conftest import FRIDAY, PASSWORD, PIN, SUPERVISOR, person, sign_in_as
from tests.test_worker_line import ADVANCE, FULL, HALF, TOOLS

LESS = {**ADVANCE, "amount_rupees": 1000}
LEAVE = {
    "first_day": "tomorrow", "first_date": 0, "first_month": 0, "last_day": "not_said", "last_date": 0,
    "last_month": 0, "number_of_days": 3, "summary": "घर जाना है", "summary_en": "I am going home",
}
CEMENT = {
    "material": "Cement", "name_said": "सीमेंट", "quantity": 5, "unit": "bags", "unit_said": "बोरी",
    "summary": "सीमेंट चाहिए", "summary_en": "Cement is needed",
}


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def changes(db):
    return [(change.who, change.what) for change in rows(db, Change)]


def save(phone, record, topic):
    phone.speak("...", record, topic=topic)
    return phone.yes()


def take_back(phone, what="not_said"):
    return phone.speak("रद्द कर दो", {"what": what}, topic="cancel")


def test_no_half_day_corrects_the_note(call, db):
    phone = call()
    phone.speak("पूरा दिन", FULL, topic="attendance")
    assert "अब यह लिखा है: आज आधा दिन, " in phone.speak("नहीं, आधा दिन", HALF, does={"changes": 0.7})
    assert rows(db, Attendance) == []
    phone.yes()
    assert rows(db, Attendance)[0].half_days == 1


def test_a_changed_day_leaves_the_old_value_in_the_log(call, db, client):
    save(call(), FULL, "attendance")
    assert changes(db) == []
    save(call(), HALF | {"overtime_said": True}, "attendance")
    assert changes(db) == []
    client.post(f"/review/{rows(db, Review)[0].id}", data={"decision": "approved"})
    assert changes(db)[:1] == [
        ("Manager", "Changed Ramesh Yadav, ID 1001 on 25 Dec: full day, overtime 2 h 30 min. Now: half day, overtime none")
    ]
    assert "overtime 2 h 30 min. Now: half day" in client.get("/changes").text


def test_a_day_in_place_of_a_saved_one_names_both(call, tool, client, db):
    db.add(Attendance(worker_id=1, day=FRIDAY.date() - timedelta(days=1), half_days=2, overtime_minutes=120))
    db.commit()
    phone = call()
    page = phone.speak("कल सिर्फ़ आधा दिन", {**HALF, "day": "yesterday"}, topic="attendance")
    assert "24 दिसंबर की हाज़िरी, पूरा दिन, ओवरटाइम 2 घंटे की जगह 24 दिसंबर: आधा दिन" in page
    assert re.search(r"In place of</dt><dd[^>]*>full day, overtime 2 h<", page)
    assert "की जगह" in phone.that_is_all()
    phone.yes()
    assert "Half day on 24 Dec, in place of full day, overtime 2 h" in client.get("/review").text
    page = call().speak("आज आधा दिन", HALF, topic="attendance")
    assert "In place of" not in page and "की जगह" not in page
    # Another phone does not hear what is on the register.
    other = tool("attendance", phone="+15550107777", interaction="other", day="yesterday", part="half")
    assert "24" not in other["say"]


@pytest.mark.parametrize(
    ("topic", "first", "second", "old", "new"),
    [
        ("advance", ADVANCE, LESS, "₹2,000 advance", "₹1,000 advance"),
        ("leave", LEAVE, {**LEAVE, "number_of_days": 1}, "Leave, 26 Dec to 28 Dec", "Leave, 26 Dec to 26 Dec"),
        ("material", CEMENT, {**CEMENT, "quantity": 8}, "Cement, 5 bags", "Cement, 8 bags"),
        ("tools", TOOLS, {**TOOLS, "count": 3}, "Helmet, 2", "Helmet, 3"),
    ],
)
def test_asking_again_changes_the_same_request(call, db, topic, first, second, old, new):
    save(call(), first, topic)
    phone = call()
    reply = phone.speak("...", second, topic=topic)
    assert "की जगह" in reply
    phone.yes()
    assert len(rows(db, Report)) == 1
    assert changes(db) == [("By voice", f"Changed for Ramesh Yadav, ID 1001: {old}. Now: {new}")]


@pytest.mark.parametrize(
    ("topic", "record", "told"),
    [
        ("attendance", FULL, "आज की हाज़िरी पहले से दर्ज है: पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट।"),
        ("advance", ADVANCE, "2000 रुपये का एडवांस. यह पहले से दर्ज है।"),
        ("leave", LEAVE, "28 दिसंबर तक की छुट्टी. यह पहले से दर्ज है।"),
        ("material", CEMENT, "सीमेंट, 5 बोरी. यह पहले से दर्ज है।"),
        ("tools", TOOLS, "हेलमेट, 2. यह पहले से दर्ज है।"),
    ],
)
def test_the_same_thing_said_in_another_call_is_told_and_not_saved_twice(call, db, topic, record, told):
    save(call(), record, topic)
    assert told in call().speak("...", record, topic=topic)
    assert len(rows(db, Report)) + len(rows(db, Attendance)) == 1


def test_every_english_sentence_begins_with_a_capital_letter(call, db):
    db.get(Worker, 1).language = "en-IN"
    db.add(Attendance(worker_id=1, day=FRIDAY.date() - timedelta(days=1), half_days=2))
    db.commit()
    yesterday = {**HALF, "day": "yesterday", "part": "full"}
    phone = call()
    phone.speak("I need two thousand as an advance", ADVANCE, topic="advance")
    told = [phone.speak("I worked the full day yesterday", yesterday, topic="attendance")]
    phone.yes()
    for what in ("attendance", "advance", "everything"):
        told.append(call().speak("What did I tell you?", {"what": what, "day": "yesterday"}, topic="my_records"))
    replies = [re.search(r"<p[^>]*>([^<]*)</p>\s*<section", re.sub(r"<(audio|div|/div|template)[^>]*>", "", page)) for page in told]
    assert all(replies), told[0][:1500]
    assert "Attendance for 24 December, full day, no overtime. This is already saved." in told[0]
    assert "An advance of 2000 rupees. The manager has not answered yet." in told[2]
    for reply in replies:
        assert not re.search(r"(^|[.?] )[a-z]", reply[1].strip()), reply[1]


def test_another_material_is_another_request(call, db):
    save(call(), CEMENT, "material")
    save(call(), {**CEMENT, "material": "Sand", "name_said": "रेत"}, "material")
    assert len(rows(db, Report)) == 2


@pytest.mark.parametrize(
    ("topic", "record", "gone"),
    [("advance", ADVANCE, "₹2,000 advance"), ("leave", LEAVE, "Leave, 26 Dec to 28 Dec"), ("tools", TOOLS, "Helmet, 2")],
)
def test_a_request_is_cancelled_after_a_yes(call, db, client, topic, record, gone):
    save(call(), record, topic)
    phone = call()
    assert "रद्द" in take_back(phone, topic)
    phone.that_is_all()
    assert rows(db, Report)[0].status == "open"
    phone.yes()
    assert rows(db, Report)[0].status == "cancelled"
    assert changes(db) == [("By voice", f"Cancelled for Ramesh Yadav, ID 1001: {gone}")]
    for page in ("/requests", "/issues", "/print/week", "/issues/export.csv"):
        assert "Ramesh Yadav" not in client.get(page).text
    assert "Cancelled" in client.get("/workers/1").text


def test_a_day_is_cancelled_after_a_yes(call, db):
    save(call(), HALF, "attendance")
    phone = call()
    assert "25 दिसंबर की हाज़िरी, आधा दिन, ओवरटाइम नहीं रद्द" in take_back(phone)
    phone.yes()
    assert rows(db, Attendance) == []
    assert changes(db)[0][1] == "Cancelled Ramesh Yadav, ID 1001 on 25 Dec: half day, overtime none"


def test_the_line_asks_which_one_and_no_keeps_it(call, db):
    save(call(), HALF, "attendance")
    save(call(), ADVANCE, "advance")
    phone = call()
    assert "क्या रद्द करना है?" in take_back(phone)
    assert "2000 रुपये का एडवांस" in phone.speak("एडवांस", {"what": "advance"})
    phone.speak("रहने दो", does={"removes": 0.95})
    assert rows(db, Report)[0].status == "open" and len(rows(db, Attendance)) == 1


def test_words_about_a_cancelled_thing_are_not_saved_as_new(call, db):
    save(call(), ADVANCE, "advance")
    phone = call()
    phone.speak("एडवांस नहीं चाहिए", {"what": "advance"}, ADVANCE, cancel=0.7, advance=0.9, parts=[("cancel", "एडवांस नहीं चाहिए"), ("advance", "एडवांस नहीं चाहिए")])
    phone.yes()
    assert [report.status for report in rows(db, Report)] == ["cancelled"]


def test_an_unclear_answer_cancels_nothing(call, db):
    save(call(), ADVANCE, "advance")
    phone = call()
    take_back(phone, "advance")
    phone.that_is_all()
    phone.speak("वैसे तो सही है", answer={"yes": 0.8, "no": 0.15})
    assert rows(db, Report)[0].status == "open"
    phone.yes()
    assert rows(db, Report)[0].status == "cancelled"


def test_nothing_from_before_today_or_from_someone_else_can_be_cancelled(call, db):
    old = {"worker_id": 1, "routed_to": "manager", "said": "x", "topic": "advance", "amount_paise": 100}
    db.add(Report(**old, draft_id="1", created_at=FRIDAY.replace(day=24)))
    db.add(Report(**old, draft_id="2", created_at=FRIDAY, reported_by=2))
    db.commit()
    assert "ऐसा कुछ दर्ज नहीं मिला" in take_back(call(), "advance")


def test_another_phone_hears_and_cancels_nothing(stranger_as_ramesh, db):
    assert "दर्ज फ़ोन पर" in take_back(stranger_as_ramesh, "advance")
    assert rows(db, Review) == []


@pytest.fixture
def stranger_as_ramesh(call, db):
    save(call(), ADVANCE, "advance")
    phone = call("unknown")
    phone.speak("1001", person(employee_id="1001"))
    return phone


def test_an_approved_or_paid_request_waits_for_a_check(call, db, client):
    save(call(), ADVANCE, "advance")
    client.post("/requests/1", data={"decision": "approved"})
    phone = call()
    phone.speak("एक हज़ार", LESS, topic="advance")
    assert say("hi-IN", "checked_later") in phone.yes()
    [report] = rows(db, Report)
    assert (report.amount_paise, report.status) == (200_000, "approved")
    page = client.get("/review").text
    assert "₹1,000 advance, in place of ₹2,000 advance" in page and "Already approved" in page
    client.post("/requests/1/paid")
    assert "Already paid" in client.get("/review").text
    client.post("/review/1", data={"decision": "approved"})
    [report] = rows(db, Report)
    assert (report.amount_paise, report.status) == (100_000, "approved")
    assert ("Manager", "Changed for Ramesh Yadav, ID 1001: ₹2,000 advance. Now: ₹1,000 advance") in changes(db)
    assert [payment.amount_paise for payment in rows(db, Payment)] == [200_000]


@pytest.mark.parametrize("change", [{**ADVANCE, "amount_rupees": 9000}, None])
def test_only_the_manager_changes_what_the_manager_approved(call, db, client, change):
    save(call(), ADVANCE, "advance")
    client.post("/requests/1", data={"decision": "approved"})
    phone = call()
    phone.speak("...", change, topic="advance") if change else take_back(phone, "advance")
    phone.yes()
    sign_in_as(client, SUPERVISOR)
    refused = client.post("/review/1", data={"decision": "approved"}, headers={"accept": "text/html"})
    assert refused.status_code == 403 and "Only the manager can do this" in refused.text
    assert [(report.amount_paise, report.status) for report in rows(db, Report)] == [(200_000, "approved")]
    assert rows(db, Review)[0].status == "waiting"
    sign_in_as(client, PASSWORD)
    assert client.post("/review/1", data={"decision": "approved"}, follow_redirects=False).status_code == 303
    assert (rows(db, Report)[0].amount_paise, rows(db, Report)[0].status) == ((900_000, "approved") if change else (200_000, "cancelled"))


def test_a_supervisor_still_approves_a_change_to_an_open_request(call, db, client):
    save(call(), ADVANCE, "advance")
    draft = {"id": "held", "topic": "advance", "said": ["x"], "danger": False, "fields": {"amount_rupees": 1000, "replaces": 1}}
    db.add(Review(draft_id="held", topic="advance", draft=draft, worker_id=1, phone="+910000000001", source="phone"))
    db.commit()
    sign_in_as(client, SUPERVISOR)
    assert client.post("/review/1", data={"decision": "approved"}, follow_redirects=False).status_code == 303
    assert [(report.amount_paise, report.status) for report in rows(db, Report)] == [(100_000, "open")]


def test_cancelling_a_paid_advance_waits_and_guests_do_not_see_it(call, db, client):
    save(call(), ADVANCE, "advance")
    client.post("/requests/1", data={"decision": "approved"})
    client.post("/requests/1/paid")
    phone = call()
    take_back(phone, "advance")
    assert say("hi-IN", "checked_later") in phone.yes()
    assert rows(db, Report)[0].status == "approved"
    assert "Cancel: ₹2,000 advance" in client.get("/review").text
    sign_in_as(client, PIN)
    assert "2,000" not in client.get("/review").text


@pytest.mark.parametrize("settle", ["console", "review", "payment"])
def test_a_settled_day_waits_for_a_check(call, db, client, settle):
    if settle == "console":
        client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "0"})
    else:
        save(call(), {**FULL, "overtime_hours": 0, "overtime_minutes": 0}, "attendance")
    if settle == "payment":
        client.post("/workers/1/payments", data={"amount": "500"})
    if settle == "review":
        fields = {"day": "2026-12-25", "half_days": 2, "overtime_minutes": 0}
        db.add(Review(draft_id="1", topic="attendance", draft={"fields": fields}, worker_id=1, phone="x", source="phone", status="approved"))
        db.commit()
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    assert say("hi-IN", "checked_later") in phone.yes()
    assert rows(db, Attendance)[0].half_days == 2
    flag = {"console": "Set by hand", "review": "Already approved", "payment": "Paid since then"}[settle]
    assert flag in client.get("/review").text


def test_a_request_approved_between_the_question_and_the_yes_still_waits(call, db, client):
    save(call(), ADVANCE, "advance")
    phone = call()
    take_back(phone, "advance")
    client.post("/requests/1", data={"decision": "approved"})
    assert say("hi-IN", "checked_later") in phone.yes()
    assert rows(db, Report)[0].status == "approved"


def test_a_danger_is_never_cancelled_by_voice_alone(call, db, client):
    phone = call()
    phone.speak("रेलिंग टूटी है", danger=0.9)
    phone.yes()
    take_back(phone, "safety")
    assert say("hi-IN", "checked_later") in phone.yes()
    assert rows(db, Report)[0].status == "open"
    assert "A safety report" in client.get("/review").text


def test_cancelling_one_of_two_joined_reports_keeps_the_issue_open(call, db, client):
    save(call(), TOOLS, "tools")
    save(call("Sunita Devi"), TOOLS, "tools")
    second = rows(db, Report)[1]
    second.same_as = 1
    db.add(second)
    db.commit()
    phone = call()
    take_back(phone, "tools")
    phone.yes()
    assert rows(db, Report)[1].same_as is None
    assert "Sunita Devi, ID 1002" in client.get("/issues").text


def test_a_task_marked_done_by_mistake_is_open_again(call, db):
    note = {"summary": "हो गया", "summary_en": "Done", "blocked": False, "finished_task": True}
    phone = call()
    phone.speak("काम पूरा", note, topic="work_update", finished=0.99)
    phone.yes()
    assert db.exec(select(PlanLine).where(PlanLine.worker_id == 1)).one().done_at
    phone = call()
    take_back(phone, "work_update")
    phone.yes()
    db.expire_all()
    assert db.exec(select(PlanLine).where(PlanLine.worker_id == 1)).one().done_at is None


def test_the_agent_changes_and_cancels_the_same_way(tool, db, yes):
    yes(tool("advance", amount_rupees=2000))
    for amount in (1000, 2000):
        draft = tool("advance", amount_rupees=amount)
        assert draft["status"] == "done" and "की जगह" in draft["say"]
        yes(draft)
        assert [report.amount_paise for report in rows(db, Report)] == [amount * 100]
    assert tool("advance", amount_rupees=2000)["status"] == "saved"
    draft = tool("cancel", what="advance")
    assert draft["status"] == "done" and "रद्द" in draft["say"]
    yes(draft)
    assert rows(db, Report)[0].status == "cancelled"
    assert tool("cancel", what="equipment")["status"] == "not_saved"


@pytest.mark.parametrize("code", LANGUAGES)
def test_every_language_tells_a_change_and_a_cancel(call, db, code):
    worker = db.get(Worker, 1)
    worker.language = code
    db.add(worker)
    db.commit()
    save(call(), ADVANCE, "advance")
    phone = call()
    old = say(code, "about_advance", amount="2000")
    assert say(code, "in_place_of", old=old, new=say(code, "about_advance", amount=1000)) in phone.speak("...", LESS, topic="advance")
    assert say(code, "about_cancel", old=old) in take_back(call(), "advance")


def test_the_same_request_after_a_cancel_in_one_call_is_new(tool, db, yes):
    def tell(path, **fields):
        noted = tool(path, **fields)
        assert noted["status"] == "done", noted
        return yes(noted)

    for _ in range(2):
        tell("advance", amount_rupees=2000, summary="घर भेजना है")
        tell("cancel", what="advance")
    tell("advance", amount_rupees=2000, summary="घर भेजना है")
    assert [report.status for report in rows(db, Report)] == ["cancelled", "cancelled", "open"]


@pytest.mark.parametrize(
    ("topic", "first", "second"), [("advance", ADVANCE, LESS), ("material", CEMENT, {**CEMENT, "quantity": 8})]
)
def test_a_second_request_can_stand_beside_the_first(call, db, topic, first, second):
    save(call(), first, topic)
    phone = call()
    assert "की जगह" in phone.speak("...", second, topic=topic)
    assert "की जगह" not in phone.speak("नहीं, यह अलग है", does={"separate": 0.9})
    phone.yes()
    assert [report.status for report in rows(db, Report)] == ["open", "open"]
    assert changes(db) == []
    for again in (first, second):
        assert "यह पहले से दर्ज है" in call().speak("...", again, topic=topic)


def test_a_change_that_is_taken_out_leaves_the_first_request(call, db):
    save(call(), ADVANCE, "advance")
    phone = call()
    phone.speak("...", LESS, topic="advance")
    phone.speak("रहने दो", does={"removes": 0.95})
    phone.that_is_all()
    assert [report.amount_paise for report in rows(db, Report)] == [200_000]


def test_a_corrected_second_request_still_stands_beside_the_first(call, db):
    save(call(), ADVANCE, "advance")
    phone = call()
    phone.speak("...", LESS, topic="advance")
    phone.speak("नहीं, यह अलग है", does={"separate": 0.9})
    assert "1500 रुपये का एडवांस" in phone.speak("पंद्रह सौ", {**LESS, "amount_rupees": 1500}, does={"changes": 0.9})
    phone.yes()
    assert [report.amount_paise for report in rows(db, Report)] == [200_000, 150_000]


WALL = {"summary": "पाँचवीं मंज़िल की दीवार रुकी है", "summary_en": "The wall on the fifth floor is stuck", "blocked": True, "finished_task": False}
SIXTH = {"wrong_detail": "पाँचवीं", "right_detail": "छठी", "summary": "छठी मंज़िल की दीवार रुकी है", "summary_en": "The wall on the sixth floor is stuck"}


def test_a_work_update_is_put_right_by_voice(call, db, sarvam):
    save(call(), WALL, "work_update")
    phone = call()
    reply = phone.speak("पाँचवीं नहीं, छठी मंज़िल", SIXTH, topic="correction", work_update=0.7)
    assert "लिख लिया: छठी मंज़िल की दीवार रुकी है।" in reply
    assert "Reported earlier: पाँचवीं मंज़िल की दीवार रुकी है" in sarvam.said_to_extract
    phone.yes()
    [report] = rows(db, Report)
    assert (report.topic, report.status, report.summary_en) == ("work_update", "open", SIXTH["summary_en"])
    assert changes(db)[0][1].endswith("The wall on the fifth floor is stuck. Now: The wall on the sixth floor is stuck")


def test_a_corrected_danger_is_asked_about_like_a_new_one(call, db):
    phone = call()
    phone.speak("रेलिंग टूटी है", danger=0.9)
    phone.yes()
    assert "अलर्ट भेज दूँ?" in phone.speak("पाँचवीं नहीं, छठी मंज़िल", topic="correction", danger=0.9, safety=0.9)
    phone.yes()
    assert [report.summary for report in rows(db, Report)] == ["रेलिंग टूटी है", "पाँचवीं नहीं, छठी मंज़िल"]
    assert len(rows(db, Alert)) == 2


def test_a_correction_of_nothing_is_a_new_report(call, db):
    phone = call()
    phone.speak("छठी मंज़िल की दीवार रुकी है", WALL, topic="correction", work_update=0.7)
    phone.yes()
    assert [report.topic for report in rows(db, Report)] == ["work_update"]


def test_a_correction_of_something_saved_stands_beside_the_notes(tell, yes, db):
    yes(tell("दीवार रुकी है", WALL, topic="work_update"))
    tell("दो हज़ार एडवांस", ADVANCE, topic="advance")
    parts = {"parts": [("work_update", "पाँचवीं नहीं, छठी मंज़िल")]}
    again = tell("पाँचवीं नहीं, छठी मंज़िल", SIXTH, topic="correction", work_update=0.7, **parts)
    assert "छठी मंज़िल" in again["say"] and "2000" not in again["say"]
    yes()
    assert {report.topic: report.summary_en for report in rows(db, Report)} == {
        "work_update": SIXTH["summary_en"], "advance": ADVANCE["summary_en"],
    }


def test_a_wrong_detail_never_stays_in_the_corrected_report(call, db):
    save(call(), WALL, "work_update")
    phone = call()
    mixed = SIXTH | {"summary": "पाँचवीं मंज़िल की दीवार रुकी है, पर वो छठी है", "summary_en": "On the fifth floor, but the sixth"}
    assert "लिख लिया: छठी मंज़िल की दीवार रुकी है।" in phone.speak("छठी", mixed, topic="correction")
    phone.yes()
    [report] = rows(db, Report)
    assert (report.summary, report.summary_en) == ("छठी मंज़िल की दीवार रुकी है", "")


def test_a_correction_that_changes_nothing_is_asked_again(call, db):
    save(call(), WALL, "work_update")
    same = {"wrong_detail": "", "right_detail": ""} | {key: WALL[key] for key in ("summary", "summary_en")}
    assert say("hi-IN", "say_again") in call().speak("वो वाली बात", same, topic="correction")


@pytest.mark.parametrize(
    ("earlier", "wrong", "right", "now"),
    [
        ("2 मज़दूर नहीं आए, 12 आए", "2", "3", "3 मज़दूर नहीं आए, 12 आए"),
        ("2 मज़दूर नहीं आए, 14 आए", "2", "12", "12 मज़दूर नहीं आए, 14 आए"),
        ("2री मंज़िल पर 20 बोरी सीमेंट गीला है", "2", "3", "3री मंज़िल पर 20 बोरी सीमेंट गीला है"),
        ("दो नंबर ब्लॉक में दोपहर से पानी नहीं है", "दो", "तीन", "तीन नंबर ब्लॉक में दोपहर से पानी नहीं है"),
        ("2 मिस्त्री और 2 हेल्पर नहीं आए", "2", "3", "3 मिस्त्री और 2 हेल्पर नहीं आए"),
    ],
)
def test_a_correction_leaves_the_other_numbers_and_words(call, db, earlier, wrong, right, now):
    save(call(), WALL | {"summary": earlier, "summary_en": "As before"}, "work_update")
    phone = call()
    put_right = {"wrong_detail": wrong, "right_detail": right, "summary": now, "summary_en": "Put right"}
    assert f"लिख लिया: {now}।" in phone.speak("गलत लिखा है, ठीक करो", put_right, topic="correction", work_update=0.7)
    phone.yes()
    assert [(report.summary, report.summary_en) for report in rows(db, Report)] == [(now, "Put right")]


def test_a_detail_inside_a_longer_number_is_another_one(call, db):
    save(call(), WALL | {"summary": "दूसरी मंज़िल पर 20 बोरी सीमेंट गीला है"}, "work_update")
    right = "तीसरी मंज़िल पर 20 बोरी सीमेंट गीला है"
    reply = call().speak("दूसरी नहीं, तीसरी मंज़िल", {"wrong_detail": "2", "right_detail": "3", "summary": right, "summary_en": ""}, topic="correction", work_update=0.7)
    assert right in reply and "30 बोरी" not in reply


def test_a_detail_that_stands_there_twice_is_asked_again(call, db):
    earlier = "2 मिस्त्री और 2 हेल्पर नहीं आए"
    save(call(), WALL | {"summary": earlier}, "work_update")
    unchanged = {"wrong_detail": "2", "right_detail": "3", "summary": earlier, "summary_en": ""}
    reply = call().speak("गलत लिखा है, ठीक करो", unchanged, topic="correction", work_update=0.7)
    assert say("hi-IN", "say_again") in reply and "3 मिस्त्री" not in reply
