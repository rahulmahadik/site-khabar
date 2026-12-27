"""Two sentences at the same moment in one call are heard one after the other, and both are kept."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from sqlmodel import Session, select

from app import conversation, tools
from app.conversation import one_by_one
from app.models import Alert, Call, Report, Turn
from app.samples import SAYINGS, WithSamples
from app.sarvam import SarvamUnavailable, within
from tests.conftest import BEARER, RAMESH
from tests.test_tools import rows

HI = "hi-IN"


def words(key):
    return SAYINGS[key]["words"][HI]


@pytest.fixture
def slow(client, sarvam):
    """The ready sentences, with a model that takes its time."""
    class Slow(WithSamples):
        def decide(self, *given):
            time.sleep(0.3)
            return super().decide(*given)

    sarvam.ready = False
    client.app.state.demo, client.app.state.sarvam = True, Slow(sarvam)


def together(send, *given):
    with ThreadPoolExecutor(len(given)) as pool:
        return list(pool.map(send, given))


@pytest.fixture
def send(call, client):
    path = call().path
    return lambda said, turn_id="": client.post(path, data={"turn_id": turn_id or str(uuid4()), "words": said})


@pytest.fixture
def tell(client):
    """One tool of the phone agent."""
    def use(given):
        path, body = given
        return client.post(f"/tools/{path}", json={"interaction_id": "1", "phone": RAMESH, **body}, headers=BEARER).json()

    use(("caller", {}))
    return use


def test_two_sentences_in_the_browser_are_both_noted(slow, send, db):
    pages = together(send, words("attendance"), words("advance"), words("leave"))
    assert [page.status_code for page in pages] == [200] * 3
    [call] = rows(db, Call)
    assert sorted(note["topic"] for note in call.noted) == ["advance", "attendance", "leave"]


def test_two_sentences_on_the_phone_are_both_noted(slow, tell, db):
    day = {"day": "today", "part": "full", "overtime_said": False}
    answers = together(tell, ("request", {"words": words("advance")}), ("request", {"words": words("leave")}), ("attendance", day))
    assert {answer["status"] for answer in answers} == {"done"}
    [call] = rows(db, Call)
    assert sorted(note["topic"] for note in call.noted) == ["advance", "attendance", "leave"]


def test_a_yes_and_a_new_sentence_at_the_same_moment_lose_nothing(slow, tell, db):
    tell(("request", {"words": words("advance")}))
    asked = tell(("request", {"finished": True}))
    yes = {"draft_id": asked["draft_id"], "answer": "yes"}
    together(tell, ("request", {"words": words("leave")}), ("confirm", yes))
    noted = [note["topic"] for note in rows(db, Call)[0].noted]
    saved = [report.topic for report in rows(db, Report)]
    assert sorted(noted + saved) == ["advance", "leave"]


def test_what_comes_after_the_end_is_not_noted(slow, send, db, monkeypatch):
    send(words("advance"))
    send(words("done"))
    ends, taken = Event(), conversation.Conversation.reply

    def reply(self):
        ends.set()
        time.sleep(0.3)
        return taken(self)

    monkeypatch.setattr(conversation.Conversation, "reply", reply)
    with ThreadPoolExecutor(2) as pool:
        yes = pool.submit(send, words("yes"))
        assert ends.wait(5)
        late = pool.submit(send, words("leave"))
        assert (yes.result().status_code, late.result().status_code) == (200, 409)
    assert rows(db, Call)[0].noted == [] and len(rows(db, Turn)) == 3


@pytest.fixture
def busy(engine, send, db):
    """Another sentence of this call is still being heard."""
    begun, done = Event(), Event()

    def hold():
        with Session(engine) as session, one_by_one(session, session.exec(select(Call)).one()):
            begun.set()
            done.wait(10)

    with ThreadPoolExecutor(1) as pool:
        pool.submit(hold)
        assert begun.wait(5)
        yield done
        done.set()


def test_nobody_waits_for_ever(slow, send, busy, db, monkeypatch):
    monkeypatch.setattr(conversation, "LONGEST_WAIT", 0.2)
    turn_id = str(uuid4())
    assert send(words("advance"), turn_id).status_code == 503
    assert rows(db, Turn) == [] and rows(db, Call)[0].noted == []
    busy.set()
    monkeypatch.undo()
    # The page sends the same sentence again.
    assert send(words("advance"), turn_id).status_code == 200
    assert [note["topic"] for note in rows(db, Call)[0].noted] == ["advance"]


def test_a_danger_is_kept_when_the_wait_is_too_long(slow, send, busy, db, monkeypatch):
    monkeypatch.setattr(conversation, "LONGEST_WAIT", 0.2)
    page = send(words("danger"))
    assert page.status_code == 200 and len(rows(db, Alert)) == 1


@pytest.mark.parametrize("path, body", [("request", {"finished": True}), ("confirm", {"answer": "yes"}), ("advance", {"amount_rupees": 2000})])
def test_the_phone_agent_gets_an_answer_before_it_gives_up(slow, tell, engine, monkeypatch, path, body):
    monkeypatch.setattr(tools, "ANSWER_WITHIN", 0.3)
    began = time.monotonic()
    with Session(engine) as session, one_by_one(session, session.exec(select(Call)).one()), ThreadPoolExecutor(1) as pool:
        reply = pool.submit(tell, (path, body)).result()
    assert reply["status"] == "failed" and time.monotonic() - began < 3


def test_no_time_left_is_no_wait_without_an_end(engine, busy):
    began = time.monotonic()
    with Session(engine) as session, within(-5), pytest.raises(SarvamUnavailable):
        with one_by_one(session, session.exec(select(Call)).one()):
            raise AssertionError("it is still busy")
    assert time.monotonic() - began < 2


def test_two_calls_do_not_wait_for_each_other(slow, busy, call, client):
    other = call("Sunita Devi")
    page = client.post(other.path, data={"turn_id": str(uuid4()), "words": words("advance")})
    assert page.status_code == 200


def test_a_failure_lets_the_next_one_in(engine, send):
    with Session(engine) as session:
        call = session.exec(select(Call)).one()
        with pytest.raises(ValueError), one_by_one(session, call):
            raise ValueError
        with one_by_one(session, call):
            pass
    assert call.id not in conversation.HEARING
