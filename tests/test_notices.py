from datetime import timedelta
from html.parser import HTMLParser

import pytest
from sqlmodel import select

from app.models import Notice, Worker
from tests.conftest import BEARER, FRIDAY, PIN, SUPERVISOR, person, sign_in_as

TEXT = "Work starts at 8 tomorrow."


class Fields(HTMLParser):
    """What a browser would send for the form that is shown."""

    def __init__(self, page):
        super().__init__()
        self.values, self.area, self.choice = {}, None, None
        self.feed(page.split('action="/announcements"')[1].split("</form>")[0])

    def handle_starttag(self, tag, attributes):
        given = dict(attributes)
        if tag == "input" and (given.get("type") not in ("radio", "checkbox") or "checked" in given):
            if given["name"] == "worker_id":
                self.values.setdefault("worker_id", []).append(given["value"])
            else:
                self.values[given["name"]] = given["value"]
        elif tag == "textarea":
            self.area = given["name"]
            self.values[self.area] = ""
        elif tag == "select":
            self.choice = given["name"]
        elif tag == "option" and "selected" in given:
            self.values[self.choice] = given["value"]

    def handle_endtag(self, tag):
        self.area = None if tag == "textarea" else self.area

    def handle_data(self, data):
        if self.area:
            self.values[self.area] += data


@pytest.fixture
def check(client):
    def send(text=TEXT, language="en-IN"):
        page = client.post("/announcements/check", data={"text": text, "language": language})
        assert page.status_code == 200, page.text
        return Fields(page.text).values

    return send


@pytest.fixture
def announce(client, check):
    def send(text=TEXT, language="en-IN", **change):
        page = client.post("/announcements", data=check(text, language) | change)
        assert page.status_code == 200 and page.url.path == "/announcements", page.text
        return page.text

    return send


@pytest.fixture
def speak(client, sarvam):
    def send(said, language="hi-IN"):
        sarvam.script = {"said": said, "language": language}
        audio = {"audio": ("speech", b"sound", "audio/webm")}
        return client.post("/announcements/check", files=audio, headers={"HX-Request": "true"})

    return send


@pytest.fixture
def greeting(client):
    def hear(interaction, phone="+910000000001"):
        body = {"interaction_id": interaction, "phone": phone}
        return client.post("/tools/caller", json=body, headers=BEARER).json()["greeting"]

    return hear


def saved(db):
    db.expire_all()
    return db.exec(select(Notice)).all()


def test_each_worker_hears_it_once_in_their_language(client, announce, greeting):
    announce()
    first = greeting("1")
    assert f"[hi-IN] {TEXT}" in first
    assert greeting("1") == first
    assert "Work starts" not in greeting("2")
    assert "[bn-IN] Work starts at 8" in greeting("3", "+910000000004")
    page = client.get("/announcements").text
    assert "Heard by 2 of 8" in page and page.count("Not yet") == 6


def test_spoken_words_are_shown_with_translations_and_saved_only_after_the_check(client, db, speak, greeting):
    page = speak("कल काम आठ बजे शुरू होगा").text
    fields = Fields(page).values
    assert "<html" not in page and saved(db) == []
    assert (fields["text"], fields["language"]) == ("कल काम आठ बजे शुरू होगा", "hi-IN")
    assert "say-hi-IN" not in fields and fields["say-bn-IN"] == "[bn-IN] कल काम आठ बजे शुरू होगा"
    client.post("/announcements", data=fields | {"say-bn-IN": "কাল কাজ ৮টায়"})
    assert "कल काम आठ बजे शुरू होगा" in greeting("1")
    assert "কাল কাজ ৮টায়" in greeting("2", "+910000000004")
    assert "Announced to everyone: कल काम" in client.get("/changes").text


def test_a_translation_with_another_number_is_left_empty(client, db, check, sarvam, greeting):
    right = {"hi-IN": "कल काम 9 बजे शुरू होगा", "bn-IN": "কাল কাজ শুরু হবে", "mr-IN": "उद्या काम आठ वाजता सुरू होईल"}
    sarvam.translate = lambda words, source, target: right.get(target, words)
    db.add(Worker(name="Savita", phone="+15550100000", language="mr-IN", verified=True))
    db.commit()
    fields = check()
    assert (fields["say-hi-IN"], fields["say-bn-IN"], fields["say-mr-IN"]) == ("", "", right["mr-IN"])
    assert client.post("/announcements/check", data={"text": TEXT, "language": "en-IN"}).text.count("Not translated.") == 2
    client.post("/announcements", data=fields)
    assert set(saved(db)[0].untranslated) == {"hi-IN", "bn-IN"}
    assert TEXT.strip(".") in greeting("1")


def test_a_changed_message_is_translated_and_checked_again(client, db, check, sarvam):
    fields = check() | {"text": "Work starts at 9 tomorrow.", "last_day": "2026-12-30"}
    page = client.post("/announcements", data=fields).text
    again = Fields(page).values
    assert "Check it once more" in page and saved(db) == []
    assert again["say-hi-IN"] == "[hi-IN] Work starts at 9 tomorrow." and again["last_day"] == "2026-12-30"
    sarvam.calls.clear()
    client.post("/announcements", data=again)
    assert [notice.text for notice in saved(db)] == ["Work starts at 9 tomorrow."]
    assert sarvam.calls == []


def test_sending_twice_saves_once(client, db, check):
    fields = check()
    for _ in range(2):
        assert client.post("/announcements", data=fields).status_code == 200
    assert len(saved(db)) == 1 and client.get("/changes").text.count("Announced to") == 1


def test_chosen_workers_hear_it_only_on_their_own_phone(client, db, announce, greeting, call):
    page = announce(to="chosen", worker_id=["1", "7"])
    assert "Heard by 0 of 2" in page and "Chosen workers" in page
    assert "Work starts" not in greeting("1", "+910000000002")
    stranger = call("unknown")
    assert "Work starts" not in stranger.speak("1001", person(employee_id="1001"))
    assert "Work starts" in greeting("2")
    assert "Heard by 1 of 2" in client.get("/announcements").text
    assert "Announced to Ramesh Yadav, ID 1001, Kamla Sahu, ID 1007" in client.get("/changes").text
    sign_in_as(client, PIN)
    assert "Work starts" not in client.get("/announcements").text


def test_it_ends_after_its_last_day(client, announce, greeting):
    from app.deps import site_now

    announce(last_day="2026-12-26")
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(days=1)
    assert "Work starts" in greeting("1")
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(days=2)
    assert "Work starts" not in greeting("2", "+910000000002")


def test_browser_calls_and_shared_phones_hear_it_too(announce, call):
    announce()
    assert "Work starts at 8" in call().greeting
    shared = call.by_id(7)
    assert "Work starts" not in shared.greeting
    assert "Work starts at 8" in shared.speak("1007", person(employee_id="1007"))


def test_it_stops_when_asked(client, db, announce, greeting):
    announce()
    client.post(f"/announcements/{saved(db)[0].id}/stop")
    assert "Work starts" not in greeting("1")
    assert "Finished" in client.get("/announcements").text


def test_own_words_are_used_when_it_cannot_be_translated(client, sarvam, announce, greeting):
    sarvam.fail_on = {"translate"}
    announce()
    assert TEXT in greeting("1")
    assert "Not translated into Bengali, Hindi" in client.get("/announcements").text


def test_silence_and_other_languages_are_explained(speak):
    assert "could not hear anything" in speak("").text
    page = speak("kal kaam par aana", "ur-IN").text
    assert "Choose one from the list." in page and "kal kaam par aana" in page


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"text": ""}, "Fill this in."),
        ({"text": "x" * 501}, "This is too long."),
        ({"language": "xx"}, "Choose one from the list."),
        ({"last_day": "2026-12-24"}, "Choose a day from today"),
        ({"last_day": "2027-02-23"}, "Choose a day from today"),
        ({"last_day": ""}, "Check this."),
        ({"to": "chosen"}, "Choose at least one worker."),
        ({"to": "chosen", "worker_id": "999"}, "Choose at least one worker."),
        ({"say-hi-IN": "x" * 1501}, "translations is too long"),
    ],
)
def test_wrong_announcements_are_explained(client, db, check, change, message):
    response = client.post("/announcements", data=check() | change)
    assert response.status_code == 422 and message in response.text
    assert saved(db) == []


def test_supervisors_announce_and_guests_do_not(client, db, check, announce):
    fields = check()
    sign_in_as(client, PIN)
    assert client.get("/announcements/new").status_code == 403
    for path in ("/announcements", "/announcements/check"):
        assert client.post(path, data=fields).status_code == 403
    assert saved(db) == []
    sign_in_as(client, SUPERVISOR)
    announce()
    assert len(saved(db)) == 1
