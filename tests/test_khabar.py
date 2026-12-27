"""The news of the site: every line comes from a record, and the sound says only what stands on the page."""

import re
from datetime import date, datetime, timedelta
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import khabar, models
from app.budget import FOR_A_DAY
from app.config import SITE_TIMEZONE
from app.demo import make_demo
from app.deps import site_now
from app.languages import ENGLISH, HINDI
from app.models import Alert, Attendance, DailyReport, PlanLine, Report, Review, Site, StockItem, StockUpdate, TaskCall, Worker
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
        ("half", "आधा हो गया है, आधा बाकी है।", f"Ramesh Yadav is not finished: {TASK}. They say: Half is done, half is left.", f"Ramesh Yadav का कुछ काम बाकी है: {SPOKEN}। उन्होंने कहा: आधा हो गया है, आधा बाकी है।"),
        ("stuck", SAND, f"Ramesh Yadav is stuck: {TASK}. They say: {SAND_EN}", f"Ramesh Yadav का काम अटका है: {SPOKEN}। उन्होंने कहा: {SAND}"),
        ("not_started", "अभी शुरू नहीं किया।", f"Ramesh Yadav says the work has not started: {TASK}.", f"Ramesh Yadav ने बताया कि काम अभी शुरू नहीं हुआ: {SPOKEN}।"),
        ("to_check", "हम्म।", f"Please check with Ramesh Yadav: {TASK}.", f"Ramesh Yadav से एक बार पूछ लीजिए: {SPOKEN}।"),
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


def test_whoever_is_on_leave_is_not_silent(quiet):
    tasked(quiet, 5, tries=0)
    told(quiet, "leave", 5, at=FRIDAY - timedelta(days=2), status="approved", leave_from=TODAY, leave_to=TODAY)
    assert texts(quiet) == []


def test_the_daily_report(client, quiet):
    quiet.add(DailyReport(id="r", day=TODAY, said=["बात"], record=RECORD | {"urgent_en": "Send cement"}, saved_at=FRIDAY))
    quiet.commit()
    assert texts(quiet) == [
        "From the daily report: Brick laying, Third floor, 200 bricks.", "Urgent, says the daily report: Send cement.", "Stuck, says the daily report: No cement.",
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
        "Ramesh Yadav asks for cement, 50 bags, by 26 December. It has waited since today for your yes.",
    ]
    assert [line.text for line in waiting(quiet, HINDI)][1:] == [
        "Imran Ali ने छुट्टी माँगी है। यह 3 दिन से आपकी हाँ के लिए रुका है।",
        "Sunita Devi ने एडवांस माँगा है। यह कल से आपकी हाँ के लिए रुका है।",
        "Ramesh Yadav ने 26 दिसंबर तक माँगा है: सीमेंट, 50 बोरी। यह आज से आपकी हाँ के लिए रुका है।",
    ]
    page = client.get("/khabar").text
    part = page[page.index(">Still waiting</h2>") :]
    assert part.count(">Answer the request</a>") == 3 and part.count(">Mark it done</a>") == 1
    assert "घर भेजना है" in part and "To send home" in part and "Nothing was said beside it." in part


def test_a_supervisor_reads_whom_it_waits_for(client, quiet):
    told(quiet, "leave", 3, at=before(2), leave_from=TODAY, leave_to=TODAY)
    told(quiet, "tools", 6, at=before(2), routed_to="supervisor", summary="हेलमेट चाहिए", summary_en="Needs a helmet")
    told(quiet, "wages", 6, at=before(2), routed_to="manager", summary="पैसे कम हैं", summary_en="Some pay is missing")
    ends = [line.text.partition("It has waited ")[2] for line in waiting(quiet, manager=False)]
    assert ends == ["2 days for the manager's yes.", "2 days for you.", "2 days for the manager."]
    sign_in_as(client, SUPERVISOR)
    page = client.get("/khabar").text
    assert "Answer the request" not in page and page.count(">Mark it done</a>") == 2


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
    assert (line.place, line.href) == ("Mark it done", f"/plan?day={second}")
    # Moved to today, it can be asked about again.
    tasked(quiet, tries=0)
    (line,) = waiting(quiet, can_ask=lambda worker, task: task.day == TODAY)
    assert (line.place, line.href) == ("Ask again", "/work-round") and line.text.endswith("It has been open 3 days.")
    assert waiting(quiet)[0].href == f"/plan?day={TODAY}"
    assert waiting(quiet, HINDI)[0].text == f"Ramesh Yadav का यह काम अभी पूरा नहीं हुआ: {SPOKEN}। यह 3 दिन से बाकी है।"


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
    assert "Ask again" not in page and f'href="/plan?day={TODAY}" class="button-quiet">Mark it done</a>' in page


def test_the_sample_shows_what_waits_since_today_and_since_days(demo):
    page = demo.get("/khabar").text
    for words in ("It has waited 3 days for your yes.", "It has waited since today for your yes.", "It has waited 11 days for the supervisor."):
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
    assert spoken == ["opening", "danger", "danger", "done", "half", "stuck", "needs", "silent", "waiting", "more"]
    assert not any(line.played for line in found.lines)
    assert "These answers are samples." in demo.get("/khabar").text


def test_more_than_fits_says_how_many_more(quiet):
    for who in range(1, 9):
        tasked(quiet, who, state="done", said="हाँ जी, काम हो गया।")
    for who in range(1, 9):
        told(quiet, "tools", who, summary="औज़ार", summary_en="Needs a hammer, a drill, a long ladder and somebody to hold it")
    found = news(quiet)
    left = len(found.lines) - len(found.spoken) + 2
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
    spoken = [line.part for line in news(quiet).spoken]
    assert spoken.count("danger") >= 3 and "stuck" in spoken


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
    assert "Sunita Devi asks for an advance. It has waited since today for the manager's yes." in page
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
            f"Asha is stuck: {TASK}. They say: {SAND_EN}", "Asha asks for an advance. It has waited 2 days for your yes.",
            f"Asha has not finished yet: {TASK}. It has been open since yesterday.",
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
        (ready("hi-IN", "done")["says"], "Done", "Ready sentence"),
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
    here = page[page.index(f">{part}</h2>") :]
    line = here[here.index("<li") : here.index("</details>")]
    assert 'id="you"' in line and "You, as Imran Ali" in line and "<details" in line and " open>" in line
    assert said in line and how in line and ">Sample<" not in line and "without an answer" not in line
    assert page.count('id="you"') == 1 and "Your answer is in the news." in page
    with Session(demo.app.state.engine) as session:
        work_in(session, 1)
        found = khabar.read(session, Reader(session, ENGLISH, ready=False), site_now().date(), site_now(), demo=True)
    assert any(line.played == "Imran Ali" for line in found.spoken)


def test_what_the_visitor_asks_for_and_the_danger_they_tell(demo):
    play(demo, "Imran Ali", "1 0 0 3", ready("hi-IN", "half")["says"], "हाँ")
    play(demo, "Kamla Sahu", "1 0 0 5", ready("hi-IN", "danger")["says"], "हाँ")
    page = demo.get("/khabar").text
    assert page.count("You, as Imran Ali") == 2 and "Imran Ali asks for cement. It has waited since today for your yes." in page
    # Asked today, so it would be the last by its age.
    waiting = page[page.index(">Still waiting</h2>") :]
    assert "You, as Imran Ali" in waiting[: waiting.index("</details>")]
    dangers = page[page.index(">Dangers</h2>") : page.index(">Done</h2>")]
    assert "You, as Kamla Sahu" in dangers[: dangers.index("</details>")] and page.count('id="you"') == 1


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
