from sqlmodel import select

from app.models import PlanLine
from tests.conftest import PIN

TOMORROW = "/plan?day=2026-12-26"


def lines(db, day):
    db.expire_all()
    return {line.worker_id: line for line in db.exec(select(PlanLine)) if str(line.day) == day}


def test_plan_is_translated_and_heard(client, db, call, sarvam):
    client.post("/plan?day=2026-12-25", data={"work-1": "Plaster, fourth floor"})
    line = lines(db, "2026-12-25")[1]
    assert (line.text, line.spoken) == ("Plaster, fourth floor", "[hi-IN] Plaster, fourth floor")
    reply = call().speak("आज क्या काम है", topic="todays_work")
    assert "आपका काम: [hi-IN] Plaster, fourth floor।" in reply


def test_only_changed_lines_are_translated(client, sarvam):
    client.post(TOMORROW, data={"work-1": "Plaster", "work-2": "Carry bricks"})
    sarvam.calls.clear()
    client.post(TOMORROW, data={"work-1": "Plaster", "work-2": "Carry sand"})
    assert sarvam.calls == ["translate"]


def test_emptied_line_is_removed(client, db, call):
    client.post("/plan?day=2026-12-25", data={})
    assert lines(db, "2026-12-25") == {}
    assert "अभी दर्ज नहीं है" in call().speak("आज क्या काम है", topic="todays_work")


def test_failed_translation_can_be_tried_again(client, db, sarvam):
    sarvam.fail_on = {"translate"}
    page = client.post(TOMORROW, data={"work-4": "Tie steel"}).text
    assert "Not translated yet" in page
    sarvam.fail_on = set()
    client.post(TOMORROW, data={"work-4": "Tie steel"})
    assert lines(db, "2026-12-26")[4].spoken == "[bn-IN] Tie steel"


def test_guests_only_look(client):
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert "Save the plan" not in client.get("/plan").text
    assert client.post("/plan", data={}).status_code == 403
