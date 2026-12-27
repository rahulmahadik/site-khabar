"""Old records go after the time the manager chose, and what still counts stays."""

from datetime import timedelta
from pathlib import Path

import pytest
from sqlmodel import select

from app.models import (
    Alert,
    Attendance,
    Call,
    CallEnd,
    Change,
    DailyReport,
    Emergency,
    Enquiry,
    Notice,
    NoticeHeard,
    Payment,
    PlanLine,
    Report,
    Review,
    Ride,
    Site,
    Translation,
    Turn,
    Visit,
    Worker,
)
from app.old_records import remove_old
from app.sites import any_site
from tests.conftest import FRIDAY
from tests.test_corrections import rows

LONG_AGO = FRIDAY - timedelta(days=200)
DECIDED = {"decided_at": LONG_AGO}
REPORT = {
    "routed_to": "manager", "said": "x", "worker_id": 1, "amount_paise": 100,
    "leave_from": LONG_AGO.date(), "leave_to": LONG_AGO.date(),
}


@pytest.fixture
def old(db):
    db.add(Call(id="old", phone="+910000000001", worker_id=1, created_at=LONG_AGO))
    db.add(Call(id="new", phone="+910000000001", worker_id=1, created_at=FRIDAY))
    db.add(Call(id="unknown", phone="+15550107777", created_at=LONG_AGO))
    db.add(Notice(id=1, text="Hi", texts={}, last_day=LONG_AGO.date()))
    db.flush()
    db.add(Turn(id="1", call_id="old", said="पुरानी बात"))
    db.add(CallEnd(call_id="old", seconds=5, ended_at=LONG_AGO))
    db.add(NoticeHeard(notice_id=1, worker_id=1, call_id="old"))
    db.add(Translation(said="पुरानी बात", language="en-IN", text="Old words"))
    for at, (topic, status, more) in enumerate(
        [
            ("safety", "closed", DECIDED), ("safety", "open", {}), ("advance", "approved", DECIDED),
            ("advance", "approved", DECIDED | {"paid_at": LONG_AGO}), ("work_update", "noted", {}), ("leave", "refused", DECIDED),
        ]
    ):
        db.add(Report(id=at + 1, draft_id=str(at), topic=topic, status=status, created_at=LONG_AGO, **REPORT, **more))
    db.add(Report(id=9, draft_id="9", topic="safety", status="closed", created_at=FRIDAY, decided_at=FRIDAY, **REPORT))
    db.add(Alert(turn_id="a", phone="", worker_id=1, said="handled", handled_at=LONG_AGO, created_at=LONG_AGO))
    db.add(Alert(turn_id="b", phone="", worker_id=1, said="not handled", created_at=LONG_AGO))
    for status in ("waiting", "approved"):
        db.add(Review(draft_id=status, topic="message", draft={}, worker_id=1, phone="", source="phone", status=status, created_at=LONG_AGO))
    day = LONG_AGO.date()
    db.add(Attendance(worker_id=1, day=day, half_days=2))
    db.add(Payment(worker_id=1, day=day, amount_paise=100))
    db.add(Ride(draft_id="r", worker_id=1, day=day, way="to_site", status="late"))
    db.add(DailyReport(id="d", day=day))
    db.commit()


def keep(client, months, name="Neem Tower"):
    form = {"name": name, "pay_day": "7", "break_minutes": "0", "keep_months": months}
    return client.post("/settings", data=form)


def test_nothing_goes_unless_the_manager_chose_a_time(engine, db, old):
    remove_old(engine, FRIDAY)
    assert len(rows(db, Call)) == 3 and len(rows(db, Report)) == 7


def test_finished_records_go_and_the_rest_stays(client, engine, db, old):
    assert keep(client, "6").status_code == 200
    remove_old(engine, FRIDAY)
    assert [call.id for call in rows(db, Call)] == ["new"]
    assert [report.id for report in rows(db, Report)] == [2, 3, 9]
    assert [alert.said for alert in rows(db, Alert)] == ["not handled"]
    assert [review.status for review in rows(db, Review)] == ["waiting"]
    for gone in (Turn, CallEnd, Translation, Ride, DailyReport, Notice):
        assert rows(db, gone) == [], gone
    assert len(rows(db, Attendance)) == len(rows(db, Payment)) == 1
    assert "Old records are now removed after 6 months" in [change.what for change in rows(db, Change)]
    for page in ("/", "/issues", "/calls", "/workers/1", "/changes"):
        assert client.get(page).status_code == 200


def test_what_goes_is_named_on_the_page_and_in_the_guides(client, engine, db, old):
    db.add(PlanLine(worker_id=1, day=LONG_AGO.date(), text="Plaster"))
    db.add(Emergency(text="Fire", texts={}, created_at=LONG_AGO))
    db.add(Enquiry(phone="+910000000001", language="hi-IN", status="closed", created_at=LONG_AGO))
    db.commit()
    named = {DailyReport: "daily reports", PlanLine: "plans", Ride: "rides", Notice: "announcements", Emergency: "emergency alerts", Enquiry: "enquiries"}
    before = {table: len(rows(db, table)) for table in named}
    keep(client, "6")
    remove_old(engine, FRIDAY)
    told = [client.get("/settings").text, *(Path("docs", f"{guide}.md").read_text("utf-8") for guide in ("privacy-and-security", "user-guide"))]
    lines = [next(line for line in text.splitlines() if "old calls" in line) for text in told]
    for gone, words in named.items():
        assert len(rows(db, gone)) == before[gone] - 1, gone
        assert all(words in line for line in lines), words
    assert not any("anything still open" in line for line in lines)


def test_a_closed_report_stays_while_one_joined_to_it_is_open(client, engine, db, old):
    second = db.get(Report, 2)
    second.same_as = 1
    db.add(second)
    db.commit()
    keep(client, "6")
    remove_old(engine, FRIDAY)
    assert {1, 2} <= {report.id for report in rows(db, Report)}


def test_an_unknown_caller_stays_while_another_site_keeps_everything(client, engine, db, old):
    db.add(Site(name="Banyan Court"))
    db.commit()
    keep(client, "3")
    remove_old(engine, FRIDAY)
    assert {call.id for call in rows(db, Call)} == {"new", "unknown"}


def test_only_the_offered_times_can_be_chosen(client, db):
    assert keep(client, "1").status_code == 422
    assert db.exec(select(Site)).one().keep_months == 0


def test_whoever_told_the_same_and_moved_does_not_stop_the_removal(client, engine, db, old):
    db.add(Site(id=2, name="Peepal House"))
    db.commit()
    db.add(Worker(id=30, name="Asha", phone="+910000000030", site_id=2, number=3001))
    db.commit()
    db.add(Alert(turn_id="c", phone="", worker_id=30, said="told again", same_as=1, created_at=FRIDAY))
    db.commit()
    keep(client, "6")
    remove_old(engine, FRIDAY)
    any_site(db)
    assert ("told again", None) in [(alert.said, alert.same_as) for alert in rows(db, Alert)]


def test_an_open_entry_and_an_open_danger_outlive_what_they_were_joined_to(client, engine, db, old):
    db.add(Visit(draft_id="v", site_id=1, name="Ravi", said="x", summary="x", report_id=1, created_at=LONG_AGO))
    db.add(Alert(turn_id="c", phone="", worker_id=1, said="told again", same_as=1, created_at=FRIDAY))
    db.commit()
    keep(client, "6")
    remove_old(engine, FRIDAY)
    assert 1 not in {report.id for report in rows(db, Report)}
    assert [(visit.status, visit.report_id) for visit in rows(db, Visit)] == [("open", None)]
    assert [(alert.said, alert.same_as) for alert in rows(db, Alert)] == [("not handled", None), ("told again", None)]
