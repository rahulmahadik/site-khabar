from sqlmodel import select

from app.models import PlanLine
from tests.conftest import PIN, person, sign_in_as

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
    client.post("/plan?day=2026-12-25", data={f"work-{worker_id}": "" for worker_id in lines(db, "2026-12-25")})
    assert lines(db, "2026-12-25") == {}
    assert "अभी दर्ज नहीं है" in call().speak("आज क्या काम है", topic="todays_work")


def test_a_page_opened_before_a_worker_was_added_keeps_their_line(client, db):
    client.post(TOMORROW, data={"work-1": "Plaster", "work-2": "Carry bricks"})
    client.post(TOMORROW, data={"work-1": "Paint"})
    assert {worker_id: line.text for worker_id, line in lines(db, "2026-12-26").items()} == {1: "Paint", 2: "Carry bricks"}


def test_failed_translation_can_be_tried_again(client, db, sarvam):
    sarvam.fail_on = {"translate"}
    page = client.post(TOMORROW, data={"work-4": "Tie steel"}).text
    assert "Not translated yet" in page
    sarvam.fail_on = set()
    client.post(TOMORROW, data={"work-4": "Tie steel"})
    assert lines(db, "2026-12-26")[4].spoken == "[bn-IN] Tie steel"


def test_a_translation_with_another_room_is_not_told(client, db, call, sarvam, monkeypatch):
    monkeypatch.setattr(sarvam, "translate", lambda *_: "पाँचवीं मंज़िल पर प्लास्टर, कमरा 502")
    page = client.post("/plan?day=2026-12-25", data={"work-1": "Plaster, second floor, room 204"}).text
    assert "Not translated yet" in page and lines(db, "2026-12-25")[1].spoken == ""
    assert "आपका काम: Plaster, second floor, room 204।" in call().speak("आज क्या काम है", topic="todays_work")


def test_guests_only_look(client):
    sign_in_as(client, PIN)
    assert "Save the plan" not in client.get("/plan").text
    assert client.post("/plan", data={}).status_code == 403


DONE = {"summary": "चिनाई पूरी हुई", "summary_en": "Brick work is finished", "blocked": False, "finished_task": True}


def test_worker_marks_the_task_done_by_voice(client, db, call):
    phone = call()
    reply = phone.speak("चिनाई पूरी हो गई", DONE, topic="work_update", finished=0.95)
    assert "आज का काम पूरा" in reply and "Done, Brick work, third floor" in reply
    assert lines(db, "2026-12-25")[1].done_at is None
    phone.yes()
    assert lines(db, "2026-12-25")[1].done_at is not None
    page = client.get("/plan").text
    assert "1 of 8 done" in page and "Done 25 Dec" in page


def test_part_of_a_task_or_another_phone_does_not_finish_it(db, call):
    phone = call()
    phone.speak("आधी दीवार हुई", DONE, topic="work_update", finished=0.6)
    phone.yes()
    other = call()
    other.speak("1007 का काम पूरा", person(employee_id="1007"), DONE, topic="work_update", for_other=0.9, finished=0.99)
    other.yes()
    assert all(line.done_at is None for line in lines(db, "2026-12-25").values())


def test_agent_marks_the_task_done(tool, yes, db):
    tool("work-update", summary_en="Finished", blocked="false", finished_task="true")
    yes()
    assert lines(db, "2026-12-25")[1].done_at is not None


def test_supervisor_can_open_a_task_again_and_a_new_task_starts_open(client, db):
    line = lines(db, "2026-12-25")[1]
    client.post(f"/plan/{line.id}/done", data={"done": "true"})
    assert "1 of 8 done" in client.get("/plan").text
    client.post(f"/plan/{line.id}/done", data={"done": "false"})
    assert lines(db, "2026-12-25")[1].done_at is None
    client.post(f"/plan/{line.id}/done", data={"done": "true"})
    client.post("/plan?day=2026-12-25", data={"work-1": "A new task"})
    assert lines(db, "2026-12-25")[1].done_at is None
    assert client.post("/plan/999/done", data={"done": "true"}).status_code == 404


def test_a_finished_task_stays_finished_when_translated_again(client, db, sarvam):
    sarvam.fail_on = {"translate"}
    client.post(TOMORROW, data={"work-1": "Plaster"})
    client.post(f"/plan/{lines(db, '2026-12-26')[1].id}/done", data={"done": "true"})
    sarvam.fail_on = set()
    client.post(TOMORROW, data={"work-1": "Plaster"})
    line = lines(db, "2026-12-26")[1]
    assert line.spoken == "[hi-IN] Plaster" and line.done_at is not None
