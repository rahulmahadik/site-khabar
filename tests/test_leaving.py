import json

import pytest
from sqlmodel import Session, SQLModel, select

from app.models import Alert, Attendance, Change, Emergency, EmergencyCall, PlanLine, Report, Review, Site, Translation, Worker
from app.sample_week import fill
from tests.conftest import FRIDAY, OTHER_PHONE, PIN, SUPERVISOR, sign_in_as
from tests.test_callers import danger  # noqa: F401
from tests.test_corrections import SIXTH, WALL, save
from tests.test_worker_line import TOOLS

FULL = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}


def everything(db):
    db.expire_all()
    return json.dumps(
        [list(row) for table in SQLModel.metadata.sorted_tables for row in db.connection().execute(select(table))],
        default=str, ensure_ascii=False,
    )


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
    })
    phone = call.by_id(1)
    phone.speak("मुझे बुखार है", {"summary": "बुखार है", "summary_en": "Has a fever", "blocked": True, "finished_task": False}, topic="work_update")
    phone.yes()
    owed = client.get("/wages/1").text.count("₹")
    assert client.post("/workers/1/erase").status_code == 409
    client.post("/workers/1/left")
    page = client.post("/workers/1/erase").text
    assert "Removed worker" in page and client.get("/wages/1").text.count("₹") == owed
    kept = everything(db)
    for trace in ("Ramesh", "+910000000001", "बुखार", "fever"):
        assert trace not in kept, trace
    assert db.get(Worker, 1).number == 1001 and db.exec(select(Attendance).where(Attendance.worker_id == 1)).all()
    assert db.exec(select(Report).where(Report.worker_id == 2)).first().summary_en == "I want to send it home"
    for path in ("/", "/issues", "/calls", "/changes", "/print/week", "/workers?show=left", "/search?q=Removed"):
        assert client.get(path).status_code == 200


def erase(client, worker_id=1):
    assert client.post(f"/workers/{worker_id}/left").status_code == 200
    assert client.post(f"/workers/{worker_id}/erase").status_code == 200


def test_their_words_go_from_dangers_the_roll_call_and_the_change_log(client, call, db, tool, yes, danger):  # noqa: F811
    save(call(), WALL, "work_update")
    phone = call()
    phone.speak("पाँचवीं नहीं, छठी मंज़िल", SIXTH, topic="correction", work_update=0.7)
    phone.yes()
    save(call(), TOOLS, "tools")
    phone = call()
    phone.speak("रेलिंग टूटी है", danger=0.9)
    phone.yes()
    handled = db.exec(select(Alert)).one().id
    danger("Wire is open", interaction="t")
    yes(tool("identity", phone=OTHER_PHONE, interaction="t", employee_id="1001"), phone=OTHER_PHONE, interaction="t")
    db.add(Emergency(id="e", site_id=1, text="Gas leak", texts={}))
    db.flush()
    db.add(EmergencyCall(emergency_id="e", worker_id=1, language="hi-IN", status="answered", answer="needs_help", said="मेरा पैर फँसा है", floor="Second floor"))
    db.add(Translation(said="मेरा पैर फँसा है", language="en-IN", text="My leg is trapped"))
    db.commit()
    client.post(f"/issues/alerts/{handled}", data={"decision": "handled"})
    traces = ("floor is stuck", "हेलमेट", "रेलिंग", "Wire is open", OTHER_PHONE, "फँसा", "trapped", "Second floor")
    before = everything(db)
    assert all(trace in before for trace in traces) and "Marked a danger report as handled: " in before
    erase(client)
    after = everything(db)
    assert [trace for trace in traces if trace in after] == []
    assert "Marked a danger report as handled: Removed worker" in after
    assert "Changed for Removed worker, ID 1001: …. Now: …" in after


@pytest.mark.parametrize(
    ("line", "kept"),
    [
        ("Changed for {}: The wall is stuck. Now: The lift is stuck", "Changed for {}: …. Now: …"),
        ("Cancelled for {}: The wall is stuck", "Cancelled for {}: …"),
        ("Undid: Approved a report for {}: The wall is stuck", "Undid: Approved a report for {}: …"),
        ("Asked {}: The wall is stuck. Which wall?", "Asked {}: …"),
        ("Changed for {}: ₹2,000 advance. Now: ₹1,000 advance", ""),
        ("Refused a report for {}: Leave, 26 Dec to 28 Dec", ""),
        ("Approved a report for {}: Full day on 25 Dec, 2 h 30 min overtime", ""),
        ("Paid {}: ₹2,000 advance", ""),
    ],
)
def test_days_and_money_stay_in_the_change_log(client, db, line, kept):
    sunita = line.format("Sunita Devi, ID 1002")
    db.add_all([Change(who="Manager", what=line.format("Ramesh Yadav, ID 1001")), Change(who="Manager", what=sunita)])
    db.commit()
    erase(client)
    db.expire_all()
    lines = db.exec(select(Change.what)).all()
    assert (kept or line).format("Removed worker, ID 1001") in lines and sunita in lines


def test_the_words_of_someone_else_stay_with_their_danger(client, db):
    others = "Confirmed a danger: The wire is open on the roof"
    db.add(Alert(turn_id="a", worker_id=1, phone="", said="The wire is open"))
    db.add_all(Change(who="Manager", what=what) for what in (others, "Closed a danger as not real: The wire is open / Come. Reason: Seen"))
    db.commit()
    erase(client)
    db.expire_all()
    lines = db.exec(select(Change.what)).all()
    assert others in lines and "Closed a danger as not real: Removed worker / Come. Reason: Seen" in lines


def test_after_a_move_nothing_stays_in_the_log_of_the_old_site(client, db, engine):
    db.add(Site(name="Peepal House"))
    db.add(Alert(turn_id="a", worker_id=1, phone="", said="Fire near the wall"))
    db.add(Change(who="Manager", what="Marked a danger report as handled: Fire near the wall"))
    db.add(Change(who="By voice", what="Cancelled for Ramesh Yadav, ID 1001: The wall is stuck"))
    db.commit()
    client.post("/workers/1/move", data={"site_id": 2})
    client.post("/site", data={"site_id": 2})
    erase(client)
    with Session(engine) as anywhere:
        lines = [(change.site_id, change.what) for change in anywhere.exec(select(Change))]
    assert "Ramesh" not in str(lines) and "wall" not in str(lines)
    assert (1, "Moved Removed worker, ID 1001 to Peepal House") in lines and lines[-1] == (2, "Removed the details of worker ID 1001")


def test_someone_with_the_same_name_on_another_site_keeps_their_log(client, db, engine):
    db.add(Site(name="Peepal House"))
    db.commit()
    with Session(engine) as anywhere:
        anywhere.add(Worker(name="Ramesh Yadav", phone="+15550100001", site_id=2, number=1001))
        anywhere.add(Change(site_id=2, who="Manager", what="Added worker Ramesh Yadav, ID 1001"))
        anywhere.add(Change(site_id=1, who="Manager", what="Added worker Ramesh Yadav, ID 1001"))
        anywhere.commit()
    erase(client)
    with Session(engine) as anywhere:
        lines = [(change.site_id, change.what) for change in anywhere.exec(select(Change))]
    assert (2, "Added worker Ramesh Yadav, ID 1001") in lines and (1, "Added worker Removed worker, ID 1001") in lines


def test_only_the_manager_may_do_this(visitor):
    for password in (SUPERVISOR, PIN):
        sign_in_as(visitor, password)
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
        anywhere.add(Worker(name="Asha", phone="+15550100001", site_id=2, number=1001))
        anywhere.commit()
    assert "Ramesh" not in client.post("/workers/1/move", data={"site_id": 2}).text
    assert "Sunita" in client.get("/issues").text and "Ramesh" not in client.get("/issues").text
    assert "Moved Ramesh Yadav, ID 1001 to Peepal House" in client.get("/changes").text
    client.post("/site", data={"site_id": 2})
    assert "Ramesh Yadav" in client.get("/wages").text and "Loose railing" in client.get("/issues").text
    assert "Ramesh Yadav, ID 1002 moved here from" in client.get("/changes").text
    with Session(engine) as anywhere:
        assert anywhere.exec(select(PlanLine).where(PlanLine.worker_id == 1)).first() is None
    client.post("/workers/1/move", data={"site_id": 1})
    client.post("/site", data={"site_id": 1})
    assert "Ramesh Yadav" in client.get("/workers").text


def test_moving_needs_a_real_other_site_and_a_manager(client):
    assert "Move to another site" not in client.get("/workers/1").text
    assert client.post("/workers/1/move", data={"site_id": 1}).status_code == 404
    assert client.post("/workers/1/move", data={"site_id": 9}).status_code == 404
    sign_in_as(client, SUPERVISOR)
    assert client.post("/workers/1/move", data={"site_id": 2}).status_code == 403
