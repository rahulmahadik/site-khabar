from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, select

from app.db import make_engine
from app.languages import say
from app.models import Alert, Attendance, Call, Change, Report, Review, Worker
from app.watch import look
from tests.conftest import BEARER, FRIDAY, OTHER_PHONE, PIN, RAMESH, sign_in_as
from tests.test_tools import rows

HALF = {"day": "2026-12-25", "half_days": 1, "overtime_minutes": 0}


@pytest.fixture
def danger(client):
    def tell(summary="Wire is open", phone=OTHER_PHONE, interaction="stranger"):
        body = {"interaction_id": interaction, "phone": phone, "summary": summary, "danger": "true"}
        response = client.post("/tools/safety", json=body, headers=BEARER)
        assert response.status_code == 200, response.text
        return response.json()["say"]

    return tell


@pytest.fixture
def ratan(db):
    db.add(Worker(name="Ratan", phone=OTHER_PHONE))
    db.commit()
    return db.exec(select(Worker).where(Worker.name == "Ratan")).one().id


def confirm(client, alert, **form):
    return client.post(f"/review/dangers/{alert.id}", data=form)


def held(db, worker_id):
    draft = {"id": "h", "topic": "attendance", "said": ["x"], "danger": False, "fields": HALF}
    db.add(Review(draft_id="h", topic="attendance", draft=draft, worker_id=worker_id, phone=OTHER_PHONE, source="phone"))
    db.commit()


def test_a_danger_from_an_unknown_phone_waits_without_an_alarm(client, danger, phones, db):
    assert danger().startswith(say("hi-IN", "danger_to_check"))
    [alert] = rows(db, Alert)
    assert alert.state == "to_confirm" and phones.calls == [] and rows(db, Report) == []
    look(client.app.state, 0)
    assert phones.calls == []
    assert "data-danger=" not in client.get("/live").text
    today = client.get("/").text
    assert "1 danger report to confirm" in today and "Danger reports" not in today
    page = client.get("/review").text
    assert "Danger to confirm" in page and "Wire is open" in page and "Unknown caller, please confirm" in page
    assert OTHER_PHONE not in page


def test_a_danger_from_someone_waiting_for_approval_waits_too(client, danger, ratan, phones, db):
    danger()
    assert rows(db, Alert)[0].state == "to_confirm" and phones.calls == []
    page = client.get("/review").text
    assert "Ratan" in page and "waiting for approval" in page


def test_an_approved_worker_on_their_own_phone_starts_the_alarm_with_a_yes(client, danger, phones, db, tell):
    assert "अभी मैनेजर को अलर्ट भेज दूँ?" in danger(phone=RAMESH)
    assert rows(db, Alert)[0].state == "asking" and phones.calls == []
    assert tell("हाँ", interaction="stranger")["say"].startswith(say("hi-IN", "danger"))
    assert rows(db, Alert)[0].state == "live" and len(phones.calls) == 1
    assert "please confirm" not in client.get("/").text


def test_an_id_given_on_another_phone_starts_it_with_a_label(client, tool, danger, phones, db, yes):
    danger(interaction="t")
    who = tool("identity", phone=OTHER_PHONE, interaction="t", employee_id="1001")
    assert rows(db, Alert)[0].state == "asking" and phones.calls == []
    yes(who, phone=OTHER_PHONE, interaction="t")
    [alert] = rows(db, Alert)
    assert (alert.state, alert.claimed_by, alert.worker_id) == ("live", 1, None)
    for page in ("/", "/live"):
        text = client.get(page).text
        assert "Ramesh Yadav, ID 1001" in text and "from another phone, please confirm" in text


def test_the_id_of_someone_not_approved_does_not_start_it(tool, danger, db, yes):
    db.add(Worker(name="Asha", phone="+15550100001", site_id=1, number=1050))
    db.commit()
    danger(interaction="t")
    who = tool("identity", phone=OTHER_PHONE, interaction="t", employee_id="1050")
    yes(who, phone=OTHER_PHONE, interaction="t")
    assert rows(db, Alert)[0].state == "to_confirm"


def test_confirming_makes_it_a_real_danger(client, danger, phones, db):
    danger()
    page = confirm(client, rows(db, Alert)[0], decision="real")
    assert page.status_code == 200 and "Unknown caller" in page.text and "confirmed by" in page.text
    [alert], [report] = rows(db, Alert), rows(db, Report)
    assert alert.state == "live" and alert.decided_by and alert.handled_at is None and len(phones.calls) == 1
    assert (report.topic, report.danger, report.worker_id, report.from_outside) == ("safety", True, None, "Unknown caller")
    assert 'data-danger="0"' not in client.get("/live").text
    for path in ("/issues", f"/print/incident/{report.id}", "/search/results?q=wire", "/print/week", "/issues/export.csv", "/"):
        assert client.get(path).status_code == 200, path
    assert "Unknown caller" in client.get("/issues").text
    assert rows(db, Change)[-1].what.startswith("Confirmed a danger")


def test_an_old_danger_still_rings_when_it_is_confirmed(client, danger, phones, db):
    danger()
    [alert] = rows(db, Alert)
    alert.created_at -= timedelta(hours=5)
    db.add(alert)
    db.commit()
    confirm(client, alert, decision="real")
    assert len(phones.calls) == 1


def test_not_real_needs_a_reason_and_closes_it(client, danger, phones, db):
    danger()
    [alert] = rows(db, Alert)
    assert confirm(client, alert, decision="not_real", reason="  ").status_code == 422
    assert "Reason: A drill" in confirm(client, alert, decision="not_real", reason="A drill").text
    [alert] = rows(db, Alert)
    assert (alert.state, alert.reason) == ("not_real", "A drill")
    assert phones.calls == [] and rows(db, Report) == []
    assert "Danger to confirm" not in client.get("/review").text


@pytest.mark.parametrize("form", [{"decision": "real"}, {"decision": "not_real", "reason": "A drill"}])
def test_the_decision_can_be_undone_and_is_made_once(client, danger, phones, db, form):
    phones.ready = False
    danger()
    [alert] = rows(db, Alert)
    confirm(client, alert, **form)
    confirm(client, alert, decision="real")
    assert len(rows(db, Report)) == (form["decision"] == "real")
    client.post("/undo")
    [alert] = rows(db, Alert)
    assert (alert.state, alert.handled_at, alert.reason) == ("to_confirm", None, "") and rows(db, Report) == []


def test_many_reports_from_one_number_are_one_item(client, danger, phones, db):
    for number in range(7):
        danger(f"Wire {number} is open", interaction=f"call {number}")
    danger("Fire near the gate", phone="+15550107778", interaction="other")
    page = client.get("/review").text
    assert page.count('value="real"') == 2 and "told 7 times" in page and "and 2 more" in page
    assert "2 danger reports to confirm" in client.get("/").text
    confirm(client, rows(db, Alert)[0], decision="real")
    assert sorted(alert.state for alert in rows(db, Alert)) == ["joined"] * 6 + ["live", "to_confirm"]
    assert len(rows(db, Report)) == 1 and len(phones.calls) == 1
    assert "Wire 0 is open / Wire 1 is open" in rows(db, Report)[0].said


def test_a_guest_cannot_decide(client, danger, db):
    danger()
    [alert] = rows(db, Alert)
    sign_in_as(client, PIN)
    assert confirm(client, alert, decision="real").status_code == 403
    assert "Confirm danger" not in client.get("/review").text


def test_what_a_new_worker_told_counts_only_after_approval(client, ratan, db):
    held(db, ratan)
    page = client.get("/review").text
    assert "Waiting for approval as a worker" in page and "Approve the worker first" in page
    assert client.post("/review/1", data={"decision": "approved"}).status_code == 409
    assert rows(db, Attendance) == []
    assert "Edit" in client.post(f"/workers/{ratan}/approve").text
    worker = db.get(Worker, ratan, populate_existing=True)
    assert worker.verified and worker.number and worker.site_id == 1
    client.post("/review/1", data={"decision": "approved"})
    assert len(rows(db, Attendance)) == 1


def test_refusing_a_new_worker_takes_them_off_the_list(client, ratan, danger, db):
    danger()
    held(db, ratan)
    client.post(f"/workers/{ratan}/refuse")
    assert db.get(Worker, ratan, populate_existing=True) is None
    assert [review.status for review in rows(db, Review)] == ["refused"]
    assert [(alert.state, alert.worker_id) for alert in rows(db, Alert)] == [("to_confirm", None)]
    assert "Danger to confirm" in client.get("/review").text


@pytest.mark.parametrize("named", ["speaks_for", "about_id", "reported_by"])
def test_a_new_worker_named_by_someone_else_can_be_refused(client, ratan, db, named):
    db.add({
        "speaks_for": Call(id="c", phone=RAMESH, worker_id=1, speaks_for=ratan),
        "about_id": Alert(turn_id="a", phone=RAMESH, worker_id=1, about_id=ratan, said="Wire is open"),
        "reported_by": Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, reported_by=ratan),
    }[named])
    db.commit()
    assert client.post(f"/workers/{ratan}/refuse", follow_redirects=False).status_code == 303
    worker = db.get(Worker, ratan, populate_existing=True)
    # A person whose report counts stays on record with their name.
    assert worker.left_on == FRIDAY.date() if named == "reported_by" else worker is None


def test_an_approved_worker_cannot_be_refused(client, db):
    client.post("/workers/1/refuse")
    assert db.get(Worker, 1, populate_existing=True).verified


def test_only_the_manager_approves(client, ratan):
    sign_in_as(client, PIN)
    assert client.post(f"/workers/{ratan}/approve").status_code == 403


def test_an_older_database_can_hold_a_report_from_outside(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    make_engine(url).dispose()
    engine = create_engine(url)
    with engine.begin() as connection:
        made = connection.exec_driver_sql("SELECT sql FROM sqlite_master WHERE name = 'report'").scalar()
        connection.exec_driver_sql("DROP TABLE report")
        connection.exec_driver_sql(made.replace("worker_id INTEGER", "worker_id INTEGER NOT NULL", 1))
        columns = "draft_id, worker_id, topic, routed_to, status, said, summary, danger"
        holes = [row for row in connection.exec_driver_sql("PRAGMA table_info(report)") if row[3] and row[1] not in columns.split(", ") and row[1] != "id"]
        names = ", ".join([columns, *[row[1] for row in holes]])
        values = ["'a', 1, 'safety', 'manager', 'open', 'x', 'x', 1", *["'2026-12-25 10:00:00'" if "DATE" in row[2] else "0" if row[2] in ("INTEGER", "BOOLEAN") else "''" for row in holes]]
        connection.exec_driver_sql(f"INSERT INTO report ({names}) VALUES ({', '.join(values)})")
    engine.dispose()
    with Session(make_engine(url)) as session:
        session.add(Report(draft_id="b", topic="safety", routed_to="manager", said="y", from_outside="Unknown caller"))
        session.commit()
        assert [(row.draft_id, row.worker_id) for row in session.exec(select(Report))] == [("a", 1), ("b", None)]
