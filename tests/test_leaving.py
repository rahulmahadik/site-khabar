import json

from sqlmodel import Session, SQLModel, select

from app.models import Attendance, EmergencyCall, PlanLine, Report, Review, Site, Worker
from app.sample_week import fill
from tests.conftest import FRIDAY, PIN, SUPERVISOR

FULL = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}


def test_someone_who_left_is_not_counted_planned_or_called(client, db):
    page = client.post("/workers/1/left").text
    assert "Left 25 Dec 2026" in page and "They came back" in page
    assert "0 of 7" in client.get("/").text
    assert "Ramesh" not in client.get("/workers").text and "Ramesh" in client.get("/workers?show=left").text
    assert "Ramesh" not in client.get("/plan").text and "Ramesh" not in client.get("/voice").text
    assert db.exec(select(PlanLine).where(PlanLine.worker_id == 1)).first() is None
    client.post("/emergency", data={"text": "Gas leak", "language": "en-IN"})
    called = db.exec(select(EmergencyCall.worker_id)).all()
    assert len(called) == 7 and 1 not in called


def test_history_and_money_stay_until_they_come_back(client, db):
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, earned_paise=80_000))
    db.commit()
    client.post("/workers/1/left")
    assert "Ramesh" in client.get("/wages").text and "Ramesh" in client.get("/attendance").text
    client.post("/workers/1/left", data={"back": "true"})
    assert "Ramesh" in client.get("/workers").text


def test_work_reported_after_leaving_waits_for_a_check(client, call, db):
    client.post("/workers/1/left")
    phone = call()
    phone.speak("पूरा दिन", FULL, topic="attendance")
    phone.yes()
    assert db.exec(select(Attendance)).all() == [] and len(db.exec(select(Review)).all()) == 1
    assert "Has left the site" in client.get("/review").text


def test_removing_details_leaves_no_trace_of_the_person(client, call, db):
    fill(db, FRIDAY)
    client.post("/workers/1", data={
        "name": "Ramesh Yadav", "language": "hi-IN", "daily_wage": "800", "overtime_hour": "120", "verified": "true",
    })  # fmt: skip
    phone = call.by_id(1)
    phone.speak("मुझे बुखार है", {"summary": "बुखार है", "summary_en": "Has a fever", "blocked": True, "finished_task": False}, topic="work_update")
    phone.yes()
    owed = client.get("/wages/1").text.count("₹")
    assert client.post("/workers/1/erase").status_code == 409
    client.post("/workers/1/left")
    page = client.post("/workers/1/erase").text
    assert "Removed worker" in page and client.get("/wages/1").text.count("₹") == owed
    db.expire_all()
    everything = json.dumps(
        [list(row) for table in SQLModel.metadata.sorted_tables for row in db.connection().execute(select(table))],
        default=str, ensure_ascii=False,
    )  # fmt: skip
    for trace in ("Ramesh", "+910000000001", "बुखार", "fever"):
        assert trace not in everything, trace
    assert db.get(Worker, 1).number == 101 and db.exec(select(Attendance).where(Attendance.worker_id == 1)).all()
    assert db.exec(select(Report).where(Report.worker_id == 2)).first().summary_en == "To send home"
    for path in ("/", "/issues", "/calls", "/changes", "/print/week", "/workers?show=left", "/search?q=Removed"):
        assert client.get(path).status_code == 200


def test_only_the_manager_may_do_this(visitor):
    for password in (SUPERVISOR, PIN):
        visitor.post("/login", data={"password": password})
        assert visitor.post("/workers/1/left").status_code == 403
        assert visitor.post("/workers/1/erase").status_code == 403


def test_moving_to_another_site_takes_the_record_along(client, db, engine):
    db.add(Site(name="Peepal House"))
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, earned_paise=80_000))
    common = {"topic": "safety", "routed_to": "manager", "said": "x", "summary_en": "Loose railing"}
    db.add(Report(draft_id="a", worker_id=1, **common))
    db.flush()
    db.add(Report(draft_id="b", worker_id=2, same_as=1, **common))
    db.commit()
    with Session(engine) as anywhere:
        anywhere.add(Worker(name="Asha", phone="+15550100001", site_id=2, number=101))
        anywhere.commit()
    assert "Ramesh" not in client.post("/workers/1/move", data={"site_id": 2}).text
    assert "Sunita" in client.get("/issues").text and "Ramesh" not in client.get("/issues").text
    assert "Moved Ramesh Yadav, ID 101 to Peepal House" in client.get("/changes").text
    client.post("/site", data={"site_id": 2})
    assert "Ramesh Yadav" in client.get("/wages").text and "Loose railing" in client.get("/issues").text
    assert "Ramesh Yadav, ID 102 moved here from" in client.get("/changes").text
    with Session(engine) as anywhere:
        assert anywhere.exec(select(PlanLine).where(PlanLine.worker_id == 1)).first() is None
    client.post("/workers/1/move", data={"site_id": 1})
    client.post("/site", data={"site_id": 1})
    assert "Ramesh Yadav" in client.get("/workers").text


def test_moving_needs_a_real_other_site_and_a_manager(client):
    assert "Move to another site" not in client.get("/workers/1").text
    assert client.post("/workers/1/move", data={"site_id": 1}).status_code == 404
    assert client.post("/workers/1/move", data={"site_id": 9}).status_code == 404
    client.post("/logout")
    client.post("/login", data={"password": SUPERVISOR})
    assert client.post("/workers/1/move", data={"site_id": 2}).status_code == 403
