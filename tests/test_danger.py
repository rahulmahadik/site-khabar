from datetime import timedelta

import pytest

from app.models import Alert, utc_now
from app.watch import look
from tests.conftest import BEARER
from tests.test_worker_line import NOTE, rows


@pytest.fixture
def report(client):
    def send(summary, phone="+910000000001", **fields):
        body = {"interaction_id": summary, "phone": phone, "summary": summary, **fields}
        assert client.post("/tools/safety", json=body, headers=BEARER).status_code == 200

    return send


def test_a_phone_report_rings_the_manager_once(report, phones, db, client):
    report("रेलिंग टूटी है")
    report("रेलिंग टूटी है")
    [[person]] = phones.batches
    assert person["user_phone_number"] == "+15550109999"
    assert "रेलिंग टूटी है" in person["app_overrides"]["initial_bot_message"]
    assert rows(db, Alert)[0].called_at
    assert "Call to the manager placed" in client.get("/").text


def test_a_browser_report_rings_before_yes(call, phones):
    call().speak("कोई गिर गया है", NOTE, danger=0.97)
    assert len(phones.batches) == 1


def test_another_language_is_translated_for_the_manager(report, phones):
    report("রেলিং ভেঙে গেছে", phone="+910000000004")
    assert "[hi-IN] রেলিং ভেঙে গেছে" in phones.batches[0][0]["app_overrides"]["initial_bot_message"]


def test_a_failed_call_is_tried_with_the_next_report(report, phones, client):
    phones.broken = True
    report("पहली")
    assert "Nobody has been called" in client.get("/").text
    phones.broken = False
    report("दूसरी")
    assert len(phones.batches) == 2


def test_no_call_without_danger_or_when_calling_is_off(report, phones):
    report("रास्ता गंदा है", danger="false")
    phones.ready = False
    report("रेलिंग टूटी है")
    assert phones.batches == []


def test_a_danger_nobody_was_called_about_rings_after_a_restart(client, phones, db, engine):
    db.add(Alert(turn_id="new", phone="", said="तार खुला है"))
    db.add(Alert(turn_id="old", phone="", said="रास्ता बंद है", created_at=utc_now() - timedelta(hours=2)))
    db.add(Alert(turn_id="done", phone="", said="आग लगी है", handled_at=utc_now()))
    db.commit()
    look(client.app.state, 1)
    assert phones.batches == []
    look(client.app.state, 0)
    look(client.app.state, 0)
    [[person]] = phones.batches
    assert "तार खुला है" in person["app_overrides"]["initial_bot_message"]
