"""Many calls at the same moment. The load test found that they once waited for each other."""

import time
from concurrent.futures import ThreadPoolExecutor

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
    """The line to say after a failure is looked up while others are served."""
    def slowly(_request, _fields):
        time.sleep(1)
        return "hi-IN"

    def fail(*_given):
        raise SarvamUnavailable("decisions")

    monkeypatch.setattr("app.tools.language_after_failure", slowly)
    monkeypatch.setattr("app.tools.hear", fail)
    with ThreadPoolExecutor(5) as pool:
        body = {"interaction_id": "a", "phone": "+910000000001", "words": "आज पूरा दिन"}
        failing = [pool.submit(client.post, "/tools/request", json=body, headers=BEARER) for _ in range(4)]
        time.sleep(0.2)
        began = time.monotonic()
        assert client.get("/health").status_code == 200
        assert time.monotonic() - began < 0.7
        assert all(one.result().json()["status"] == "failed" for one in failing)
