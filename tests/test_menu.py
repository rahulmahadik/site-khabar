import re

from app.models import Report, Review
from tests.conftest import PIN, sign_in_as


def counts(page):
    return dict(re.findall(r'data-count="([^"]+)"(?: +class| hidden class)="[^"]+"><span>(\d+)<', page))


def add(db, number, topic, **fields):
    db.add(Report(draft_id=str(number), worker_id=1, topic=topic, routed_to="manager", said="x", **fields))


def test_the_menu_counts_what_waits(client, db):
    add(db, 1, "safety")
    db.commit()
    add(db, 2, "safety", same_as=1)
    add(db, 3, "tools", status="in_progress")
    add(db, 4, "material", item="Cement")
    add(db, 5, "advance", amount_paise=100)
    db.add(Review(draft_id="6", topic="attendance", draft={}, phone="+910000000001", source="phone"))
    db.commit()
    assert counts(client.get("/help").text) == {"/review": "1", "/workers": "0", "/visitors": "0", "/requests": "2", "/sales": "0", "/issues": "1", "more": "3"}
    sign_in_as(client, PIN)
    assert counts(client.get("/help").text)["/requests"] == "1"


def test_nothing_waiting_shows_no_number(client):
    page = client.get("/help").text
    assert set(counts(page).values()) == {"0"}
    assert len(re.findall(r'data-count="[^"]+" hidden', page)) == len(re.findall("data-count=", page))


def test_an_error_page_has_the_menu_too(client):
    page = client.get("/workers/999", headers={"accept": "text/html"})
    assert page.status_code == 404 and 'data-count="/issues"' in page.text
