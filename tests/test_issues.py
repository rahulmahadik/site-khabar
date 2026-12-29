from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlmodel import select

from app import alarms
from app.config import SITE_TIMEZONE
from app.danger_talk import DangerTalk
from app.deps import site_now
from app.models import Alert, Call, Report
from app.rules import site_day
from tests.conftest import BEARER, PASSWORD, PIN, sign_in_as


@pytest.fixture
def report(client, db):
    def send(path, **fields):
        body = {"interaction_id": path, "phone": "+910000000001", **fields}
        noted = client.post(f"/tools/{path}", json=body, headers=BEARER).json()
        asked = noted["draft_id"] or client.post("/tools/request", json=body | {"finished": True}, headers=BEARER).json()["draft_id"]
        answer = body | {"draft_id": asked, "answer": "yes"}
        client.post("/tools/confirm", json=answer, headers=BEARER)
        db.expire_all()
        return db.exec(select(Report).order_by(Report.id.desc())).first()

    return send


def test_an_issue_moves_from_open_to_closed_and_back(client, report):
    issue = report("equipment", summary_en="Needs helmets", item="Helmet", count="2")
    assert "Helmet, 2" in client.get("/issues").text
    for status in ("in_progress", "closed", "open"):
        client.post(f"/issues/{issue.id}", data={"status": status})
        assert "Needs helmets" in client.get(f"/issues?show={status}").text
    changes = client.get("/changes").text
    assert "Moved tools and gear issue from Ramesh Yadav, ID 1001 to in progress" in changes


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


def test_a_handled_danger_reads_the_same_everywhere_until_it_is_closed(client, report, db):
    issue = report("safety", summary="रेलिंग टूटी है")
    pages, open_repair, close = ("/", "/issues", "/khabar"), "repair still open", "Close in Issues"
    assert [path for path in pages if open_repair in client.get(path).text] == []
    client.post(f"/issues/alerts/{db.exec(select(Alert)).one().id}")
    found = {path: client.get(path).text for path in pages}
    assert all(open_repair in page and "रेलिंग टूटी है" in page for page in found.values())
    assert close in found["/"] and close in found["/khabar"]
    # Once on the list, and once under how danger reports ended.
    assert found["/issues"].count("Handled, repair still open") == 2
    client.post(f"/issues/{issue.id}", data={"status": "in_progress"})
    assert open_repair in client.get("/issues?show=in_progress").text and open_repair in client.get("/khabar").text
    client.post(f"/issues/{issue.id}", data={"status": "closed"})
    assert [path for path in (*pages, "/issues?show=closed") if open_repair in client.get(path).text] == []


def test_a_danger_that_somebody_tells_of_again_is_not_handled(client, report, db):
    issue = report("safety", summary="रेलिंग टूटी है")
    client.post(f"/issues/alerts/{db.exec(select(Alert)).one().id}")
    db.add(Report(draft_id="again", topic="safety", danger=True, said="रेलिंग गिर गई", summary="रेलिंग गिर गई", same_as=issue.id, worker_id=2, routed_to=issue.routed_to))
    db.commit()
    assert alarms.repair_still_open(db) == set() and "repair still open" not in client.get("/issues").text


def test_export(client, report):
    report("equipment", summary_en="Needs helmets", item="Helmet", count=2)
    text = client.get("/issues/export.csv").text
    assert "Tools and gear,No,Helmet,2,Needs helmets,Needs helmets,Open," in text
    assert "Needs helmets" not in client.get("/issues/export.csv?topic=safety").text


def test_guests_cannot_move_issues(client, report):
    issue = report("safety", summary_en="Broken railing")
    sign_in_as(client, PIN)
    assert "Close</button>" not in client.get("/issues").text
    assert client.post(f"/issues/{issue.id}", data={"status": "closed"}).status_code == 403
    assert client.post("/issues/alerts/1").status_code == 403


def test_age_is_counted_in_site_days(client, report):
    just_after_midnight = datetime(2026, 12, 25, 0, 30, tzinfo=SITE_TIMEZONE)
    client.app.dependency_overrides[site_now] = lambda: just_after_midnight
    report("safety", summary_en="Broken railing")
    assert "old</span>" not in client.get("/issues").text
    next_day = datetime(2026, 12, 26, 0, 5, tzinfo=SITE_TIMEZONE)
    client.app.dependency_overrides[site_now] = lambda: next_day
    client.post("/login", data={"password": PASSWORD})
    assert "1 day old" in client.get("/issues").text


def test_progress_is_information_not_an_issue(client, report):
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


def greeting(client, interaction, phone="+910000000001"):
    body = {"interaction_id": interaction, "phone": phone}
    return client.post("/tools/caller", json=body, headers=BEARER).json()["greeting"]


def test_the_worker_hears_once_that_their_issue_was_closed(client, report):
    issue = report("safety", summary="रेलिंग ढीली है।", summary_en="Loose railing")
    client.post(f"/issues/{issue.id}", data={"status": "in_progress"})
    assert "रेलिंग" not in greeting(client, "1")
    client.post(f"/issues/{issue.id}", data={"status": "closed"})
    first = greeting(client, "2")
    assert "आपने बताया था: रेलिंग ढीली है। साइट ने लिखा है" in first and "ठीक नहीं हुआ है" in first
    assert greeting(client, "2") == first
    assert "रेलिंग" not in greeting(client, "3")
    assert "रेलिंग" not in greeting(client, "4", "+910000000002")


def test_closing_again_is_news_again_but_old_news_is_not(client, report, db):
    issue = report("equipment", summary="हेलमेट चाहिए", item="Helmet")
    client.post(f"/issues/{issue.id}", data={"status": "closed"})
    assert "हेलमेट" in greeting(client, "1")
    for status in ("open", "closed"):
        client.post(f"/issues/{issue.id}", data={"status": status})
    assert "हेलमेट" in greeting(client, "2")
    db.expire_all()
    old = db.get(Report, issue.id)
    old.told_in_call, old.decided_at = "", old.decided_at - timedelta(days=9)
    db.add(old)
    db.commit()
    assert "हेलमेट" not in greeting(client, "3")


def test_the_same_problem_reported_twice_is_told_once(client, report, db):
    first = report("safety", summary="रेलिंग ढीली है")
    second = report("safety", summary="रेलिंग अब भी ढीली है")
    second.same_as = first.id
    db.add(second)
    db.commit()
    client.post(f"/issues/{first.id}", data={"status": "closed"})
    assert greeting(client, "1").count("आपने बताया था") == 1


def test_a_handled_danger_that_is_told_again_counts_again(client, report, db):
    issue = report("safety", summary="तार खुला है")
    client.post(f"/issues/alerts/{db.exec(select(Alert)).one().id}")
    assert alarms.repair_still_open(db) == {issue.id}
    again = Report(draft_id="again", topic="safety", said="तार से अभी भी करंट आ रहा है", summary="तार से अभी भी करंट आ रहा है", same_as=issue.id, worker_id=2, routed_to="manager")
    db.add(again)
    db.commit()
    assert alarms.repair_still_open(db) == set() and "repair still open" not in client.get("/issues").text


@pytest.mark.parametrize("state", ["live", "unconfirmed"])
def test_more_about_a_handled_danger_in_the_same_call_brings_it_back(client, report, db, sarvam, state):
    report("safety", summary="रेलिंग टूटी है")
    alert = db.exec(select(Alert)).one()
    client.post(f"/issues/alerts/{alert.id}")
    db.expire_all()
    alert.state = state
    sarvam.same = {str(alert.id): .95}
    talk = SimpleNamespace(call=db.get(Call, alert.call_id), turn=SimpleNamespace(id="later"), session=db, sarvam=sarvam)
    assert DangerTalk.told_before(talk, "अब एक आदमी नीचे गिर गया")
    db.commit()
    [[known]] = alarms.open_dangers(db)
    assert known.id == alert.id and "गिर गया" in known.said and alarms.repair_still_open(db) == set()


def test_more_after_a_false_alarm_is_a_danger_of_its_own(client, report, db, sarvam):
    report("safety", summary="रेलिंग टूटी है")
    alert = db.exec(select(Alert)).one()
    alert.state, sarvam.same = "false_alarm", {str(alert.id): .95}
    db.commit()
    talk = SimpleNamespace(call=db.get(Call, alert.call_id), turn=SimpleNamespace(id="later"), session=db, sarvam=sarvam)
    assert not DangerTalk.told_before(talk, "अब एक आदमी नीचे गिर गया")
