"""The two lines a worker still hears when speech, the app or the network fails."""

import pytest

from app.languages import LANGUAGES
from app.spoken_clips import KEYS, clip_address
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
