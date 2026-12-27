import re
from pathlib import Path

from app.models import Alert, Review
from tests.conftest import PIN, sign_in_as


def test_live_has_the_numbers_and_the_newest_danger(client, db):
    assert "data-danger=" not in client.get("/live").text
    db.add(Alert(turn_id="1", worker_id=1, phone="+910000000001", said="Railing is broken"))
    db.add(Alert(turn_id="2", worker_id=2, phone="+910000000002", said="Wire is open"))
    db.add(Review(draft_id="6", topic="attendance", draft={}, phone="+910000000001", source="phone"))
    db.commit()
    page = client.get("/live").text
    assert "Wire is open" in page and "Sunita Devi, ID 1002" in page
    assert dict(re.findall(r'data-now="([^"]+)">(\d+)<', page)) == {"/review": "1", "/workers": "0", "/visitors": "0", "/requests": "0", "/sales": "0", "/issues": "0", "more": "1"}
    client.post("/issues/alerts/2")
    client.post("/issues/alerts/1")
    assert "data-danger=" not in client.get("/live").text
    sign_in_as(client, PIN)
    assert client.get("/live").status_code == 200


def test_pages_refresh_themselves(client):
    assert 'hx-get="/board"' in client.get("/").text
    page = client.get("/review?show=refused").text
    assert 'hx-get="/review?show=refused"' in page and 'id="reviews-problem"' in page


def test_live_needs_a_sign_in(visitor):
    assert visitor.get("/live", headers={"HX-Request": "true"}).headers["HX-Redirect"] == "/login"


def test_the_danger_leads_to_the_page_where_it_stands(client, db):
    db.add(Alert(turn_id="1", worker_id=1, phone="+910000000001", said="Railing is broken"))
    db.commit()
    assert 'href="/#alerts"' in client.get("/live").text
    client.app.state.demo = True
    # There "/" is the start page for visitors.
    assert 'href="/today#alerts"' in client.get("/live").text and 'id="alerts"' in client.get("/today").text


def test_every_icon_is_drawn():
    app = Path(__file__).parents[1] / "app"
    drawn = set(re.findall(r'<symbol[^>]*id="([^"]+)"', (app / "static/icons.svg").read_text("utf-8")))
    used = {name for page in (app / "templates").glob("*.html") for name in re.findall(r'icon\("([a-z0-9-]+)"\)', page.read_text("utf-8"))}
    assert drawn and used - drawn == set()
