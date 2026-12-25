import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.config import Settings
from app.deps import site_now
from app.main import create_app
from app.models import Call, CallEnd, Report, Review
from app.watch import look
from tests.conftest import BEARER, FRIDAY, SECRET, SIGNING_SECRET

NOW = int(FRIDAY.timestamp())

# The example payload from the Sarvam docs, with a sample worker's number.
RESULT = {
    "app_id": "Conversatio-4889d972-cc49",
    "app_version": 3,
    "deployment_id": "site-khabar",
    "interaction_id": "20260828/8448d531-12:47:17-0f1a2cb7",
    "user_phone_number": "+910000000001",
    "agent_phone_number": "+910000088888",
    "duration": 71.58,
    "final_agent_variables": None,
    "output_agent_variables": None,
    "start_datetime": "2026-08-28T07:16:25Z",
    "end_datetime": "2026-08-28T07:17:17Z",
    "interaction_transcript": [{"role": "user", "en_text": "Yes, speaking.", "indic_text": None}],
    "metadata": None,
}


def sign(raw, timestamp=NOW, secret=SIGNING_SECRET):
    signed = f"{timestamp}.".encode() + raw
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return {"Sarvam-Timestamp": str(timestamp), "Sarvam-Signature": f"sha256={signature}"}


def deliver(client, raw=None, headers=None):
    raw = json.dumps(RESULT).encode() if raw is None else raw
    return client.post("/hooks/call-end", content=raw, headers=BEARER | (headers or sign(raw)))


def send(client, **changes):
    return deliver(client, json.dumps(RESULT | changes).encode())


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def test_signed_result_closes_the_call_once(client, db):
    assert deliver(client).json() == {"ok": True}
    assert deliver(client).json() == {"ok": True}
    [end] = rows(db, CallEnd)
    assert (end.seconds, end.unconfirmed) == (72, "")
    assert [call.state for call in rows(db, Call)] == ["ended"]
    page = client.get("/calls").text
    assert "Ramesh Yadav" in page and "1 min 12 s" in page
    assert "Yes, speaking." in client.get(f"/calls/{RESULT['interaction_id']}").text


def test_a_request_without_a_yes_waits_for_a_person_and_is_shown(client, db):
    call = {"interaction_id": RESULT["interaction_id"], "phone": RESULT["user_phone_number"]}
    asked = call | {"finished": True}
    client.post("/tools/advance", json=call | {"amount_rupees": 500}, headers=BEARER)
    question = client.post("/tools/request", json=asked, headers=BEARER).json()
    deliver(client)
    late = call | {"draft_id": question["draft_id"], "answer": "yes"}
    assert client.post("/tools/confirm", json=late, headers=BEARER).json()["status"] == "not_saved"
    assert rows(db, Report) == [] and [review.topic for review in rows(db, Review)] == ["advance"]
    assert "Ended before the last yes" in client.get("/calls").text


def test_a_caller_who_speaks_again_after_a_long_silence_goes_on(tool, yes, client, db):
    tool("advance", amount_rupees=500)
    call = rows(db, Call)[0]
    call.last_at -= timedelta(minutes=9)
    db.add(call)
    db.commit()
    look(client.app.state, 1)
    assert [review.status for review in rows(db, Review)] == ["waiting"]
    assert tool("advance", amount_rupees=700)["status"] in ("done", "confirm")
    assert rows(db, Review) == []
    yes()
    assert [report.amount_paise for report in rows(db, Report)] == [70000] and rows(db, Review) == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Sarvam-Signature": "", "Sarvam-Timestamp": ""},
        {**sign(b"other body")},
        {**sign(json.dumps(RESULT).encode(), secret="whsec_wrong")},
        {**sign(json.dumps(RESULT).encode(), timestamp=NOW - 301)},
        {**sign(json.dumps(RESULT).encode(), timestamp=NOW + 301)},
        {**sign(json.dumps(RESULT).encode()), "Sarvam-Timestamp": str(NOW - 1)},
    ],
)
def test_wrong_signature_is_refused(client, db, headers):
    assert deliver(client, headers=headers).status_code == 401
    assert rows(db, CallEnd) == []


def test_signature_alone_is_not_enough(client):
    raw = json.dumps(RESULT).encode()
    assert client.post("/hooks/call-end", content=raw, headers=sign(raw)).status_code == 401


@pytest.mark.parametrize("raw", [b"not json", b"{}"])
def test_signed_nonsense_is_refused(client, raw):
    assert deliver(client, raw=raw).status_code == 422


def test_hook_stays_closed_without_a_signing_secret(engine, sarvam):
    app = create_app(Settings(_env_file=None, morning_summary="off", agent_secret=SECRET), engine=engine, sarvam=sarvam)
    app.dependency_overrides[site_now] = lambda: FRIDAY
    with TestClient(app) as client:
        assert deliver(client).status_code == 503
