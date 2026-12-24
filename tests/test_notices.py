import pytest
from sqlmodel import select

from app.models import Notice
from tests.conftest import PIN, SECRET, person

BEARER = {"Authorization": f"Bearer {SECRET}"}
START = {"text": "Work starts at 8 tomorrow.", "days": "2"}


@pytest.fixture
def greeting(client):
    def hear(interaction, phone="+910000000001"):
        body = {"interaction_id": interaction, "phone": phone}
        return client.post("/tools/caller", json=body, headers=BEARER).json()["greeting"]

    return hear


def test_each_worker_hears_it_once_in_their_language(client, greeting):
    client.post("/announcements", data=START)
    first = greeting("1")
    assert "[hi-IN] Work starts at 8 tomorrow." in first
    assert greeting("1") == first
    assert "Work starts" not in greeting("2")
    assert "[bn-IN] Work starts at 8" in greeting("3", "+910000000004")
    assert "Heard by 2 of 8" in client.get("/announcements").text


def test_browser_calls_and_shared_phones_hear_it_too(client, call):
    client.post("/announcements", data=START)
    assert "Work starts at 8" in call().greeting
    shared = call.by_id(7)
    assert "Work starts" not in shared.greeting
    shared.speak("107", person(employee_id="107"))
    assert "Work starts at 8" in shared.yes()


def test_it_stops_when_asked(client, db, greeting):
    client.post("/announcements", data=START)
    client.post(f"/announcements/{db.exec(select(Notice)).one().id}/stop")
    assert "Work starts" not in greeting("1")
    assert "Finished" in client.get("/announcements").text


def test_english_is_used_when_it_cannot_be_translated(client, sarvam, greeting):
    sarvam.fail_on = {"translate"}
    client.post("/announcements", data=START)
    assert "Work starts at 8 tomorrow." in greeting("1")
    assert "Could not be translated into Bengali, Hindi" in client.get("/announcements").text


def test_wrong_and_guest_announcements_are_refused(client, db):
    for change in ({"text": ""}, {"days": "0"}, {"days": "61"}):
        assert client.post("/announcements", data=START | change).status_code == 422
    client.post("/logout")
    client.post("/login", data={"password": PIN})
    assert client.post("/announcements", data=START).status_code == 403
    assert db.exec(select(Notice)).all() == []
