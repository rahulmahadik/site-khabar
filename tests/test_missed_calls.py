"""Calls that came while the app was not answering. Their words wait under To check and never count alone."""

import json
from datetime import timedelta

import httpx
import pytest
from sqlmodel import select

from app.call_log import SETTLED_AFTER, CallLog, fetch_missed
from app.config import Settings
from app.models import Alert, Attendance, CallEnd, Outage, Report, Review
from app.tools import LONGEST_CALL
from tests.conftest import FRIDAY, RAMESH, without_chance
from tests.test_hooks import RESULT, deliver, sign
from tests.test_numbers import pins_on  # noqa: F401

FLAG = "The app was not answering during this call"
SAID = "आज पूरा दिन काम किया"
KEY = "a-key-that-is-never-shown"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def ended(client, *said, id="missed-1", phone=RAMESH, **more):
    lines = [{"role": "user", "indic_text": own, "en_text": english} for own, english in said]
    lines.insert(0, {"role": "agent", "indic_text": "नमस्ते", "en_text": "Hello"})
    body = RESULT | {"interaction_id": id, "user_phone_number": phone, "interaction_transcript": lines} | more
    raw = json.dumps(body).encode()
    assert deliver(client, raw, sign(raw)).status_code == 200


def test_the_words_of_a_missed_call_wait_for_a_supervisor(client, db):
    for _ in range(3):
        ended(client, (SAID, "Worked a full day today"), ("बस", "That is all"))
    [review] = rows(db, Review)
    assert (review.worker_id, review.status) == (1, "waiting")
    page = client.get("/review").text
    assert f"{SAID} बस" in page and FLAG in page and "नमस्ते" not in page
    assert rows(db, Attendance) == rows(db, Report) == rows(db, Alert) == []


def test_a_call_that_the_app_heard_is_not_kept_again(tool, yes, client, db):
    tool("attendance", interaction="heard", day="today", part="full")
    yes(interaction="heard")
    ended(client, (SAID, "x"), id="heard")
    assert rows(db, Review) == [] and len(rows(db, CallEnd)) == 1


def test_a_call_that_met_an_outage_half_way_is_kept(tool, client, db):
    tool("caller", interaction="half")
    db.add(Outage(began_at=FRIDAY - timedelta(minutes=2), ended_at=FRIDAY))
    db.commit()
    ended(client, (SAID, "x"), id="half", end_datetime=(FRIDAY + timedelta(seconds=30)).isoformat())
    assert len(rows(db, Review)) == 1


def test_a_missed_danger_shows_on_the_console(client, db):
    for _ in range(2):
        ended(client, ("तीसरी मंज़िल पर आग लगी है", "There is a fire on the third floor"))
    assert [alert.worker_id for alert in rows(db, Alert)] == [1]
    assert "तीसरी मंज़िल पर आग लगी है" in client.get("/").text


@pytest.mark.parametrize(("phone", "worker"), [("+15550107777", None), ("+910000000005", None), (RAMESH, 1)])
def test_only_a_phone_with_one_owner_names_the_worker(client, db, phone, worker):
    ended(client, (SAID, "x"), phone=phone)
    assert [review.worker_id for review in rows(db, Review)] == [worker]


def test_a_silent_call_leaves_nothing_to_check(client, db):
    ended(client, ("", ""))
    assert rows(db, Review) == []


def test_a_pin_said_in_a_missed_call_is_hidden(pins_on, client, db):  # noqa: F811
    said = ("मेरी आईडी 1001 है", "My ID is 1001"), ("पिन 4729 है", "The PIN is 4729")
    ended(client, *said, phone="+15550107777")
    kept = [review.draft for review in rows(db, Review)] + [end.transcript for end in rows(db, CallEnd)]
    assert "1001" in str(kept) and "4729" not in without_chance(kept)


def test_a_signature_is_known_with_and_without_its_prefix(client):
    raw = json.dumps(RESULT).encode()
    headers = sign(raw)
    headers["Sarvam-Signature"] = headers["Sarvam-Signature"].removeprefix("sha256=")
    assert deliver(client, raw, headers).status_code == 200


def settings(**change):
    given = {
        "fetch_missed_calls": "on", "sarvam_voice_agents_api_key": KEY, "voice_agents_org_id": "org",
        "voice_agents_workspace_id": "space", "voice_agents_app_id": "app",
    }
    return Settings(_env_file=None, **given | change)


def found(id, direction="inbound", **more):
    return {
        "interaction_id": id, "user_contact": RAMESH, "channel_direction": direction,
        "end_datetime": "2026-12-25T12:20:00", "duration_in_seconds": 40,
        "original_transcript": [{"role": "agent", "text": "नमस्ते"}, {"role": "user", "text": SAID}],
        "translate_transcript": [{"role": "agent", "text": "Hello"}, {"role": "user", "text": "Worked a full day"}],
    } | more


def log_of(*calls, status=200, page=100, answer=None):
    asked = []

    def server(request):
        asked.append(request)
        start = int(request.url.params["offset"])
        body = {"items": calls[start : start + page], "total": len(calls)} if answer is None else answer
        return httpx.Response(status, json=body)

    return CallLog(settings(), httpx.Client(transport=httpx.MockTransport(server))), asked


@pytest.fixture
def out(db):
    outage = Outage(began_at=FRIDAY - timedelta(minutes=20), ended_at=FRIDAY - timedelta(minutes=5))
    db.add(outage)
    db.commit()
    return outage


def fetch(client, log, now=FRIDAY):
    fetch_missed(client.app.state.engine, log, client.app.state.health, now)


@pytest.mark.parametrize(
    "change",
    [
        {"fetch_missed_calls": "off"}, {"sarvam_voice_agents_api_key": ""}, {"voice_agents_org_id": ""},
        {"voice_agents_workspace_id": ""}, {"voice_agents_app_id": ""},
    ],
)
def test_it_is_off_until_everything_is_set(client, out, db, change):
    log = CallLog(settings(**change), httpx.Client(transport=httpx.MockTransport(lambda _: 1 / 0)))
    assert not log.ready
    fetch(client, log)
    assert not client.app.state.call_log.ready and not rows(db, Outage)[0].looked_up


def test_missed_calls_are_fetched_once_and_wait_for_a_check(client, out, db):
    log, asked = log_of(*(found(f"c{number}") for number in range(5)), found("ours", "outbound"), page=2)
    fetch(client, log)
    fetch(client, log)
    assert len(rows(db, Review)) == len(rows(db, CallEnd)) == 5 and rows(db, Attendance) == []
    assert [int(request.url.params["offset"]) for request in asked] == [0, 2, 4] * 2
    first = asked[0]
    assert first.url.path == "/api/analytics/v1/org/space/app/interactions"
    assert first.headers["X-API-Key"] == KEY and KEY not in str(first.url)
    assert SAID in client.get("/review").text


def test_a_long_call_gets_time_to_end_before_the_search_stops(client, out, db):
    log, asked = log_of()
    fetch(client, log)
    assert not rows(db, Outage)[0].looked_up
    late = FRIDAY + LONGEST_CALL + SETTLED_AFTER
    fetch(client, log, late)
    assert rows(db, Outage)[0].looked_up
    fetch(client, log, late)
    assert len(asked) == 2


def test_a_call_that_also_came_by_the_webhook_counts_once(client, out, db):
    ended(client, (SAID, "x"), id="c1")
    log, _ = log_of(found("c1"))
    fetch(client, log)
    assert len(rows(db, Review)) == 1


@pytest.mark.parametrize(("status", "answer"), [(500, None), (401, None), (200, {}), (200, []), (200, {"items": [{}], "total": 1})])
def test_a_log_that_cannot_be_read_is_tried_again_later(client, out, db, caplog, status, answer):
    log, _ = log_of(status=status, answer=answer)
    fetch(client, log)
    assert not rows(db, Outage)[0].looked_up and rows(db, Review) == []
    assert KEY not in caplog.text and RAMESH not in caplog.text


def test_english_of_another_length_is_left_out(client, out, db):
    log, _ = log_of(found("c1", translate_transcript=[{"role": "user", "text": "Worked a full day"}]))
    fetch(client, log)
    [review] = rows(db, Review)
    assert review.draft["fields"]["summary"] == SAID and review.draft["fields"]["summary_en"] == ""
