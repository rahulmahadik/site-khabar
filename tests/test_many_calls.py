"""Many calls at the same moment must not wait for each other."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

from sqlalchemy.exc import TimeoutError as NoConnection
from sqlmodel import Session, text

from app.db import make_engine
from app.sarvam import SarvamUnavailable
from tests.conftest import BEARER


def test_more_connections_than_the_server_has_threads(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'site.db'}", pool_timeout=1)
    opened = [Session(engine) for _ in range(60)]
    try:
        assert all(session.exec(text("SELECT 1")).scalar() == 1 for session in opened)
    except NoConnection as problem:
        raise AssertionError("A call had to wait for a connection") from problem
    finally:
        for session in opened:
            session.close()


def test_a_failing_call_does_not_hold_up_the_others(client, sarvam, monkeypatch):
    """The sentence to say after a failure is looked up while others are served."""
    looking_up, others_were_served = Event(), Event()

    def slowly(_request, _fields):
        looking_up.set()
        others_were_served.wait(10)
        return "hi-IN"

    def fail(*_given):
        raise SarvamUnavailable("decisions")

    monkeypatch.setattr("app.tools.language_after_failure", slowly)
    monkeypatch.setattr("app.tools.hear", fail)
    with ThreadPoolExecutor(5) as pool:
        body = {"interaction_id": "a", "phone": "+910000000001", "words": "आज पूरा दिन"}
        failing = [pool.submit(client.post, "/tools/request", json=body, headers=BEARER) for _ in range(4)]
        assert looking_up.wait(10)
        assert client.get("/health").status_code == 200
        in_time = not any(one.done() for one in failing)
        others_were_served.set()
        assert in_time
        assert all(one.result().json()["status"] == "failed" for one in failing)
