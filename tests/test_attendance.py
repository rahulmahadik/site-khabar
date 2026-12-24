import csv
import io
from datetime import date

import pytest
from sqlmodel import select

from app.models import Attendance, Report, Worker
from tests.conftest import PIN

FULL = {"half_days": "2", "overtime_minutes": "90"}


def rows(db):
    db.expire_all()
    return db.exec(select(Attendance)).all()


def test_manager_marks_changes_and_clears_a_day(client, db):
    page = client.post("/attendance/1?day=2026-12-24", data=FULL).text
    [row] = rows(db)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 24), 2, 90)
    assert row.source == "console" and "In the console" in page
    client.post("/attendance/1?day=2026-12-24", data=FULL | {"half_days": "1"})
    assert [row.half_days for row in rows(db)] == [1]
    client.post("/attendance/1?day=2026-12-24", data=FULL | {"half_days": "0"})
    assert rows(db) == []
    changes = client.get("/changes").text
    assert "Set Ramesh Yadav on 24 Dec to full day, overtime 1 h 30 min" in changes
    assert "to not marked" in changes


def test_filters_split_present_and_not_marked(client):
    client.post("/attendance/1", data=FULL)
    present = client.get("/attendance?show=present").text
    missing = client.get("/attendance?show=not_marked").text
    assert 'id="worker-1"' in present and 'id="worker-2"' not in present
    assert 'id="worker-1"' not in missing and 'id="worker-2"' in missing
    assert "Present 1" in present and "Not marked 7" in present


def test_a_future_day_becomes_today(client):
    assert "Friday, 25 December 2026" in client.get("/attendance?day=2027-01-01").text


@pytest.mark.parametrize("change", [{"half_days": "3"}, {"overtime_minutes": "961"}, {"overtime_minutes": "-1"}])
def test_impossible_marks_are_refused(client, db, change):
    assert client.post("/attendance/1", data=FULL | change).status_code == 422
    assert client.post("/attendance/999", data=FULL).status_code == 422
    assert rows(db) == []


def test_export_has_only_the_chosen_days(client, db):
    db.get(Worker, 1).name = "=HYPERLINK(1)"
    db.commit()
    for day in ("2026-12-23", "2026-12-24", "2026-12-25"):
        client.post(f"/attendance/1?day={day}", data=FULL)
    response = client.get("/attendance/export.csv?start=2026-12-24&end=2026-12-25")
    lines = list(csv.reader(io.StringIO(response.text.removeprefix("\ufeff"))))
    assert lines[0] == ["Date", "Worker", "Trade", "Days", "Overtime hours", "Reported by"]
    assert lines[1] == ["2026-12-24", "'=HYPERLINK(1)", "Mason", "1.0", "1.5", "In the console"]
    assert len(lines) == 3
    assert client.get("/attendance/export.csv?start=2026-12-25&end=2026-12-24").status_code == 422


def test_approved_leave_shows_on_the_register(client, db):
    db.add(
        Report(
            draft_id="1", worker_id=2, topic="leave", routed_to="manager", said="", status="approved",
            leave_from=date(2026, 12, 25), leave_to=date(2026, 12, 26),
        )
    )  # fmt: skip
    db.commit()
    assert "On leave" in client.get("/attendance").text
    assert "On leave" not in client.get("/attendance?day=2026-12-24").text


def test_guests_cannot_mark(client, db):
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert "<summary" not in client.get("/attendance").text
    assert client.post("/attendance/1", data=FULL).status_code == 403
