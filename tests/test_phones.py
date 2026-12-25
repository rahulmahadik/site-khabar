"""Numbers here are made up, or are the public examples of the phone number library."""

import pytest
from sqlmodel import select

from app.models import Call, Worker
from app.phones import NO_COUNTRY, NOT_FULL, TWO_COUNTRIES, UnclearPhone, typed_phone
from app.settings_page import set_up
from tests.conftest import BEARER
from tests.test_workers import NEW, find

SINGAPORE, INDIA = "+6581234567", "+918123456789"


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        *((given, SINGAPORE) for given in (
            "+6581234567", "+65 8123 4567", "+65-8123-4567", "(+65) 8123 4567", "+65 (8123) 4567", "006581234567",
            "00 65 8123 4567", " +65\u00a08123\u20114567 ", "\u202a+65 8123 4567\u202c", "＋６５ ８１２３ ４５６７",
        )),
        *((given, INDIA) for given in (
            "8123456789", "81234 56789", "08123456789", "+91 81234 56789", "918123456789", "0091 81234-56789",
            "+91 081234 56789", "८१२३४५६७८९",
        )),
        ("00000 00099", "+910000000099"),
        ("910000000099", "+910000000099"),
        ("+44 (0)7400 123456", "+447400123456"),
        ("447400123456", "+447400123456"),
        ("+1 (415) 555-0100", "+14155550100"),
        ("14155550100", "+14155550100"),
        ("971501234567", "+971501234567"),
        ("+977 984-1234567", "+9779841234567"),
        ("8801812345678", "+8801812345678"),
        ("+3725123456", "+3725123456"),
        ("9591234567", "+919591234567"),
    ],
)
def test_numbers_are_kept_in_one_form(given, stored):
    assert typed_phone(given) == stored


@pytest.mark.parametrize(
    ("given", "message"),
    [
        *((given, NO_COUNTRY) for given in ("81234567", "9123 4567", "6123-4567")),
        *((given, TWO_COUNTRIES) for given in ("6581234567", "65 8123 4567")),
        *((given, NOT_FULL) for given in (
            "123", "+", "00", "+65 8123", "+65 8123 4567 89", "+999 1234567", "+91 81234 5678", "0065 8123", "0012345678", "12345678", "812345678",
            "98123456789", "phone", "8123456789 or 8123456780", "+65+81234567", "1" * 40, "0",
        )),
    ],
)
def test_other_numbers_say_what_to_type(given, message):
    with pytest.raises(UnclearPhone) as refused:
        typed_phone(given)
    assert str(refused.value) == message


def test_a_singapore_worker_is_added_and_changed(client, db):
    client.post("/workers", data=NEW | {"phone": "+65 8123 4567"})
    asha = find(db, "Asha")
    assert asha.phone == SINGAPORE
    client.post(f"/workers/{asha.id}", data=NEW | {"phone": "0091 (81234) 56789"})
    assert find(db, "Asha").phone == INDIA


@pytest.mark.parametrize("message", [NO_COUNTRY, TWO_COUNTRIES, NOT_FULL])
def test_the_form_explains_in_both_languages(client, db, caplog, message):
    given = {NO_COUNTRY: "8123 4567", TWO_COUNTRIES: "65 8123 4567", NOT_FULL: "8123"}[message]
    form = NEW | {"phone": given}
    assert message in client.post("/workers", data=form).text
    client.post("/language", data={"language": "hi"})
    page = client.post("/workers", data=form)
    assert page.status_code == 422 and message not in page.text
    assert {NO_COUNTRY: "देश का कोड नहीं", TWO_COUNTRIES: "भारत का भी", NOT_FULL: "पूरा नंबर लिखें"}[message] in page.text
    assert find(db, "Asha") is None
    assert given not in caplog.text


@pytest.mark.parametrize("sent", ["+6581234567", "6581234567", "006581234567", " 6581234567", 6581234567, "6581234567.0"])
def test_a_singapore_caller_is_known_with_or_without_the_plus(client, db, sent):
    client.post("/workers", data=NEW | {"phone": SINGAPORE})
    start = client.post("/tools/caller", json={"interaction_id": "1", "phone": sent}, headers=BEARER).json()
    assert (start["known"], start["name"]) == (True, "Asha")
    assert db.exec(select(Call)).one().phone == SINGAPORE


@pytest.mark.parametrize("sent", ["+918123456789", "918123456789", "8123456789", "08123456789"])
def test_an_indian_caller_is_known_however_the_number_comes(client, db, sent):
    client.post("/workers", data=NEW | {"phone": "81234 56789"})
    start = client.post("/tools/caller", json={"interaction_id": "1", "phone": sent}, headers=BEARER).json()
    assert start["known"] is True


def test_a_number_that_fits_two_workers_names_nobody(client, db):
    for name, phone in (("Asha", "+6581234567"), ("Bina", "+916581234567")):
        client.post("/workers", data=NEW | {"name": name, "phone": phone})
    start = client.post("/tools/caller", json={"interaction_id": "1", "phone": "6581234567"}, headers=BEARER).json()
    assert start["known"] is False
    for number, phone, known in (("2", "+6581234567", True), ("3", "+916581234567", False)):
        body = {"interaction_id": number, "phone": phone}
        assert client.post("/tools/caller", json=body, headers=BEARER).json()["known"] is known


def test_sample_numbers_stay_as_they_are(db):
    assert all(typed_phone(worker.phone) == worker.phone for worker in db.exec(select(Worker)))


@pytest.mark.parametrize(
    ("typed", "called"),
    [("006581234567", [SINGAPORE]), ("81234 56789", [INDIA]), ("81234567", []), ("6581234567", [])],
)
def test_the_manager_is_called_only_on_a_clear_number(client, phones, typed, called):
    client.app.state.settings.manager_phone = typed
    body = {"interaction_id": "1", "phone": "+910000000001", "summary": "रेलिंग टूटी है"}
    client.post("/tools/safety", json=body, headers=BEARER)
    assert [person["user_phone_number"] for batch in phones.batches for person in batch] == called
    assert dict((name, ready) for _, ready, name in set_up(client.app.state.settings, True, True))[
        "MANAGER_PHONE"
    ] is bool(called)


def start(client, sent, number="1"):
    return client.post("/tools/caller", json={"interaction_id": number, "phone": sent}, headers=BEARER).json()


@pytest.mark.parametrize(
    ("registered", "sent"),
    [
        *((SINGAPORE, sent) for sent in (
            "+916581234567", "916581234567", "00916581234567", "+91 65 8123 4567", "06581234567", "+9106581234567",
        )),
        ("+3725123456", "+913725123456"),
    ],
)
def test_an_added_indian_code_still_finds_the_one_worker(client, db, registered, sent):
    client.post("/workers", data=NEW | {"phone": registered})
    assert start(client, sent)["name"] == "Asha"
    assert db.exec(select(Call)).one().phone == registered
    body = {"interaction_id": "1", "phone": sent, "day": "today", "part": "full"}
    assert client.post("/tools/attendance", json=body, headers=BEARER).json()["status"] == "confirm"


def test_an_added_code_never_picks_between_people(client, db):
    client.post("/workers", data=NEW | {"phone": SINGAPORE})
    client.post("/workers", data=NEW | {"name": "Bina", "phone": SINGAPORE})
    assert start(client, "+916581234567")["known"] is False
    asha, bina = find(db, "Asha"), find(db, "Bina")
    client.post(f"/workers/{bina.id}", data=NEW | {"name": "Bina", "phone": "+916581234567"})
    assert start(client, "+916581234567", "2")["known"] is False
    assert start(client, "06581234567", "4")["known"] is False
    assert start(client, SINGAPORE, "3")["employee_id"] == str(asha.number)


@pytest.mark.parametrize("sent", ["+916581234568", "+656581234567", "+9181234567", "+446581234567", "81234567", "06581234568"])
def test_nothing_else_is_matched_more_loosely(client, sent):
    client.post("/workers", data=NEW | {"phone": SINGAPORE})
    assert start(client, sent)["known"] is False


def test_an_indian_worker_is_not_mistaken_for_a_foreign_one(client):
    client.post("/workers", data=NEW | {"phone": "+916581234567"})
    assert start(client, "+916581234567")["name"] == "Asha"
    assert start(client, SINGAPORE, "2")["known"] is False
