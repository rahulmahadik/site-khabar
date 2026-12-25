from datetime import date, datetime, timedelta

import pytest
from sqlmodel import select

from app import morning
from app.config import SITE_TIMEZONE
from app.models import Attendance, DailyReport, MorningSummary, Report, StockItem, StockUpdate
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
    sarvam.records = [{"summary": "2 of 8 workers came.", "summary_hi": ""}]
    page = client.post("/summary").text
    assert "2 of 8 workers came." in page and "No cement, 5 bags left" in page
    assert "2 of 8 workers came." in client.get("/").text


@pytest.mark.parametrize("text", ["", "7 workers came.", "2 of 8 came, 25% of the site.", "x" * 901])
def test_text_that_does_not_match_the_facts_is_not_used(client, busy_day, sarvam, text):
    sarvam.records = [{"summary": text, "summary_hi": ""}]
    page = client.post("/summary").text
    assert "On 24 December, 2 of 8 workers came." in page


def test_summary_works_without_the_model(client, busy_day, sarvam):
    sarvam.fail_on = {"extract"}
    assert "Stuck: No cement, 5 bags left" in client.post("/summary").text


def test_it_is_written_once_and_not_before_six(engine, db, sarvam):
    early = datetime(2026, 12, 25, 5, 59, tzinfo=SITE_TIMEZONE)
    morning.write_if_missing(engine, sarvam, early)
    assert db.exec(select(MorningSummary)).all() == []
    sarvam.records = [{"summary": "First", "summary_hi": ""}, {"summary": "Second", "summary_hi": ""}]
    morning.write_if_missing(engine, sarvam, FRIDAY)
    morning.write_if_missing(engine, sarvam, FRIDAY)
    assert db.exec(select(MorningSummary)).one().text == "First"


def test_audio_is_made_once_for_each_language(client, sarvam):
    sarvam.records = [{"summary": "All well.", "summary_hi": ""}]
    client.post("/summary")
    sarvam.calls.clear()
    for _ in range(2):
        response = client.get("/summary/2026-12-25/audio.mp3?language=hi-IN")
        assert response.headers["content-type"] == "audio/mpeg"
    assert sarvam.calls == ["translate", "speak"]
    assert sarvam.spoken == ("[hi-IN] All well.", "hi-IN")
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


def test_empty_facts_are_not_given_to_the_model(client, sarvam):
    sarvam.records = [{"summary": "0 of 8 workers came.", "summary_hi": ""}]
    client.post("/summary")
    assert '"workers_who_came": 0' in sarvam.said_to_extract
    assert "low_stock" not in sarvam.said_to_extract and "half_days" not in sarvam.said_to_extract


def test_the_same_news_in_another_order_is_said_once():
    lines = ["Water line finished, Second floor", "The second floor water line is finished.", "Water line, Third floor"]
    assert morning.without_repeats(lines) == ["Water line finished, Second floor", "Water line, Third floor"]


def test_the_summary_is_kept_in_hindi_too(client, busy_day, sarvam):
    sarvam.records = [{"summary": "2 of 8 workers came.", "summary_hi": "8 में से 2 कामगार आए।"}]
    page = client.post("/summary").text
    assert "2 of 8 workers came." in page and "8 में से 2 कामगार आए।" in page
    client.post("/language", data={"language": "hi"})
    page = client.get("/summary").text
    assert page.index("8 में से 2 कामगार आए।") < page.index("2 of 8 workers came.")
    assert "8 में से 2 कामगार आए।" in client.get("/").text
    sarvam.calls.clear()
    client.get("/summary/2026-12-25/audio.mp3?language=hi-IN")
    assert sarvam.calls == ["speak"] and sarvam.spoken == ("8 में से 2 कामगार आए।", "hi-IN")


def test_hindi_with_other_numbers_is_not_used(client, busy_day, sarvam):
    sarvam.records = [{"summary": "2 of 8 workers came.", "summary_hi": "8 में से 1 कामगार आया।"}]
    assert "कामगार" not in client.post("/summary").text
