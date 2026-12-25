import re
from html import unescape
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.demo import make_demo
from app.hindi import PHRASES
from app.samples import SAYINGS
from app.tour import STEPS


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTBOUND_CALLS", "on")
    monkeypatch.setenv("AGENT_SECRET", "real-agent-secret")
    monkeypatch.setenv("SARVAM_API_KEY", "")
    with TestClient(make_demo(tmp_path)) as client:
        yield client


def test_one_tap_opens_the_manager_side_and_every_step_leads_to_the_next(demo):
    page = demo.get("/today").text
    for number, (path, text) in enumerate(STEPS, 1):
        assert f"Step {number} of {len(STEPS)}" in page, path
        assert text in PHRASES
        follow = STEPS[number][0] if number < len(STEPS) else "/help"
        assert f'<a href="{follow}" class="inline-flex' in page
        page = demo.get(follow).text
    assert "Walkthrough" not in page


def test_the_demo_calls_nobody_and_keeps_agents_out(demo):
    assert not demo.app.state.outbound.ready
    headers = {"Authorization": "Bearer real-agent-secret"}
    assert demo.post("/tools/caller", json={"interaction_id": "1"}, headers=headers).status_code == 503


def test_a_real_site_has_no_demo_door(visitor):
    for path in ("/", "/today", "/try"):
        answer = visitor.get(path, follow_redirects=False)
        assert (answer.status_code, answer.headers["location"]) == (303, "/login"), path
    assert visitor.post("/try", data={"call_id": str(uuid4())}, follow_redirects=False).status_code == 303
    page = visitor.get("/login").text
    assert "live demo" not in page and 'type="password"' in page


def test_the_signed_in_manager_of_a_real_site_has_no_demo_pages(client):
    assert client.get("/today").status_code == client.get("/try").status_code == 404
    assert "<title>Today" in client.get("/").text


def test_the_first_page_needs_no_cookie_no_script_and_no_sign_in(demo):
    first = demo.get("/", follow_redirects=False)
    assert first.status_code == 200
    assert "<title>Site Khabar, live demo</title>" in first.text
    assert "No sign up. Made-up people. Try it now." in first.text
    for path, words in (("/try", "Speak or type as a worker"), ("/today", "See the manager's screen")):
        assert re.search(rf'<a href="{path}"[^>]*>.*?{words}.*?</a>', unescape(first.text), re.DOTALL)
    assert "sign in" not in first.text.lower() and 'type="password"' not in first.text
    login = demo.get("/login", follow_redirects=False)
    assert (login.status_code, login.headers["location"]) == (303, "/")


def test_coming_back_shows_the_first_page(demo):
    page = demo.get("/today").text
    assert "<title>Today" in page and "Sign out" not in page and "Back to start" in page
    page = demo.get("/").text
    assert "live demo" in page and "Continue where you were" in page


def test_a_worker_can_tell_and_save_without_a_script(demo):
    page = demo.get("/try").text
    call_id = re.search(r'name="call_id" value="([\w-]+)"', page)[1]
    page = demo.post("/try", data={"call_id": call_id, "words": SAYINGS["danger"]["words"]["hi-IN"]}).text
    assert "being checked with the worker" in page
    page = demo.post("/try", data={"call_id": call_id, "words": SAYINGS["yes"]["words"]["hi-IN"]}).text
    assert SAYINGS["danger"]["words"]["hi-IN"] in page
    assert SAYINGS["danger"]["english"] in demo.get("/today").text


@pytest.mark.parametrize(("answer", "is_saved"), [("Yes", True), ("haan", True), ("हाँ।", True), ("no", False)])
def test_a_typed_yes_or_no_needs_no_key(demo, answer, is_saved):
    call_id = re.search(r'name="call_id" value="([\w-]+)"', demo.get("/try").text)[1]
    for key in ("advance", "done"):
        demo.post("/try", data={"call_id": call_id, "words": SAYINGS[key]["words"]["hi-IN"]})
    page = demo.post("/try", data={"call_id": call_id, "words": answer}).text
    assert ("Nothing yet." not in page.partition("Saved from this call")[2]) == is_saved
