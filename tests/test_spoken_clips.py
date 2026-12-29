"""The two lines a worker still hears when speech, the app or the network fails."""

from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app import spoken_clips
from app.languages import LANGUAGES, say
from app.spoken_clips import KEYS, clip_address, clip_name
from tests.test_worker_line import FULL


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("code", LANGUAGES)
def test_every_language_has_a_recording_of_its_current_words(visitor, code, key):
    address = clip_address(code, key)
    assert address, f"Run uv run python -m app.spoken_clips for {code} {key}"
    response = visitor.get(address)
    assert response.headers["content-type"] == "audio/mpeg" and len(response.content) > 10_000


def test_a_changed_line_never_plays_an_old_recording(monkeypatch):
    monkeypatch.setitem(LANGUAGES["hi-IN"]["say"], "try_again", "और कुछ")
    assert clip_address("hi-IN", "try_again") == ""


def test_the_line_hands_the_browser_both_recordings(call, sarvam):
    sarvam.fail_on = {"speak"}
    phone = call()
    reply = phone.speak("पूरा दिन", FULL, topic="attendance")
    for page in (phone.greeting, reply):
        assert "data-clips='[]'" in page
        assert clip_address("hi-IN", "try_again") in page and clip_address("hi-IN", "no_voice") in page


@pytest.fixture
def recorder(tmp_path, monkeypatch, sarvam):
    """The command that records the lines, with a folder of its own and no real voice."""
    monkeypatch.setattr(spoken_clips, "STATIC", tmp_path)
    monkeypatch.setattr(spoken_clips, "Settings", lambda: SimpleNamespace(sarvam_api_key=SecretStr("test-key")))
    monkeypatch.setattr(spoken_clips, "Sarvam", lambda key: sarvam)
    return tmp_path / "spoken"


def test_the_command_records_what_is_missing_and_takes_away_what_is_old(recorder, sarvam):
    spoken_clips.main()
    names = {clip_name(code, key).removeprefix("spoken/") for code in LANGUAGES for key in KEYS}
    assert {clip.name for clip in recorder.iterdir()} == names and sarvam.calls == ["speak"] * len(names)
    assert sarvam.spoken[0] in {say(sarvam.spoken[1], key) for key in KEYS}
    assert all(clip.read_bytes() == b"RIFF" for clip in recorder.iterdir())

    kept, gone, old = recorder / clip_name("hi-IN", "no_voice").removeprefix("spoken/"), recorder / clip_name("ta-IN", "try_again").removeprefix("spoken/"), recorder / "hi-IN-try_again-00000000.mp3"
    kept.write_bytes(b"recorded before")
    gone.unlink()
    old.write_bytes(b"words of last month")
    sarvam.calls.clear()
    spoken_clips.main()
    assert sarvam.calls == ["speak"] and sarvam.spoken == (say("ta-IN", "try_again"), "ta-IN")
    assert kept.read_bytes() == b"recorded before" and gone.exists() and not old.exists()


def test_without_a_key_the_command_deletes_nothing(recorder, sarvam):
    recorder.mkdir()
    (recorder / "old.mp3").write_bytes(b"x")
    sarvam.ready = False
    with pytest.raises(SystemExit, match="SARVAM_API_KEY"):
        spoken_clips.main()
    assert (recorder / "old.mp3").exists() and sarvam.calls == []
