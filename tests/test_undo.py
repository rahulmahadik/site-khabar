from datetime import timedelta

import pytest
from sqlmodel import select

from app import undo
from app.models import Alert, Answer, Attendance, Change, DayTimes, PlanLine, Report, Review, Ride
from tests.conftest import FRIDAY, PASSWORD, PIN, SUPERVISOR, sign_in_as

TODAY = FRIDAY.date()
HALF = {"day": TODAY.isoformat(), "half_days": 1, "overtime_minutes": 60}


def everything(db):
    db.expire_all()
    tables = (Alert, Attendance, DayTimes, PlanLine, Report, Review, Ride)
    # That the manager has had a request on the screen stays true.
    return {table.__name__: [row.model_dump(exclude={"seen_at"}) for row in db.exec(select(table).order_by(table.id))] for table in tables}


def add_review(db, topic, fields, worker_id=1):
    draft = {"id": "held", "topic": topic, "said": ["x"], "danger": False, "fields": fields}
    db.add(Review(draft_id="held", topic=topic, draft=draft, worker_id=worker_id, phone="+910000000099", source="phone"))
    db.commit()


def add_request(db, **fields):
    db.add(Report(draft_id="r", worker_id=1, topic="material", item="Cement", routed_to="manager", said="x", compared=True, **fields))
    db.commit()


def test_a_handled_danger_comes_back(client, db):
    db.add(Alert(turn_id="1", worker_id=1, phone="+910000000001", said="Railing is broken"))
    db.commit()
    before = everything(db)
    page = client.post("/issues/alerts/1").text
    assert "Marked a danger report as handled: Railing is broken" in page and 'action="/undo"' in page
    assert "Mark as handled" not in page
    assert "Mark as handled" in client.post("/undo").text
    assert everything(db) == before
    assert db.exec(select(Change.what).order_by(Change.id.desc())).first().startswith("Undid: Marked a danger")


def test_a_closed_issue_opens_again_and_the_older_undo_is_gone(client, db):
    db.add(Alert(turn_id="1", worker_id=1, phone="+910000000001", said="Railing is broken"))
    db.add(Report(draft_id="1", worker_id=1, topic="safety", summary="Railing is broken", routed_to="manager", said="x", compared=True))
    db.commit()
    client.post("/issues/alerts/1")
    before = everything(db)
    number = db.exec(select(Report.id)).one()
    page = client.post(f"/issues/{number}", data={"status": "closed"}).text
    assert "to closed" in page and "Marked a danger report as handled" not in page
    client.post("/undo")
    assert everything(db) == before


@pytest.mark.parametrize("step", ["", "/mistake"])
def test_what_the_manager_wrote_before_stays(client, db, step):
    db.add(Report(draft_id="1", worker_id=1, topic="tools", summary="The drill is broken", routed_to="manager", said="x", compared=True))
    db.commit()
    number = db.exec(select(Report.id)).one()
    client.post(f"/answers/report/{number}", data={"decision": "question", "words": "Which drill?"})
    written = len(db.exec(select(Answer)).all())
    client.post(f"/issues/{number}{step}", data={"status": "in_progress"})
    assert client.post("/undo").status_code == 200
    db.expire_all()
    assert written == 1 and len(db.exec(select(Answer)).all()) == 1


@pytest.mark.parametrize("decision", ["approved", "refused"])
def test_a_decided_request_waits_again(client, db, decision):
    add_request(db)
    before = everything(db)
    assert decision.capitalize() in client.post("/requests/1", data={"decision": decision}).text
    client.post("/undo")
    assert everything(db) == before


@pytest.mark.parametrize("decision", ["approved", "refused"])
@pytest.mark.parametrize(
    ("topic", "fields"),
    [
        ("attendance", HALF),
        ("times", {"day": TODAY.isoformat(), "came": 480, "left": 1020}),
        ("transport", {"day": TODAY.isoformat(), "way": "to_site", "status": "missed", "said_at": None}),
        ("material", {"item": "Sand", "quantity": "2 tonnes", "summary": "x", "replaces": 1, "old": "Cement"}),
        ("cancel", {"what": "material", "replaces": 1, "old": "Cement"}),
        ("cancel", {"what": "attendance", "day": TODAY.isoformat(), "old": "full day"}),
        ("tools", {"summary": "x", "item": "Drill", "item_count": 1}),
        ("work_update", {"summary": "x", "blocked": False, "finished_plan_id": 1}),
    ],
)
def test_every_kind_of_checked_report_can_be_undone(client, db, topic, fields, decision):
    db.add(Attendance(worker_id=1, day=TODAY, half_days=2, earned_paise=80000))
    db.add(DayTimes(worker_id=1, day=TODAY, came=500))
    add_request(db)
    db.add(Report(draft_id="s", worker_id=2, topic="material", item="Cement", routed_to="manager", said="x", compared=True, same_as=1))
    add_review(db, topic, fields)
    before = everything(db)
    client.post("/review/1", data={"decision": decision})
    assert everything(db) != before
    client.post("/undo")
    assert everything(db) == before


def test_a_message_gets_its_unknown_worker_and_topic_back(client, db):
    add_review(db, "message", {"summary": "x", "summary_en": "Drill is broken"}, worker_id=None)
    before = everything(db)
    client.post("/review/1", data={"decision": "approved", "worker_id": 2, "topic": "tools"})
    client.post("/undo")
    assert everything(db) == before


def test_what_changed_since_is_left_alone(client, db):
    add_review(db, "attendance", HALF)
    client.post("/review/1", data={"decision": "approved"})
    row = db.exec(select(Attendance)).one()
    row.half_days = 2
    db.add(row)
    db.commit()
    after = everything(db)
    answer = client.post("/undo", headers={"accept": "text/html"})
    assert answer.status_code == 409 and "changed since" in answer.text
    assert everything(db) == after


def test_not_after_the_worker_was_told(client, db):
    add_request(db)
    client.post("/requests/1", data={"decision": "approved"})
    report = db.get(Report, 1)
    report.told_in_call = "call"
    db.add(report)
    db.commit()
    assert client.post("/undo").status_code == 409


def test_undo_is_short_and_works_once(client, db, monkeypatch):
    add_request(db)
    client.post("/requests/1", data={"decision": "approved"})
    now = undo.monotonic()
    monkeypatch.setattr(undo, "monotonic", lambda: now + undo.SHOWN_FOR)
    assert 'action="/undo"' not in client.get("/requests").text
    monkeypatch.setattr(undo, "monotonic", lambda: now + undo.ACCEPTED_FOR + 1)
    assert client.post("/undo").status_code == 409
    monkeypatch.setattr(undo, "monotonic", lambda: now)
    assert client.post("/undo").status_code == 200
    assert client.post("/undo").status_code == 409


def test_only_the_person_who_did_it_can_undo(client, db):
    add_request(db)
    client.post("/requests/1", data={"decision": "approved"})
    for password, status in [(SUPERVISOR, 409), (PIN, 403)]:
        sign_in_as(client, password)
        assert client.post("/undo").status_code == status
        assert 'action="/undo"' not in client.get("/requests").text
    sign_in_as(client, PASSWORD)
    assert client.post("/undo").status_code == 200


def test_a_day_later_is_kept_as_it_was(client, db):
    db.add(Attendance(worker_id=1, day=TODAY - timedelta(days=1), half_days=2, updated_at=FRIDAY - timedelta(days=1)))
    add_review(db, "attendance", HALF | {"day": (TODAY - timedelta(days=1)).isoformat()})
    before = everything(db)
    client.post("/review/1", data={"decision": "approved"})
    client.post("/undo")
    assert everything(db) == before
