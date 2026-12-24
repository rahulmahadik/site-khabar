import pytest
from sqlmodel import select

from app.models import Payment, Worker
from tests.conftest import PIN

NEW = {
    "name": "Asha", "phone": "98765 00000", "language": "bn-IN", "trade": "Mason",
    "home_state": "West Bengal", "daily_wage": "700", "overtime_hour": "100", "verified": "true",
}  # fmt: skip


def find(db, name):
    db.expire_all()
    return db.exec(select(Worker).where(Worker.name == name)).first()


def test_add_a_worker(client, db):
    page = client.post("/workers", data=NEW).text
    asha = find(db, "Asha")
    assert (asha.phone, asha.daily_wage_paise, asha.verified) == ("+919876500000", 70_000, True)
    assert asha.agreed_to_calls is False
    assert "Asha" in page and "9876500000" not in page
    assert "Added worker Asha, ID 109" in client.get("/changes").text


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"name": " "}, "Fill this in."),
        ({"phone": "123"}, "Enter a full phone number."),
        ({"phone": ""}, "Enter a full phone number."),
        ({"number": "101"}, "Another worker on this site has this ID."),
        ({"number": "0"}, "Enter zero or more."),
        ({"daily_wage": "-1"}, "Enter zero or more."),
        ({"daily_wage": "abc"}, "Enter a whole number."),
        ({"language": "xx"}, "Choose one from the list."),
    ],
)
def test_wrong_details_are_explained_and_kept(client, db, change, message):
    response = client.post("/workers", data=NEW | change)
    assert response.status_code == 422 and message in response.text
    assert 'value="West Bengal"' in response.text
    assert find(db, "Asha") is None


def test_edit_keeps_the_number_when_left_empty(client, db):
    ramesh = find(db, "Ramesh Yadav")
    assert ramesh.phone not in client.get(f"/workers/{ramesh.id}/edit").text
    client.post(f"/workers/{ramesh.id}", data=NEW | {"name": "Ramesh Kumar", "phone": ""})
    changed = find(db, "Ramesh Kumar")
    assert (changed.id, changed.phone, changed.trade) == (ramesh.id, "+910000000001", "Mason")
    assert "Edited worker Ramesh Kumar, ID 101" in client.get("/changes").text


def test_payment_lowers_the_balance(client, db):
    ramesh = find(db, "Ramesh Yadav")
    page = client.post(f"/workers/{ramesh.id}/payments", data={"amount": "500"}).text
    assert "-₹500" in page
    assert db.exec(select(Payment)).one().amount_paise == 50_000
    refused = client.post(f"/workers/{ramesh.id}/payments", data={"amount": "0"})
    assert refused.status_code == 422 and "above zero" in refused.text


def test_guests_can_only_look(client, db):
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    page = client.get("/workers/1").text
    assert "Add worker" not in page and "Edit" not in page
    for path in ("/workers", "/workers/1", "/workers/1/payments"):
        assert client.post(path, data=NEW | {"amount": "5"}).status_code == 403
    assert client.get("/workers/new").status_code == 403


def test_missing_worker(client):
    assert client.get("/workers/999").status_code == 404


def test_older_changes_are_on_the_next_page(client):
    for amount in range(1, 53):
        client.post("/workers/1/payments", data={"amount": str(amount)})
    first = client.get("/changes").text
    assert "₹52 paid" in first and "₹2 paid" not in first
    link = first.split('href="/changes?before=')[1].split('"')[0]
    assert "₹2 paid" in client.get(f"/changes?before={link}").text


def test_pay_day(client):
    assert "Day 20 of each month" in client.post("/workers/pay-day", data={"pay_day": "20"}).text
    assert client.post("/workers/pay-day", data={"pay_day": "32"}).status_code == 422
    assert "Not set" in client.post("/workers/pay-day", data={"pay_day": "0"}).text
    assert "Set pay day to 20 of each month" in client.get("/changes").text


def test_a_new_wage_does_not_change_days_already_worked(client, db):
    client.post("/attendance/1?day=2026-12-24", data={"half_days": "2", "overtime_minutes": "0"})
    client.post("/workers/1", data=NEW | {"phone": "", "daily_wage": "1000"})
    client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "0"})
    assert "₹1,800" in client.get("/workers/1").text


def test_first_wage_prices_the_days_before_it(client, db):
    client.post("/workers", data=NEW | {"daily_wage": "0", "overtime_hour": "0"})
    asha = find(db, "Asha")
    client.post(f"/attendance/{asha.id}", data={"half_days": "2", "overtime_minutes": "30"})
    client.post(f"/workers/{asha.id}", data=NEW | {"phone": ""})
    assert "₹750" in client.get(f"/workers/{asha.id}").text
