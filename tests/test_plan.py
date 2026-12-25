from sqlmodel import select

from app.models import PlanLine
from tests.conftest import PIN, SECRET, person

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


DONE = {"summary": "चिनाई पूरी हुई", "summary_en": "Brick work is finished", "blocked": False, "finished_task": True}


def test_worker_marks_the_task_done_by_voice(client, db, call):
    phone = call()
    reply = phone.speak("चिनाई पूरी हो गई", DONE, topic="work_update", finished=0.95)
    assert "पूरा हो गया लिखूँ" in reply and "Done, Brick work, third floor" in reply.replace("&#39;", "'")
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
    other.speak("107 का काम पूरा", person(employee_id="107"), DONE, topic="work_update", for_other=0.9, finished=0.99)
    other.yes()
    assert all(line.done_at is None for line in lines(db, "2026-12-25").values())


def test_agent_marks_the_task_done(client, db):
    body = {"interaction_id": "1", "phone": "+910000000001", "summary_en": "Finished"}
    headers = {"Authorization": f"Bearer {SECRET}"}
    asked = body | {"blocked": "false", "finished_task": "true"}
    draft = client.post("/tools/work-update", json=asked, headers=headers).json()
    client.post("/tools/confirm", json=body | {"draft_id": draft["draft_id"], "answer": "yes"}, headers=headers)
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
