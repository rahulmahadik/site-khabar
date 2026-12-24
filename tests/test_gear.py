import pytest
from sqlmodel import select

from app.models import GearIssue, Report
from tests.conftest import PIN

HELMET = {"worker_id": "1", "item": "helmet", "count": "1"}


def rows(db):
    db.expire_all()
    return db.exec(select(GearIssue)).all()


def test_gear_goes_out_and_comes_back_once(client, db):
    page = client.post("/gear", data=HELMET).text
    [gear] = rows(db)
    assert (gear.item, gear.status) == ("Helmet", "out") and "7 without" in page
    client.post(f"/gear/{gear.id}", data={"status": "back"})
    client.post(f"/gear/{gear.id}", data={"status": "lost"})
    assert rows(db)[0].status == "back"
    assert "8 without" in client.get("/gear").text
    changes = client.get("/changes").text
    assert "Gave 1 Helmet to Ramesh Yadav, ID 101" in changes and "Returned: 1 Helmet" in changes
    assert "Helmet,1,Returned,2026-12-25" in client.get("/gear/export.csv").text


def test_giving_what_was_asked_closes_the_request(client, db):
    asked = {"worker_id": 1, "routed_to": "supervisor", "said": "x", "topic": "tools", "item": "Helmet"}
    db.add(Report(**asked, draft_id="1", item_count=2))
    db.commit()
    assert "Asked for on the line" in client.get("/gear").text
    client.post("/gear", data=HELMET | {"worker_id": "2", "report_id": "1"})
    assert db.get(Report, 1).status == "open"
    client.post("/gear", data=HELMET | {"count": "2", "report_id": "1"})
    db.expire_all()
    assert db.get(Report, 1).status == "closed"
    assert "Asked for on the line" not in client.get("/gear").text


@pytest.mark.parametrize("change", [{"worker_id": "999"}, {"worker_id": ""}, {"item": " "}, {"count": "0"}])
def test_wrong_gear_is_refused(client, db, change):
    assert client.post("/gear", data=HELMET | change).status_code == 422
    assert rows(db) == []


def test_guests_only_look(client):
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert "Give gear</button>" not in client.get("/gear").text
    assert client.post("/gear", data=HELMET).status_code == 403
