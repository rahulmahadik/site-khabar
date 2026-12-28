"""The news of the site: every line comes from a record, and the sound says only what stands on the page."""

import re
from datetime import date, datetime, timedelta
from html import unescape
from time import perf_counter
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, select

from app import alarms, khabar, models
from app.budget import FOR_A_DAY
from app.config import SITE_TIMEZONE
from app.covered import covered
from app.demo import make_demo
from app.deps import site_now
from app.languages import ENGLISH, HINDI, LANGUAGES
from app.models import (
    Alert,
    Answer,
    Attendance,
    DailyReport,
    Emergency,
    EmergencyCall,
    PlanLine,
    Report,
    Review,
    Site,
    StockItem,
    StockUpdate,
    TaskCall,
    Worker,
)
from app.reading import Reader
from app.round_words import ready
from app.sites import work_in
from app.task_call import Heard
from tests.conftest import FRIDAY, PIN, SUPERVISOR, sign_in_as
from tests.test_hindi import left_in_english, words_of_people
from tests.test_public_demo import clock, records, service, site, stranger  # noqa: F401
from tests.test_reports import RECORD

TODAY = FRIDAY.date()
TASK, SPOKEN = "Plaster, third floor", "तीसरी मंज़िल पर प्लास्टर"
SAND, SAND_EN = "रेत ख़त्म हो गई है, काम रुका पड़ा है।", "The sand ran out, the work has stopped."


@pytest.fixture
def quiet(db):
    """A day on which nothing was planned."""
    for line in db.exec(select(PlanLine)).all():
        db.delete(line)
    db.commit()
    return db


def news(db, language=ENGLISH, day=TODAY, **more):
    db.expire_all()
    return khabar.read(db, Reader(db, language, ready=True), day, FRIDAY, **more)


def texts(db, *given, **more):
    return [line.text for line in news(db, *given, **more).lines]


def tasked(db, who=1, state="", said="", tries=2, day=TODAY, **more):
    done = {"done_at": FRIDAY} if state == "done" else {}
    db.add(PlanLine(worker_id=who, day=day, text=TASK, spoken=SPOKEN, **done | more))
    called = [{"at": FRIDAY.isoformat(), "result": "answered" if state else "no_answer"}] * tries
    db.add(TaskCall(worker_id=who, day=day, text=TASK, language="hi-IN", kind="ask", state=state, said=said, said_at=FRIDAY if said else None, sent_at=FRIDAY, tries=called))
    db.commit()


def told(db, topic, who=1, at=FRIDAY, **more):
    given = {"draft_id": f"report-{topic}-{who}-{at}-{more}", "routed_to": "manager", "said": "x", "source": "phone"} | more
    db.add(Report(topic=topic, worker_id=who, created_at=at, **given))
    db.commit()


def test_a_day_with_nothing_says_so(client, quiet):
    found = news(quiet)
    assert found.lines == [] and [line.text for line in found.spoken] == ["The news of Neem Tower for Friday, 25 December.", "Nothing has been told for this day yet."]
    assert "Nothing has been told for this day yet." in client.get("/khabar").text


@pytest.mark.parametrize(
    ("state", "said", "english", "hindi"),
    [
        ("done", "हाँ जी, काम हो गया।", f"Ramesh Yadav says it is done: {TASK}.", f"Ramesh Yadav ने बताया कि काम पूरा हो गया: {SPOKEN}।"),
        ("half", "आधा हो गया है, आधा बाकी है।", f"Ramesh Yadav has not finished: {TASK}. They say: Half is done, half is left.", f"Ramesh Yadav का कुछ काम बाकी है: {SPOKEN}। उन्होंने कहा: आधा हो गया है, आधा बाकी है।"),
        ("stuck", SAND, f"Ramesh Yadav is stuck: {TASK}. They say: {SAND_EN}", f"Ramesh Yadav का काम अटका है: {SPOKEN}। उन्होंने कहा: {SAND}"),
        ("not_started", "अभी शुरू नहीं किया।", f"Ramesh Yadav says the work has not started: {TASK}.", f"Ramesh Yadav ने बताया कि काम अभी शुरू नहीं हुआ: {SPOKEN}।"),
        ("to_check", "हम्म।", f"The answer of Ramesh Yadav was not clear: {TASK}.", f"Ramesh Yadav का जवाब साफ़ नहीं था: {SPOKEN}।"),
        ("", "", "No answer from Ramesh Yadav.", "इनका जवाब नहीं आया: Ramesh Yadav।"),
    ],
)
def test_each_answer_of_the_work_round(client, quiet, state, said, english, hindi):
    tasked(quiet, state=state, said=said)
    assert texts(quiet) == [english] and texts(quiet, HINDI) == [hindi]
    source = news(quiet).lines[0].sources[0]
    assert (source.words.original if source.words else "") == said
    assert source.words or source.note == "Called 2 times, without an answer."


def test_a_line_opens_the_words_the_meaning_the_time_and_the_way(client, quiet):
    tasked(quiet, state="stuck", said=SAND)
    page = client.get("/khabar").text
    line = page[page.index("<details") : page.index("</details>")]
    for part in (f'lang="hi">{SAND}', f'lang="en">{SAND_EN}', "25 Dec, 18:00", "By phone", "Ramesh Yadav, ID 1001", "/work-round?day=2026-12-25"):
        assert part in line, part


def test_two_answers_one_after_the_other_are_two_sentences(quiet):
    tasked(quiet, state="stuck", said=f"अभी शुरू नहीं किया। / {SAND}")
    assert texts(quiet)[0].endswith(f"They say: I have not started yet. {SAND_EN}")


def test_words_without_a_translation_are_shown_and_never_guessed(client, quiet):
    said = "मेरी सीढ़ी कोई ले गया"
    tasked(quiet, state="stuck", said=said)
    assert texts(quiet) == [f"Ramesh Yadav is stuck: {TASK}."]
    told(quiet, "safety", summary=said, danger=True)
    assert texts(quiet)[0] == "Danger, still open: The words are not translated yet."
    assert news(quiet).lines[0].sources[0].words.first == said and said in client.get("/khabar").text


def test_a_tick_is_not_the_word_of_the_worker(client, quiet):
    for who in (1, 2, 3):
        quiet.add(PlanLine(worker_id=who, day=TODAY, text=TASK, spoken=SPOKEN, done_at=FRIDAY))
    quiet.commit()
    assert texts(quiet) == [f"The supervisor ticked the work of Imran Ali as done: {TASK}.", "The supervisor ticked 2 more tasks as done."]
    assert "The supervisor ticked it. The worker said nothing about it." in client.get("/khabar").text


def test_done_in_a_call_of_their_own_is_told_once(quiet):
    words = {"summary": "प्लास्टर हो गया", "summary_en": "The plaster is finished"}
    told(quiet, "work_update", status="noted", call_id="own", **words)
    assert texts(quiet) == ["Ramesh Yadav says: The plaster is finished."]
    tasked(quiet, state="", done_at=FRIDAY, done_in_call="own")
    line = news(quiet).lines
    assert [one.text for one in line] == [f"Ramesh Yadav says it is done: {TASK}."]
    assert line[0].sources[0].words.original == "प्लास्टर हो गया"


def test_silent_people_are_named(quiet):
    for who in (1, 2, 3, 4):
        tasked(quiet, who, tries=2)
    tasked(quiet, 5, tries=0)
    assert texts(quiet) == ["No answer from Bikash Mondal, Imran Ali and 2 more.", "Not asked yet: Kamla Sahu."]
    assert texts(quiet, HINDI)[0] == "इनका जवाब नहीं आया: Bikash Mondal, Imran Ali और 2 लोग।"
    assert len(news(quiet).lines[0].sources) == 4


@pytest.mark.parametrize("tries", [0, 2])
def test_whoever_is_on_leave_is_not_silent(quiet, tries):
    tasked(quiet, 5, tries=tries)
    told(quiet, "leave", 5, at=FRIDAY - timedelta(days=2), status="approved", leave_from=TODAY, leave_to=TODAY)
    assert texts(quiet) == []


@pytest.mark.parametrize(
    ("results", "text", "note"),
    [
        (["no_answer", "busy"], "No answer from Ramesh Yadav.", "Called 2 times, without an answer."),
        (["told", "no_answer"], "No answer from Ramesh Yadav.", "Called 2 times. Nothing was said about the work."),
        (["failed", "failed"], "The calls did not go through to Ramesh Yadav.", "The calls did not go through."),
    ],
)
def test_how_the_calls_ended_is_told_as_it_was(quiet, results, text, note):
    tasked(quiet)
    call = quiet.exec(select(TaskCall)).one()
    call.tries = [{"at": FRIDAY.isoformat(), "result": result} for result in results]
    quiet.add(call)
    quiet.commit()
    line = news(quiet).lines[0]
    assert (line.text, line.sources[0].note) == (text, note)


def test_only_a_task_that_is_done_stands_under_done(quiet):
    told(quiet, "work_update", status="noted", summary="आधी दीवार हुई", summary_en="Half of the wall is plastered, the rest tomorrow")
    half = {"work_en": "Half of the plaster", "place_en": "Third floor", "quantity": 0, "unit_en": ""}
    quiet.add(DailyReport(id="r", day=TODAY, said=["बात"], record=RECORD | {"work": [half], "blocked_by_en": []}, saved_at=FRIDAY))
    quiet.commit()
    assert [(line.part, line.text) for line in news(quiet).lines] == [
        ("told", "From the daily report: Half of the plaster, Third floor."),
        ("told", "Ramesh Yadav says: Half of the wall is plastered, the rest tomorrow."),
    ]


def test_the_work_of_somebody_who_left_later_stays_in_the_news(quiet):
    yesterday = TODAY - timedelta(days=1)
    tasked(quiet, state="done", said="हाँ जी, काम हो गया।", day=yesterday)
    quiet.get(Worker, 1).left_on = TODAY
    quiet.commit()
    assert texts(quiet, day=yesterday) == [f"Ramesh Yadav says it is done: {TASK}."]


def test_work_that_was_done_on_the_last_day_of_a_worker_stays(quiet):
    tasked(quiet, state="done", said="हाँ जी, काम हो गया।")
    tasked(quiet, 2)
    for who in (1, 2):
        quiet.get(Worker, who).left_on = TODAY
    quiet.commit()
    # Nobody waits for the answer of somebody who has left.
    assert texts(quiet) == [f"Ramesh Yadav says it is done: {TASK}."]


def test_work_that_was_opened_again_was_told_clearly(quiet):
    tasked(quiet, state="done", said="हाँ जी, काम हो गया।")
    quiet.exec(select(PlanLine)).one().done_at = None
    quiet.commit()
    assert texts(quiet) == [f"Ramesh Yadav said it is done, and it was opened again: {TASK}."]
    assert texts(quiet, HINDI) == [f"Ramesh Yadav ने बताया था कि काम पूरा है, फिर उसे दोबारा खोला गया: {SPOKEN}।"]


def test_the_daily_report(client, quiet):
    quiet.add(DailyReport(id="r", day=TODAY, said=["बात"], record=RECORD | {"urgent_en": "Send cement"}, saved_at=FRIDAY))
    quiet.commit()
    assert texts(quiet) == [
        "Urgent, says the daily report: Send cement.", "Stuck, says the daily report: No cement.", "From the daily report: Brick laying, Third floor, 200 bricks.",
    ]
    assert RECORD["summary"] in client.get("/khabar").text


def test_an_open_danger_is_first_whenever_it_was_told(quiet):
    tasked(quiet, state="done", said="हाँ जी, काम हो गया।")
    before = FRIDAY - timedelta(days=2)
    told(quiet, "safety", at=before, summary="रेलिंग टूटी है", summary_en="The railing is broken", danger=True)
    told(quiet, "safety", 2, summary="तार खुला है", summary_en="A wire is open", danger=True)
    quiet.add(Alert(turn_id="a", phone="+15550100077", said="A pipe fell down", state="to_confirm", created_at=FRIDAY))
    quiet.commit()
    assert texts(quiet)[:3] == ["A danger, not confirmed yet: A pipe fell down.", "Danger since 23 December: The railing is broken.", "Danger, still open: A wire is open."]
    assert texts(quiet, HINDI)[1].startswith("23 दिसंबर से ख़तरा:")
    assert [line.part for line in news(quiet).spoken][1:4] == ["danger"] * 3


def test_a_danger_that_two_people_told_is_one_line(client, quiet):
    said = "रेलिंग टूटी है"
    first = Alert(turn_id="a", worker_id=1, phone="+910000000001", said=said, created_at=FRIDAY)
    quiet.add(first)
    quiet.flush()
    quiet.add(Alert(turn_id="b", worker_id=3, phone="+910000000003", said=said, same_as=first.id, created_at=FRIDAY))
    quiet.commit()
    lines = news(quiet).lines
    assert len(lines) == 1 and {source.who for source in lines[0].sources} == {"Ramesh Yadav, ID 1001", "Imran Ali, ID 1003"}


def test_a_danger_that_is_settled_is_never_called_open(client, quiet):
    told(quiet, "safety", summary="तार खुला है", summary_en="A wire is open", danger=True, status="closed")
    assert texts(quiet) == ["A danger that is settled now: A wire is open."]
    assert "A wire is open" in unescape(client.get(news(quiet).lines[0].href).text)


def test_a_danger_that_was_taken_back_stays_in_the_news_of_its_day(quiet):
    quiet.add(Alert(turn_id="a", worker_id=1, phone="1", said="A wire is open", state="taken_back", created_at=before(3), moved_at=before(3)))
    quiet.commit()
    assert texts(quiet, day=TODAY - timedelta(days=3)) == ["A danger that the worker took back, please have a look: A wire is open."]
    assert texts(quiet) == []


@pytest.mark.parametrize("mode", ["", "demo"])
def test_a_call_to_everybody_is_one_line(client, quiet, mode):
    alarm = Emergency(text="Fire on the third floor", texts={HINDI: "तीसरी मंज़िल पर आग"}, state="ended", mode=mode, started_at=FRIDAY, ended_at=FRIDAY)
    quiet.add(alarm)
    quiet.flush()
    for who, answer in ((1, "safe"), (2, "safe"), (3, "needs_help"), (4, "")):
        said = "मेरा पैर फँस गया" if answer == "needs_help" else ""
        quiet.add(EmergencyCall(emergency_id=alarm.id, worker_id=who, language=HINDI, status="answered" if answer else "no_answer", answer=answer, said=said, sent_at=FRIDAY))
    quiet.commit()
    start = "The emergency alert was tried out" if mode else "Everybody was called in an emergency"
    assert texts(quiet) == [f"{start}: Fire on the third floor. Safe: 2. Need help: 1. No answer yet: 1."]
    assert "तीसरी मंज़िल पर आग। सुरक्षित: 2।" in texts(quiet, HINDI)[0]
    line = news(quiet).lines[0]
    assert line.part == "danger" and client.get(line.href).status_code == 200
    assert "मेरा पैर फँस गया" in client.get("/khabar").text
    assert texts(quiet, day=TODAY - timedelta(days=1)) == []


def alarmed(db, at=FRIDAY, mode="", state="ended", text="Fire on the third floor", ended_at=None):
    alarm = Emergency(text=text, texts={}, state=state, mode=mode, started_at=at, ended_at=ended_at)
    db.add(alarm)
    db.flush()
    db.add(EmergencyCall(emergency_id=alarm.id, worker_id=1, language=HINDI, status="answered", answer="needs_help", sent_at=at))
    db.commit()


@pytest.mark.parametrize("state", ["live", "to_confirm"])
def test_where_somebody_is_hurt_is_always_read_aloud(quiet, state):
    said = ["A wire is open", "The railing is loose", "A board is missing", "Oil is on the stairs", "A man is under the wall"]
    for n, words in enumerate(said):
        quiet.add(Alert(turn_id=f"a{n}", worker_id=1, phone="1", said=words, state=state if n == 4 else "unconfirmed", hurt=n == 4, created_at=FRIDAY + timedelta(minutes=n)))
    quiet.commit()
    spoken = [line.text for line in news(quiet).spoken]
    assert "A man is under the wall" in spoken[1] and "2 more dangers stand on the page." in spoken


def test_an_emergency_that_goes_on_over_midnight_is_in_the_news(client, quiet):
    late, now = datetime(2026, 12, 24, 23, 50, tzinfo=SITE_TIMEZONE), datetime(2026, 12, 25, 0, 10, tzinfo=SITE_TIMEZONE)
    alarmed(quiet, late, state="calling")

    def lines(day=TODAY):
        quiet.expire_all()
        return [line.text for line in khabar.read(quiet, Reader(quiet, ENGLISH, ready=True), day, now).lines]

    text = "Everybody was called in an emergency: Fire on the third floor. Safe: 0. Need help: 1. No answer yet: 0."
    assert lines() == lines(TODAY - timedelta(days=1)) == [f"An emergency call is still going on. {text}"]
    alarm = quiet.exec(select(Emergency)).one()
    alarm.state, alarm.ended_at = "ended", now
    quiet.commit()
    assert lines() == [text]
    alarm.ended_at = late
    quiet.commit()
    assert lines() == []


def test_what_was_only_tried_out_never_takes_the_place_of_a_danger(client, quiet):
    for hours in (1, 2, 3):
        alarmed(quiet, FRIDAY - timedelta(hours=hours), mode="test")
    quiet.add(Alert(turn_id="a", worker_id=1, phone="1", said="A man is under the wall", state="live", hurt=True, created_at=FRIDAY))
    quiet.commit()
    found = news(quiet)
    assert found.lines[0].text == found.spoken[1].text == "Danger, still open: A man is under the wall."
    assert [line.text.startswith("The emergency alert was tried out") for line in found.lines] == [False, True, True, True]
    for who in (2, 3, 4):
        told(quiet, "safety", who, danger=True, summary="तार", summary_en="A wire is open")
    assert [line.name for line in news(quiet).spoken if line.name.startswith("more ")] == ["more danger"]
    assert "One more danger stands on the page." in [line.text for line in news(quiet).spoken]


def test_a_danger_that_was_told_again_says_both(quiet):
    told(quiet, "safety", at=before(5), danger=True, summary="ढीली", summary_en="The railing is a little loose")
    told(quiet, "safety", 2, danger=True, same_as=1, summary="गिर गई", summary_en="The railing fell and a man hangs there")
    assert texts(quiet) == ["Danger since 20 December: The railing is a little loose. Also told: The railing fell and a man hangs there."]
    assert "यह भी बताया गया: गिर गई।" in texts(quiet, HINDI)[0]


def test_whoever_told_that_somebody_is_hurt_is_heard_first(quiet):
    first = Alert(turn_id="a", worker_id=1, phone="1", said="A man is under the wall", hurt=True, state="unconfirmed", created_at=FRIDAY)
    quiet.add(first)
    quiet.flush()
    quiet.add(Alert(turn_id="b", worker_id=2, phone="2", said="The wall is broken", same_as=first.id, created_at=FRIDAY))
    quiet.commit()
    assert texts(quiet) == ["Danger, still open: A man is under the wall. Also told: The wall is broken."]


def test_a_confirmed_danger_that_was_closed_in_issues_is_one_line(client, quiet):
    alert = Alert(turn_id="a", worker_id=1, phone="1", said="A wire is open", state="unconfirmed", created_at=FRIDAY)
    quiet.add(alert)
    quiet.flush()
    alarms.confirm(quiet, alert, FRIDAY, "Asha")
    quiet.commit()
    assert texts(quiet) == ["Danger, still open: A wire is open."]
    client.post(f"/issues/{quiet.exec(select(Report)).one().id}", data={"status": "closed"})
    assert texts(quiet) == ["A danger that is settled now: A wire is open."]
    # Somebody else tells of it, and nobody has looked at that yet.
    quiet.add(Alert(turn_id="b", worker_id=2, phone="2", said="The wire is sparking", state="unconfirmed", same_as=alert.id, created_at=FRIDAY))
    quiet.commit()
    assert "settled" not in texts(quiet)[0] and "sparking" in texts(quiet)[0]


@pytest.mark.parametrize("state", ["unconfirmed", "live"])
def test_a_danger_that_was_marked_as_handled_stays_in_the_news_of_its_day(client, quiet, state):
    alert = Alert(turn_id="a", worker_id=1, phone="1", said="A wire is open", state="unconfirmed", created_at=FRIDAY)
    quiet.add(alert)
    quiet.flush()
    if state == "live":
        alarms.confirm(quiet, alert, FRIDAY, "Asha")
    quiet.commit()
    client.post(f"/issues/alerts/{alert.id}", data={"decision": "handled"})
    # A confirmed one has an issue, and that one is still open.
    assert texts(quiet) == ["A danger that is settled now: A wire is open." if state == "unconfirmed" else "Danger since 25 December, handled, repair still open: A wire is open."]


@pytest.mark.parametrize(
    ("said", "shown"),
    [
        ("My number is +15550100077", "My number is ••••"), ("मेरा नंबर 15550 100077 है", "मेरा नंबर •••• है"), ("My PIN is 4821, please", "My PIN is ••••, please"),
        ("मेरा पिन 4 8 2 1 है", "मेरा पिन •••• है"),
        ("My PIN is 4821, call +15550100077", "My PIN is ••••, call ••••"), ("I need 2000 rupees by 2026-12-28", "I need 2000 rupees by 2026-12-28"), ("Room 1204, 1,00,000 bricks", "Room 1204, 1,00,000 bricks"),
    ],
)
def test_a_number_of_a_person_is_never_shown_or_read_aloud(client, quiet, said, shown):
    told(quiet, "tools", summary=said, summary_en=said)
    assert texts(quiet) == [f"Ramesh Yadav says: {shown}."] or texts(quiet, HINDI) == [f"Ramesh Yadav ने बताया: {shown}।"]
    page = client.get("/khabar").text
    assert shown in page and (shown == said or said not in page)


def covers(text, *left):
    return "•" in covered(text) and not any(part in covered(text) for part in left)


def test_a_pin_is_covered_wherever_it_stands_in_the_sentence():
    said = ["4821 is my PIN", "My PIN number is now 4821", "मेरा पिन कोड अब से है 4821", "मेरा पिन ४८२१ है", "My PIN? It is 4821.", "My PIN no. is 48 21", "The pin: 482 193", "4821. This is my PIN."]
    assert [text for text in said if not covers(text, "4821", "४८२१", "48 21", "193")] == []
    assert covers("My PIN is four eight two one", "eight") and covers("मेरा पिन चार आठ दो एक है", "आठ") and covers("PIN four double eight one", "eight")
    # The question of the agent has the word for it in each of the eleven languages.
    for code, language in LANGUAGES.items():
        assert covers(f"{language['say']['pin_right'].strip(' .।')} 4821", "4821"), code
    assert covers("My number is nine eight seven six five four three two one zero", "seven")
    for text in ("My PIN does not work today. The lorry brought 2000 bricks to the third floor.", "Spinning 2000 metres", "Room 1204", "1,00,000 bricks", "எனக்கு பின்னர் 2000 வேண்டும்"):
        assert covered(text) == text


TEN = "9" + "0" * 9
HALVES = TEN[:5], TEN[5:]


@pytest.mark.parametrize("text", [
    ", ".join(HALVES), " - ".join(HALVES), "/".join(HALVES), "+91 " + " ".join(HALVES), "0" + "-".join(HALVES), " ".join((*HALVES, "4821")), TEN,
    "nine, eight, four, five, zero, one, two, three, four, five", "नौ आठ चार पाँच शून्य एक दो तीन चार पाँच",
])
def test_a_phone_number_is_covered_however_it_is_written(text):
    assert covered(f"Call me on {text}") == "Call me on ••••"


@pytest.mark.parametrize("text", [
    "Asks for cotter pins, 5000 pieces", "The crane pin breaks at 1500 kg", "My PIN fails, I need 2000 rupees", "मेरा पिन नहीं चलता, 2000 रुपये चाहिए", "My PIN fails, pay ₹2000",
    "Leave from 28.12.2026 10:30", "Leave 28-12-2026 - 30-12-2026", "2026-12-28 09:15", "Beams of 1200 2400 3600 mm", "Beams of 800 900 1000 mm", "Cement 1000 bags, sand 2500 bags",
])
def test_what_is_counted_paid_or_a_date_stays_readable(text):
    assert covered(text) == text


SPACED = " ".join(HALVES)
# They begin like a date.
PAIRS = "90", "10", "10", "00", "00"


@pytest.mark.parametrize("text", [
    "My room is 5, {}", "Worker 12, {} call him", "Flat 302 {}", "ID 1001, {}", "Call after 5, {}", "I came at 8. {} is my number", "Call {} people are waiting",
    "Ring {}, 2 days off", "The {} meter is broken", "rs {}", "0091 {}", "091 {}",
])
def test_a_phone_number_is_covered_beside_other_numbers(text):
    assert covers(text.format(SPACED), *HALVES)


def test_a_second_phone_number_is_covered_too_and_long_texts_are_fast():
    assert covered(f"Call {SPACED}, {SPACED} days or nights") == "Call ••••, •••• days or nights"
    started = perf_counter()
    for part in ("12 ", "100 ", "12, ", "12345 ", "9 ", "nine "):
        covered(part * (5000 // len(part)))
    assert perf_counter() - started < 2


@pytest.mark.parametrize("between", ["–", " – ", " — ", "\u2011", "  -  ", ":", "_", "\n"])
def test_a_phone_number_is_covered_with_any_sign_between_its_halves(between):
    assert covered(f"Call {between.join(HALVES)}") == "Call ••••"


@pytest.mark.parametrize("text", ["-".join(PAIRS[:3]) + " " + " ".join(PAIRS[3:]), ".".join(PAIRS), "nine triple zero triple zero triple zero", "nau aath chaar paanch ek do teen chaar paanch chhe", "nine-eight-seven-six-five-four-three-two-one-zero"])
def test_a_phone_number_in_pairs_or_in_words_is_covered(text):
    assert covered(text) == "••••"


@pytest.mark.parametrize("text", [
    "My PINs are 4821 and 5932", "PIN ₹4821", "My PIN is 4821 bags", "मेरा पिन 4821 रुपये", "My PIN is 4 - 8 - 2 - 1", "My PIN is 4/8/2/1", "P-I-N 4821", "என் பின்நம்பர் 4821", "My PIN is\n4821",
    "mera pin chaar aath do ek hai",
])
def test_a_pin_is_covered_however_it_is_written(text):
    assert covers(text, "4821", "5932", "4 -", "4/8", "aath")


@pytest.mark.parametrize("text", [
    "Paid 7000, 8000, 90", "Paid 9000/6000/12 to three men", "From 8.30, 9.30, 10.30", "From 8:30, 9:30, 10:30", "Flats 101, 102, 103, 104, 105", "Flats 901, 902, 903, 1004 need paint", "Paid 25000, 30000, 28000", "Sizes 600 900 1200 1500",
    "Steel 7000 9500 12000 mm", "Leave 1.1.27 - 3.1.27", "do teen log aaye", "one two three four bags",
])
def test_lists_of_amounts_flats_and_hours_stay_readable(text):
    assert covered(text) == text


def test_only_the_pin_is_covered_beside_an_amount():
    assert covered("The PIN is 4821. I need 2000 rupees.") == "The PIN is ••••. I need 2000 rupees."
    assert covered("P.I.N. 4821") == "P.I.N. ••••"
    assert covered("My PIN is 4821, 2000 rupees") == "My PIN is ••••, 2000 rupees"


def test_the_same_danger_told_twice_is_said_once(quiet):
    told(quiet, "safety", 1, danger=True, summary="तार", summary_en="A wire is open")
    told(quiet, "safety", 2, danger=True, same_as=1, summary="तार", summary_en="A wire is open.")
    told(quiet, "safety", 3, danger=True, summary="आग")
    told(quiet, "safety", 4, danger=True, same_as=3, summary="धुआँ")
    assert len(texts(quiet)) == 2 and not any("lso told" in text for text in texts(quiet))


def test_no_number_of_a_person_gets_into_any_line_or_source(client, quiet):
    call, pin = "+15550100077", "My PIN is 4821"
    fields = {"summary": f"{pin}, call {call}", "summary_en": f"{pin}, call {call}"}
    quiet.add(Review(draft_id="r", topic="message", draft={"fields": fields}, phone=call, source="phone", created_at=FRIDAY))
    alarmed(quiet, text=f"Fire, ring {call}")
    quiet.add(PlanLine(worker_id=1, day=TODAY, text=f"Ring Asha {call}", spoken="x", done_at=FRIDAY))
    quiet.add(PlanLine(worker_id=2, day=TODAY, text=f"{pin}, wall", spoken="x"))
    quiet.add(StockItem(id=1, name=f"Bricks from {call}", unit="pieces", low_at=500_000))
    told(quiet, "material", item=f"Cement from {call}", quantity="5", summary="x", summary_en=pin)
    told(quiet, "safety", danger=True, summary=pin, summary_en=pin)
    quiet.add(DailyReport(id="r", day=TODAY, said=["बात"], record=RECORD | {"urgent_en": f"Ring {call}. {pin}"}, saved_at=FRIDAY))
    quiet.commit()
    page = client.get("/khabar").text
    assert "5550100" not in page and "4821" not in page and page.count("••••") > 8
    assert not any("5550100" in text or "4821" in text for text in texts(quiet) + texts(quiet, HINDI))


def test_who_told_it_from_another_phone_is_not_proved(client, quiet):
    told(quiet, "tools", summary="ड्रिल", summary_en="A drill is missing", unproven_phone="+15550100077")
    told(quiet, "leave", 2, leave_from=TODAY, leave_to=TODAY, summary="छुट्टी", summary_en="Leave please", unproven_phone="+15550100077")
    assert "Ramesh Yadav says, from another phone: A drill is missing." in texts(quiet)
    assert "Ramesh Yadav ने दूसरे फ़ोन से बताया: ड्रिल।" in texts(quiet, HINDI)
    page = client.get("/khabar").text
    assert page.count("From another phone, please confirm") == 2 and "5550100" not in page


def test_what_somebody_else_tells_again_today_is_news(quiet):
    told(quiet, "tools", at=before(4), status="in_progress", summary="हेलमेट नहीं", summary_en="No helmet")
    first = quiet.exec(select(Report)).one()
    told(quiet, "tools", 2, status="in_progress", same_as=first.id, summary="अब भी हेलमेट नहीं", summary_en="Still no helmet here")
    (line,) = news(quiet).lines
    assert line.text == "Sunita Devi says: Still no helmet here." and len(line.sources) == 2


def test_what_people_need(quiet):
    told(quiet, "tools", 6, summary="ଦୁଇଟି ହେଲମେଟ୍ ଦରକାର", summary_en="Needs two helmets")
    told(quiet, "work_update", 8, summary="पाणी नाही", summary_en="There is no water")
    told(quiet, "safety", 2, at=FRIDAY - timedelta(days=4), status="in_progress", summary="लाइट नहीं है", summary_en="There is no light")
    quiet.add(StockItem(id=1, name="Bricks", unit="pieces", low_at=500_000))
    quiet.flush()
    quiet.add(StockUpdate(item_id=1, change=200_000, source="console"))
    quiet.commit()
    assert texts(quiet) == [
        "Ganesh Pawar says: There is no water.", "Low in stock: Bricks, 200 pieces.", "Prakash Behera says: Needs two helmets.",
        "One thing from earlier days has been started and is not closed yet.",
    ]


# Still waiting


def before(days):
    return FRIDAY - timedelta(days=days)


def waiting(db, *given, **more):
    return [line for line in news(db, *given, **more).lines if line.part == "waiting"]


def test_what_waits_says_since_when_and_for_whom(client, quiet):
    told(quiet, "material", item="Cement", quantity="50 bags", needed_on=TODAY + timedelta(days=1), summary="सीमेंट चाहिए", summary_en="I need cement")
    told(quiet, "advance", 2, at=before(1), amount_paise=200_000, summary="घर भेजना है", summary_en="To send home")
    told(quiet, "leave", 3, at=before(3), leave_from=TODAY, leave_to=TODAY)
    told(quiet, "tools", 6, at=before(5), routed_to="supervisor", summary="हेलमेट चाहिए", summary_en="Needs a helmet")
    # What waits longest comes first.
    assert [line.text for line in waiting(quiet)] == [
        "Prakash Behera says: Needs a helmet. It has waited 5 days for the supervisor.",
        "Imran Ali asks for leave. It has waited 3 days for your yes.",
        "Sunita Devi asks for an advance. It has waited since yesterday for your yes.",
        "Ramesh Yadav asks for cement, 50 bags, by 26 December. It came today and waits for your yes.",
    ]
    assert [line.text for line in waiting(quiet, HINDI)][1:] == [
        "Imran Ali ने छुट्टी माँगी है। 3 दिन से आपकी हाँ के लिए रुका है।",
        "Sunita Devi ने एडवांस माँगा है। कल से आपकी हाँ के लिए रुका है।",
        "Ramesh Yadav ने 26 दिसंबर तक माँगा है: सीमेंट, 50 बोरी। यह बात आज आई है और आपकी हाँ के लिए रुकी है।",
    ]
    page = client.get("/khabar").text
    part = page[page.index("<span>Still waiting</span>") :]
    assert part.count(">Answer the request</a>") == 3 and part.count(">Open in Issues</a>") == 1
    assert "घर भेजना है" in part and "To send home" in part and "Nothing was said beside it." in part


def test_a_supervisor_reads_whom_it_waits_for(client, quiet):
    told(quiet, "leave", 3, at=before(2), leave_from=TODAY, leave_to=TODAY)
    told(quiet, "tools", 6, at=before(2), routed_to="supervisor", summary="हेलमेट चाहिए", summary_en="Needs a helmet")
    told(quiet, "wages", 6, at=before(2), routed_to="manager", summary="पैसे कम हैं", summary_en="Some pay is missing")
    ends = [line.text.partition("It has waited ")[2] for line in waiting(quiet, manager=False)]
    assert ends == ["2 days for the manager's yes.", "2 days for you.", "2 days for the manager."]
    sign_in_as(client, SUPERVISOR)
    page = client.get("/khabar").text
    assert "Answer the request" not in page and page.count(">Open in Issues</a>") == 2


def test_a_request_is_told_for_whom_it_is(client, quiet):
    told(quiet, "leave", 1, reported_by=3, at=before(1), leave_from=TODAY, leave_to=TODAY)
    told(quiet, "material", 1, reported_by=3, at=before(1), item="Cement", quantity="50 bags")
    told(quiet, "tools", 1, reported_by=3, summary="हेलमेट", summary_en="Ramesh needs a helmet")
    assert [text.partition(".")[0] for text in texts(quiet)] == ["Ramesh Yadav asks for leave", "Ramesh Yadav asks for cement, 50 bags", "Imran Ali says: Ramesh needs a helmet"]
    assert "Imran Ali, ID 1003, for Ramesh Yadav, ID 1001" in client.get("/khabar").text


def test_a_request_that_the_manager_asked_back_about_waits_for_the_worker(client, quiet):
    told(quiet, "leave", at=before(3), leave_from=TODAY, leave_to=TODAY)
    asked = Answer(worker_id=1, report_id=quiet.exec(select(Report)).one().id, kind="question", words="Which days?", language=HINDI, status="asked", created_at=before(1))
    quiet.add(asked)
    quiet.commit()
    assert texts(quiet) == ["Ramesh Yadav asks for leave. The manager asked back and has waited since yesterday for the answer."]
    assert texts(quiet, HINDI) == ["Ramesh Yadav ने छुट्टी माँगी है। मैनेजर ने वापस पूछा है और कल से जवाब का इंतज़ार है।"]
    assert ">Answer the request</a>" not in client.get("/khabar").text
    asked.created_at = FRIDAY
    quiet.commit()
    assert texts(quiet) == ["Ramesh Yadav asks for leave. The manager asked back today and waits for the answer."]
    # With the answer it is the manager's turn again.
    asked.status = "answered"
    quiet.commit()
    assert texts(quiet) == ["Ramesh Yadav asks for leave. It has waited 3 days for your yes."]


@pytest.mark.parametrize("status", ["", "waiting", "no_answer"])
def test_nobody_owes_an_answer_to_a_question_they_have_not_heard(quiet, status):
    told(quiet, "leave", at=before(3), leave_from=TODAY, leave_to=TODAY)
    asked = Answer(worker_id=1, report_id=1, kind="question", words="Which days?", language=HINDI, status=status, created_at=before(2))
    quiet.add(asked)
    quiet.commit()
    assert texts(quiet) == ["Ramesh Yadav asks for leave. The manager asked back. The question has waited 2 days, and the worker has not heard it yet."]
    asked.created_at = FRIDAY
    quiet.commit()
    assert texts(quiet) == ["Ramesh Yadav asks for leave. The manager asked back today. The worker has not heard the question yet."]
    assert texts(quiet, HINDI)[0].endswith("मैनेजर ने आज वापस पूछा है। मज़दूर ने सवाल अभी सुना नहीं है।")


def test_an_issue_that_the_manager_asked_back_about_waits_for_the_worker(client, quiet):
    told(quiet, "tools", at=before(3), summary="ड्रिल", summary_en="Needs a drill")
    asked = Answer(worker_id=1, report_id=1, kind="question", words="Which?", language=HINDI, status="asked", created_at=before(1))
    quiet.add(asked)
    quiet.commit()
    (line,) = news(quiet).lines
    assert line.text == "Ramesh Yadav says: Needs a drill. The manager asked back and has waited since yesterday for the answer."
    assert not line.is_yours and line.place == "Open in Issues"
    asked.status = "answered"
    quiet.commit()
    assert texts(quiet) == ["Ramesh Yadav says: Needs a drill. It has waited 3 days for you."]


def test_what_was_opened_again_waits_since_then(client, quiet):
    told(quiet, "tools", at=before(11), status="closed", decided_at=before(9), summary="ड्रिल चाहिए", summary_en="Needs a drill")
    report = quiet.exec(select(Report)).one()
    client.post(f"/issues/{report.id}", data={"status": "open"})
    assert texts(quiet) == ["Ramesh Yadav says: Needs a drill. It was opened again today and waits for you."]
    quiet.refresh(report)
    report.decided_at = before(2)
    quiet.commit()
    assert texts(quiet) == ["Ramesh Yadav says: Needs a drill. It was opened again. It has waited 2 days for you."]


def test_a_task_put_off_and_told_about_today_is_one_line(quiet):
    tasked(quiet, state="half", said="आधा हो गया है, आधा बाकी है।", day=TODAY - timedelta(days=2))
    tasked(quiet, state="stuck", said=SAND)
    assert texts(quiet) == [f"Ramesh Yadav is stuck: {TASK}. They say: {SAND_EN} It has been open 2 days."]


@pytest.mark.parametrize("before_that", [True, False])
def test_a_task_that_was_told_about_today_and_moved_to_tomorrow_still_waits(quiet, before_that):
    if before_that:
        tasked(quiet, state="half", said="आधा", day=TODAY - timedelta(days=2))
    tasked(quiet, state="stuck", said=SAND)
    task = quiet.exec(select(PlanLine).where(PlanLine.day == TODAY)).one()
    task.day = TODAY + timedelta(days=1)
    quiet.commit()
    (line,) = waiting(quiet)
    assert line.text == f"Ramesh Yadav has not finished yet: {TASK}. " + ("It has been open 2 days." if before_that else "This was told today.")
    assert line.sources[0].words.original == SAND and line.href == f"/plan?day={task.day}"


def test_it_looks_back_two_weeks_for_tasks_and_says_so(client, quiet):
    older = "For tasks this page looks back 14 days. Older ones stand in the plan of their day."
    tasked(quiet, state="half", said="आधा", day=TODAY - timedelta(days=14))
    assert "It has been open 14 days." in texts(quiet)[0] and older not in client.get("/khabar").text
    tasked(quiet, 2, state="half", said="आधा", day=TODAY - timedelta(days=15))
    assert len(texts(quiet)) == 1 and older in client.get("/khabar").text
    # Put off once more last week, it keeps its first day.
    tasked(quiet, 2, state="half", said="आधा", day=TODAY - timedelta(days=5))
    assert "It has been open 15 days." in texts(quiet)[0] and older not in client.get("/khabar").text


def test_the_days_are_those_of_the_site(quiet):
    # Shortly before and after midnight on the site.
    late, early = datetime(2026, 12, 23, 23, 50, tzinfo=SITE_TIMEZONE), datetime(2026, 12, 24, 0, 10, tzinfo=SITE_TIMEZONE)
    told(quiet, "advance", 2, at=late)
    told(quiet, "advance", 3, at=early)
    assert [line.text.partition("waited ")[2] for line in waiting(quiet)] == ["2 days for your yes.", "since yesterday for your yes."]


def test_what_is_answered_started_or_closed_waits_no_more(quiet):
    for status in ("approved", "refused", "cancelled"):
        told(quiet, "advance", 2, at=before(3), status=status)
    for number, status in enumerate(("in_progress", "closed", "cancelled")):
        told(quiet, "tools", 3 + number, at=before(3), status=status, summary="हेलमेट", summary_en="Helmet")
    assert waiting(quiet) == []


def test_reports_to_check_wait_as_one_line(client, quiet):
    for number, days in enumerate((0, 2)):
        draft = {"fields": {"summary_en": "No pay yet", "summary": "पैसे नहीं मिले"}}
        quiet.add(Review(draft_id=f"r{number}", topic="message", draft=draft, phone="1", source="phone", created_at=before(days)))
    quiet.commit()
    assert texts(quiet) == ["2 reports still have to be checked by a person. The oldest has waited 2 days."]
    assert texts(quiet, day=TODAY - timedelta(days=2)) == ["One report still has to be checked by a person. It has waited 2 days."]
    assert ">Check it</a>" in client.get("/khabar").text


def test_a_task_that_was_put_off_keeps_its_first_day(quiet):
    first, second = TODAY - timedelta(days=3), TODAY - timedelta(days=1)
    tasked(quiet, state="not_started", said="अभी शुरू नहीं किया।", day=first)
    tasked(quiet, state="half", said="आधा हो गया है, आधा बाकी है।", day=second)
    (line,) = waiting(quiet)
    assert line.text == f"Ramesh Yadav has not finished yet: {TASK}. It has been open 3 days."
    assert [source.words.original for source in line.sources] == ["आधा हो गया है, आधा बाकी है।", "अभी शुरू नहीं किया।"]
    assert (line.place, line.href) == ("Open in the plan", f"/plan?day={second}")
    # Moved to today, it can be asked about again.
    tasked(quiet, tries=0)
    (line,) = waiting(quiet, can_ask=lambda worker, task: task.day == TODAY)
    assert (line.place, line.href) == ("Ask again", "/work-round") and line.text.endswith("It has been open 3 days.")
    assert waiting(quiet)[0].href == f"/plan?day={TODAY}"
    assert waiting(quiet, HINDI)[0].text == f"Ramesh Yadav का यह काम अभी पूरा नहीं हुआ: {SPOKEN}। 3 दिन से बाकी है।"


def test_a_task_waits_no_more_once_it_is_done(quiet):
    tasked(quiet, state="stuck", said=SAND, day=TODAY - timedelta(days=3))
    tasked(quiet, state="half", said="आधा हो गया है, आधा बाकी है।", day=TODAY - timedelta(days=1))
    middle = PlanLine(worker_id=1, day=TODAY - timedelta(days=2), text=TASK, done_at=FRIDAY)
    quiet.add(middle)
    quiet.commit()
    # Done in between, and begun again since.
    assert waiting(quiet)[0].text.endswith("It has been open since yesterday.")
    quiet.add(PlanLine(worker_id=1, day=TODAY, text=TASK, done_at=FRIDAY))
    quiet.commit()
    assert waiting(quiet) == []


@pytest.mark.parametrize("what", ["taken off the plan", "another task", "left", "silent", "unclear"])
def test_a_task_that_nobody_put_off_is_not_listed(quiet, what):
    yesterday = TODAY - timedelta(days=1)
    tasked(quiet, state={"silent": "", "unclear": "to_check"}.get(what, "half"), said="" if what == "silent" else "आधा", day=yesterday)
    task, worker = quiet.exec(select(PlanLine)).one(), quiet.get(Worker, 1)
    if what == "taken off the plan":
        quiet.delete(task)
    if what == "another task":
        task.text = "Brick work"
    if what == "left":
        worker.left_on = TODAY
    quiet.commit()
    assert waiting(quiet) == []


def test_the_button_to_ask_again_stands_only_where_a_call_is_possible(demo, client, quiet):
    page = demo.get("/khabar").text
    assert page.count(">Ask again</a>") == 1
    tasked(quiet, state="half", said="आधा", day=TODAY - timedelta(days=1))
    tasked(quiet, tries=0)
    page = client.get("/khabar").text
    assert "Ask again" not in page and f'href="/plan?day={TODAY}" class="button-quiet">Open in the plan</a>' in page


def test_the_sample_shows_what_waits_since_today_and_since_days(demo):
    page = demo.get("/khabar").text
    for words in ("It has waited 3 days for your yes.", "It came today and waits for your yes.", "It has waited 4 days for the supervisor."):
        assert words in page
    with Session(demo.app.state.engine) as session:
        work_in(session, 1)
        for language, words in ((ENGLISH, "3 days for your yes."), (HINDI, "3 दिन से आपकी हाँ के लिए रुका है।")):
            found = khabar.read(session, Reader(session, language, ready=False), site_now().date(), site_now(), demo=True)
            assert any(line.text.endswith(words) for line in found.spoken)


def test_a_yes_is_given_on_its_own_page(client, quiet):
    told(quiet, "advance", 2, amount_paise=200_000, summary="घर भेजना है", summary_en="To send home")
    told(quiet, "wish", 3, summary="पानी", summary_en="Water")
    page = client.get("/khabar").text
    main = page[page.index("<main") : page.index("</main>")]
    assert main.count('href="/requests"') == 2 and "<form" not in main


def test_attendance_is_one_line(quiet):
    quiet.add_all([Attendance(worker_id=who, day=TODAY, half_days=2) for who in (1, 2, 3)])
    quiet.commit()
    assert texts(quiet) == ["3 of 8 workers are marked present so far."]
    line = news(quiet).lines[0]
    assert line.sources[0].words is None and line.sources[0].note == "Counted from the records. Nobody said this."


def test_another_day_has_its_own_news(client, quiet):
    yesterday = TODAY - timedelta(days=1)
    tasked(quiet, state="done", said="हाँ जी, काम हो गया।", day=yesterday)
    tasked(quiet, 2, state="stuck", said=SAND)
    assert texts(quiet, day=yesterday) == [f"Ramesh Yadav says it is done: {TASK}."]
    assert "Sunita Devi" not in client.get(f"/khabar?day={yesterday}").text
    assert "The news of Neem Tower for Friday, 25 December." in client.get("/khabar?day=2027-01-05").text


def names_a_record(session, mark):
    table, _, number = mark.partition(" ")
    kind = next(one for one in vars(models).values() if getattr(one, "__tablename__", "") == table)
    return session.get(kind, int(number) if number.isdecimal() else number) is not None


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "")
    with TestClient(make_demo(tmp_path)) as visitor:
        visitor.get("/today")
        yield visitor


@pytest.mark.parametrize("language", [ENGLISH, HINDI])
@pytest.mark.parametrize("ago", range(7))
def test_every_spoken_line_stands_on_the_page_and_every_line_leads_to_a_record(demo, language, ago):
    demo.post("/language", data={"language": language[:2]})
    now = site_now()
    day = now.date() - timedelta(days=ago)
    page = unescape(demo.get(f"/khabar?day={day}").text)
    with Session(demo.app.state.engine) as session:
        work_in(session, 1)
        found = khabar.read(session, Reader(session, language, ready=False), day, now, demo=True)
        for line in found.lines:
            assert line.sources and all(names_a_record(session, source.record) for source in line.sources), line.text
            assert line.href and line.place
    assert all(f">{line.text}<" in page for line in [*found.lines, *found.spoken])
    assert set(re.findall(r'data-sound="/khabar/[^/]+/[^/]+/(\w+)\.mp3"', page)) == {line.key for line in found.spoken}
    assert len(found.spoken) <= khabar.MOST_LINES and sum(map(khabar.words_in, found.spoken)) <= khabar.MOST_WORDS


def test_the_sample_day_has_every_kind_of_answer(demo):
    with Session(demo.app.state.engine) as session:
        work_in(session, 1)
        found = khabar.read(session, Reader(session, ENGLISH, ready=False), site_now().date(), site_now(), demo=True)
    spoken = [line.part for line in found.spoken]
    assert spoken == ["opening", "danger", "danger", "waiting", "waiting", "done", "half", "stuck", "needs", "silent", "more"]
    assert not any(line.played for line in found.lines)
    assert "Answer as a worker, and your own answer comes into the news." in demo.get("/khabar").text


def test_more_than_fits_says_how_many_more(quiet):
    for who in range(1, 9):
        tasked(quiet, who, state="done", said="हाँ जी, काम हो गया।")
    for who in range(1, 9):
        told(quiet, "tools", who, summary="औज़ार", summary_en="Needs a hammer, a drill, a long ladder and somebody to hold it")
    found = news(quiet)
    # The first and the last sentence and the two numbers are no lines of their own.
    left = len(found.lines) - len(found.spoken) + 4
    assert found.spoken[-1].text == f"{left} more lines stand on the page." and left > 5
    assert {"done", "needs"} <= {line.part for line in found.spoken}
    assert sum(map(khabar.words_in, found.spoken)) <= khabar.MOST_WORDS


def test_a_danger_told_in_many_words_is_still_heard(client, quiet):
    told(quiet, "safety", summary="तार " * 150, summary_en="wire " * 150, danger=True)
    assert news(quiet).spoken[1].text == "Danger, still open: It is a long story, all of it is on the page."
    assert ("wire " * 150).strip() in client.get("/khabar").text


def test_many_dangers_leave_room_for_the_rest(quiet):
    for who in range(1, 9):
        told(quiet, "safety", who, summary="तार", summary_en="A bare wire is hanging beside the stairs on this floor", danger=True)
    tasked(quiet, state="stuck", said=SAND)
    spoken = news(quiet).spoken
    assert [line.part for line in spoken] == ["opening", *["danger"] * 3, "more", "stuck"]
    assert spoken[4].text == "5 more dangers stand on the page."
    assert news(quiet, HINDI).spoken[4].text == "5 और ख़तरे इस पेज पर लिखे हैं।"


def test_a_long_danger_that_does_not_fit_is_counted_aloud(quiet):
    for who in (1, 2, 3):
        told(quiet, "safety", who, summary="तार", summary_en="A bare wire is hanging beside the stairs " * 5, danger=True)
    assert [line.text for line in news(quiet).spoken[1:]][-1] == "One more danger stands on the page."


def test_urgent_things_are_heard_or_counted(client, quiet):
    urgent = "\n".join(f"Send a doctor to floor {floor}" for floor in range(1, 6))
    quiet.add(DailyReport(id="r", day=TODAY, said=["बात"], record=RECORD | {"urgent_en": urgent}, saved_at=FRIDAY))
    for who in range(1, 5):
        tasked(quiet, who, state="stuck", said=SAND)
    spoken = [line.text for line in news(quiet).spoken]
    first = [f"Urgent, says the daily report: Send a doctor to floor {floor}." for floor in (1, 2, 3)]
    assert [text for text in spoken if text.startswith("Urgent")] == first
    assert "2 more urgent things stand on the page." in spoken and "2 और ज़रूरी बातें इस पेज पर लिखी हैं।" in [line.text for line in news(quiet, HINDI).spoken]
    page = client.get("/khabar").text
    assert "Send a doctor to floor 5" in page and sounds(page) == [f"/khabar/{TODAY}/{ENGLISH}/{line.key}.mp3" for line in news(quiet).spoken]


def test_dangers_with_the_same_words_are_heard_as_often_as_the_news_says(client, quiet):
    for who in range(1, 6):
        told(quiet, "safety", who, danger=True, summary="तार खुला है जी")
    assert "2 more dangers stand on the page." in [line.text for line in news(quiet).spoken]
    assert len(sounds(client.get("/khabar").text)) == len(news(quiet).spoken) == 5


def test_each_danger_of_an_unknown_number_has_its_own_line(quiet):
    for number, (said, hurt) in enumerate((("There is a fire on the third floor", True), ("A wire is open", False))):
        quiet.add(Alert(turn_id=str(number), phone="+15550100077", said=said, state="to_confirm", created_at=FRIDAY, hurt=hurt))
        quiet.commit()
    assert texts(quiet) == ["A danger, not confirmed yet: There is a fire on the third floor.", "A danger, not confirmed yet: A wire is open."]


def test_a_part_with_many_lines_is_told_as_a_number(client, quiet):
    for who in range(1, 7):
        tasked(quiet, who, state="done" if who < 5 else "stuck", said="हाँ जी, काम हो गया।" if who < 5 else SAND)
    assert [line.text for line in news(quiet).spoken][1] == "4 tasks are done." and [line.text for line in news(quiet, HINDI).spoken][1] == "4 काम पूरे हो गए।"
    page = unescape(client.get("/khabar").text)
    assert re.findall(r"<h2[^>]*><span>(.*?)</span> <span[^>]*>(.*?)</span></h2>", page) == [("Finished work", "(4)"), ("Stuck, and why", "(2)")]
    assert "4 tasks are done." in page and "things are stuck" not in page


def test_the_page_does_not_say_that_more_stands_on_the_page(client, quiet):
    for who in range(1, 9):
        told(quiet, "tools", who, summary="औज़ार", summary_en="Needs a hammer, a drill, a long ladder and somebody to hold it")
    assert re.search(r"<p hidden><span[^>]*data-sound[^>]*>\d more lines stand on the page\.</span></p>", client.get("/khabar").text)


# Read aloud


def sounds(page):
    return re.findall(r'data-sound="([^"]+)"', page)


def test_nothing_is_spoken_before_a_tap_and_no_line_twice(client, quiet, sarvam):
    tasked(quiet, state="stuck", said=SAND)
    page = client.get("/khabar").text
    assert "speak" not in sarvam.calls and "data-read-news" in page
    for _ in range(2):
        for address in sounds(page):
            heard = client.get(address)
            assert heard.status_code == 200 and heard.headers["content-type"] == "audio/mpeg"
    assert sarvam.calls.count("speak") == len(sounds(page)) == 2
    tasked(quiet, 2, state="done", said="हाँ जी, काम हो गया।")
    for address in sounds(client.get("/khabar").text):
        client.get(address)
    assert sarvam.calls.count("speak") == 3


def test_the_sound_is_in_the_language_of_the_page(client, quiet, sarvam):
    tasked(quiet, state="stuck", said=SAND)
    client.post("/language", data={"language": "hi"})
    client.get(sounds(client.get("/khabar").text)[1])
    assert sarvam.spoken == (f"Ramesh Yadav का काम अटका है: {SPOKEN}। उन्होंने कहा: {SAND}", HINDI)


def test_only_lines_of_the_news_are_ever_spoken(client, quiet, sarvam):
    tasked(quiet, state="stuck", said=SAND)
    old = sounds(client.get("/khabar").text)[1]
    task = quiet.exec(select(TaskCall)).one()
    task.state = "half"
    quiet.add(task)
    quiet.commit()
    for address in (old, old.replace("en-IN", "ta-IN"), old.replace("2026-12-25", "2026-12-26"), "/khabar/2026-12-25/en-IN/anything.mp3"):
        assert client.get(address).status_code == 404, address
    assert "speak" not in sarvam.calls


def test_a_line_that_is_no_longer_in_the_minute_can_still_be_heard(client, quiet, sarvam):
    for who in range(1, 9):
        told(quiet, "tools", who, summary="औज़ार", summary_en="Needs a hammer, a drill, a long ladder and somebody to hold it")
    heard, addresses = {line.key for line in news(quiet).spoken}, sounds(client.get("/khabar").text)
    told(quiet, "safety", summary="तार", summary_en="A bare wire is hanging beside the stairs on this floor and people walk past it", danger=True)
    assert not heard <= {line.key for line in news(quiet).spoken}
    assert all(client.get(address).status_code == 200 for address in addresses if "more" not in address and address.split("/")[-1][:-4] in {line.key for line in news(quiet).lines})


def test_a_translation_that_comes_later_finds_its_own_line(client, quiet):
    told(quiet, "safety", summary="तार खुला है जी", danger=True)

    def names():
        return re.findall(r'data-words="(danger [^"]+)"', client.get("/khabar").text)

    (name,) = names()
    quiet.add(Alert(turn_id="a", worker_id=2, phone="1", said="A pipe fell", state="live", created_at=FRIDAY))
    quiet.commit()
    assert len(names()) == 2 and names()[1] == name
    assert names() == ["danger alert 1 1", "danger report 1 1"]


def test_a_big_site_is_fast(client, quiet):
    """200 workers and a month of tasks. The queries are counted, because the time depends on the computer."""
    story = "सीमेंट ख़त्म हो गया है और रेत भी नहीं है " * 12
    quiet.add_all([Worker(id=who, name=f"Worker {who}", phone=f"+1555{who:07d}", number=5000 + who, verified=True, site_id=1) for who in range(100, 300)])
    quiet.commit()
    for days in range(30):
        for who in range(100, 300):
            state, day = ["done", "half", "stuck", ""][(who + days) % 4], TODAY - timedelta(days=days)
            text, at = f"{TASK} {who} {days}", before(days)
            quiet.add(PlanLine(worker_id=who, day=day, text=text, spoken=SPOKEN, done_at=at if state == "done" else None))
            quiet.add(TaskCall(worker_id=who, day=day, text=text, language=HINDI, kind="ask", state=state, said=story if state else "", said_at=at if state else None, sent_at=at, tries=[{"at": "", "result": "no_answer"}] * 2))
    for who in range(100, 300):
        quiet.add(Report(draft_id=f"z{who}", topic="tools", worker_id=who, routed_to="supervisor", said="x", source="phone", summary=story, summary_en="No cement " * 40, created_at=before(who % 5)))
    quiet.commit()
    asked = []
    event.listen(quiet.get_bind(), "before_cursor_execute", lambda *_: asked.append(1))
    page = client.get("/khabar").text
    assert len(asked) < 600 and page.count("<details") < 300 and len(page) < 1_500_000
    assert "Only the first 50 are shown here." in page
    del asked[:]
    assert client.get(sounds(page)[1]).status_code == 200 and len(asked) < 600
    counted = [line.text for line in news(quiet).spoken if line.name.endswith("number")]
    assert "50 tasks are done." in counted and "50 things are stuck." in counted


def test_only_a_danger_has_a_sentence_for_when_its_sound_fails(client, quiet, sarvam):
    tasked(quiet, state="stuck", said=SAND)
    assert "data-unheard" not in client.get("/khabar").text
    told(quiet, "safety", danger=True, summary="तार", summary_en="A wire is open")
    (address,) = re.findall(r'data-unheard="([^"]+)"', client.get("/khabar").text)
    assert client.get(address).status_code == 200 and sarvam.spoken == ("A danger could not be read aloud. Please read it on the page.", ENGLISH)


def test_a_voice_that_fails_is_no_broken_page(client, quiet, sarvam):
    sarvam.fail_on = {"speak"}
    page = client.get("/khabar").text
    assert client.get(sounds(page)[0]).status_code == 503


def test_without_a_key_it_works_silently(demo):
    page = demo.get("/khabar").text
    assert "It cannot be read aloud here right now." in page and "data-read-news" not in page and "Shivanna Gowda is stuck" in page


def test_the_money_limit_of_the_demo(site, service):  # noqa: F811
    first, second = stranger(site), stranger(site, "203.0.113.2")
    page = first.get("/khabar").text
    for address in sounds(page):
        assert first.get(address).status_code == 200
    spoken = service.calls.count("speak")
    # The same words are not paid again for the next visitor.
    assert sounds(second.get("/khabar").text) == sounds(page)
    assert all(second.get(address).status_code == 200 for address in sounds(page)) and service.calls.count("speak") == spoken
    site.budget._spent["everyone"] = FOR_A_DAY
    assert "data-read-news" in second.get("/khabar").text
    second.post("/language", data={"language": "hi"})
    page = second.get("/khabar").text
    assert "data-read-news" not in page and "मुफ़्त कोशिशें पूरी हो गई हैं" in page
    assert second.get(sounds(page)[1]).status_code == 429 and service.calls.count("speak") == spoken


# Who sees it


def test_guests_stay_out_and_a_supervisor_reads_it(client, quiet, sarvam):
    told(quiet, "advance", 2, amount_paise=200_000, summary="घर", summary_en="Home")
    address = sounds(client.get("/khabar").text)[0]
    sign_in_as(client, SUPERVISOR)
    page = unescape(client.get("/khabar").text)
    assert "Sunita Devi asks for an advance. It came today and waits for the manager's yes." in page
    assert all(client.get(one).status_code == 200 for one in sounds(page))
    sign_in_as(client, PIN)
    assert client.get("/khabar").status_code == client.get(address).status_code == 403
    client.post("/logout")
    assert client.get(address, follow_redirects=False).status_code == 303


def test_two_sites_never_mix(client, quiet):
    other = Site(name="House Two")
    quiet.add(other)
    quiet.flush()
    quiet.add(worker := Worker(name="Asha", phone="+15550100001", number=7, verified=True, site_id=other.id))
    quiet.commit()
    tasked(quiet, state="done", said="हाँ जी, काम हो गया।")
    with Session(quiet.get_bind()) as session:
        work_in(session, other.id)
        tasked(session, worker.id, state="stuck", said=SAND)
        tasked(session, worker.id, state="half", said="आधा", day=TODAY - timedelta(days=1))
        told(session, "advance", worker.id, at=before(2), amount_paise=100_000)
        assert texts(session) == [
            "Asha asks for an advance. It has waited 2 days for your yes.",
            f"Asha is stuck: {TASK}. They say: {SAND_EN} It has been open since yesterday.",
        ]
    first = client.get("/khabar").text
    assert "Asha" not in first and "Ramesh Yadav says it is done" in first
    second = client.post("/site", data={"site_id": other.id}) and client.get("/khabar").text
    assert "Asha is stuck" in second and "Ramesh" not in second and "The news of House Two" in second
    client.post("/site", data={"site_id": 1})
    assert client.get(sounds(second)[1]).status_code == 404


# The visitor of the demo


def play(demo, name, *words, page="/work-round"):
    row = next(row for row in re.findall(r"<tr>.*?</tr>", demo.get(page).text, re.S) if f">{name}<" in row)
    path = re.search(r'action="(/work-round/\d+)/call"', row)[1]
    demo.post(f"{path}/call")
    demo.post(f"{path}/play", data={"act": "pick_up"})
    for said in words:
        last = demo.post(f"{path}/play", data={"act": "say", "words": said}).text
    return last


@pytest.mark.parametrize(
    ("said", "part", "how"),
    [
        (ready("hi-IN", "done")["says"], "Finished work", "Ready sentence"),
        ("आधा हुआ, बाकी कल", "Not finished", "Typed"),
        (ready("hi-IN", "stuck")["says"], "Stuck, and why", "Ready sentence"),
    ],
)
def test_the_answer_of_the_visitor_is_the_first_of_its_part(demo, said, part, how, monkeypatch):
    if how == "Typed":
        monkeypatch.setattr("app.task_call.stored", lambda *_: Heard("half", why=True))
    # Whoever is stuck is asked once more, about material.
    end = play(demo, "Imran Ali", "1 0 0 3", said, *["नहीं"] * (part == "Stuck, and why"))
    assert 'href="/khabar"' in end and "Hear the news of today" in end
    page = demo.get("/khabar").text
    here = page[page.index(f"<span>{part}</span>") :]
    line = here[here.index("<li") : here.index("</details>")]
    assert 'id="you"' in line and "You, as Imran Ali" in line and "<details" in line and " open>" in line
    assert said in line and how in line and ">Sample<" not in line and "without an answer" not in line
    assert page.count('id="you"') == 1 and "Your answer is in the news." in page
    # The third step of the story, and the way to the tour stands below the news.
    assert re.search(r'aria-current="step".{0,400}<span>Evening</span>', page, re.DOTALL) and page.index("Show the tour") > page.index('id="you"')
    with Session(demo.app.state.engine) as session:
        work_in(session, 1)
        found = khabar.read(session, Reader(session, ENGLISH, ready=False), site_now().date(), site_now(), demo=True)
    assert any(line.played == "Imran Ali" for line in found.spoken)


def test_what_the_visitor_asks_for_and_the_danger_they_tell(demo):
    play(demo, "Imran Ali", "1 0 0 3", ready("hi-IN", "half")["says"], "हाँ")
    play(demo, "Kamla Sahu", "1 0 0 5", ready("hi-IN", "danger")["says"], "हाँ")
    page = demo.get("/khabar").text
    assert page.count("You, as Imran Ali") == 2 and "Imran Ali asks for cement. It came today and waits for your yes." in page
    # Asked today, so it would be the last by its age.
    waiting = page[page.index("<span>Still waiting</span>") :]
    assert 'id="you"' not in waiting[: waiting.index("</details>")]
    assert "You, as Imran Ali" in waiting[: waiting.index("</details>")]
    dangers = page[page.index("<span>Dangers</span>") : page.index("<span>Still waiting</span>")]
    assert "You, as Kamla Sahu" in dangers[: dangers.index("</details>")] and page.count('id="you"') == 1


def test_the_visitor_is_named_as_the_one_they_were(quiet):
    told(quiet, "leave", 1, reported_by=3, draft_id=str(uuid4()), leave_from=TODAY, leave_to=TODAY)
    assert news(quiet, demo=True).lines[0].played == "Imran Ali"


def test_samples_are_marked_and_a_real_site_has_none(demo, client, quiet):
    page = demo.get("/khabar").text
    assert page.count('tag-off">Sample') > 10
    tasked(quiet, state="stuck", said=SAND)
    page = client.get("/khabar").text
    assert "Sample" not in page and "You, as" not in page


def test_nothing_rings(demo, phones):
    demo.get("/khabar")
    assert phones.calls == []


# In Hindi


def test_everything_is_in_hindi(demo):
    demo.post("/language", data={"language": "hi"})
    play(demo, "Imran Ali", "1 0 0 3", ready("hi-IN", "half")["says"], "हाँ")
    with Session(demo.app.state.engine) as session:
        known = words_of_people(session)
    for ago in range(7):
        page = demo.get(f"/khabar?day={site_now().date() - timedelta(days=ago)}").text
        assert left_in_english(page.replace("&#39;", "'"), known) == []
        for text in re.findall(r'data-sound="[^"]+">([^<]+)<', page):
            rest = re.sub("|".join(map(re.escape, ["Neem Tower", *(name for name in re.findall(r"[A-Z][a-z]+ [A-Z][a-z]+", text) if name in page)])), "", text)
            assert not re.search("[A-Za-z]{3}", rest), text


def test_the_page_can_be_read_before_the_first_hour(client, quiet):
    client.app.dependency_overrides[site_now] = lambda: datetime(2026, 12, 25, 0, 5, tzinfo=SITE_TIMEZONE)
    assert client.get("/khabar").status_code == 200 and date(2026, 12, 25) == TODAY
