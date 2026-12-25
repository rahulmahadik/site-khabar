import re

from app.models import Alert, Review
from tests.conftest import PIN, sign_in_as


def test_live_has_the_numbers_and_the_newest_danger(client, db):
    assert 'data-danger="0"' in client.get("/live").text
    db.add(Alert(turn_id="1", worker_id=1, phone="+910000000001", said="Railing is broken"))
    db.add(Alert(turn_id="2", worker_id=2, phone="+910000000002", said="Wire is open"))
    db.add(Review(draft_id="6", topic="attendance", draft={}, phone="+910000000001", source="phone"))
    db.commit()
    page = client.get("/live").text
    assert "Wire is open" in page and "Sunita Devi, ID 1002" in page and "Railing" not in page
    assert dict(re.findall(r'data-now="([^"]+)">(\d+)<', page)) == {"/review": "1", "/workers": "0", "/visitors": "0", "/requests": "0", "/issues": "0", "more": "1"}
    client.post("/issues/alerts/2")
    client.post("/issues/alerts/1")
    assert 'data-danger="0"' in client.get("/live").text
    sign_in_as(client, PIN)
    assert client.get("/live").status_code == 200


def test_pages_refresh_themselves(client):
    assert 'hx-get="/board"' in client.get("/").text
    page = client.get("/review?show=refused").text
    assert 'hx-get="/review?show=refused"' in page and 'id="reviews-problem"' in page


def test_live_needs_a_sign_in(visitor):
    assert visitor.get("/live", headers={"HX-Request": "true"}).headers["HX-Redirect"] == "/login"
