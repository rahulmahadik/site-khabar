import csv
import io
from datetime import date

import pytest

from app import wages
from app.models import Attendance, Payment


@pytest.fixture
def money(db):
    for day, half_days, overtime, earned in [
        (date(2026, 11, 30), 2, 0, 80_000), (date(2026, 12, 1), 2, 90, 98_000), (date(2026, 12, 31), 1, 0, 40_000),
        (date(2027, 1, 1), 2, 0, 80_000),
    ]:  # fmt: skip
        db.add(Attendance(worker_id=1, day=day, half_days=half_days, overtime_minutes=overtime, earned_paise=earned))
    for day, amount in [(date(2026, 11, 30), 30_000), (date(2026, 12, 10), 50_000), (date(2027, 1, 5), 1_000)]:
        db.add(Payment(worker_id=1, day=day, amount_paise=amount))
    db.add(Payment(worker_id=2, day=date(2026, 12, 2), amount_paise=20_000))
    db.commit()


def test_month_carries_what_was_owed_before(db, money):
    [line] = wages.wage_lines(db, date(2026, 12, 1), worker_id=1)
    assert (line["full"], line["half"], line["overtime"]) == (1, 1, 90)
    assert (line["opening"], line["earned"], line["paid"]) == (50_000, 138_000, 50_000)
    assert line["closing"] == 138_000


def test_one_month_ends_where_the_next_begins(db, money):
    november, december, january = (
        {line["worker"].id: line for line in wages.wage_lines(db, month)}
        for month in (date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1))
    )
    for worker_id in (1, 2, 3):
        assert november[worker_id]["closing"] == december[worker_id]["opening"]
        assert december[worker_id]["closing"] == january[worker_id]["opening"]
    assert december[2]["closing"] == -20_000


def test_wage_sheet_and_csv_agree(client, money):
    page = client.get("/wages?month=2026-12").text
    assert "December 2026" in page and "₹1,380" in page and "-₹200" in page
    text = client.get("/wages/export.csv?month=2026-12").text.removeprefix("\ufeff")
    rows = {row[0]: row for row in csv.reader(io.StringIO(text))}
    assert rows["Ramesh Yadav"][1] == "101" and rows["Ramesh Yadav"][3:] == ["1", "1", "1.5", "500.0", "1380.0", "500.0", "1380.0"]


def test_payslip_lists_the_days_and_payments_of_the_month(client, money):
    page = client.get("/wages/1?month=2026-12").text
    assert "Tue, 01" in page and "Thu, 31" in page and "Mon, 30" not in page and "Fri, 01" not in page
    assert "10 Dec" in page and "Neem Tower" in page
    assert client.get("/wages/999").status_code == 404


def test_months_are_checked(client):
    assert "December 2026" in client.get("/wages?month=2027-05").text
    for month in ("2026-13", "december", "2026-1"):
        assert client.get(f"/wages?month={month}").status_code == 422
