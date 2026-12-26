from tests.test_worker_line import HALF


def test_call_shows_what_was_said_and_saved(client, call):
    phone = call()
    phone.speak("आधा दिन काम किया", HALF, topic="attendance")
    call_id = phone.path.split("/")[3]
    before = client.get(f"/calls/{call_id}").text
    assert "Nothing was confirmed" in before and "Understood from the words" not in before
    phone.yes()
    page = client.get(f"/calls/{call_id}").text
    assert "आधा दिन काम किया" in page and "सही है?" in page
    assert "Half day, overtime none" in page and "Understood from the words in this call" in page
    assert f'href="/calls/{call_id}"' in client.get("/attendance/1/edit").text


def test_calls_can_be_filtered(client, call):
    call()
    assert "Ramesh Yadav" in client.get("/calls?show=browser").text
    assert "No calls yet" in client.get("/calls?show=phone").text


def test_a_change_by_hand_cuts_the_link_to_the_call(client, call):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.yes()
    client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "0"})
    page = client.get("/attendance/1/edit").text
    assert "/calls/" + phone.path.split("/")[3] not in page


def test_missing_call(client):
    assert client.get("/calls/nothing/here").status_code == 404
