"""What happens when Sarvam 105B does not fill in a record: an open model on Token Factory gets the same request."""

import json

import httpx
import pytest

from app.health import REST_SECONDS, STOP_AFTER, Health
from app.sarvam import Sarvam, SarvamUnavailable
from app.templating import LANGUAGE_COOKIE
from app.topics import AttendanceShape
from tests.test_down import Clock
from tests.test_sarvam import RECORD, chat_answer

MAIN, BACKUP = "sarvam-105b", "gemma4"


@pytest.fixture
def service(monkeypatch):
    """The real SDK in front of a server that has one answer for each model."""
    monkeypatch.setattr("app.sarvam.RETRY_AFTER", 0)

    def start(**answers):
        def server(request):
            sent.append(json.loads(request.read()))
            answer = answers["main" if sent[-1]["model"] == MAIN else "backup"]
            if isinstance(answer, int):
                return httpx.Response(answer, json={})
            return httpx.Response(200, json=chat_answer(answer))

        clock = Clock()
        health = Health(clock)
        client = httpx.Client(transport=httpx.MockTransport(server))
        return Sarvam("test-key", httpx_client=client, health=health), health, clock, answers

    sent = start.sent = []
    return start


def fill(sarvam):
    return sarvam.extract("Copy only what was said.", "आधा दिन", AttendanceShape)


@pytest.mark.parametrize("broken", [500, 503, 403, 400, "not a record", '{"day": "someday"}'])
def test_the_backup_gets_the_same_request(service, broken):
    sarvam, *_ = service(main=broken, backup=json.dumps(RECORD))
    assert fill(sarvam) == AttendanceShape(**RECORD)
    first, last = service.sent[0], service.sent[-1]
    assert (first["model"], last["model"]) == (MAIN, BACKUP)
    assert {**first, "model": ""} == {**last, "model": ""}


def test_the_backup_is_not_asked_while_the_main_model_works(service):
    sarvam, health, *_ = service(main=json.dumps(RECORD), backup=500)
    assert fill(sarvam).part == "half" and [sent["model"] for sent in service.sent] == [MAIN]
    assert health.trouble() == ""


@pytest.mark.parametrize("answer", [500, "not a record", '{"day": "someday"}'])
def test_the_same_checks_apply_to_the_backup(service, answer):
    sarvam, *_ = service(main=500, backup=answer)
    with pytest.raises(SarvamUnavailable):
        fill(sarvam)


def test_a_resting_model_is_skipped_and_tried_again(service):
    sarvam, health, clock, answers = service(main=500, backup=json.dumps(RECORD))
    for _ in range(STOP_AFTER):
        assert health.trouble() == ""
        fill(sarvam)
    assert health.trouble() == "backup"
    service.sent.clear()
    fill(sarvam)
    assert [sent["model"] for sent in service.sent] == [BACKUP]
    clock.now, answers["main"] = REST_SECONDS + 1, json.dumps(RECORD)
    fill(sarvam)
    assert service.sent[-1]["model"] == MAIN and health.trouble() == ""


def test_both_down_is_told_as_sarvam_down(service):
    sarvam, health, *_ = service(main=500, backup=500)
    for _ in range(STOP_AFTER):
        with pytest.raises(SarvamUnavailable):
            fill(sarvam)
    assert health.trouble() == "sarvam"


def test_without_a_key_nothing_is_asked(service):
    sarvam, *_ = service(main=500, backup=json.dumps(RECORD))
    sarvam.ready = False
    with pytest.raises(SarvamUnavailable):
        fill(sarvam)
    assert service.sent == []


def test_the_console_says_calmly_that_the_backup_is_in_use(client):
    for _ in range(STOP_AFTER):
        client.app.state.health.failed("chat")
    page = client.get("/").text
    assert "A backup model is filling in the records just now." in page
    assert "Sarvam is not answering just now." not in page and "by hand" not in client.get("/live").text
    assert client.get("/health").json()["sarvam"] == "ok"
    client.cookies.set(LANGUAGE_COOKIE, "hi")
    assert "बैकअप मॉडल" in client.get("/live").text
