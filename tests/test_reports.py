import re
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlmodel import select

from app.models import DailyReport, Report
from tests.conftest import FRIDAY, PIN

RECORD = {
    "summary": "तीसरी मंज़िल पर 200 ईंटें लगीं", "summary_en": "200 bricks were laid on the third floor",
    "work": [{"work_en": "Brick laying", "place_en": "Third floor", "quantity": 200, "unit_en": "bricks"}],
    "people": [{"trade_en": "Mason", "count": 2}, {"trade_en": "Helper", "count": 3}],
    "blocked_by_en": ["No cement"], "urgent_en": "",
}  # fmt: skip


@pytest.fixture
def speak(client, sarvam):
    def send(said="तीसरी मंज़िल पर 200 ईंटें लगीं", record=RECORD, turn_id=None, draft_id=None):
        sarvam.script, sarvam.records = {"said": said}, [record]
        data = {"turn_id": turn_id or str(uuid4())} | ({"draft_id": draft_id} if draft_id else {})
        audio = {"audio": ("speech", b"sound", "audio/webm")}
        return client.post("/reports/drafts", data=data, files=audio)

    return send


def draft_of(page):
    return re.search(r'name="draft_id" value="([\w-]+)"', page)[1]


def saved(db):
    db.expire_all()
    return db.exec(select(DailyReport).where(DailyReport.saved_at.is_not(None))).all()


def test_report_is_saved_only_after_the_check(client, db, speak):
    page = speak().text
    assert "Brick laying" in page and "200 bricks" in page and "सेव दबाइए" in page
    assert saved(db) == []
    assert "No daily report yet" in client.get("/reports").text
    page = client.post(f"/reports/{draft_of(page)}").text
    [report] = saved(db)
    assert report.people == 5
    assert "200 bricks were laid" in page
    assert "counts 5 people. The attendance register has 0" in page


def test_speaking_again_corrects_the_same_draft(client, db, sarvam, speak):
    draft_id = draft_of(speak().text)
    changed = RECORD | {"people": [{"trade_en": "Mason", "count": 4}]}
    page = speak("राजमिस्त्री चार थे", changed, draft_id=draft_id).text
    assert draft_of(page) == draft_id and "Mason: 4" in page
    assert sarvam.said_to_extract == "तीसरी मंज़िल पर 200 ईंटें लगीं\nराजमिस्त्री चार थे"
    client.post(f"/reports/{draft_id}")
    assert [report.people for report in saved(db)] == [4]


def test_resent_recording_is_heard_once(sarvam, speak):
    turn_id = str(uuid4())
    draft_id = draft_of(speak(turn_id=turn_id).text)
    sarvam.calls.clear()
    speak(turn_id=turn_id, draft_id=draft_id)
    speak(turn_id=turn_id)
    assert "dictate" not in sarvam.calls


def test_silence_and_failure_save_nothing(db, sarvam, speak):
    assert "could not hear" in speak("").text
    sarvam.fail_on = {"dictate"}
    assert speak().status_code == 503
    assert db.exec(select(DailyReport)).all() == []


def test_urgent_news_is_on_the_front_page(client, speak):
    page = speak(record=RECORD | {"urgent_en": "Crane has stopped"}).text
    client.post(f"/reports/{draft_of(page)}")
    assert "Crane has stopped" in client.get("/").text


def test_day_filter_and_export(client, speak):
    client.post(f"/reports/{draft_of(speak().text)}")
    assert "200 bricks were laid" in client.get("/reports?day=2026-12-25").text
    assert "No report was saved for this day" in client.get("/reports?day=2026-12-24").text
    text = client.get("/reports/export.csv").text
    assert "2026-12-25,Brick laying,Third floor,200,bricks,5,No cement" in text


def test_guests_cannot_report(client, speak):
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert client.get("/reports").status_code == 200
    assert client.get("/reports/new").status_code == 403
    assert speak().status_code == 403


def test_progress_of_an_older_day_is_found_among_many(client, db):
    day = FRIDAY - timedelta(days=3)
    for number in range(40):
        db.add(
            Report(
                draft_id=str(number), worker_id=1, topic="work_update", routed_to="supervisor", status="noted",
                said="", summary_en=f"Wall {number}", created_at=FRIDAY if number else day,
            )
        )  # fmt: skip
    db.commit()
    assert "Wall 0" in client.get(f"/reports?day={day.date()}").text
