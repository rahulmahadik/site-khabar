from datetime import date
from uuid import uuid4

import pytest
from sqlmodel import select

from app.languages import say
from app.models import Alert, Attendance, Payment, Report, Review, Turn, Worker
from app.sarvam import Heard, SarvamUnavailable
from app.topics import in_order
from tests.conftest import person

FULL = {"day": "today", "part": "full", "overtime_said": True, "overtime_hours": 2, "overtime_minutes": 30}
HALF = {"day": "today", "part": "half", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
ONLY_OVERTIME = {**FULL, "part": "not_said", "overtime_hours": 1, "overtime_minutes": 0}
TOOLS = {"summary": "दो हेलमेट चाहिए", "summary_en": "Needs two helmets", "item": "Helmet", "name_said": "हेलमेट", "count": 2}
NOTE = {"summary": "दो हेलमेट चाहिए", "summary_en": "Needs two helmets"}
ADVANCE = {"amount_rupees": 2000, "summary": "घर भेजना है", "summary_en": "To send home"}


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def test_attendance_is_read_back_and_saved_only_after_yes(call, db):
    phone = call()
    reply = phone.speak("पूरा दिन और ढाई घंटे ओवरटाइम", FULL, topic="attendance")
    assert "पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट" in reply
    assert "read back to confirm" in reply
    assert rows(db, Attendance) == []

    assert "दर्ज हो गया" in phone.yes()
    [row] = rows(db, Attendance)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 25), 2, 150)


def test_no_saves_nothing(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    assert "दर्ज नहीं किया" in phone.no()
    assert rows(db, Attendance) == []


@pytest.mark.parametrize("answer", [{"yes": 0.7, "unclear": 0.3}, {"unclear": 1.0}])
def test_a_doubtful_yes_is_asked_again(call, db, answer):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    assert "हाँ या नहीं" in phone.speak("हम्म", answer=answer)
    assert rows(db, Attendance) == []


def test_gives_up_without_saving_after_three_unclear_answers(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.speak("हम्म")
    phone.speak("हम्म")
    assert "दर्ज नहीं किया" in phone.speak("हम्म")
    assert rows(db, Attendance) == []


def test_words_the_line_cannot_sort_are_kept_for_the_supervisor(call, db, client):
    phone = call()
    for _ in range(2):
        assert "समझ नहीं आया" in phone.speak("वो वाला देखना")
    assert "सुपरवाइज़र के लिए" in phone.speak("वो वाला देखना")
    assert "दर्ज करूँ" in phone.speak("मेरा खाता नंबर बदल गया", NOTE)
    assert "जाँच के बाद" in phone.yes()
    [review] = rows(db, Review)
    assert (review.worker_id, review.topic) == (1, "message")
    assert "could not tell what it is about" in client.get("/review").text
    path = f"/review/{review.id}"
    assert client.post(path, data={"decision": "approved"}).status_code == 422
    client.post(path, data={"decision": "approved", "topic": "wages"})
    [report] = rows(db, Report)
    assert (report.worker_id, report.topic, report.status) == (1, "wages", "open")


def test_correction_is_read_back_again(call, db, sarvam):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    reply = phone.speak("नहीं, पूरा दिन और ढाई घंटे", FULL, answer={"change": 0.9})
    assert "पूरा दिन" in reply
    assert sarvam.said_to_extract == in_order(["आधा दिन", "नहीं, पूरा दिन और ढाई घंटे"])
    assert rows(db, Attendance) == []
    phone.yes()
    assert rows(db, Attendance)[0].half_days == 2


def test_second_report_of_the_day_changes_the_same_row(call, db):
    first = call()
    first.speak("आधा दिन", HALF, topic="attendance")
    first.yes()
    second = call()
    reply = second.speak("एक घंटा ओवरटाइम", ONLY_OVERTIME, topic="attendance")
    assert "पहले से दर्ज है" in reply and "आधा दिन, ओवरटाइम 1 घंटे" in reply
    second.yes()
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
    assert "बीते कल, 24 दिसंबर की हाज़िरी: पूरा दिन, ओवरटाइम 2 घंटे 30 मिनट" in reply
    assert "जाँच के बाद" in phone.yes()
    assert rows(db, Attendance) == []
    [review] = rows(db, Review)
    page = client.get("/review").text
    assert "Full day on 24 Dec, 2 h 30 min overtime" in page and "Told a day late" in page
    client.post(f"/review/{review.id}", data={"decision": "approved"})
    [row] = rows(db, Attendance)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 24), 2, 150)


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
    turn_id = str(uuid4())
    sarvam.fail_on = {"decide"}
    assert phone.send(turn_id).status_code == 503
    assert rows(db, Report) == []
    sarvam.fail_on = set()
    phone.yes(turn_id=turn_id)
    assert len(rows(db, Report)) == 1


def test_a_failed_voice_does_not_undo_a_save(call, db, sarvam):
    phone = call()
    phone.speak("एडवांस चाहिए", ADVANCE, topic="advance")
    sarvam.fail_on = {"speak"}
    assert "दर्ज हो गया" in phone.yes()
    assert len(rows(db, Report)) == 1


def test_advance_is_routed_and_never_approved(call, db):
    phone = call()
    reply = phone.speak("दो हज़ार एडवांस", ADVANCE, topic="advance")
    assert "2000 रुपये" in reply and "मंज़ूरी नहीं" in reply
    phone.yes()
    [report] = rows(db, Report)
    assert (report.amount_paise, report.routed_to, report.status) == (200_000, "manager", "open")


def test_leave_dates_are_worked_out_in_code(call, db):
    leave = {
        "first_day": "tomorrow", "first_date": 0, "first_month": 0,
        "last_day": "not_said", "last_date": 0, "last_month": 0,
        "number_of_days": 7, "summary": "घर जाना है", "summary_en": "Going home",
    }
    phone = call()
    reply = phone.speak("कल से सात दिन छुट्टी", leave, topic="leave")
    assert "26 दिसंबर से 1 जनवरी तक, 7 दिन" in reply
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
    assert "इस महीने की कमाई 1380 रुपये" in reply and "कुल बाकी 1680 रुपये" in reply
    assert "अगली तनख़्वाह 7 जनवरी को है" in reply
    phone.yes()
    assert rows(db, Report)[0].topic == "wages"


def test_todays_work_is_answered_without_saving(call, db):
    assert "ईंट की चिनाई" in call().speak("आज क्या काम है", topic="todays_work")
    assert rows(db, Report) == []


def test_danger_is_on_the_console_before_yes(call, db, client):
    note = {"summary": "रमेश गिर गया", "summary_en": "Ramesh fell"}
    phone = call()
    reply = phone.speak("कोई गिर गया है", note, danger=0.6)
    assert "साइट कंसोल पर दर्ज" in reply and "सुपरवाइज़र को अभी" in reply
    assert "मैनेजर" not in reply
    [alert] = rows(db, Alert)
    assert alert.routed_to == "manager"
    assert rows(db, Report) == []
    assert "Danger reports" in client.get("/").text
    phone.yes()
    [report] = rows(db, Report)
    assert report.danger and report.routed_to == "manager"


def test_danger_alert_survives_a_later_failure_and_is_not_repeated(call, db, sarvam):
    phone = call()
    turn_id = str(uuid4())
    sarvam.script = {"said": "आग लगी है", "danger": 0.99}
    sarvam.fail_on = {"extract"}
    first = phone.send(turn_id)
    assert "ख़तरे की ख़बर" in first.text and "आपने बताया" not in first.text
    sarvam.fail_on = set()
    assert phone.send(turn_id).text == first.text
    [alert] = rows(db, Alert)
    assert alert.said == "आग लगी है"
    assert "आपने बताया" in phone.speak("तीसरी मंज़िल पर", NOTE)
    phone.yes()
    assert rows(db, Report)[0].danger


def test_yes_to_a_danger_read_back_is_not_a_second_alert(call, db):
    phone = call()
    phone.speak("कोई गिर गया है", NOTE, danger=0.97)
    phone.yes(danger=0.9)
    assert len(rows(db, Alert)) == 1
    assert len(rows(db, Report)) == 1


def test_danger_while_confirming_is_kept_for_next(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    reply = phone.speak(
        "हाँ, और यहाँ आग लगी है", NOTE, answer={"yes": 0.95}, danger=0.99
    )
    assert "दर्ज हो गया" in reply and "आपने बताया" in reply
    assert len(rows(db, Attendance)) == 1
    phone.yes()
    assert rows(db, Report)[0].danger


def test_two_topics_in_one_breath_are_confirmed_one_by_one(call, db):
    phone = call()
    phone.speak("आधा दिन किया, हेलमेट चाहिए", HALF, attendance=0.95, tools=0.9)
    phone.sarvam.records = []
    reply = phone.speak("हाँ", TOOLS, answer={"yes": 0.97})
    assert "दो हेलमेट चाहिए" in reply
    assert rows(db, Report) == []
    phone.yes()
    [report] = rows(db, Report)
    assert (report.topic, report.item, report.item_count) == ("tools", "Helmet", 2)


def test_unknown_number_is_asked_then_saved_as_unverified(call, db, sarvam):
    phone = call("unknown")
    assert "नाम और साइट" in phone.greeting
    phone.speak("मैं", person())
    reply = phone.speak("আমি রতন, নিম টাওয়ার", person("রতন", "নিম টাওয়ার"), language="bn-IN")
    assert sarvam.language_sent == "unknown"
    assert "আপনার নাম রতন" in reply
    assert len(rows(db, Worker)) == 8
    phone.yes(language="bn-IN")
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
    assert "आवाज़ नहीं आई" in phone.speak("")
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
    reply = phone.speak("हाँ", NOTE, answer={"yes": 0.97})
    assert "आपने बताया" in reply
    phone.yes()
    assert [alert.state for alert in rows(db, Alert)] == ["to_confirm"]
    assert rows(db, Report) == rows(db, Review) == []


def test_a_turn_still_being_handled_is_refused(call, db):
    phone = call()
    turn_id = str(uuid4())
    db.add(Turn(id=turn_id, call_id=phone.path.split("/")[3]))
    db.commit()
    assert phone.send(turn_id).status_code == 409


@pytest.mark.parametrize(
    ("language", "word"), [("kn-IN", "ಹೆಸರು"), ("ta-IN", "பெயர்"), ("te-IN", "పేరు"), ("gu-IN", "નામ")]
)
def test_new_callers_are_answered_in_four_more_languages(call, sarvam, language, word):
    reply = call("unknown").speak("...", person("A", "B"), language=language)
    assert word in reply and sarvam.spoken[1] == language


@pytest.mark.parametrize(("blocked", "status"), [(True, "open"), (False, "noted")])
def test_spoken_work_update_knows_if_it_is_blocked(call, db, blocked, status):
    phone = call()
    note = {"summary": "दीवार पूरी हुई", "summary_en": "The wall is finished", "blocked": blocked, "finished_task": False}
    reply = phone.speak("दीवार पूरी हुई", note, topic="work_update")
    assert ("Blocked" if blocked else "Going on") in reply
    phone.yes()
    assert rows(db, Report)[0].status == status


def ask_during_a_danger(call, sarvam, monkeypatch, said, alone):
    """The open question makes the answer sound like a danger. Without it, the scores are the given ones."""
    phone = call()
    phone.speak("चौथी मंज़िल पर तार खुला है", {"summary": "तार खुला है", "summary_en": "Open wire"}, topic="safety", danger=0.95)
    decide = sarvam.decide

    def in_context(state, questions):
        return decide(state, questions) if "phone_line_asked" in state else alone

    monkeypatch.setattr(sarvam, "decide", in_context)
    return phone.speak(said, danger=0.9)


def test_asking_what_the_line_can_do_is_answered_before_the_open_question(call, db, sarvam, monkeypatch):
    reply = ask_during_a_danger(call, sarvam, monkeypatch, "तुम क्या कर सकते हो?", {"danger": 0.04, "help": 0.95})
    assert say("hi-IN", "help_own") in reply and "तार खुला है" in reply
    assert say("hi-IN", "help_offer") not in reply
    assert len(rows(db, Alert)) == 1


def test_a_second_danger_during_the_question_is_a_new_alert(call, db, sarvam, monkeypatch):
    ask_during_a_danger(call, sarvam, monkeypatch, "वह उठ नहीं रहा", {"danger": 0.6, "help": 0.0})
    assert len(rows(db, Alert)) == 2
