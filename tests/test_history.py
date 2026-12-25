from datetime import timedelta

from app import history
from app.models import Attendance, Call, Payment, Report, Turn, Worker
from app.reading import Reader
from tests.conftest import FRIDAY

TODAY = FRIDAY.date()


def fill(db):
    db.add(Attendance(worker_id=1, day=TODAY, half_days=1, overtime_minutes=60, earned_paise=52_000))
    db.add(Attendance(worker_id=2, day=TODAY, half_days=2))
    db.add(Payment(worker_id=1, day=TODAY - timedelta(days=2), amount_paise=30_000))
    asked = {"worker_id": 1, "routed_to": "manager", "said": "x"}
    db.add(Report(**asked, draft_id="1", topic="advance", amount_paise=50_000, status="refused", created_at=FRIDAY - timedelta(days=1)))
    db.add(Report(**asked, draft_id="2", topic="safety", danger=True, summary_en="Broken railing", created_at=FRIDAY - timedelta(days=3)))
    db.add(Report(**asked, draft_id="3", topic="work_update", status="noted", summary_en="Wall done", created_at=FRIDAY - timedelta(days=4)))
    db.commit()


def test_history_has_only_this_worker_newest_first(client, db):
    fill(db)
    items = history.history(db, Reader(db, "en-IN", ready=False), db.get(Worker, 1), "all")
    assert [item["title"] for item in items] == ["Half day", "₹500 advance", "Paid", "Safety", "Work"]
    assert [item.get("status", ("",))[0] for item in items] == ["", "Refused", "", "Danger", "Progress"]


def test_history_filter(client, db):
    fill(db)
    page = client.get("/workers/1?kind=money").text
    assert "₹300" in page and "Broken railing" not in page
    assert "Broken railing" in client.get("/workers/1?kind=reports").text
    assert client.get("/workers/1?kind=other").status_code == 422


def test_long_history_has_pages(client, db):
    for ago in range(30):
        db.add(Payment(worker_id=1, day=TODAY - timedelta(days=ago), amount_paise=100 * (ago + 1)))
    db.commit()
    first, second = client.get("/workers/1").text, client.get("/workers/1?page=2").text
    assert "Older" in first and "₹30<" not in first
    assert "₹30<" in second and "Newer" in second and "Older" not in second


def test_last_four_weeks(client, db):
    fill(db)
    page = client.get("/workers/1").text
    assert "25 December: Half day" in page and "28 November: Not marked" in page
    assert "27 November" not in page


def test_a_turn_without_an_answer_leaves_no_empty_line(client, db):
    db.add(Call(id="quiet", phone="+910000000001", worker_id=1, language="hi-IN"))
    db.add(Turn(id="quiet-1", call_id="quiet", said="मुझे छुट्टी चाहिए", done=True))
    db.commit()
    assert client.get("/calls/quiet").text.count('class="bubble') == 1
