import pytest
from sqlmodel import select

from app import reading
from app.languages import language_of
from app.models import Alert, Report, Translation
from app.reading import Reader
from tests.conftest import BEARER
from tests.test_worker_line import rows

RAILING = "रेलिंग टूटी है"


@pytest.fixture
def danger(client):
    body = {"interaction_id": "1", "phone": "+910000000001", "summary": RAILING}
    assert client.post("/tools/safety", json=body, headers=BEARER).status_code == 200


@pytest.mark.parametrize(
    ("text", "spoken", "language"),
    [
        ("The railing is broken", "", "en-IN"), (RAILING, "", "hi-IN"), ("third floor की रेलिंग", "", "hi-IN"),
        ("रेलिंग तुटली आहे", "mr-IN", "mr-IN"), ("ଦୁଇଟି ହେଲମେଟ୍", "hi-IN", "od-IN"), ("2026", "", "en-IN"),
    ],
)
def test_the_language_is_told_from_the_letters(text, spoken, language):
    assert language_of(text, spoken) == language


def test_a_danger_is_in_the_language_of_the_reader_with_the_original_below(client, danger, sarvam):
    page = client.get("/").text
    english, original = page.index(f"[en-IN] {RAILING}"), page.index(f'lang="hi">{RAILING}')
    assert english < original and "data-awaited" not in page
    client.get("/")
    assert sarvam.calls.count("translate") == 1
    client.post("/language", data={"language": "hi"})
    assert f"[en-IN] {RAILING}" not in client.get("/").text


def test_known_english_needs_no_translation(client, db, sarvam):
    db.add(Report(draft_id="1", worker_id=6, topic="tools", routed_to="manager", said="x", summary="ଦୁଇଟି", summary_en="Two helmets"))
    db.commit()
    page = client.get("/issues").text
    assert page.index("Two helmets") < page.index('lang="or">ଦୁଇଟି') and "translate" not in sarvam.calls
    assert "Two helmets" in client.post("/language", data={"language": "hi", "back": "/issues"}).text
    page = client.get("/issues").text
    assert "[hi-IN] ଦୁଇଟି" in page and "Two helmets" not in page


def test_words_of_a_person_are_never_put_half_into_hindi(client, db):
    said = "The vehicle came late"
    db.add(Report(draft_id="1", worker_id=6, topic="tools", routed_to="manager", said=said, summary=said, summary_en=said))
    db.commit()
    client.post("/language", data={"language": "hi", "back": "/issues"})
    page = client.get("/issues").text
    assert f"[hi-IN] {said}" in page and f'lang="en">{said}<' in page and "The vehicle came देर से" not in page


def test_a_failing_translation_shows_the_words_and_is_not_asked_every_time(client, danger, sarvam, monkeypatch):
    sarvam.fail_on.add("translate")
    for _ in range(3):
        assert RAILING in client.get("/").text
    assert sarvam.calls.count("translate") == 1
    sarvam.fail_on.clear()
    later = reading.monotonic() + reading.TRY_AGAIN_AFTER + 1
    monkeypatch.setattr(reading, "monotonic", lambda: later)
    client.get("/")
    assert f"[en-IN] {RAILING}" in client.get("/").text


def test_without_a_key_nothing_is_awaited(db):
    reader = Reader(db, "en-IN", ready=False)
    assert not reader.read(RAILING).awaited and not reader.missing
    assert not Reader(db, "en-IN", ready=True).read(RAILING * 100).awaited


def test_the_translation_goes_when_a_person_is_removed(client, db, danger):
    client.get("/")
    assert db.exec(select(Translation)).all()
    client.post("/workers/1/left")
    client.post("/workers/1/erase")
    assert rows(db, Alert)[0].said != RAILING and not rows(db, Translation)
