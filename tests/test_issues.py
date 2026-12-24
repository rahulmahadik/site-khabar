from datetime import datetime

import pytest
from sqlmodel import select

from app.config import SITE_TIMEZONE
from app.deps import site_now
from app.models import Alert, Report
from app.rules import site_day
from tests.conftest import PASSWORD, PIN, SECRET

BEARER = {"Authorization": f"Bearer {SECRET}"}


@pytest.fixture
def report(client, db):
    def send(path, **fields):
        body = {"interaction_id": path, "phone": "+910000000001", **fields}
        draft = client.post(f"/tools/{path}", json=body, headers=BEARER).json()
        answer = body | {"draft_id": draft["draft_id"], "answer": "yes"}
        client.post("/tools/confirm", json=answer, headers=BEARER)
        db.expire_all()
        return db.exec(select(Report).order_by(Report.id.desc())).first()

    return send


def test_an_issue_moves_from_open_to_closed_and_back(client, report, db):
    issue = report("equipment", summary_en="Needs helmets", item="Helmet", count="2")
    assert "Helmet, 2" in client.get("/issues").text
    for status in ("in_progress", "closed", "open"):
        client.post(f"/issues/{issue.id}", data={"status": status})
        assert "Needs helmets" in client.get(f"/issues?show={status}").text
    changes = client.get("/changes").text
    assert "Moved tools and gear issue from Ramesh Yadav, ID 101 to in progress" in changes


def test_topic_filter_and_danger_first(client, report):
    report("safety", summary_en="Broken railing")
    report("work-update", summary_en="Second floor wall is stuck")
    page = client.get("/issues").text
    assert page.index("Broken railing") < page.index("Second floor wall is stuck")
    safety = client.get("/issues?topic=safety").text
    assert "Broken railing" in safety and "Second floor wall" not in safety


def test_requests_are_not_issues(client, report):
    advance = report("advance", amount_rupees=500, summary_en="Money")
    assert "Money" not in client.get("/issues").text
    assert client.post(f"/issues/{advance.id}", data={"status": "closed"}).status_code == 404


def test_handled_danger_leaves_the_front_page(client, report, db):
    report("safety", summary="रेलिंग टूटी है")
    alert = db.exec(select(Alert)).one()
    page = client.post(f"/issues/alerts/{alert.id}").text
    assert "Danger reports" not in page
    assert "Marked a danger report as handled" in client.get("/changes").text


def test_export(client, report):
    report("equipment", summary_en="Needs helmets", item="Helmet", count=2)
    text = client.get("/issues/export.csv").text
    assert "Tools and gear,No,Helmet,2,Needs helmets,Open," in text
    assert "Needs helmets" not in client.get("/issues/export.csv?topic=safety").text


def test_guests_cannot_move_issues(client, report, db):
    issue = report("safety", summary_en="Broken railing")
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert "Close</button>" not in client.get("/issues").text
    assert client.post(f"/issues/{issue.id}", data={"status": "closed"}).status_code == 403
    assert client.post("/issues/alerts/1").status_code == 403


def test_age_is_counted_in_site_days(client, report, db):
    just_after_midnight = datetime(2026, 12, 25, 0, 30, tzinfo=SITE_TIMEZONE)
    client.app.dependency_overrides[site_now] = lambda: just_after_midnight
    report("safety", summary_en="Broken railing")
    assert "old</span>" not in client.get("/issues").text
    next_day = datetime(2026, 12, 26, 0, 5, tzinfo=SITE_TIMEZONE)
    client.app.dependency_overrides[site_now] = lambda: next_day
    client.post("/login", data={"password": PASSWORD})
    assert "1 day old" in client.get("/issues").text


def test_progress_is_information_not_an_issue(client, report, db):
    update = report("work-update", summary_en="Second floor water line is finished", blocked="false")
    assert update.status == "noted"
    for page in ("/issues", "/issues?show=closed", "/issues/export.csv"):
        assert "water line" not in client.get(page).text, page
    assert "water line" in client.get("/reports").text
    assert "water line" in client.get("/reports?day=" + str(site_day(update.created_at))).text
    assert "water line" not in client.get("/reports?day=2026-01-01").text
    assert client.post(f"/issues/{update.id}", data={"status": "open"}).status_code == 404


@pytest.mark.parametrize("fields", [{"blocked": True}, {}])
def test_blocked_work_is_an_open_issue(client, report, fields):
    report("work-update", summary_en="Wall is stuck, no bricks", **fields)
    assert "Wall is stuck" in client.get("/issues").text
    assert "Wall is stuck" not in client.get("/reports").text
