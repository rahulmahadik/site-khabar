"""Employee IDs and PINs said one digit at a time."""

import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import timedelta
from functools import partial
from threading import Barrier, BrokenBarrierError

import pytest
from sqlmodel import Session, select

from app import identity, pins
from app.auth import role_for
from app.config import Settings
from app.hooks import SpokenLine, without_pin
from app.languages import LANGUAGES
from app.models import Alert, Attendance, CallEnd, Change, Report, Review, Site, Turn, Worker
from app.passwords import hash_password
from app.pins import left_out, told_with
from app.spoken_numbers import digit_runs, spoken_id
from tests.conftest import FRIDAY, OTHER_PHONE, person
from tests.test_hooks import RESULT, deliver, send
from tests.test_worker_line import ADVANCE, FULL, TOOLS, rows

ONE_ZERO_ZERO_SEVEN = {
    "bn-IN": "এক শূন্য শূন্য সাত",
    "gu-IN": "એક શૂન્ય શૂન્ય સાત",
    "hi-IN": "एक शून्य शून्य सात",
    "kn-IN": "ಒಂದು ಸೊನ್ನೆ ಸೊನ್ನೆ ಏಳು",
    "mr-IN": "एक शून्य शून्य सात",
    "od-IN": "ଏକ ଶୂନ ଶୂନ ସାତ",
    "ta-IN": "ஒன்று பூஜ்ஜியம் பூஜ்ஜியம் ஏழு",
    "te-IN": "ఒకటి సున్నా సున్నా ఏడు",
    "pa-IN": "ਇੱਕ ਸਿਫ਼ਰ ਸਿਫ਼ਰ ਸੱਤ",
    "ml-IN": "ഒന്ന് പൂജ്യം പൂജ്യം ഏഴ്",
    "en-IN": "one zero zero seven",
}


@pytest.mark.parametrize("code", LANGUAGES)
def test_an_id_is_understood_digit_by_digit_in_every_language(stranger, code):
    reply = stranger.speak(ONE_ZERO_ZERO_SEVEN[code], person(employee_id="17"), language=code)
    assert "Kamla Sahu" in reply


@pytest.mark.parametrize("code", LANGUAGES)
def test_every_digit_is_known_in_every_language(code):
    words = [same.split()[0] for same in LANGUAGES[code]["digits"]]
    assert digit_runs(" ".join(words)) == ["0123456789"]


@pytest.mark.parametrize(
    ("said", "understood", "expected"),
    [
        ("one double zero seven", "107", "1007"),
        ("आईडी 1 0 0 7 है", "17", "1007"),
        ("१००७", "", "1007"),
        ("एक हज़ार सात", "1007", "1007"),
        ("1007 कमला को 2000 एडवांस", "1007", "1007"),
        ("वन नहीं पता", "", ""),
        ("एक शून्य सात", "107", "107"),
        ("1001, 1001", "1001", "1001"),
        ("my ID is 1001. 50 bags of cement", "1001", "1001"),
        ("एक शून्य शून्य एक, दो घंटे ओवरटाइम", "1001", "1001"),
        ("one zero zero two", "1001", "1002"),
    ],
)
def test_spelled_out_digits_win_over_a_guess(said, understood, expected):
    assert spoken_id(said, understood) == expected


def test_an_id_said_twice_is_found(stranger):
    assert "Ramesh Yadav" in stranger.speak("1001, 1001", person(employee_id="1001"), worker=0.95)


def test_new_ids_have_four_digits_and_old_ones_stay_valid(db, client, stranger):
    old = db.get(Worker, 1)
    old.number = 101
    db.add(old)
    db.commit()
    assert "धन्यवाद Ramesh Yadav" in stranger.speak("एक शून्य एक", person(employee_id="101"))
    site = Site(name="Peepal House")
    db.add(site)
    db.commit()
    assert identity.next_number(db, site.id) == 1001
    db.add(Worker(name="Asha", phone="+15550100001", site_id=site.id, number=108))
    db.commit()
    assert identity.next_number(db, site.id) == 1001


def test_the_guest_pin_stays_at_six_digits():
    settings = Settings(_env_file=None, guest_pin="47291")
    assert role_for(settings, "47291") is None


@pytest.fixture
def pins_on(client, db):
    """PINs are on for the site, and Ramesh has one."""
    client.post("/settings", data={"name": "Neem Tower", "pay_day": "7", "worker_pins": "true"})
    page = client.post("/workers/1", data=form(pin="4729"))
    assert page.status_code == 200
    db.expire_all()


def form(**more):
    given = {"name": "Ramesh Yadav", "language": "hi-IN", "daily_wage": "800", "overtime_hour": "120", "verified": "true"}
    return given | more


def say_who(phone):
    return phone.speak("1001", person(employee_id="1001"))


def test_pins_are_off_by_default(stranger, db, client):
    assert "New PIN" not in client.get("/workers/1/edit").text
    assert "पिन" not in say_who(stranger)


def test_a_worker_without_a_pin_is_not_asked(pins_on, stranger):
    assert "पिन" not in stranger.speak("1002", person(employee_id="1002"))


def test_the_own_phone_is_never_asked(pins_on, call):
    assert "पिन" not in call().greeting


def test_the_right_pin_saves_reports_but_never_pay(pins_on, stranger, db, client):
    assert "एक-एक अंक" in say_who(stranger)
    reply = stranger.speak("चार सात दो नौ")
    assert "पिन सही है" in reply and "देख लेंगे" not in reply
    stranger.speak("हेलमेट चाहिए", TOOLS, topic="tools")
    for topic, record in (("attendance", FULL), ("advance", ADVANCE)):
        stranger.speak("...", record, topic=topic)
    assert "दर्ज फ़ोन पर" in stranger.speak("कितना पैसा", topic="wages")
    assert "ईंट" in stranger.speak("आज क्या काम है", topic="todays_work")
    assert "देखकर पक्की करेंगे" in stranger.yes()
    [report] = rows(db, Report)
    assert (report.topic, report.worker_id, report.unproven_phone) == ("tools", 1, "")
    assert rows(db, Attendance) == []
    assert [review.topic for review in rows(db, Review)] == ["attendance", "advance", "wages"]


def test_the_pin_is_not_kept_anywhere(pins_on, stranger, db, client):
    say_who(stranger)
    stranger.sarvam.calls.clear()
    stranger.speak("मेरा पिन 4729 है")
    assert "decide" not in stranger.sarvam.calls
    assert [turn.said for turn in rows(db, Turn)][-1] == "मेरा पिन है"
    kept = "\n".join(db.connection().connection.iterdump())
    # An id, a time or the hash can hold the same digits by chance.
    assert "4729" not in re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{32,}|\.\d{6}\b", "", kept)
    assert "4729" not in client.get("/workers/1/edit").text


def test_the_pin_is_not_kept_or_said_when_no_model_answers(pins_on, stranger, sarvam, db):
    say_who(stranger)
    sarvam.fail_on = {"decide"}
    reply = stranger.speak("मेरा पिन 4729 है, यहाँ आग लग गई है")
    [alert], turn = rows(db, Alert), rows(db, Turn)[-1]
    assert alert.said == turn.said == "मेरा पिन है, यहाँ आग लग गई है" and alert.said in turn.reply
    assert "4729" not in reply


def test_three_wrong_tries_lock_the_pin_across_calls(pins_on, stranger, call, db, client):
    say_who(stranger)
    assert "पिन सही नहीं" in stranger.speak("1 1 1 2")
    assert "पिन सही नहीं" in stranger.speak("1 1 1 3")
    second = call("unknown")
    say_who(second)
    reply = second.speak("1 1 1 4")
    assert "पिन कुछ देर के लिए बंद है" in reply and "देख लेंगे" in reply
    second.speak("हेलमेट चाहिए", TOOLS, topic="tools")
    assert "देखकर पक्की करेंगे" in second.yes()
    third = call("unknown")
    assert "बंद है" in say_who(third)
    assert "Locked the PIN of Ramesh Yadav, ID 1001 after 3 wrong tries" in client.get("/changes").text
    assert "Locked for a while" in client.get("/workers/1").text
    worker = db.get(Worker, 1)
    db.refresh(worker)
    worker.pin_locked_until = FRIDAY - timedelta(minutes=1)
    db.add(worker)
    db.commit()
    fourth = call("unknown")
    say_who(fourth)
    assert "पिन सही है" in fourth.speak("4 7 2 9")


def test_tries_at_the_same_moment_count_too(pins_on, engine, monkeypatch):
    together, checked, is_password = Barrier(6), [], pins.is_password

    def slowly(given, saved):
        checked.append(given)
        with suppress(BrokenBarrierError):
            together.wait(0.3)
        return is_password(given, saved)

    def one(given):
        with Session(engine) as session:
            return pins.is_right(session, session.get(Worker, 1), given, FRIDAY)

    monkeypatch.setattr("app.pins.is_password", slowly)
    with ThreadPoolExecutor(6) as phones:
        assert not any(phones.map(one, ["1112", "1113", "1114", "1115", "1116", "1117"]))
    assert len(checked) == pins.MAX_TRIES and not one("4729")


def test_the_right_pin_clears_the_wrong_tries(pins_on, stranger, db):
    say_who(stranger)
    stranger.speak("1 1 1 2")
    stranger.speak("4 7 2 9")
    db.expire_all()
    assert db.get(Worker, 1).pin_failures == 0


def test_someone_who_forgot_goes_on_without_it(pins_on, stranger, db):
    say_who(stranger)
    for _ in range(2):
        assert "एक-एक अंक" in stranger.speak("याद नहीं")
    assert "देख लेंगे" in stranger.speak("याद नहीं")
    assert db.get(Worker, 1).pin_failures == 0


def test_danger_does_not_wait_for_a_pin(pins_on, stranger, db):
    say_who(stranger)
    assert "अलर्ट भेज दूँ?" in stranger.speak("यहाँ आग लग गई है", danger=0.9)
    assert "एक-एक अंक" in stranger.yes()
    assert len(rows(db, Alert)) == 1


@pytest.mark.parametrize(
    ("pin", "problem"), [("123", "Enter 4 digits."), ("12a4", "Enter 4 digits."), ("7777", "too easy"), ("1234", "too easy"), ("1001", "too easy")]
)
def test_weak_pins_are_refused(pins_on, client, pin, problem):
    page = client.post("/workers/1", data=form(pin=pin))
    assert page.status_code == 422 and problem in page.text


def test_a_pin_can_be_removed(pins_on, client, db):
    client.post("/workers/1", data=form(remove_pin="true"))
    db.expire_all()
    assert db.get(Worker, 1).pin_hash == ""
    assert "Removed the PIN of Ramesh Yadav, ID 1001" in [change.what for change in rows(db, Change)]


@pytest.fixture
def from_another_phone(tool):
    return partial(tool, phone=OTHER_PHONE)


def test_the_agent_checks_the_pin(pins_on, from_another_phone, yes, db):
    asked = from_another_phone("identity", employee_id="1001")
    assert from_another_phone("identity", employee_id="1001")["status"] == "pin"
    assert asked["status"] == "pin" and "एक-एक अंक" in asked["say"]
    assert from_another_phone("pin", pin="47")["status"] == "pin"
    assert from_another_phone("pin", pin="one one one two")["status"] == "pin"
    right = from_another_phone("pin", pin=4729)
    assert right["status"] == "identified" and "पिन सही है" in right["say"]
    from_another_phone("equipment", summary="हेलमेट", item="Helmet", count=1)
    from_another_phone("attendance", day="today", part="full")
    assert "देखकर पक्की करेंगे" in yes(phone=OTHER_PHONE)["say"]
    assert len(rows(db, Report)) == len(rows(db, Review)) == 1


def test_a_pin_told_together_with_the_id_is_taken_out(pins_on, from_another_phone, sarvam, client, db):
    said = "My ID is 1001 and my PIN is 4729"
    sarvam.script, sarvam.records = {"worker": 0.95}, [person(employee_id="1001")]
    this_call = RESULT["interaction_id"]
    assert from_another_phone("request", interaction=this_call, words=said)["status"] == "pin"
    right = from_another_phone("pin", interaction=this_call, pin="4729")
    assert "4729" not in right["say"] and [turn.said for turn in rows(db, Turn)] == ["My ID is 1001 and my PIN is"]
    assert send(client, user_phone_number=OTHER_PHONE).status_code == 200
    assert "4729" not in client.get("/review").text and "4729" not in client.get(f"/calls/{this_call}").text


def test_a_pin_that_comes_with_another_tool_is_checked_and_not_read_out(pins_on, from_another_phone, sarvam, db):
    from_another_phone("identity", employee_id="1001")
    right = from_another_phone("request", words="4 7 2 9")
    assert "पिन सही है" in right["say"] and "4 7 2 9" not in right["say"]
    assert sarvam.calls == [] and [turn.said for turn in rows(db, Turn)] == ["••••"]


@pytest.mark.parametrize("words", ["जी 4729", "yes 4 7 2 9", "नहीं, 4729"])
def test_a_pin_with_a_small_word_is_checked(pins_on, from_another_phone, sarvam, db, words):
    from_another_phone("identity", employee_id="1001")
    assert "पिन सही है" in from_another_phone("request", words=words)["say"]
    assert sarvam.calls == [] and "4729" not in str([turn.said for turn in rows(db, Turn)])


def test_the_sum_of_an_advance_can_be_the_same_as_the_pin(pins_on, from_another_phone, sarvam, db):
    from_another_phone("identity", employee_id="1001")
    from_another_phone("pin", pin="4729")
    sarvam.script, sarvam.records = {"advance": 0.95}, [ADVANCE | {"amount_rupees": 0}]
    from_another_phone("request", words="मुझे एडवांस चाहिए")
    sarvam.script, sarvam.records = {"advance": 0.95}, [ADVANCE | {"amount_rupees": 4729}]
    assert "4729" in from_another_phone("request", words="4729")["say"]


@pytest.mark.parametrize("pin", ["4729", "4720"])
def test_a_danger_told_while_the_pin_is_asked_repeats_no_pin(pins_on, from_another_phone, sarvam, db, pin):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    from_another_phone("identity", employee_id="1001")
    reply = from_another_phone("request", words=f"{pin} आग लग गई है")
    assert reply["status"] == "confirm" and pin not in reply["say"] + str([alert.said for alert in rows(db, Alert)])


def test_the_same_words_with_id_pin_and_danger_sent_twice_hold_no_pin(pins_on, from_another_phone, sarvam, db):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    for _ in range(2):
        reply = from_another_phone("identity", employee_id="1001", words="मेरी आईडी 1001 है पिन 4729 है, आग लग गई है")
        assert "4729" not in reply["say"]
    assert "4729" not in str([alert.said for alert in rows(db, Alert)])


@pytest.mark.parametrize(("number", "said"), [
    (1001, "4729 4729 4729"), (1001, "मेरा पिन 4729, 4729, 4729 है"), (1001, "मेरी आईडी 10014729 है"), (12345, "123454729"),
    (12345, "मेरी आईडी 12345 4729 है"), (100001, "1 0 0 0 0 1 4 7 2 9"),
])
def test_a_pin_is_found_behind_every_id_and_when_it_is_repeated(number, said):
    worker = Worker(id=1, number=number, name="Ramesh", phone="", pin_hash=hash_password("4729"))
    [line] = without_pin([SpokenLine(role="user", indic_text=said)], [worker])
    assert "4729" not in "".join(digit_runs(line.indic_text))
    assert told_with(said, worker) == "4729" and "4729" not in "".join(digit_runs(left_out(said, "4729", number)))


def test_a_right_pin_sent_twice_is_not_read_out_either(pins_on, from_another_phone, db):
    from_another_phone("identity", employee_id="1001")
    for _ in range(2):
        assert "4 7 2 9" not in from_another_phone("request", words="4 7 2 9")["say"]
    assert {turn.said for turn in rows(db, Turn)} == {"••••"}


def test_money_told_while_the_pin_is_asked_is_no_wrong_pin(pins_on, from_another_phone, db):
    from_another_phone("identity", employee_id="1001")
    from_another_phone("request", words="2000 रुपये")
    db.expire_all()
    assert db.get(Worker, 1).pin_failures == 0


def test_a_pin_told_with_the_id_does_not_wait_with_the_words(pins_on, from_another_phone, client, db):
    this_call = RESULT["interaction_id"]
    from_another_phone("identity", interaction=this_call, employee_id="1001", words="मेरी आईडी 1001 है, पिन 4729 है, दो हेलमेट चाहिए")
    assert send(client, user_phone_number=OTHER_PHONE).status_code == 200
    [review] = rows(db, Review)
    assert "दो हेलमेट चाहिए" in str(review.draft) and "4729" not in str(review.draft)


def test_a_pin_told_with_a_danger_is_left_out_of_the_alert(pins_on, from_another_phone, sarvam, db):
    sarvam.script = {"danger": 0.95, "hurt": 0.95}
    reply = from_another_phone("identity", employee_id="1001", words="आईडी 1001 पिन 4729, राजू छत से गिर गया है")
    [alert] = rows(db, Alert)
    assert "राजू छत से गिर गया है" in alert.said and "4729" not in alert.said + reply["say"]


@pytest.mark.parametrize("said", [
    {"indic_text": "1001 4729, यहाँ आग लग गई है", "en_text": "1001 4729, there is a fire here"},
    {"en_text": "One zero zero one. Four seven two nine. Raju fell down from the roof"},
])
def test_a_danger_beside_a_pin_is_kept(pins_on, client, db, said):
    assert send(client, user_phone_number=OTHER_PHONE, interaction_transcript=[{"role": "user"} | said]).status_code == 200
    [alert], [end] = rows(db, Alert), rows(db, CallEnd)
    assert any(words in alert.said and words in end.transcript[0]["text"] for words in ("यहाँ आग लग गई है", "Raju fell down from the roof"))
    assert "4729" not in alert.said and "Four seven" not in alert.said


def test_phone_numbers_in_the_words_are_not_tried_as_a_pin(pins_on, client, db, monkeypatch):
    tried = []
    monkeypatch.setattr("app.hooks.is_password", lambda four, _: tried.append(four))
    lines = [{"role": "user", "en_text": words} for words in ("1001", "call 98765" + "01234", "98765 " + "01234")]
    assert send(client, user_phone_number=OTHER_PHONE, interaction_transcript=lines).status_code == 200
    assert tried == ["1001"]


def test_the_id_sent_again_is_no_wrong_pin(pins_on, from_another_phone, db):
    from_another_phone("identity", employee_id="1001")
    from_another_phone("request", words="1001")
    db.expire_all()
    assert db.get(Worker, 1).pin_failures == 0


def test_the_transcript_of_a_phone_call_does_not_keep_the_pin(pins_on, from_another_phone, client, db, monkeypatch):
    from_another_phone("identity", interaction=RESULT["interaction_id"], employee_id="1001")
    lines = [{"role": "user", "en_text": "four seven two nine", "indic_text": "चार सात दो नौ"}, {"role": "user", "en_text": "1001"}]
    monkeypatch.setitem(RESULT, "interaction_transcript", lines)
    monkeypatch.setitem(RESULT, "user_phone_number", OTHER_PHONE)
    deliver(client)
    [end] = db.exec(select(CallEnd)).all()
    assert [line["text"] for line in end.transcript] == ["••••", "1001"]


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        (["1001", "चार सात", "दो नौ"], ["1001", "••••", "••••"]),
        (["1001, 4729"], ["••••"]),
        (["1001", "सीमेंट 47 बोरी", "29"], ["1001", "सीमेंट 47 बोरी", "29"]),
    ],
)
def test_a_pin_in_parts_or_behind_the_id_is_not_kept_either(pins_on, client, db, said, kept):
    lines = [line for own in said for line in ({"role": "agent", "indic_text": "एक-एक अंक"}, {"role": "user", "indic_text": own})]
    assert send(client, user_phone_number=OTHER_PHONE, interaction_transcript=lines).status_code == 200
    [end] = rows(db, CallEnd)
    assert [line["text"] for line in end.transcript if line["who"] == "worker"] == kept
    [review] = rows(db, Review)
    assert review.draft["said"] == [" ".join(kept)]
