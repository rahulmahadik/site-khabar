"""What still works, and what is said, when the app, the database or Sarvam does not answer."""

import sqlite3
import time
from datetime import timedelta
from threading import Event, Thread
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event
from sqlmodel import Session, select

from app import watch
from app.db import make_engine, plain_default
from app.health import OLD_AFTER_SECONDS, PHONE, REST_SECONDS, STOP_AFTER, Health
from app.languages import NAMES, say
from app.missed import free_unfinished_turns, note_alive
from app.models import Alert, Alive, Attendance, Outage, Report, Turn, utc_now
from app.sarvam import Sarvam, SarvamUnavailable
from app.templating import LANGUAGE_COOKIE
from tests.conftest import BEARER, RAMESH
from tests.test_worker_line import ADVANCE, FULL, NOTE

MODELS = ["transcribe", "dictate", "decide", "extract", "translate", "speak", "read_challan"]
TOOL_LIMIT = 10


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def locked(engine):
    def lock():
        other = sqlite3.connect(engine.url.database, timeout=5, check_same_thread=False)
        other.execute("BEGIN EXCLUSIVE")
        held.append(other)

    held = []
    yield lock
    for other in held:
        other.close()


@pytest.fixture
def broken(monkeypatch):
    def fail(*_args, **_more):
        raise RuntimeError

    monkeypatch.setattr("app.tools.prepare", fail)
    return monkeypatch


@pytest.mark.parametrize("down", [*([name] for name in MODELS), MODELS])
def test_the_phone_needs_no_model_for_attendance_and_danger(tool, db, sarvam, down):
    sarvam.fail_on = set(down)
    draft = tool("attendance", day="today", part="full")
    assert tool("confirm", draft_id=draft["draft_id"], answer="yes")["status"] == "saved"
    danger = tool("safety", danger="true", summary="रेलिंग टूटी है")
    assert danger["say"].startswith(say("hi-IN", "danger"))
    assert len(rows(db, Attendance)) == 1 and [alert.said for alert in rows(db, Alert)] == ["रेलिंग टूटी है"]
    assert not {"transcribe", "decide", "extract", "speak"} & set(sarvam.calls)


def test_a_report_keeps_the_workers_words_and_is_translated_later(tool, client, db, sarvam):
    sarvam.fail_on = {"translate"}
    draft = tool("safety", danger="true", summary="रेलिंग टूटी है")
    assert tool("confirm", draft_id=draft["draft_id"], answer="yes")["status"] == "saved"
    page = client.get("/issues").text
    assert "रेलिंग टूटी है" in page and "[en-IN]" not in page
    sarvam.fail_on = set()
    client.app.state.tried.clear()
    client.get("/issues")
    assert "[en-IN] रेलिंग टूटी है" in client.get("/issues").text


@pytest.mark.parametrize("path", ["caller", "attendance", "safety"])
def test_a_locked_database_is_answered_in_time_and_never_called_saved(tool, db, locked, path):
    locked()
    began = time.monotonic()
    answer = tool(path, day="today", part="full", summary="आग")
    assert time.monotonic() - began < TOOL_LIMIT / 2
    assert answer["status"] == "failed" and answer["say"] in {
        say("hi-IN", "danger_unsure" if path == "safety" else "try_again")
    }


def test_a_full_disk_is_never_called_saved(tool, engine, db):
    with engine.connect() as connection:
        pages = connection.exec_driver_sql("PRAGMA page_count").scalar()

    @event.listens_for(engine, "checkout")
    def no_more_room(connection, *_):
        connection.execute(f"PRAGMA max_page_count={pages}")

    for number in range(400):
        answer = tool("safety", interaction=str(number), danger="true", summary="रेलिंग " * 60)
        if answer["status"] == "failed":
            break
    assert answer["say"] == say("hi-IN", "danger_unsure")


@pytest.mark.parametrize("code", NAMES)
def test_the_second_failure_says_to_call_later_and_a_new_call_starts_again(tool, broken, code):
    ask = {"day": "today", "part": "full", "language_name": NAMES[code]}
    said = [tool("attendance", **ask)["say"] for _ in range(3)]
    assert said == [say(code, "try_again"), say(code, "app_down"), say(code, "app_down")]
    assert tool("attendance", interaction="another", **ask)["say"] == say(code, "try_again")


@pytest.mark.parametrize("code", NAMES)
def test_danger_always_says_to_move_away(tool, db, monkeypatch, code):
    ask = {"summary": "x", "language_name": NAMES[code]}
    with monkeypatch.context() as patch:
        patch.setattr("app.tools.find_call", lambda *_: 1 / 0)
        for _ in range(3):
            assert tool("safety", **ask)["say"] == say(code, "danger_unsure")
    assert rows(db, Alert) == []


@pytest.mark.parametrize("code", NAMES)
def test_a_danger_on_the_console_counts_even_if_its_report_fails(tool, db, broken, code):
    answer = tool("safety", summary="x", language_name=NAMES[code])
    assert (answer["status"], answer["say"]) == ("done", say(code, "danger"))
    assert len(rows(db, Alert)) == 1


def test_a_report_repeated_after_a_failure_is_saved_once(tool, db, monkeypatch):
    draft = tool("advance", amount_rupees=500)["draft_id"]
    saved = tool("confirm", draft_id=draft, answer="yes")
    with monkeypatch.context() as patch:
        patch.setattr("app.tools.find_call", lambda *_: 1 / 0)
        assert tool("confirm", draft_id=draft, answer="yes")["status"] == "failed"
    assert tool("confirm", draft_id=draft, answer="yes") == saved
    assert len(rows(db, Report)) == 1


def test_a_thinking_model_does_not_hold_up_a_phone_call(call, client, sarvam, db):
    phone = call()
    phone.speak("पूरा दिन", FULL, topic="attendance")
    thinking, go_on, decide = Event(), Event(), sarvam.decide

    def slow(state, questions):
        thinking.set()
        go_on.wait(10)
        return decide(state, questions)

    sarvam.decide, sarvam.script = slow, {"said": "हाँ", "answer": {"yes": 0.97}}
    browser = Thread(target=phone.send)
    browser.start()
    assert thinking.wait(10)
    body = {"interaction_id": "z", "phone": RAMESH, "danger": "true", "summary": "आग"}
    answer = client.post("/tools/safety", json=body, headers=BEARER).json()
    go_on.set()
    browser.join()
    assert answer["say"].startswith(say("hi-IN", "danger")) and len(rows(db, Alert)) == 1


def test_what_was_saved_stays_saved_when_the_next_thing_fails(call, sarvam, db):
    phone = call()
    phone.speak("पूरा दिन किया, दो हज़ार चाहिए", FULL, attendance=0.95, advance=0.9)
    sarvam.fail_on = {"extract"}
    turn = str(uuid4())
    reply = phone.speak("हाँ", answer={"yes": 0.97}, turn_id=turn)
    assert say("hi-IN", "saved") in reply and say("hi-IN", "anything_else") in reply
    assert len(rows(db, Attendance)) == 1 and rows(db, Report) == []
    assert say("hi-IN", "saved") in phone.speak("हाँ", answer={"yes": 0.97}, turn_id=turn)
    sarvam.fail_on = set()
    assert "2000" in phone.speak("और बोलो", ADVANCE)
    phone.yes()
    assert len(rows(db, Attendance)) == len(rows(db, Report)) == 1


def connected(clock, *answers):
    """The real SDK in front of a server that answers with these, the last one again and again."""
    asked, left = [], list(answers)

    def server(request):
        asked.append(request)
        answer = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json={"request_id": "1", "translated_text": "ok", "source_language_code": "hi-IN"})

    client = httpx.Client(transport=httpx.MockTransport(server))
    return Sarvam("test-key", httpx_client=client, health=Health(clock)), asked


def ask(sarvam):
    return sarvam.translate("ठीक", "hi-IN", "en-IN")


@pytest.mark.parametrize("first", [500, 503, 429, httpx.ConnectError("no")])
def test_a_short_problem_gets_one_more_try(monkeypatch, clock, first):
    monkeypatch.setattr("app.sarvam.RETRY_AFTER", 0)
    sarvam, asked = connected(clock, first, 200)
    assert ask(sarvam) == "ok" and len(asked) == 2


@pytest.mark.parametrize(("answer", "tries"), [(500, 2), (httpx.ReadTimeout("slow"), 1), (400, 1), (403, 1)])
def test_there_is_never_a_third_try_or_a_second_wait(monkeypatch, clock, answer, tries):
    monkeypatch.setattr("app.sarvam.RETRY_AFTER", 0)
    sarvam, asked = connected(clock, answer)
    with pytest.raises(SarvamUnavailable):
        ask(sarvam)
    assert len(asked) == tries


def test_a_failing_service_gets_a_rest_and_is_tried_again(clock):
    sarvam, asked = connected(clock, *[httpx.ReadTimeout("slow")] * STOP_AFTER, 200)
    for _ in range(STOP_AFTER + 5):
        with pytest.raises(SarvamUnavailable):
            ask(sarvam)
    assert len(asked) == STOP_AFTER
    clock.now = REST_SECONDS + 1
    assert ask(sarvam) == "ok" and ask(sarvam) == "ok"


def test_a_wrong_request_does_not_make_a_service_rest(clock):
    sarvam, asked = connected(clock, 400)
    for _ in range(STOP_AFTER + 2):
        with pytest.raises(SarvamUnavailable):
            ask(sarvam)
    assert len(asked) == STOP_AFTER + 2


def test_trouble_is_told_and_goes_away(clock):
    health = Health(clock)
    for _ in range(STOP_AFTER):
        assert health.trouble() == ""
        health.failed("translation")
    assert health.trouble() == "sarvam"
    health.failed(PHONE)
    assert health.trouble() == "phone"
    health.worked(PHONE)
    health.worked("translation")
    assert health.trouble() == ""
    health.failed(PHONE)
    clock.now = OLD_AFTER_SECONDS
    assert health.trouble() == ""


def test_one_broken_call_is_not_blamed_on_sarvam(tool, client, broken):
    for _ in range(STOP_AFTER):
        tool("attendance", day="today", part="full")
    assert client.app.state.health.trouble() == "phone"
    tool("caller", interaction="another")
    assert client.app.state.health.trouble() == ""


def test_the_console_says_what_still_works_until_it_is_over(tool, client, broken):
    words = "The phone line could not save something just now."
    assert words not in client.get("/").text
    tool("attendance", day="today", part="full")
    for path in ("/", "/attendance", "/live"):
        page = client.get(path).text
        assert page.count(words) == 1 and "Fill in attendance by hand" in page
    client.cookies.set(LANGUAGE_COOKIE, "hi")
    assert "फ़ोन लाइन अभी कुछ दर्ज नहीं कर पाई।" in client.get("/live").text
    client.cookies.delete(LANGUAGE_COOKIE)
    tool("caller", interaction="another")
    assert words not in client.get("/live").text


def test_the_console_says_when_sarvam_does_not_answer(client):
    for _ in range(STOP_AFTER):
        client.app.state.health.failed("translation")
    assert "Sarvam is not answering just now." in client.get("/live").text


def test_health_needs_no_sign_in_and_tells_nothing_about_the_site(visitor):
    answer = visitor.get("/health")
    assert (answer.status_code, answer.json()) == (200, {"records": "ok", "sarvam": "ok"})
    for _ in range(STOP_AFTER):
        visitor.app.state.health.failed("translation")
    answer = visitor.get("/health")
    assert (answer.status_code, answer.json()) == (200, {"records": "ok", "sarvam": "failing"})


def test_health_fails_when_nothing_can_be_written(visitor, locked):
    locked()
    assert visitor.get("/health").status_code == 503


def test_health_fails_when_the_disk_is_nearly_full(visitor, monkeypatch):
    monkeypatch.setattr("app.watch.ENOUGH_ROOM", 1 << 80)
    assert visitor.get("/health").json()["records"] == "failing"


def test_a_time_without_the_app_is_written_down_once(db):
    db.exec(Alive.__table__.delete())
    now, health = utc_now(), Health()
    for minutes in (0, 0.5, 1, 30, 30.5):
        note_alive(db, health, now + timedelta(minutes=minutes))
    [outage] = rows(db, Outage)
    assert outage.ended_at - outage.began_at == timedelta(minutes=29)


def test_a_time_of_failing_tools_is_written_down_once(db):
    health, now = Health(), utc_now()
    health.failed(PHONE)
    health.failed(PHONE)
    note_alive(db, health, now)
    note_alive(db, health, now)
    assert len(rows(db, Outage)) == 1 and health.phone_trouble is None


def test_the_watch_goes_on_after_a_failure(client, db, monkeypatch):
    client.app.state.health.failed(PHONE)
    watch.look(client.app.state, 1)
    assert len(rows(db, Outage)) == 1


def test_a_recording_cut_off_by_a_crash_can_be_sent_again(call, db, client, engine):
    phone = call()
    turn = str(uuid4())
    db.add(Turn(id=turn, call_id=phone.path.split("/")[3], started_at=utc_now()))
    db.commit()
    phone.sarvam.script = {"said": "दो हज़ार एडवांस", "advance": 0.95}
    phone.sarvam.records = [ADVANCE]
    assert phone.send(turn).status_code == 409
    with Session(engine) as session:
        free_unfinished_turns(session)
    assert "2000" in phone.send(turn).text


def test_an_upgrade_cut_off_by_a_crash_leaves_the_old_database(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    make_engine(f"sqlite:///{path}").dispose()
    with sqlite3.connect(path) as old:
        old.execute("ALTER TABLE worker DROP COLUMN language")
        old.execute("ALTER TABLE worker DROP COLUMN verified")

    def columns():
        with sqlite3.connect(path) as found:
            return {row[1] for row in found.execute("PRAGMA table_info(worker)")}

    made = []

    def crash(column):
        made.append(column.name)
        if len(made) == 2:
            raise KeyboardInterrupt
        return plain_default(column)

    with monkeypatch.context() as patch:
        patch.setattr("app.db.plain_default", crash)
        with pytest.raises(KeyboardInterrupt):
            make_engine(f"sqlite:///{path}")
    assert len(made) == 2 and not {"language", "verified"} & columns()
    make_engine(f"sqlite:///{path}").dispose()
    assert {"language", "verified"} <= columns()


def test_danger_words_reach_the_console_when_the_model_is_slow(call, sarvam, db):
    phone = call()
    sarvam.script, sarvam.fail_on = {"said": "यहाँ आग लगी है"}, {"decide", "extract"}
    assert say("hi-IN", "danger") in phone.send().text
    assert len(rows(db, Alert)) == 1
    sarvam.fail_on = set()
    phone.speak("आग", NOTE)
    assert len(rows(db, Alert)) == 1
