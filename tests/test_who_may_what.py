"""What a supervisor or a guest cannot reach, and calm answers where something odd is sent."""

import io
import wave

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.deps import site_now
from app.models import Change, Enquiry, Notice, Partner, Review, SalesProject, Site, Supervisor, Worker
from tests.conftest import FRIDAY, PASSWORD, PIN, SUPERVISOR, SUPERVISOR_HASH, Phone, person, sign_in_as
from tests.test_emergency import alert, call_of, crew, press  # noqa: F401

PAGE = {"accept": "text/html"}


def test_a_supervisor_of_one_site_reaches_nobody_of_another_in_a_call(client, db, sarvam):
    other = Site(name="House Two")
    db.add(other)
    db.flush()
    db.add(Worker(name="Peepal Asha", phone="+15550100001", site_id=other.id, number=2044, verified=True, language="en-IN"))
    db.add(Supervisor(name="Kiran Rao", password_hash=SUPERVISOR_HASH, site_id=1))
    db.commit()
    as_manager = Phone(client, sarvam, "unknown").speak("My ID is 2044", person(employee_id="2044"), language="en-IN")
    assert "Peepal Asha" in as_manager
    client.post("/logout")
    client.post("/login", data={"name": "Kiran Rao", "password": SUPERVISOR})
    heard = Phone(client, sarvam, "unknown").speak("My ID is 2044", person(employee_id="2044"), language="en-IN")
    assert "Peepal Asha" not in heard
    # A worker of their own site is still found.
    assert "Ramesh Yadav" in Phone(client, sarvam, "unknown").speak("My ID is 1001", person(employee_id="1001"), language="en-IN")
    assert db.exec(select(Review)).all() == []


@pytest.fixture
def booked(client, db):
    db.add(SalesProject(name="Green Heights", place="Pune", site_id=1, flats={"2": 620_000_000}))
    db.add(Partner(name="Meena", phone="+910000200001", commission=150, language="en-IN", created_at=FRIDAY, site_id=1))
    db.flush()
    enquiry = Enquiry(name="Rahim", phone="+910000200002", language="en-IN", site_id=1, partner_id=1, status="visited", created_at=FRIDAY)
    db.add(enquiry)
    db.commit()
    client.post(f"/sales/enquiries/{enquiry.id}/booked", data={"price": "6200000"})
    return enquiry


def stands(db, enquiry):
    db.refresh(enquiry)
    return enquiry.status, enquiry.price_paise, enquiry.commission_paise


def test_only_the_manager_takes_back_a_booked_flat(client, db, booked):
    here = f"/sales/enquiries/{booked.id}"
    sign_in_as(client, SUPERVISOR)
    assert 'name="status"' not in client.get(here).text
    assert client.post(here, data={"status": "new"}).status_code == 403
    assert client.post(f"{here}/visit", data={"day": "2026-12-27", "at": "10:00"}).status_code == 409
    assert stands(db, booked) == ("booked", 620_000_000, 9_300_000)
    sign_in_as(client, PASSWORD)
    assert client.post(here, data={"status": "visited"}, follow_redirects=False).status_code == 303
    assert stands(db, booked) == ("visited", None, None)
    assert db.exec(select(Change.what).order_by(Change.id.desc())).first() == "Moved the enquiry of Rahim to site visit done, and took back the booked flat"


def test_a_guest_does_not_read_the_words_of_the_roll_call(client, alert, phones, db):  # noqa: F811
    press(client, alert, "call")
    call = call_of(db, "Ramesh Yadav")
    call.said = "My foot hurts, my wages are 5000"
    db.add(call)
    db.commit()
    assert "My foot hurts" in client.get(f"/emergency/{alert.id}").text and "My foot hurts" in client.get("/api/roll-call").text
    sign_in_as(client, PIN)
    assert "My foot hurts" not in client.get(f"/emergency/{alert.id}").text
    assert "My foot hurts" not in client.get("/api/roll-call").text


def test_the_own_voice_page_stays_when_sarvam_is_silent(client, db, sarvam):
    db.add(Notice(text="Hello", texts={"en-IN": "Hello"}, last_day=FRIDAY.date(), site_id=1))
    db.commit()
    sound = io.BytesIO()
    with wave.open(sound, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8000)
        file.writeframes(b"\0\0" * 8000 * 6)
    sarvam.fail_on = {"transcribe"}
    page = client.post("/announcements/1/voice", files={"audio": ("a.wav", sound.getvalue(), "audio/wav")}, headers=PAGE)
    assert page.status_code == 503 and "could not be heard just now" in page.text and "<nav" in page.text


@pytest.fixture
def odd(client):
    """Shows the page of an error instead of raising it, as a real server does."""
    with TestClient(client.app, raise_server_exceptions=False, cookies=client.cookies) as calm:
        calm.app.dependency_overrides[site_now] = lambda: FRIDAY
        yield calm


@pytest.mark.parametrize("path", ["/khabar?day=0001-01-01", "/khabar/0001-01-01/en-IN/x.mp3", "/attendance?day=0001-01-01"])
def test_a_day_that_no_record_can_have_is_not_found(odd, path):
    assert odd.get(path, headers=PAGE).status_code == 404


def test_an_address_that_only_takes_a_form_shows_a_calm_page(odd):
    page = odd.get("/workers/1/payments", headers=PAGE)
    assert page.status_code == 405 and "Page not found" in page.text and "detail" not in page.text


@pytest.mark.parametrize(
    ("path", "sent"),
    [
        ("/api/session", '{"name": NaN, "password": "x"}'),
        ("/api/session", r'{"name": "\ud800", "password": "x"}'),
        ("/api/session", r'{"name": "a", "password": "\ud800"}'),
        ("/api/worker-session", r'{"code": "\ud800"}'),
        ("/hooks/alert-call", '{"attempt_id": NaN}'),
        ("/hooks/call-back", r'{"attempt_id":"a","webhook_config":{"metadata":{"call_back_id":1,"proof":"\ud800aaaaaaaaaaaaaaaaaaaaaaaaaa"}}}'),
    ],
)
def test_odd_text_is_refused_and_not_an_error(odd, path, sent):
    answer = odd.post(path, content=sent, headers={"content-type": "application/json"})
    assert 400 <= answer.status_code < 500 and answer.headers["content-type"].startswith("application/json")
