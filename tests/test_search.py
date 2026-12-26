import re

import pytest

from app.models import GearIssue, Report, StockItem
from tests.conftest import FRIDAY, PIN, sign_in_as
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
    assert "₹2,000 advance" in client.get("/search?q=send it home").text
    assert f"/calls/{phone.path.split('/')[3]}" in client.get("/search", params={"q": "एडवांस"}).text
    assert "In stock" in client.get("/search?q=cem").text
    assert "With Sunita Devi, ID 1002" in client.get("/search?q=helm").text


def test_results_are_grouped_by_type_and_lead_to_the_right_list(client, db):
    common = {"worker_id": 1, "routed_to": "manager", "said": "x"}
    db.add(Report(draft_id="1", topic="tools", status="in_progress", summary_en="Drill is broken", **common))
    db.add(Report(draft_id="2", topic="work_update", status="noted", summary_en="Drill work is done", **common))
    db.add(Report(draft_id="3", topic="material", status="approved", item="Drill bits", **common))
    db.commit()
    found = client.get("/search/results?q=drill").text
    assert [label for label in re.findall(r'role="group" aria-label="([^"]+)"', found)] == ["Requests", "Reports"]
    for path in ("/issues?topic=tools&amp;show=in_progress", "/workers/1?kind=reports", "/requests?show=approved"):
        assert f'href="{path}"' in found
    assert re.findall(r'id="found-(\d+)"', found) == ["0", "1", "2"] and "3 found." in found


def test_pages_are_found_in_both_languages_but_not_closed_ones(client):
    assert 'href="/wages"' in client.get("/search/results?q=wag").text
    assert 'href="/wages"' in client.get("/search/results", params={"q": "मज़दूरी"}).text
    sign_in_as(client, PIN)
    assert 'href="/wages"' not in client.get("/search/results?q=wag").text


def test_the_box_is_on_every_page_once(client):
    for path in ("/", "/issues", "/search"):
        assert client.get(path).text.count('id="search-words"') == 1


@pytest.mark.parametrize("words", ["%", "_", "zzz", "²", "'; DROP TABLE worker"])
def test_odd_words_find_nothing(client, words):
    assert "Nothing found" in client.get("/search", params={"q": words}).text


def test_phone_numbers_stay_masked(client):
    assert "+910000000008" not in client.get("/search?q=0008").text
