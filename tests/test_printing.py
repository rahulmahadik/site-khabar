from datetime import timedelta

from sqlmodel import select

from app.models import Alert, Attendance, Payment, Report
from tests.conftest import FRIDAY

MONDAY = FRIDAY.date() - timedelta(days=4)


def test_week_counts_only_that_week(client, db):
    for ago, earned in [(0, 80_000), (4, 40_000), (5, 99_999)]:
        day = FRIDAY.date() - timedelta(days=ago)
        db.add(Attendance(worker_id=1, day=day, half_days=2, overtime_minutes=30, earned_paise=earned))
    db.add(Payment(worker_id=1, day=MONDAY, amount_paise=10_000))
    db.add(Payment(worker_id=1, day=MONDAY - timedelta(days=1), amount_paise=77_700))
    base = {"worker_id": 1, "topic": "safety", "routed_to": "manager", "said": "x"}
    db.add(Report(**base, draft_id="1", summary_en="New issue", created_at=FRIDAY))
    old = FRIDAY - timedelta(days=20)
    db.add(Report(**base, draft_id="2", summary_en="Old issue", created_at=old, status="closed", decided_at=FRIDAY))
    db.add(Report(**base, draft_id="3", summary_en="Older issue", created_at=old))
    db.commit()
    page = client.get("/print/week").text
    assert "21 Dec to 27 Dec 2026" in page and "₹1,200" in page and "₹100<" in page and "₹777" not in page
    assert "1 new this week, 1 closed this week, 2 open now" in page
    assert "New issue" in page and "Old issue" not in page
    assert "₹999.99" in client.get("/print/week?day=2026-12-20").text


def test_incident_has_its_timeline(client, db, call):
    phone = call()
    phone.speak("रेलिंग टूटी है", danger=0.99)
    phone.yes()
    report = db.exec(select(Report)).one()
    page = client.get(f"/print/incident/{report.id}").text
    assert "रेलिंग टूटी है" in page and "Shown on screen" in page
    assert "Marked as handled" not in page
    client.post(f"/issues/alerts/{db.exec(select(Alert)).one().id}")
    assert "Marked as handled" in client.get(f"/print/incident/{report.id}").text


def test_each_incident_has_the_times_of_its_own_danger(client, db, call):
    phone = call()
    for said in ("रेलिंग टूटी है", "बेसमेंट में आग लगी है"):
        phone.speak(said, danger=0.99)
        phone.yes()
        if said.startswith("रेलिंग"):
            client.post("/issues/alerts/1")
    first, second = db.exec(select(Report).order_by(Report.id)).all()
    assert "Marked as handled" in client.get(f"/print/incident/{first.id}").text
    page = client.get(f"/print/incident/{second.id}").text
    assert "बेसमेंट में आग लगी है" in page and "Shown on screen" in page and "Marked as handled" not in page


def test_only_safety_reports_are_incidents(client, db):
    db.add(Report(draft_id="1", worker_id=1, topic="tools", routed_to="manager", said="x"))
    db.commit()
    assert client.get("/print/incident/1").status_code == 404
