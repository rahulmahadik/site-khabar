import pytest
from sqlmodel import select

from app.models import Payment, Report
from tests.conftest import PIN, SECRET

BEARER = {"Authorization": f"Bearer {SECRET}"}


@pytest.fixture
def tool(client):
    def use(path, interaction="1", **fields):
        body = {"interaction_id": interaction, "phone": "+910000000001", **fields}
        return client.post(f"/tools/{path}", json=body, headers=BEARER).json()

    return use


@pytest.fixture
def ask(tool, db):
    def request(path, **fields):
        draft = tool(path, **fields)
        tool("confirm", draft_id=draft["draft_id"], answer="yes")
        db.expire_all()
        return db.exec(select(Report).order_by(Report.id.desc())).first()

    return request


def decide(client, report, decision):
    return client.post(f"/requests/{report.id}", data={"decision": decision})


def test_request_waits_until_the_manager_decides(client, ask, db):
    report = ask("advance", amount_rupees=2000, summary_en="To send home")
    page = client.get("/requests").text
    assert "₹2,000 advance" in page and 'href="/calls/1"' in page and "To send home" in page
    decide(client, report, "approved")
    db.expire_all()
    assert db.get(Report, report.id).status == "approved"
    assert "₹2,000 advance" in client.get("/requests?show=approved").text
    assert "Approved Ramesh Yadav, ID 101: ₹2,000 advance" in client.get("/changes").text


def test_a_decision_is_final(client, ask, db):
    report = ask("advance", amount_rupees=2000)
    decide(client, report, "refused")
    decide(client, report, "approved")
    db.expire_all()
    assert db.get(Report, report.id).status == "refused"


def test_worker_hears_the_answer_once_on_the_next_call(client, ask, tool):
    decide(client, ask("advance", amount_rupees=2000), "approved")
    decide(client, ask("leave", first_day="tomorrow", number_of_days=2), "refused")
    first = tool("caller", interaction="2")["greeting"]
    assert "2000 रुपये का एडवांस मंज़ूर हो गया" in first
    assert "26 दिसंबर से 27 दिसंबर तक आपकी छुट्टी मंज़ूर नहीं हुई" in first
    assert tool("caller", interaction="2")["greeting"] == first
    assert "एडवांस" not in tool("caller", interaction="3")["greeting"]


def test_browser_greeting_carries_the_answer(client, ask, call):
    decide(client, ask("advance", amount_rupees=500), "refused")
    assert "500 रुपये का एडवांस मंज़ूर नहीं हुआ" in call().greeting


def test_approved_leave_is_marked_on_the_register(client, ask):
    decide(client, ask("leave", first_day="today", number_of_days=1), "approved")
    assert "On leave" in client.get("/attendance").text


def test_wrong_decisions_are_refused(client, ask):
    note = ask("work-update", summary="काम")
    assert decide(client, note, "approved").status_code == 404
    assert client.post("/requests/999", data={"decision": "approved"}).status_code == 404
    report = ask("advance", amount_rupees=5)
    assert decide(client, report, "maybe").status_code == 422
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert decide(client, report, "approved").status_code == 403
    assert "Approve</button>" not in client.get("/requests").text


def test_approved_advance_is_paid_once(client, ask, db):
    report = ask("advance", amount_rupees=2000)
    client.post(f"/requests/{report.id}/paid")
    assert db.exec(select(Payment)).all() == []
    decide(client, report, "approved")
    for _ in range(2):
        page = client.post(f"/requests/{report.id}/paid").text
    assert "Paid 25 Dec" in page
    assert [payment.amount_paise for payment in db.exec(select(Payment))] == [200_000]
    assert "-₹2,000" in client.get("/workers/1").text


def test_material_is_asked_for_decided_and_heard(client, ask, tool, db):
    assert tool("material")["say"].startswith("कौन सा सामान")
    report = ask("material", material="Cement", quantity="20", unit="bags", summary_en="Cement has run out")
    assert (report.item, report.quantity, report.routed_to) == ("Cement", "20 bags", "manager")
    assert "Cement, 20 bags" in client.get("/requests").text
    assert "Cement" not in client.get("/issues").text
    decide(client, report, "approved")
    assert "मंज़ूर हो गई है: Cement, 20 bags" in tool("caller", interaction="2")["greeting"]
    assert "Mark as paid" not in client.get("/requests?show=approved").text


def test_material_by_browser_voice(call, db):
    record = {"summary": "सीमेंट चाहिए", "summary_en": "Needs cement", "material": "Cement", "quantity": 0, "unit": ""}
    phone = call()
    assert "सामान की माँग: Cement।" in phone.speak("सीमेंट चाहिए", record, topic="material")
    phone.yes()
    db.expire_all()
    assert db.exec(select(Report)).one().quantity == ""
