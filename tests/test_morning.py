from datetime import date, datetime, timedelta

import pytest
from sqlmodel import select

from app import morning
from app.config import SITE_TIMEZONE
from app.models import Attendance, DailyReport, MorningSummary, Report, StockItem, StockUpdate, Worker
from tests.conftest import FRIDAY, PIN, sign_in_as
from tests.test_reports import RECORD

THURSDAY = date(2026, 12, 24)


@pytest.fixture
def busy_day(db):
    db.add_all(
        [
            Attendance(worker_id=1, day=THURSDAY, half_days=2, overtime_minutes=90),
            Attendance(worker_id=2, day=THURSDAY, half_days=1),
            DailyReport(id="1", day=THURSDAY, record=RECORD, saved_at=FRIDAY),
            DailyReport(id="2", day=THURSDAY, record=RECORD | {"summary_en": "Not saved"}),
            StockItem(id=1, name="Cement", unit="bags", low_at=10_000),
        ]
    )
    db.flush()
    db.add(StockUpdate(item_id=1, change=5_000, source="console"))
    for number, (danger, status) in enumerate([(False, "open"), (True, "in_progress"), (False, "closed")]):
        db.add(
            Report(
                draft_id=str(number), worker_id=1, topic="safety", routed_to="manager", said="x",
                summary_en=f"Issue {number}", danger=danger, status=status,
                created_at=FRIDAY - timedelta(days=3), decided_at=FRIDAY,
            )
        )
    db.commit()


def test_facts_are_counted_from_the_records(db, busy_day):
    facts = morning.gather(db, FRIDAY.date())
    assert (facts["workers_who_came"], facts["workers_on_the_list"], facts["half_days"]) == (2, 8, 1)
    assert facts["overtime"] == "1 h 30 min"
    assert facts["work_done"] == ["Brick laying, Third floor, 200 bricks"]
    assert (facts["stuck"], facts["low_stock"]) == (["No cement, 5 bags left"], [])
    assert facts["open_issues"] == 2
    assert facts["oldest_and_dangerous_issues"][0] == {"issue": "Issue 1", "danger": True, "days_open": 3}


def test_summary_is_shown_with_its_facts(client, busy_day, sarvam):
    page = client.post("/summary").text
    assert "On 24 December, 2 of 8 workers came." in page and "No cement, 5 bags left" in page
    assert "2 of 8 workers came." in client.get("/").text


def test_no_model_words_the_summary(client, busy_day, sarvam):
    """The model once wrote of a gas leak and a fire that stood in no record."""
    client.post("/summary")
    assert "extract" not in sarvam.calls


def test_the_summary_says_only_what_is_in_the_records(db, busy_day):
    assert morning.plain_text(morning.gather(db, FRIDAY.date())) == (
        "Danger, open for 3 days: Issue 1. On 24 December, 2 of 8 workers came. Brick laying, Third floor, 200 bricks. "
        "Stuck: No cement, 5 bags left. Open issues: 2. Requests waiting: 0."
    )


def test_a_long_summary_leaves_out_whole_lines(db, busy_day):
    facts = morning.gather(db, FRIDAY.date()) | {"work_done": ["Plaster " * 60, "Tiles " * 80, "Wiring"]}
    text = morning.plain_text(facts)
    assert len(text) <= morning.MAX_TEXT and "Tiles" not in text and "Wiring." in text and text.endswith("Requests waiting: 0.")


def test_summary_works_without_sarvam(client, busy_day, sarvam):
    sarvam.fail_on = {"extract", "translate"}
    assert "Stuck: No cement, 5 bags left" in client.post("/summary").text


def test_it_is_written_once_and_not_before_six(engine, db, sarvam):
    early = datetime(2026, 12, 25, 5, 59, tzinfo=SITE_TIMEZONE)
    morning.write_if_missing(engine, sarvam, early)
    assert db.exec(select(MorningSummary)).all() == []
    morning.write_if_missing(engine, sarvam, FRIDAY)
    db.add(Attendance(worker_id=1, day=THURSDAY, half_days=2))
    db.commit()
    morning.write_if_missing(engine, sarvam, FRIDAY)
    assert "0 of 8 workers came" in db.exec(select(MorningSummary)).one().text


def test_audio_is_made_once_for_each_language(client, sarvam):
    sarvam.fail_on = {"translate"}
    client.post("/summary")
    sarvam.fail_on = set()
    sarvam.calls.clear()
    for _ in range(2):
        response = client.get("/summary/2026-12-25/audio.mp3?language=hi-IN")
        assert response.headers["content-type"] == "audio/mpeg"
    assert sarvam.calls == ["translate", "speak"]
    assert sarvam.spoken == ("[hi-IN] On 24 December, 0 of 8 workers came. Open issues: 0. Requests waiting: 0.", "hi-IN")
    sarvam.fail_on = {"speak"}
    assert client.get("/summary/2026-12-25/audio.mp3").status_code == 503


def test_empty_days_and_guests(client):
    assert "is written after 6 in the morning" in client.get("/summary").text
    assert "no summary for this day" in client.get("/summary?day=2026-12-01").text
    assert client.get("/summary/2026-12-01/audio.mp3").status_code == 404
    sign_in_as(client, PIN)
    assert client.post("/summary").status_code == 403


def low(name, left, unit="bags"):
    return {"item": StockItem(name=name, unit=unit), "left": left}


@pytest.mark.parametrize(
    ("urgent", "stuck", "stock", "expected"),
    [
        ([], ["Cement is running low"], [low("Cement", 15_000)], ([], ["Cement is running low, 15 bags left"], [])),
        (
            ["Send cement today, work will stop"],
            ["Cement has run out", "Crane is broken"],
            [low("Cement", 5_000)],
            (["Send cement today, work will stop, 5 bags left"], ["Crane is broken"], []),
        ),
        ([], ["No cement.", "no cement"], [], ([], ["No cement"], [])),
        (
            ["Send cement"],
            ["Rain and no cement"],
            [low("Cement", 5_000)],
            (["Send cement, 5 bags left"], ["Rain and no cement"], []),
        ),
        (
            [],
            ["No cement since noon", "Cement has run out", "Cement mixer is broken", "Two men are hurt at the cement mixer"],
            [low("Cement", 5_000)],
            ([], ["No cement since noon, 5 bags left", "Cement mixer is broken", "Two men are hurt at the cement mixer"], []),
        ),
        ([], ["Cement mixer is broken", "No cement"], [low("Cement", 5_000)], ([], ["Cement mixer is broken", "No cement, 5 bags left"], [])),
        ([], ["Rain"], [low("Bricks", 400_000, "pieces")], ([], ["Rain"], ["400 pieces of Bricks left"])),
        (
            [],
            ["Sand and brick are low"],
            [low("Bricks", 9_000, "pieces"), low("River sand", 500, "tonnes")],
            ([], ["Sand and brick are low, 9 pieces of Bricks left, 0.5 tonnes of River sand left"], []),
        ),
    ],
)
def test_each_material_is_named_in_one_line(urgent, stuck, stock, expected):
    assert morning.say_once(urgent, stuck, stock) == expected


def test_plain_summary_does_not_repeat_itself(db, busy_day):
    db.add(
        DailyReport(id="3", day=THURSDAY, record=RECORD | {"summary_en": "No cement."}, saved_at=FRIDAY)
    )
    db.commit()
    text = morning.plain_text(morning.gather(db, FRIDAY.date()))
    assert text.lower().count("cement") == 1
    assert text.count("Brick laying") == 1


def test_an_amount_already_in_the_work_is_not_added():
    line = {"work_en": "Laid 200 bricks", "place_en": "Third floor", "quantity": 200.0, "unit_en": "bricks"}
    assert morning.work_lines({"work": [line]}) == ["Laid 200 bricks, Third floor"]
    line = {"work_en": "Fixing 12 mm steel", "place_en": "Third floor", "quantity": 2.0, "unit_en": "tonnes"}
    assert morning.work_lines({"work": [line]}) == ["Fixing 12 mm steel, Third floor, 2 tonnes"]


def test_the_same_news_in_another_order_is_said_once():
    lines = ["Water line finished, Second floor", "The second floor water line is finished.", "Water line, Third floor"]
    assert morning.without_repeats(lines) == ["Water line finished, Second floor", "Water line, Third floor"]


def test_the_summary_is_kept_in_hindi_too(client, busy_day, sarvam):
    page = client.post("/summary").text
    assert "2 of 8 workers came." in page and "[hi-IN] Danger" in page
    client.post("/language", data={"language": "hi"})
    page = client.get("/summary").text
    assert page.index("[hi-IN] Danger") < page.index('<p lang="en"')
    assert "[hi-IN] Danger" in client.get("/").text
    sarvam.calls.clear()
    client.get("/summary/2026-12-25/audio.mp3?language=hi-IN")
    assert sarvam.calls == ["speak"] and sarvam.spoken[1] == "hi-IN"


def test_hindi_with_other_numbers_is_not_used(sarvam, monkeypatch):
    text = "2 of 8 workers came."
    monkeypatch.setattr(sarvam, "translate", lambda *given: "8 में से 1 कामगार आया।")
    assert morning.in_hindi(sarvam, text) == ""
    monkeypatch.setattr(sarvam, "translate", lambda *given: "8 में से 2 कामगार आए।")
    assert morning.in_hindi(sarvam, text) == "8 में से 2 कामगार आए।"


@pytest.mark.parametrize("language", ["hi-IN", "ta-IN"])
def test_a_translation_with_other_numbers_is_not_spoken(client, db, sarvam, monkeypatch, language):
    db.add_all(Attendance(worker_id=who, day=THURSDAY, half_days=2) for who in (1, 2))
    db.commit()
    monkeypatch.setattr(sarvam, "translate", lambda *given: "24 दिसंबर को 8 में से 1 कामगार आया।")
    client.post("/summary")
    address = f"/summary/2026-12-25/audio.mp3?language={language}"
    assert client.get(address).status_code == 503 and "speak" not in sarvam.calls
    # A number that became a word is no wrong number.
    monkeypatch.setattr(sarvam, "translate", lambda *given: "24 दिसंबर को आठ में से 2 कामगार आए।")
    assert client.get(address).status_code == 200


def test_someone_who_left_since_still_counts_for_yesterday(db):
    workers = db.exec(select(Worker).where(Worker.verified)).all()
    db.add_all(Attendance(worker_id=worker.id, day=THURSDAY, half_days=2) for worker in workers)
    workers[0].left_on = FRIDAY.date()
    db.commit()
    assert f"{len(workers)} of {len(workers)} workers came" in morning.plain_text(morning.gather(db, FRIDAY.date()))


def test_two_urgent_matters_of_one_report_are_two_lines(db, busy_day):
    urgent = "Send cement tomorrow.\nRepair the crane today"
    db.add(DailyReport(id="3", day=THURSDAY, record=RECORD | {"blocked_by_en": [], "urgent_en": urgent}, saved_at=FRIDAY))
    db.commit()
    assert morning.gather(db, FRIDAY.date())["urgent"] == ["Send cement tomorrow, 5 bags left", "Repair the crane today"]
