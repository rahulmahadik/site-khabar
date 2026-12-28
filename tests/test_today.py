from datetime import timedelta

import pytest

from app import trends
from app.models import Attendance, Change, Report
from app.reading import Reader
from tests.conftest import FRIDAY

TODAY = FRIDAY.date()


def add_report(db, number, **fields):
    values = {"worker_id": 1, "topic": "safety", "routed_to": "manager", "said": "x", "summary_en": f"Issue {number}"}
    db.add(Report(draft_id=str(number), **(values | fields)))


def by_label(db):
    return {metric["label"]: metric for metric in trends.metrics(db, TODAY, 8)}


def test_trends_count_real_records_for_each_day(db):
    for ago, half_days, minutes in [(0, 2, 30), (1, 2, 0), (1, 1, 60), (6, 1, 0), (7, 2, 600)]:
        db.add(Attendance(worker_id=ago % 5 + half_days, day=TODAY - timedelta(days=ago), half_days=half_days, overtime_minutes=minutes))
    db.commit()
    found = by_label(db)
    assert found["Present today"]["values"] == [1, 0, 0, 0, 0, 2, 1]
    assert (found["Present today"]["shown"], found["Present today"]["note"]) == ("1 of 8", "So far. Yesterday: 2")
    assert found["Present today"]["tone"] == "off"
    assert found["Overtime today"]["note"] == "So far. Yesterday: 1 h"
    assert found["Overtime today"]["values"] == [0, 0, 0, 0, 0, 60, 30]


def test_open_issues_are_counted_as_they_stood_each_day(db):
    ago = [FRIDAY - timedelta(days=days) for days in range(7)]
    add_report(db, 1, created_at=ago[5])
    add_report(db, 2, created_at=ago[4], status="closed", decided_at=ago[2])
    add_report(db, 3, created_at=ago[3], status="noted", topic="work_update")
    add_report(db, 4, created_at=ago[1], topic="advance", amount_paise=100)
    db.commit()
    found = by_label(db)
    assert found["Issues not closed"]["values"] == [1, 2, 2, 1, 1, 1]
    assert found["Waiting for an answer"]["values"] == [0, 0, 0, 0, 1, 1]
    assert (found["Issues not closed"]["note"], found["Issues not closed"]["tone"]) == ("Same as yesterday", "off")


def test_more_open_issues_than_last_night_is_worse(db):
    add_report(db, 1, created_at=FRIDAY - timedelta(days=1))
    add_report(db, 2, created_at=FRIDAY)
    db.commit()
    found = by_label(db)["Issues not closed"]
    assert (found["values"], found["note"], found["tone"]) == ([1, 2], "1 more than yesterday", "bad")


@pytest.mark.parametrize(("ago", "bars"), [(0, 1), (3, 4), (40, trends.CHART_DAYS)])
def test_the_chart_starts_on_the_first_day_with_a_record(client, db, ago, bars):
    db.add(Attendance(worker_id=1, day=TODAY - timedelta(days=ago), half_days=2))
    db.commit()
    assert client.get("/").text.count('<tr class="border-t border-line">') == bars


def test_the_first_day_is_not_compared_with_nothing(client, db):
    db.add(Attendance(worker_id=1, day=TODAY, half_days=2))
    db.commit()
    page = client.get("/").text
    assert "So far today" in page and "The first day on record" in page and "Yesterday:" not in page


def test_feed_is_newest_first_and_ends_at_its_limit(client, db):
    add_report(db, 1, created_at=FRIDAY - timedelta(hours=3), danger=True)
    db.add(Attendance(worker_id=2, day=TODAY, half_days=1, overtime_minutes=60, updated_at=FRIDAY - timedelta(hours=1)))
    db.add(Attendance(worker_id=3, day=TODAY, half_days=1, source="console", updated_at=FRIDAY))
    for number in range(12):
        db.add(Change(who="Manager", what=f"Old change {number}", at=FRIDAY - timedelta(days=2, minutes=-number)))
    db.commit()
    feed = trends.feed(db, Reader(db, "en-IN", ready=False), link_calls=True)
    assert [item.get("text") or item["words"].first for item in feed[:3]] == ["Half day and 1 h overtime", "Issue 1", "Old change 11"]
    assert len(feed) == trends.FEED_LENGTH
    page = client.get("/").text
    assert "1 h ago" in page and "3 h ago" in page and "2 days ago" in page


@pytest.mark.parametrize(
    ("ago", "text"),
    [(0, "Just now"), (59, "59 min ago"), (60, "1 h ago"), (19 * 60, "Yesterday"), (49 * 60, "2 days ago")],
)
def test_how_long_ago(ago, text):
    assert trends.how_long_ago(FRIDAY - timedelta(minutes=ago), FRIDAY) == text


def test_empty_site_has_a_first_step(client):
    page = client.get("/").text
    assert "No activity yet" in page and "Talk to the agent" in page and "Nothing is waiting" in page


def test_chart_has_a_table_for_every_day(client, db):
    db.add(Attendance(worker_id=1, day=TODAY, half_days=2))
    db.commit()
    assert "25 December: 1 full days, 0 half days" in client.get("/").text
