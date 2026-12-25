import re
from types import SimpleNamespace

import pytest
from sqlmodel import select

from app.models import Challan, StockItem, StockUpdate
from tests.conftest import PIN

CEMENT = {"name": "Cement", "unit": "bags", "low_at": "10"}
JPEG = b"\xff\xd8\xff photo"
READ = SimpleNamespace(
    result={
        "supplier": "Shree Traders",
        "number": "118",
        "day": "2026-12-24",
        "items": [
            {"name": "Cement", "quantity": 50, "unit": "bags"},
            {"name": "Sand", "quantity": 2.5, "unit": "tonnes"},
        ],
    },
    annotations={
        "supplier": {"confidence": 0.95},
        "number": {"confidence": 0.4},
        "day": {"confidence": 0.9},
        "items": [
            {key: {"confidence": 0.9} for key in ("name", "quantity", "unit")},
            {"name": {"confidence": 0.9}, "quantity": {"confidence": 0.5}, "unit": {"confidence": 0.9}},
        ],
    },
)
LINES = {
    "supplier": "Shree Traders", "number": "118", "day": "2026-12-24",
    "name-0": "cement", "quantity-0": "50", "unit-0": "bags",
    "name-1": "Sand", "quantity-1": "2.5", "unit-1": "tonnes",
}  # fmt: skip


def left(db, name):
    db.expire_all()
    changes = db.exec(select(StockUpdate.change).join(StockItem).where(StockItem.name == name)).all()
    return sum(changes)


@pytest.fixture
def challan(client, sarvam):
    def upload(answer=READ):
        response = client.post("/stock/challans", files={"photo": ("a.jpg", JPEG)})
        path = response.url.path
        assert "Reading the challan" in response.text
        sarvam.challan = answer
        return path

    return upload


def test_stock_goes_down_and_warns_when_low(client, db):
    client.post("/stock/items", data=CEMENT)
    item = db.exec(select(StockItem)).one()
    client.post(f"/stock/items/{item.id}", data={"kind": "received", "quantity": "30.5"})
    assert ">Low</span>" not in client.get("/stock").text
    client.post(f"/stock/items/{item.id}", data={"kind": "used", "quantity": "20.5"})
    page = client.get("/stock").text
    assert left(db, "Cement") == 10_000 and ">Low</span>" in page
    refused = client.post(f"/stock/items/{item.id}", data={"kind": "used", "quantity": "11"})
    assert refused.status_code == 422 and "more than what is left" in refused.text
    assert "Used 20.5 bags of Cement" in client.get("/changes").text


@pytest.mark.parametrize(
    ("change", "message"),
    [({"name": ""}, "Fill this in."), ({"name": "CEMENT"}, "already in the list"), ({"low_at": "x"}, "Enter a number.")],
)
def test_wrong_material_is_explained(client, change, message):
    client.post("/stock/items", data=CEMENT)
    response = client.post("/stock/items", data=CEMENT | {"name": "Steel"} | change)
    assert response.status_code == 422 and message in response.text


def test_challan_is_checked_then_added_once(client, db, challan):
    client.post("/stock/items", data=CEMENT)
    path = challan()
    page = client.get(path).text
    assert "Shree Traders" in page and page.count("border-half") >= 2
    assert re.search(r'name="quantity-1" value="2.5"[^>]*border-half', page)
    assert left(db, "Cement") == 0
    client.post(path, data=LINES)
    client.post(path, data=LINES)
    assert (left(db, "Cement"), left(db, "Sand")) == (50_000, 2_500)
    assert "Added a delivery from Shree Traders to stock, 2 lines" in client.get("/changes").text


def test_same_challan_photographed_twice_is_refused(client, db, sarvam, challan):
    for _ in range(2):
        sarvam.challan = None
        path = challan()
        client.get(path)
        response = client.post(path, data=LINES)
    assert response.status_code == 422 and "already in stock" in response.text
    assert left(db, "Sand") == 2_500


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"quantity-0": "many"}, "Enter a number."),
        ({"unit-1": ""}, "Fill in the material"),
        ({"unit-0": "kg"}, "Cement is counted in bags, not kg"),
        ({key: "" for key in LINES}, "nothing to add"),
    ],
)
def test_wrong_lines_are_explained_and_nothing_is_added(client, db, challan, change, message):
    client.post("/stock/items", data=CEMENT)
    path = challan()
    client.get(path)
    response = client.post(path, data=LINES | change)
    assert response.status_code == 422 and message in response.text
    assert db.exec(select(StockUpdate)).all() == []


def test_unreadable_photo_says_what_to_do(client, challan):
    path = challan(SimpleNamespace(result={}, annotations={}))
    assert "Try a sharper photo" in client.get(path).text


def test_thrown_away_challan_adds_nothing(client, db, challan):
    path = challan()
    client.get(path)
    client.post(f"{path}/cancel")
    client.post(path, data=LINES)
    assert db.exec(select(StockUpdate)).all() == []


@pytest.mark.parametrize(
    ("content", "status"), [(b"<svg>", 422), (b"", 422), (JPEG + b"0" * (10 * 1024 * 1024), 413)]
)
def test_only_small_photos_are_sent(client, sarvam, content, status):
    assert client.post("/stock/challans", files={"photo": ("a.jpg", content)}).status_code == status
    assert "read_challan" not in sarvam.calls


def test_reading_service_down(client, sarvam, db):
    sarvam.fail_on = {"read_challan"}
    response = client.post("/stock/challans", files={"photo": ("a.jpg", JPEG)})
    assert response.status_code == 503 and "Nothing was saved" in response.text
    assert db.exec(select(Challan)).all() == []


def test_guests_cannot_change_stock(client):
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert "Add a material" not in client.get("/stock").text
    assert client.post("/stock/items", data=CEMENT).status_code == 403
    assert client.post("/stock/challans", files={"photo": ("a.jpg", JPEG)}).status_code == 403


def test_a_new_material_cannot_come_in_two_units(client, db, challan):
    path = challan()
    client.get(path)
    response = client.post(path, data=LINES | {"name-1": "Cement"})
    assert response.status_code == 422 and "is counted in bags, not tonnes" in response.text
    assert db.exec(select(StockUpdate)).all() == []
