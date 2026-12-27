"""A tapped sentence in the demo is understood and spoken by the real models. The stored answer only helps out."""

import re
from html import unescape
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import budget, samples
from app.models import Report
from app.public_demo import COOKIE, PublicDemo
from app.samples import SAYINGS
from app.site_words import nothing_more
from tests.conftest import TapSarvam

HTMX = {"HX-Request": "true"}
BOTH = "<span>Understood by Prism, Sarvam 105B</span>"
ADVANCE, DONE, YES = (SAYINGS[key]["words"]["hi-IN"] for key in ("advance", "done", "yes"))


@pytest.fixture
def service():
    return TapSarvam()


@pytest.fixture
def site(tmp_path, service):
    (tmp_path / "copies").mkdir()
    return PublicDemo(tmp_path / "copies", tmp_path / "spent.json", service)


@pytest.fixture
def tapper(site):
    client = TestClient(site)
    client.get("/today")
    return client


def begin(client):
    return re.search(r"/voice/calls/([\w-]+)/turns", client.get("/try").text)[1]


def tap(client, call_id, words):
    return client.post(f"/voice/calls/{call_id}/turns", data={"turn_id": str(uuid4()), "words": words}, headers=HTMX).text


def voice(client, page):
    given = {"stored": "true"} if "data-stored" in page else {}
    return client.post(re.search(r'data-voice-at="([^"]+)"', page)[1], data=given).text


def test_a_tap_is_understood_by_the_models_and_then_spoken(tapper, service, site):
    page = tap(tapper, begin(tapper), ADVANCE)
    assert BOTH in page and {"decide", "split"} <= set(service.calls) and "speak" not in service.calls
    spent = site.budget._spent["everyone"]
    said = voice(tapper, page)
    assert "<span>Spoken by Bulbul</span>" in said and "data-clips='[]'" not in said
    assert site.budget._spent["everyone"] > spent > 0


def test_a_whole_tapped_talk_is_saved(tapper, site):
    call_id = begin(tapper)
    with Session(site.copies[tapper.cookies[COOKIE]].app.state.engine) as session:
        before = len(session.exec(select(Report)).all())
        pages = [tap(tapper, call_id, words) for words in (ADVANCE, DONE, YES)]
        assert "data-ended" in pages[-1] and len(session.exec(select(Report)).all()) == before + 1
    assert all("Spoken by Bulbul" in voice(tapper, page) for page in pages)


@pytest.mark.parametrize("why", ["failing", "slow", "used up"])
def test_the_stored_answer_helps_out_and_names_no_product(tapper, service, site, monkeypatch, why):
    call_id = begin(tapper)
    if why == "failing":
        service.fail_on = {"decide", "extract", "split"}
    elif why == "slow":
        monkeypatch.setattr(samples, "FOR_A_TAP", 0.05)
        service.wait = 0.06
    else:
        site.budget.used_up("", "")
        site.budget._spent["everyone"] = budget.FOR_A_DAY
    page = tap(tapper, call_id, ADVANCE)
    assert "2000" in page and "data-stored" in page
    assert "Understood by" not in page and " by " not in unescape(voice(tapper, page))


def test_the_voice_is_only_for_an_answer_of_this_visitor(tapper, site):
    address = re.search(r'data-voice-at="([^"]+)"', tap(tapper, begin(tapper), ADVANCE))[1]
    other = TestClient(site)
    other.get("/today")
    assert other.post(address, follow_redirects=False).status_code != 200
    assert tapper.post(address[:-10] + "0000/voice", follow_redirects=False).status_code != 200


def test_nobody_can_empty_the_credits_by_tapping(tapper, service, site):
    call_id = begin(tapper)
    site.budget.used_up("", "")
    site.budget._spent[tapper.cookies[COOKIE]] = budget.FOR_A_VISITOR - 4
    for _ in range(60):
        call_id = begin(tapper) if "data-ended" in voice(tapper, tap(tapper, call_id, ADVANCE)) else call_id
    assert site.budget._spent[tapper.cookies[COOKIE]] <= budget.FOR_A_VISITOR
    asked = len(service.calls)
    assert "2000" in tap(tapper, call_id, ADVANCE)
    assert len(service.calls) - asked <= 1


def test_only_the_demo_asks_for_the_voice_by_itself(client):
    assert client.post(f"/voice/calls/{uuid4()}/turns/{uuid4()}/voice", headers=HTMX).status_code == 404


@pytest.mark.parametrize("words", SAYINGS["done"]["words"].values(), ids=SAYINGS["done"]["words"])
def test_plain_code_knows_the_ready_sentence_that_ends_a_talk(words):
    assert nothing_more(words)
