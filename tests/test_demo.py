import pytest
from fastapi.testclient import TestClient

from app.demo import make_demo
from app.hindi import PHRASES
from app.tour import STEPS


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTBOUND_CALLS", "on")
    monkeypatch.setenv("AGENT_SECRET", "real-agent-secret")
    monkeypatch.setenv("SARVAM_API_KEY", "")
    with TestClient(make_demo(tmp_path)) as client:
        yield client


def test_one_tap_opens_the_demo_and_every_step_leads_to_the_next(demo):
    assert "Open the demo" in demo.get("/login").text
    page = demo.post("/demo").text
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
    assert visitor.post("/demo").status_code == 404
    assert "Open the demo" not in visitor.get("/login").text
    assert visitor.get("/", follow_redirects=False).status_code == 303
