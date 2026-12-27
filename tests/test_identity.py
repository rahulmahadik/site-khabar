from datetime import timedelta

import pytest
from sqlmodel import Session, select, text

from app import identity, visits
from app.db import make_engine
from app.from_outside import is_named
from app.languages import NAMES, say
from app.models import Alert, Attendance, Call, Payment, Report, Review, Site, Worker, utc_now
from app.noting import end_call
from app.passwords import hash_password
from app.sites import any_site
from app.topics import IdentityShape
from tests.conftest import BEARER, FRIDAY, OTHER_PHONE, PIN, person, sign_in_as
from tests.test_hooks import RESULT, send
from tests.test_plain_talk import WISH
from tests.test_worker_line import ADVANCE, FULL, HALF, rows


@pytest.fixture
def as_ramesh(stranger):
    """Someone on another phone who says they are Ramesh, ID 1001."""
    reply = stranger.speak("आईडी एक शून्य शून्य एक", person(employee_id="1001"))
    assert "धन्यवाद Ramesh Yadav। सुपरवाइज़र इसे एक बार देख लेंगे।" in reply
    return stranger


@pytest.fixture
def tool(client):
    def use(path, interaction="t1", phone=OTHER_PHONE, **fields):
        body = {"interaction_id": interaction, "phone": phone, **fields}
        response = client.post(f"/tools/{path}", json=body, headers=BEARER)
        assert response.status_code == 200, response.text
        return response.json()

    return use


def decide(client, review, decision, **more):
    return client.post(f"/review/{review.id}", data={"decision": decision, **more})


def test_ids_are_unique_on_a_site_but_can_repeat_on_another(db, client):
    other = Site(name="Peepal House")
    db.add(other)
    db.flush()
    db.add(Worker(name="Asha", phone="+15550100001", site_id=other.id, number=identity.next_number(db, other.id)))
    db.commit()
    any_site(db)
    assert [worker.name for worker in identity.with_number(db, "1001")] == ["Ramesh Yadav", "Asha"]
    assert [worker.name for worker in identity.with_number(db, "1001", "peepal house")] == ["Asha"]
    assert identity.next_number(db, 1) == 1009


def test_two_people_with_one_name_and_one_phone_are_told_apart_by_id(call, db):
    phone = call_shared(call, db)
    assert "एक से ज़्यादा लोग" in phone.greeting
    assert "अपनी कर्मचारी आईडी बोलिए" in phone.speak("कमला साहू", person("कमला साहू", name_en="Kamla Sahu"))
    reply = phone.speak("एक शून्य शून्य सात", person(employee_id="1007"))
    assert "Kamla Sahu" in reply and "देख लेंगे" not in reply
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.yes()
    assert [row.worker_id for row in rows(db, Attendance)] == [7]
    assert rows(db, Review) == []


def call_shared(call, db):
    worker = db.get(Worker, 7)
    return call.by_id(worker.id)


def test_a_known_name_from_an_unknown_phone_is_asked_for_the_id(stranger, db):
    reply = stranger.speak("मैं रमेश यादव", person("रमेश यादव", "नीम टावर", name_en="Ramesh Yadav"))
    assert "इस नाम का कोई पहले से दर्ज है" in reply and "1001" not in reply
    assert len(rows(db, Worker)) == 8


@pytest.mark.parametrize(
    ("listed", "said", "kind"),
    [("रामू", "रीमा", "new"), ("रामू", "रामू।", "name_taken"), ("फिरोज़", "फिरो\u095b", "name_taken"), ("முருகன்", "மாரிகன்", "new")],
)
def test_a_name_in_indian_letters_is_compared_with_its_vowels(db, listed, said, kind):
    worker = db.get(Worker, 2)
    worker.name = listed
    db.add(worker)
    db.commit()
    assert identity.recognise(db, OTHER_PHONE, [said], "Neem Tower", "").kind == kind


def test_a_site_is_found_with_another_vowel_sign(db):
    site = db.get(Site, 1)
    site.name = "नीम टावर"
    db.add_all([site, Site(name="नदी प्लाज़ा")])
    db.commit()
    assert visits.site_named(db, "नीम टॉवर") == 1


def test_wrong_ids_are_never_guessed_and_end_in_a_message(stranger, db, client):
    assert "यह आईडी नहीं मिली" in stranger.speak("999", person(employee_id="999"))
    assert say("hi-IN", "ask_message") in stranger.speak("999", person(employee_id="999"))
    assert "लिख लिया" in stranger.speak("मेरी मज़दूरी नहीं मिली")
    [review] = rows(db, Review)
    assert (review.worker_id, review.topic, review.phone) == (None, "message", OTHER_PHONE)
    page = client.get("/review").text
    assert "Caller not known" in page and OTHER_PHONE not in page
    assert decide(client, review, "approved").status_code == 422
    decide(client, review, "approved", worker_id="2", topic="wages")
    [report] = rows(db, Report)
    assert (report.worker_id, report.topic, report.status) == (2, "wages", "open")


def test_same_id_on_two_sites_asks_for_the_site(stranger, db):
    other = Site(name="Peepal House")
    db.add(other)
    db.flush()
    db.add(Worker(name="Asha", phone="+15550100001", site_id=other.id, number=1001))
    db.commit()
    assert "एक से ज़्यादा साइट" in stranger.speak("1001", person(employee_id="1001"))
    reply = stranger.speak("पीपल हाउस", person(site="Peepal House", employee_id="1001"))
    assert "धन्यवाद Asha" in reply


@pytest.mark.parametrize(
    ("topic", "record"), [("attendance", FULL), ("advance", ADVANCE), ("wages", None)]
)
def test_claims_from_another_phone_wait_and_do_not_count(as_ramesh, db, topic, record):
    as_ramesh.speak("...", *([record] if record else []), topic=topic)
    assert "देखकर पक्की करेंगे" in as_ramesh.yes()
    assert rows(db, Attendance) == [] and rows(db, Report) == []
    [review] = rows(db, Review)
    assert (review.worker_id, review.topic, review.phone, review.status) == (1, topic, OTHER_PHONE, "waiting")


def test_another_phone_never_hears_money_plans_or_answers(as_ramesh, db):
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, earned_paise=80_000))
    db.add(Payment(worker_id=1, day=FRIDAY.date(), amount_paise=12_300))
    db.commit()
    wages = as_ramesh.speak("कितना पैसा बना", topic="wages")
    assert "दर्ज फ़ोन पर बताई जाती है" in wages
    assert not any(secret in wages for secret in ("800", "677", "677", "₹"))
    work = as_ramesh.speak("आज क्या काम है", topic="todays_work")
    assert "ईंट" not in work and "दर्ज फ़ोन पर" in work
    attendance = as_ramesh.speak("आधा दिन", HALF, topic="attendance")
    assert "पहले से दर्ज" not in attendance


def test_answers_to_requests_are_kept_from_another_phone(tool, db):
    asked = {"worker_id": 1, "routed_to": "manager", "said": "x", "topic": "advance", "status": "approved"}
    db.add(Report(**asked, draft_id="1", amount_paise=500_000))
    db.commit()
    tool("caller")
    assert "5000" not in tool("identity", employee_id=1001)["say"]
    assert "5000 रुपये का एडवांस" in tool("caller", "own", "+910000000001")["greeting"]


def test_safety_is_accepted_at_once_from_anyone(as_ramesh, db, client):
    as_ramesh.speak("रेलिंग ढीली है", topic="safety")
    as_ramesh.yes()
    [report] = rows(db, Report)
    assert (report.worker_id, report.unproven_phone) == (1, OTHER_PHONE)
    assert rows(db, Review) == []
    assert "From another phone, please confirm" in client.get("/issues").text


def test_safety_before_the_name_is_known_goes_on_the_console(stranger, db):
    stranger.speak("यहाँ रेलिंग टूटी है", person(), safety=0.9)
    [alert] = rows(db, Alert)
    assert (alert.worker_id, alert.phone) == (None, OTHER_PHONE)


def test_what_was_told_before_the_id_is_noted_after_it(stranger, db):
    """"I worked the whole day." "What is your ID?" "1001." The day has to be there."""
    asked = stranger.speak("आज पूरा दिन काम किया", person(), worker=0.9)
    assert "मैंने" not in asked and rows(db, Review) == []
    noted = stranger.speak("1001", person(employee_id="1001"), FULL, topic="attendance")
    assert "Ramesh" in noted and "आज पूरा दिन" in noted and noted.index("Ramesh") < noted.index("आज पूरा दिन")
    stranger.yes()
    [review] = rows(db, Review)
    assert (review.worker_id, review.topic, review.phone) == (1, "attendance", OTHER_PHONE)


def test_a_complaint_and_the_id_in_one_breath_are_both_heard(stranger, db):
    said = "मैं रमेश, आईडी 1001, ठेकेदार ने पैसे नहीं दिए"
    noted = stranger.speak(said, person("रमेश", employee_id="1001"), WISH, worker=0.9, trouble=0.95)
    assert "Ramesh" in noted and rows(db, Call)[-1].noted[0]["said"] == [said]


@pytest.mark.parametrize(
    ("said", "name", "name_en", "counts"),
    [
        ("actually that thing with the", "John", "John", False),
        ("वो पैसे वाला मतलब वो जो", "राजू", "Raju", False),
        ("1001", "John", "John", False),
        ("mera naam Rameesh hai", "रमेश", "Ramesh", True),
        ("मैं रतन हूँ", "रतन", "Ratan", True),
        ("मैं रतन हूँ", "Ratan", "Ratan", True),
        ("என் பெயர் ஆஷா", "ஆஷா", "Asha", True),
        ("Asha here, 1001", "Asha", "Asha", True),
    ],
)
def test_a_name_counts_only_if_it_was_said(said, name, name_en, counts):
    assert is_named(IdentityShape(name=name, name_en=name_en, site="", employee_id=""), [said]) is counts


def test_only_an_id_is_no_report(stranger, db):
    stranger.speak("मेरी आईडी 1001 है", person(employee_id="1001"), worker=0.9)
    assert rows(db, Call)[-1].noted == []


@pytest.mark.parametrize("invented", ["", "John"])
def test_unclear_words_before_the_id_are_asked_about(stranger, db, invented):
    stranger.speak("वो पैसे वाला... मतलब वो जो", person(invented))
    asked = stranger.speak("1001", person(employee_id="1001"))
    assert "Ramesh" in asked and "वो पैसे वाला" in asked and rows(db, Call)[-1].state == "clarifying"


def test_only_the_name_before_the_id_is_not_asked_about(stranger, db):
    stranger.speak("नमस्ते मैं रमेश बोल रहा हूँ", person("रमेश", name_en="Ramesh"))
    assert "बोल रहा" not in stranger.speak("1001", person(employee_id="1001"))
    assert rows(db, Call)[-1].state != "clarifying"


def test_words_that_nobody_gave_an_id_for_are_kept_when_the_line_goes_dead(stranger, db):
    stranger.speak("ठेकेदार ने पैसे नहीं दिए", person(), worker=0.9)
    end_call(db, rows(db, Call)[-1], utc_now())
    db.commit()
    [review] = rows(db, Review)
    assert (review.worker_id, review.draft["said"]) == (None, ["ठेकेदार ने पैसे नहीं दिए"])


def test_new_worker_waits_until_checked(stranger, db, client):
    stranger.speak("मैं रतन, नीम टावर", person("रतन", "नीम टावर", name_en="Ratan"))
    stranger.speak("आधा दिन", HALF, topic="attendance")
    stranger.yes()
    assert rows(db, Attendance) == []
    assert "Waiting for approval as a worker" in client.get("/review").text


def test_reporting_for_a_coworker_is_recorded_as_such(call, db, client):
    phone = call()
    reply = phone.speak("1007 कमला का पूरा दिन लगाओ", person(employee_id="1007"), FULL, topic="attendance", for_other=0.9)
    assert "Kamla Sahu, आईडी 1 0 0 7 के लिए: आज पूरा दिन" in reply
    phone.yes()
    [review] = rows(db, Review)
    assert (review.worker_id, review.reporter_id) == (7, 1)
    assert "Ramesh Yadav, ID 1001" in client.get("/review").text
    decide(client, review, "approved")
    [row] = rows(db, Attendance)
    assert (row.worker_id, row.reported_by, row.earned_paise) == (7, 1, 70_000)
    assert "told by Ramesh Yadav, ID 1001" in client.get("/workers/7").text


@pytest.mark.parametrize("before", ["ring", "danger"])
def test_the_name_is_wrong_and_the_worker_with_it_has_called_before(call, db, before):
    db.add(Worker(name="Suresh", phone="+15550100123", language="hi-IN", verified=False))
    db.commit()
    phone = call("Suresh")
    if before == "ring":
        phone.speak("हैलो")
        phone.ring()
    else:
        phone.speak("सीढ़ी टूटी है", danger=0.95, safety=0.95)
    assert say("hi-IN", "ask_identity") in phone.speak("मैं सुरेश नहीं हूँ", not_me=0.97)
    assert phone.state == "identity"
    assert [worker.name for worker in rows(db, Worker)].count("Suresh") == 1


def test_a_worker_who_was_only_just_signed_up_under_a_wrong_name_is_taken_off(stranger, db):
    stranger.speak("मैं सुरेश, नीम टावर", person("सुरेश", "नीम टावर", name_en="Suresh"))
    count = len(rows(db, Worker))
    assert say("hi-IN", "ask_identity") in stranger.speak("मैं सुरेश नहीं हूँ", not_me=0.97)
    assert len(rows(db, Worker)) == count - 1


HELMET = {"summary": "एक हेलमेट चाहिए", "summary_en": "Needs a helmet", "item": "Helmet", "name_said": "हेलमेट", "count": 1}


def ask_the_id(call):
    phone = call()
    assert "उनकी कर्मचारी आईडी बोलिए" in phone.speak("मेरे साथी की आज पूरी हाज़िरी लगा दो", person(), topic="attendance", for_other=0.9)
    return phone


def test_one_more_thing_next_to_the_id_of_a_coworker_is_noted_too(call, db):
    phone = ask_the_id(call)
    parts = [("attendance", "1002"), ("tools", "और उसको एक हेलमेट भी चाहिए", True)]
    reply = phone.speak("1002, और उसको एक हेलमेट भी चाहिए", person(employee_id="1002"), FULL, HELMET, tools=0.95, for_other=0.9, parts=parts)
    assert "आज पूरा दिन" in reply and "एक हेलमेट चाहिए" in reply
    phone.yes()
    assert [(review.topic, review.worker_id) for review in rows(db, Review)] == [("attendance", 2), ("tools", 2)]


def test_ones_own_wish_next_to_the_id_of_a_coworker_stays_ones_own(call, db):
    phone = ask_the_id(call)
    parts = [("not_clear", "1002"), ("tools", "और मुझे एक हेलमेट चाहिए")]
    phone.speak("1002, और मुझे एक हेलमेट चाहिए", person(employee_id="1002"), FULL, HELMET, tools=0.95, for_other=0.1, parts=parts)
    [noted] = [row.noted for row in rows(db, Call)]
    assert [(note["topic"], note["about"]) for note in noted] == [("attendance", 2), ("tools", None)]


def test_one_more_thing_waits_until_the_id_of_the_coworker_is_known(call, db):
    phone = ask_the_id(call)
    parts = [("tools", "उसको एक हेलमेट भी चाहिए", True)]
    asked = phone.speak("उसको एक हेलमेट भी चाहिए", person(), person(), tools=0.95, for_other=0.9, parts=parts)
    assert "आईडी" in asked
    phone.speak("1002", person(employee_id="1002"), FULL, HELMET)
    [noted] = [row.noted for row in rows(db, Call)]
    assert [(note["topic"], note["about"]) for note in noted] == [("attendance", 2), ("tools", 2)]


def test_coworker_needs_an_id(call):
    phone = call()
    asked = phone.speak("कमला का पूरा दिन", person("कमला", name_en="Kamla"), topic="attendance", for_other=0.9)
    assert "उनकी कर्मचारी आईडी बोलिए" in asked
    assert "आईडी 1 0 0 5 के लिए" in phone.speak("एक शून्य शून्य पाँच", person(employee_id="1005"), FULL)


def test_coworkers_money_is_not_told(call):
    phone = call()
    reply = phone.speak("1002 का कितना बाकी है", person(employee_id="1002"), topic="wages", for_other=0.9)
    assert "दर्ज फ़ोन पर बताई जाती है" in reply


def test_own_id_is_just_oneself(call, db):
    phone = call()
    phone.speak("1001 का पूरा दिन", person(employee_id="1001"), FULL, topic="attendance", for_other=0.9)
    phone.yes()
    assert len(rows(db, Attendance)) == 1 and rows(db, Review) == []


def hold(db, number, **changes):
    fields = {"day": "2026-12-25", "half_days": 2, "overtime_minutes": 0} | changes.pop("fields", {})
    draft = {"id": str(number), "topic": "attendance", "said": ["x"], "danger": False, "fields": fields}
    values = {"worker_id": 1, "topic": "attendance", "phone": OTHER_PHONE, "source": "phone", "created_at": FRIDAY}
    db.add(Review(draft_id=str(number), draft=draft, **(values | changes)))
    db.commit()


def test_one_phone_reporting_for_many_is_flagged(client, db):
    for number, worker_id in enumerate([1, 2, 3]):
        hold(db, number, worker_id=worker_id)
    hold(db, 9, worker_id=4, created_at=FRIDAY - timedelta(days=9))
    assert client.get("/review").text.count("This number reported for 3 people this week") == 3


def test_duplicates_and_conflicts_are_flagged(client, db):
    hold(db, 1)
    hold(db, 2)
    hold(db, 3, fields={"half_days": 1})
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=1))
    leave = {"topic": "leave", "status": "approved", "leave_from": FRIDAY.date(), "leave_to": FRIDAY.date()}
    db.add(Report(draft_id="l", worker_id=1, routed_to="manager", said="x", **leave))
    db.commit()
    page = client.get("/review").text
    for flag in ("Sent twice", "Another report for this day differs", "The register says half day",
                 "Already on the register", "On approved leave that day", "Not from their phone"):
        assert flag in page, flag


def test_a_decision_is_made_once(client, db):
    hold(db, 1)
    [review] = rows(db, Review)
    decide(client, review, "refused")
    decide(client, review, "approved")
    assert rows(db, Attendance) == []
    assert "Refused a report for Ramesh Yadav, ID 1001: Full day on 25 Dec" in client.get("/changes").text
    assert "1 report needs" not in client.get("/").text


def test_queue_shows_on_the_front_page_and_guests_only_look(client, db):
    hold(db, 1)
    [review] = rows(db, Review)
    assert "1 report needs someone to check who sent it" in client.get("/").text
    sign_in_as(client, PIN)
    assert "Approve</button>" not in client.get("/review").text
    assert decide(client, review, "approved").status_code == 403


def test_agent_settles_who_is_calling(tool, db, yes):
    start = tool("caller", phone="+910000000005")
    assert start["known"] is False and "एक से ज़्यादा लोग" in start["greeting"]
    assert tool("attendance", day="today", phone="+910000000005", part="full")["status"] == "ask"
    known = tool("identity", phone="+910000000005", employee_id=1007.0)
    assert known["status"] == "identified" and "Kamla Sahu" in known["say"]
    draft = tool("attendance", day="today", phone="+910000000005", part="full")
    yes(draft, phone="+910000000005")
    assert [row.worker_id for row in rows(db, Attendance)] == [7]


def test_agent_leaves_a_message_when_nobody_can_be_placed(tool, db):
    assert tool("identity", employee_id="999")["status"] == "ask"
    assert tool("identity", employee_id="999")["status"] == "message"
    assert tool("advance", amount_rupees=500)["status"] == "message"
    for _ in range(2):
        tool("message", summary="पैसे नहीं मिले", summary_en="Not paid")
    assert [review.topic for review in rows(db, Review)] == ["message"]


def test_agent_reports_for_a_coworker(tool, db, yes):
    own = {"phone": "+910000000001"}
    assert tool("attendance", day="today", **own, for_another_worker=True, part="full")["status"] == "ask"
    draft = tool("attendance", day="today", **own, for_employee_id=1007, part="full")
    assert "आईडी 1 0 0 7 के लिए" in draft["say"]
    yes(draft, **own)
    [review] = rows(db, Review)
    assert (review.worker_id, review.reporter_id) == (7, 1)


def test_agent_safety_from_an_unknown_phone_is_on_the_console(tool, db):
    result = tool("safety", summary="रेलिंग ढीली है", danger="false")
    assert result["status"] == "ask"
    assert len(rows(db, Alert)) == 1


def test_older_database_gets_ids_and_shared_phones(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = make_engine(url)
    with Session(engine) as session:
        session.add(Site(id=1, name="Neem Tower"))
        session.flush()
        session.add(Worker(name="A", phone="+15550100001", site_id=1))
        session.add(Worker(name="B", phone="+15550100002", site_id=1))
        session.add(Call(phone="x"))
        session.commit()
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX ix_worker_site_number"))
        connection.execute(text("DROP INDEX ix_worker_phone"))
        connection.execute(text("ALTER TABLE worker DROP COLUMN number"))
        connection.execute(text("CREATE UNIQUE INDEX ix_worker_phone ON worker (phone)"))
    with Session(make_engine(url)) as session:
        identity.give_numbers(session)
        assert [worker.number for worker in session.exec(select(Worker))] == [1001, 1002]
        session.add(Worker(name="C", phone="+15550100001", site_id=1, number=1003))
        session.commit()


@pytest.mark.parametrize("language", NAMES)
def test_the_agent_goes_on_as_soon_as_the_id_is_known(tool, db, language, yes):
    ramesh = db.get(Worker, 1)
    ramesh.language = language
    db.add(ramesh)
    db.commit()
    in_language = {"language_name": NAMES[language]}
    tool("caller", **in_language)
    known = tool("identity", employee_id="1001", **in_language)
    assert (known["status"], known["next_draft_id"]) == ("identified", "")
    assert known["say"] == say(language, "person_known", name="Ramesh Yadav", notice=say(language, "other_phone"))
    assert "?" not in known["say"]
    report = tool("attendance", day="today", part="full", overtime_said="true", overtime_hours="2", **in_language)
    assert report["status"] == "done"
    assert yes(report, **in_language)["status"] == "saved"
    [review] = rows(db, Review)
    assert (review.worker_id, review.topic) == (1, "attendance")


def test_the_agent_goes_on_with_a_new_worker(tool):
    known = tool("identity", name="आशा", name_en="Asha", site="नीम टावर")
    assert known["status"] == "identified" and "?" not in known["say"]
    assert tool("attendance", day="today", part="full")["status"] == "done"


NEEDS = "सीमेंट ख़त्म हो गया है और पचास बोरी चाहिए"


@pytest.mark.parametrize(("tool_name", "number"), [("identity", "9999"), ("identity", "1001"), ("request", "1001")])
def test_what_was_told_with_the_id_waits_if_the_line_drops(tool, sarvam, client, db, tool_name, number):
    db.get(Worker, 1).pin_hash, db.get(Site, 1).worker_pins = hash_password("4729"), True
    db.commit()
    words = f"मेरी आईडी {number} है, {NEEDS}"
    sarvam.records = [person(employee_id=number)]
    given = {"employee_id": number} if tool_name == "identity" else {}
    tool(tool_name, interaction=RESULT["interaction_id"], phone=OTHER_PHONE, words=words, **given)
    assert send(client, user_phone_number=OTHER_PHONE).status_code == 200
    [review] = rows(db, Review)
    assert (review.status, review.draft["said"]) == ("waiting", [words])
