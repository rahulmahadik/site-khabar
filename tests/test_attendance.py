import csv
import io
from datetime import date

import pytest
from sqlmodel import select

from app.models import Attendance, Report, Site, Worker
from tests.conftest import PIN, sign_in_as

FULL = {"half_days": "2", "overtime_minutes": "90"}


def rows(db):
    db.expire_all()
    return db.exec(select(Attendance)).all()


def test_manager_marks_changes_and_clears_a_day(client, db):
    page = client.post("/attendance/1?day=2026-12-24", data=FULL).text
    [row] = rows(db)
    assert (row.day, row.half_days, row.overtime_minutes) == (date(2026, 12, 24), 2, 90)
    assert row.source == "console" and "Thursday 24: Full, 1 h 30 min overtime" in page
    assert "In the console" in client.get("/attendance/1/edit?day=2026-12-24").text
    client.post("/attendance/1?day=2026-12-24", data=FULL | {"half_days": "1"})
    assert [row.half_days for row in rows(db)] == [1]
    client.post("/attendance/1?day=2026-12-24", data=FULL | {"half_days": "0"})
    assert rows(db) == []
    changes = client.get("/changes").text
    assert "Set Ramesh Yadav, ID 1001 on 24 Dec to full day, overtime 1 h 30 min" in changes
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
    assert lines[0] == [
        "Date", "Worker", "Employee ID", "Trade", "Days", "Overtime hours", "Came in", "Told by",
        "Arrived", "Left", "Minutes late", "Minutes left early", "Hours on site",
    ]
    assert lines[1] == ["2026-12-24", "'=HYPERLINK(1)", "1001", "Mason", "1.0", "1.5", "In the console", *[""] * 6]
    assert len(lines) == 3
    assert client.get("/attendance/export.csv?start=2026-12-25&end=2026-12-24").status_code == 422


def test_approved_leave_shows_on_the_register(client, db):
    db.add(
        Report(
            draft_id="1", worker_id=2, topic="leave", routed_to="manager", said="", status="approved",
            leave_from=date(2026, 12, 25), leave_to=date(2026, 12, 26),
        )
    )
    db.commit()
    assert "On leave" in client.get("/attendance").text
    assert "On leave" not in client.get("/attendance?day=2026-12-24").text
    assert "Friday 25: Leave" in client.get("/attendance?day=2026-12-24").text


def test_guests_cannot_mark(client):
    sign_in_as(client, PIN)
    assert "data-open=\"edit\"" not in client.get("/attendance").text
    assert client.get("/attendance/1/edit").status_code == 403
    assert client.post("/attendance/1", data=FULL).status_code == 403


def test_week_grid_adds_up_each_worker_and_day(client):
    for day, half_days in [("21", "2"), ("22", "1"), ("25", "2")]:
        client.post(f"/attendance/1?day=2026-12-{day}", data=FULL | {"half_days": half_days})
    client.post("/attendance/2?day=2026-12-25", data=FULL)
    page = client.get("/attendance").text
    row = page.split('id="worker-1"')[1].split("</tr>")[0]
    assert "2.5 days" in row and "4 h 30 min extra" in row
    came = page.split(">Came</th>")[1].split("</tr>")[0]
    assert [part.split("<")[0] for part in came.split('text-soft">')[1:]] == ["1", "1", "0", "0", "2", "", ""]


def test_missing_worker_cannot_be_opened(client):
    assert client.get("/attendance/999/edit").status_code == 404


def test_a_corrected_day_no_longer_names_who_told_it(client, db):
    db.add(Attendance(worker_id=1, day=date(2026, 12, 24), half_days=1, source="phone", reported_by=2))
    db.commit()
    assert "told by Sunita Devi" in client.get("/attendance/1/edit?day=2026-12-24").text
    client.post("/attendance/1?day=2026-12-24", data=FULL)
    assert "told by" not in client.get("/attendance/1/edit?day=2026-12-24").text


def test_the_export_works_after_the_one_who_told_has_moved_to_another_site(client, db):
    db.add(Attendance(worker_id=2, day=date(2026, 12, 24), half_days=2, source="phone", reported_by=1))
    db.add(Site(id=2, name="Peepal Court"))
    db.flush()
    db.get(Worker, 1).site_id = 2
    db.commit()
    response = client.get("/attendance/export.csv?start=2026-12-24&end=2026-12-24")
    assert response.status_code == 200 and "2026-12-24,Sunita Devi,1002" in response.text


def test_a_day_saved_again_as_it_was_keeps_its_pay(client, db):
    client.post("/attendance/1?day=2026-12-24", data=FULL)
    before = rows(db)[0].earned_paise
    worker = db.get(Worker, 1)
    worker.daily_wage_paise += 20_000
    db.commit()
    client.post("/attendance/1?day=2026-12-24", data=FULL)
    assert rows(db)[0].earned_paise == before
    client.post("/attendance/1?day=2026-12-24", data=FULL | {"overtime_minutes": "0"})
    assert rows(db)[0].earned_paise == worker.daily_wage_paise
