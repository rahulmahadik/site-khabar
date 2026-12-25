import pytest
from sqlmodel import select

from app.models import Report
from tests.conftest import BEARER


@pytest.fixture
def report(client, db):
    def send(worker, summary, danger=False):
        body = {
            "interaction_id": f"{worker}{summary}", "phone": f"+91{worker:010d}",
            "summary_en": summary, "danger": danger,
        }
        noted = client.post("/tools/safety", json=body, headers=BEARER).json()
        asked = noted["draft_id"] or client.post("/tools/request", json=body | {"finished": True}, headers=BEARER).json()["draft_id"]
        yes = body | {"draft_id": asked, "answer": "yes"}
        client.post("/tools/confirm", json=yes, headers=BEARER)
        db.expire_all()
        return db.exec(select(Report).order_by(Report.id.desc())).first()

    return send


def test_the_same_problem_becomes_one_issue(client, db, sarvam, report):
    first = report(1, "Railing broken on floor 3")
    sarvam.same = {str(first.id): 0.93, "none": 0.07}
    second = report(2, "Third floor railing has come off", danger=True)
    assert "Railing broken on floor 3" in sarvam.compared_with.values()
    assert second.same_as == first.id
    page = client.get("/issues").text
    assert "Open 1" in page and "Also reported by</span> <span>Sunita Devi" in page and ">Danger</span>" in page
    client.post(f"/issues/{first.id}", data={"status": "closed"})
    db.expire_all()
    assert db.get(Report, second.id).status == "closed"


@pytest.mark.parametrize("sureness", [0.6, 0.0])
def test_an_unsure_match_stays_separate(client, sarvam, report, sureness):
    first = report(1, "Railing broken on floor 3")
    sarvam.same = {str(first.id): sureness, "none": 1 - sureness}
    assert report(2, "Ladder is broken").same_as is None
    assert "Open 2" in client.get("/issues").text


def test_no_question_is_asked_without_earlier_reports(sarvam, report):
    report(1, "Railing broken on floor 3")
    assert "decide" not in sarvam.calls


def test_model_down_keeps_both(client, sarvam, report):
    report(1, "Railing broken on floor 3")
    sarvam.fail_on = {"decide"}
    report(2, "Railing broken on floor 3")
    assert "Open 2" in client.get("/issues").text
