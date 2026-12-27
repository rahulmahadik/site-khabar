import io
import json
import re
import wave
from base64 import b64decode

import httpx
import pytest
from sqlmodel import select

from app import own_voice
from app.models import Change, Notice, OwnVoice, Turn
from app.own_voice import CONSENT, agrees
from app.sarvam import Sarvam
from app.templating import LANGUAGE_COOKIE
from app.watch import look
from tests.conftest import FRIDAY, PIN, sign_in_as
from tests.test_logins import give, sign_in  # noqa: F401
from tests.test_notices import announce, check  # noqa: F401

HINDI = "[hi-IN] Work starts at 8 tomorrow"


def recording(seconds=6):
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(8000)
        sound.writeframes(b"\1\2" * int(8000 * seconds))
    return file.getvalue()


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


@pytest.fixture
def record(client, sarvam, announce):  # noqa: F811
    announce()

    def send(said=None, sample=None):
        page = client.get("/announcements/1/voice").text
        sentence = re.search(r'id="consent"[^>]*>([^<]+)<', page)[1]
        sarvam.script = {"said": sentence if said is None else said}
        return client.post("/announcements/1/voice", files={"audio": ("a.wav", sample or recording(), "audio/wav")})

    return send


def test_a_worker_hears_the_announcement_in_the_managers_voice(client, call, db, sarvam, record):
    assert record().url.path == "/announcements"
    page = client.get("/announcements").text
    assert "Spoken in the voice of Manager" in page and "Use my own voice" not in page
    assert client.get("/announcements/1/voice/hi-IN.mp3").content.startswith(b"ID3[hi-IN]")
    sarvam.calls.clear()
    greeting = call().greeting
    clips = json.loads(re.search(r"data-clips='([^']+)'", greeting)[1])
    assert [b64decode(clip)[:4] for clip in clips] == [b"RIFF", b"ID3[", b"RIFF"]
    assert HINDI in greeting and HINDI not in sarvam.spoken[0]
    assert sarvam.calls == ["speak", "speak"]


def test_it_is_off_until_someone_asks_for_it(call, db, sarvam, announce):  # noqa: F811
    announce()
    call()
    assert "speak_as" not in sarvam.calls and rows(db, OwnVoice) == []
    assert HINDI in sarvam.spoken[0]


def test_the_sample_and_the_words_are_not_stored(db, engine, sarvam, record):
    sample = recording()
    record(sample=sample)
    assert set(sarvam.samples) == {sample}
    assert rows(db, Turn) == []
    with open(engine.url.database, "rb") as file:
        assert sample[44:300] not in file.read()


@pytest.mark.parametrize(
    "change",
    [
        lambda right: "",
        lambda right: "Work starts at 8 tomorrow",
        lambda right: re.sub(r"\d", "0", right),
        lambda right: re.sub(r"\d", "", right),
        lambda right: right.replace("I agree", "I do not agree"),
        lambda right: re.sub(r".*code is", "", right),
    ],
)
def test_without_the_whole_sentence_nothing_is_made(client, db, sarvam, record, change):
    page = client.get("/announcements/1/voice").text
    right = re.search(r'id="consent"[^>]*>([^<]+)<', page)[1]
    answer = record(said=change(right))
    assert answer.status_code == 422 and "I could not hear the whole sentence" in answer.text
    assert "speak_as" not in sarvam.calls and rows(db, OwnVoice) == []


@pytest.mark.parametrize("sample", [recording(1), recording(16), b"not a sound"])
def test_a_wrong_recording_goes_nowhere(sarvam, record, sample):
    assert record(sample=sample).status_code == 422
    assert not {"transcribe", "speak_as"} & set(sarvam.calls)


def test_a_code_is_for_one_person_one_announcement_and_a_few_minutes(client, record, announce, monkeypatch):  # noqa: F811
    def sentence(notice=1):
        return re.search(r'id="consent"[^>]*>([^<]+)<', client.get(f"/announcements/{notice}/voice").text)[1]

    old = sentence()
    announce("Tomorrow is a holiday.")
    assert sentence(2) != old
    now = own_voice.time()
    monkeypatch.setattr(own_voice, "time", lambda: now + 3 * own_voice.CODE_SECONDS)
    assert sentence() != old and record(said=old).status_code == 422


def test_the_usual_voice_speaks_where_the_copy_fails(client, call, db, sarvam, record):
    sarvam.cannot_copy = {"hi-IN"}
    record()
    languages = {spoken.language for spoken in rows(db, OwnVoice)}
    assert languages and "hi-IN" not in languages
    assert "RIFF" not in call().greeting and HINDI in sarvam.spoken[0]


def test_nothing_changes_when_the_voice_service_is_down(client, db, sarvam, record):
    sarvam.fail_on = {"speak_as"}
    answer = record()
    assert answer.status_code == 503 and "Workers hear the usual voice" in answer.text
    assert rows(db, OwnVoice) == [] and client.app.state.health.trouble() == ""


def test_a_long_message_keeps_the_usual_voice(sarvam):
    assert own_voice.say_it(sarvam, b"x", {"hi-IN": "क" * 1001, "bn-IN": "ক"}).keys() == {"bn-IN"}


@pytest.mark.parametrize("path", ["/announcements/1/voice/delete", "/announcements/1/stop"])
def test_it_is_deleted_on_request_and_when_the_announcement_stops(client, db, record, path):
    record()
    client.post(path)
    assert rows(db, OwnVoice) == []
    assert client.get("/announcements/1/voice/hi-IN.mp3").status_code == 404


def test_it_is_deleted_after_the_last_day(client, db, record, monkeypatch):
    monkeypatch.setattr("app.watch.utc_now", lambda: FRIDAY)
    record()
    look(client.app.state, 1)
    assert rows(db, OwnVoice)
    notice = rows(db, Notice)[0]
    notice.last_day = notice.last_day.replace(year=2020)
    db.add(notice)
    db.commit()
    look(client.app.state, 1)
    assert rows(db, OwnVoice) == []


def test_the_change_log_has_the_consent_and_the_deletion(client, db, record):
    record()
    client.post("/announcements/1/voice/delete")
    said = [change.what for change in rows(db, Change)][-2:]
    assert said == [
        "Agreed to use their own voice for the announcement: Work starts at 8 tomorrow.",
        "Deleted the own voice of the announcement: Work starts at 8 tomorrow.",
    ]


def test_a_guest_cannot_use_their_voice(client, record):
    sign_in_as(client, PIN)
    assert client.get("/announcements/1/voice").status_code == 403
    assert client.post("/announcements/1/voice", files={"audio": ("a.wav", recording())}).status_code == 403
    assert "Use my own voice" not in client.get("/announcements").text


def test_a_supervisor_with_their_own_login_can(client, record, give):  # noqa: F811
    assert sign_in(client, "Meena", give("Meena")) == 303
    assert client.get("/announcements/1/voice").status_code == 200
    record()
    assert "Spoken in the voice of Meena, supervisor" in client.get("/announcements").text


def test_a_finished_announcement_takes_no_voice(client, record):
    client.post("/announcements/1/stop")
    assert client.get("/announcements/1/voice").status_code == 409


def test_the_page_is_in_hindi_too(client, record):
    client.cookies.set(LANGUAGE_COOKIE, "hi")
    page = client.get("/announcements/1/voice").text
    assert "मेरी सहमति है" in page and "Read this aloud" not in page and "The recording goes" not in page
    record()
    assert "की आवाज़ में" in client.get("/announcements").text


@pytest.mark.parametrize("code", ["4 8 2 7", "4827", "four eight two seven"])
def test_the_code_can_be_written_down_in_any_way(code):
    assert agrees(CONSENT["en-IN"].format(code=code), CONSENT["en-IN"], ["4827"])
    assert not agrees(CONSENT["en-IN"].format(code=code), CONSENT["en-IN"], ["4828"])


def test_what_is_sent_to_the_voice_service():
    sent = []

    def server(request):
        sent.append((str(request.url), request.read()))
        return httpx.Response(200, json={"request_id": "1", "audio_b64": "SUQz", "audio": "SUQz"})

    client = httpx.Client(transport=httpx.MockTransport(server))
    assert Sarvam("test-key", httpx_client=client).speak_as(b"sample", "काम आठ बजे", "hi-IN") == b"ID3"
    [(address, body)] = sent
    assert address == "https://api.sarvam.ai/voices/clone"
    assert b"sample" in body and b"hi-IN" in body and b"voice_id" not in body
