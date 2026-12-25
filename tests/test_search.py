import pytest

from app.models import GearIssue, StockItem
from tests.conftest import FRIDAY
from tests.test_worker_line import ADVANCE


@pytest.mark.parametrize(
    ("words", "found"), [("kamla", ["ID 1005", "ID 1007"]), ("1007", ["ID 1007"]), ("0008", ["Ganesh Pawar"]), ("०००८", ["Ganesh Pawar"]), ("mason", ["Ramesh"])]
)
def test_people_are_found_by_name_id_phone_or_trade(client, words, found):
    page = client.get("/search", params={"q": words}).text
    assert all(text in page for text in found)
    assert page.count("/workers/") >= len(found)


def test_reports_calls_stock_and_gear(client, db, call):
    phone = call()
    phone.speak("घर भेजना है, एडवांस चाहिए", ADVANCE, topic="advance")
    phone.yes()
    db.add(StockItem(name="Cement", unit="bags"))
    db.add(GearIssue(worker_id=2, item="Helmet", given_on=FRIDAY.date()))
    db.commit()
    assert "₹2,000 advance" in client.get("/search?q=send home").text
    assert f"/calls/{phone.path.split('/')[3]}" in client.get("/search", params={"q": "एडवांस"}).text
    assert "In stock" in client.get("/search?q=cem").text
    assert "With Sunita Devi, ID 1002" in client.get("/search?q=helm").text


@pytest.mark.parametrize("words", ["%", "_", "zzz", "²", "'; DROP TABLE worker"])
def test_odd_words_find_nothing(client, words):
    assert "Nothing found" in client.get("/search", params={"q": words}).text


def test_phone_numbers_stay_masked(client):
    assert "+910000000008" not in client.get("/search?q=0008").text
