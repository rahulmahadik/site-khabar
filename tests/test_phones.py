"""Numbers written here cannot be real. Where a valid one is needed, the phone number library gives its own example."""

import pytest
from phonenumbers import PhoneNumberFormat, PhoneNumberType, example_number_for_type, format_number
from sqlmodel import select

from app.models import Call, Worker
from app.phones import NO_COUNTRY, NOT_FULL, TWO_COUNTRIES, UnclearPhone, typed_phone
from app.settings_page import set_up
from tests.conftest import BEARER
from tests.test_workers import NEW, find


def example(country):
    return format_number(example_number_for_type(country, PhoneNumberType.MOBILE), PhoneNumberFormat.E164)


SINGAPORE, INDIA, MYANMAR, ABROAD = example("SG"), example("IN"), example("MM"), example("DK")
# The same numbers as people type them, without the country code.
SG, IN = SINGAPORE.removeprefix("+65"), INDIA.removeprefix("+91")
OTHER_SINGAPORE = SINGAPORE[:-1] + "0"


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        *((given, "+6500000099") for given in (
            "+6500000099", "+65 0000 0099", "+65-0000-0099", "(+65) 0000 0099", "+65 (0000) 0099", "006500000099",
            "00 65 0000 0099", " +65\u00a00000\u20110099 ", "\u202a+65 0000 0099\u202c", "＋６５ ００００ ００９９",
        )),
        *((given, "+910000000099") for given in (
            "0000000099", "00000 00099", "000000 00099", "+91 00000 00099", "910000000099", "0091 00000-00099",
            "००००००००९९",
        )),
        (f"+91 0{IN}", INDIA),
        (example("GB").replace("+44", "+44 (0)"), example("GB")),
        ("+1 (415) 555-0100", "+14155550100"),
        ("14155550100", "+14155550100"),
        *((example(country).removeprefix("+"), example(country)) for country in ("AE", "BD", "GB", "NP")),
        (MYANMAR, MYANMAR),
        (MYANMAR.removeprefix("+"), f"+91{MYANMAR.removeprefix('+')}"),
    ],
)
def test_numbers_are_kept_in_one_form(given, stored):
    assert typed_phone(given) == stored


@pytest.mark.parametrize(
    ("given", "message"),
    [
        *((given, NO_COUNTRY) for given in (SG, f"9{SG[1:4]} {SG[4:]}", f"6{SG[1:4]}-{SG[4:]}")),
        *((given, TWO_COUNTRIES) for given in (f"65{SG}", f"65 {SG[:4]} {SG[4:]}")),
        *((given, NOT_FULL) for given in (
            "123", "+", "00", "+65 0000", "+65 0000 0099 89", "+999 1234567", "+91 00000 0009", "0065 0000", "0012345678",
            "12345678", "800000009", "98000000009", "phone", "0000000099 or 0000000098", "+65+00000099", "1" * 40, "0",
        )),
    ],
)
def test_other_numbers_say_what_to_type(given, message):
    with pytest.raises(UnclearPhone) as refused:
        typed_phone(given)
    assert str(refused.value) == message


def test_a_singapore_worker_is_added_and_changed(client, db):
    client.post("/workers", data=NEW | {"phone": "+65 0000 0099"})
    asha = find(db, "Asha")
    assert asha.phone == "+6500000099"
    client.post(f"/workers/{asha.id}", data=NEW | {"phone": "0091 (00000) 00098"})
    assert find(db, "Asha").phone == "+910000000098"


@pytest.mark.parametrize("message", [NO_COUNTRY, TWO_COUNTRIES, NOT_FULL])
def test_the_form_explains_in_both_languages(client, db, caplog, message):
    given = {NO_COUNTRY: SG, TWO_COUNTRIES: f"65 {SG}", NOT_FULL: "8123"}[message]
    form = NEW | {"phone": given}
    assert message in client.post("/workers", data=form).text
    client.post("/language", data={"language": "hi"})
    page = client.post("/workers", data=form)
    assert page.status_code == 422 and message not in page.text
    assert {NO_COUNTRY: "देश का कोड नहीं", TWO_COUNTRIES: "भारत का भी", NOT_FULL: "पूरा नंबर लिखें"}[message] in page.text
    assert find(db, "Asha") is None
    assert given not in caplog.text


@pytest.mark.parametrize("sent", [SINGAPORE, f"65{SG}", f"0065{SG}", f" 65{SG}", int(f"65{SG}"), f"65{SG}.0"])
def test_a_singapore_caller_is_known_with_or_without_the_plus(client, db, sent):
    client.post("/workers", data=NEW | {"phone": SINGAPORE})
    start = client.post("/tools/caller", json={"interaction_id": "1", "phone": sent}, headers=BEARER).json()
    assert (start["known"], start["name"]) == (True, "Asha")
    assert db.exec(select(Call)).one().phone == SINGAPORE


@pytest.mark.parametrize("sent", [INDIA, f"91{IN}", IN, f"0{IN}"])
def test_an_indian_caller_is_known_however_the_number_comes(client, db, sent):
    client.post("/workers", data=NEW | {"phone": IN})
    start = client.post("/tools/caller", json={"interaction_id": "1", "phone": sent}, headers=BEARER).json()
    assert start["known"] is True


def test_a_number_that_fits_two_workers_names_nobody(client, db):
    for name, phone in (("Asha", SINGAPORE), ("Bina", f"+9165{SG}")):
        client.post("/workers", data=NEW | {"name": name, "phone": phone})
    start = client.post("/tools/caller", json={"interaction_id": "1", "phone": f"65{SG}"}, headers=BEARER).json()
    assert start["known"] is False
    for number, phone, known in (("2", SINGAPORE, True), ("3", f"+9165{SG}", False)):
        body = {"interaction_id": number, "phone": phone}
        assert client.post("/tools/caller", json=body, headers=BEARER).json()["known"] is known


def test_sample_numbers_stay_as_they_are(db):
    assert all(typed_phone(worker.phone) == worker.phone for worker in db.exec(select(Worker)))


@pytest.mark.parametrize(
    ("typed", "called"),
    [("006500000099", ["+6500000099"]), (IN, [INDIA]), (SG, []), (f"65{SG}", [])],
)
def test_the_manager_is_called_only_on_a_clear_number(client, phones, typed, called):
    client.app.state.settings.manager_phone = typed
    body = {"interaction_id": "1", "phone": "+910000000001", "summary": "रेलिंग टूटी है"}
    client.post("/tools/safety", json=body, headers=BEARER)
    client.post("/tools/request", json=body | {"words": "हाँ"}, headers=BEARER)
    assert [call["phone"] for call in phones.calls] == called
    assert dict((name, ready) for _, ready, name in set_up(client.app.state.settings, True, True, True))[
        "MANAGER_PHONE"
    ] is bool(called)


def start(client, sent, number="1"):
    return client.post("/tools/caller", json={"interaction_id": number, "phone": sent}, headers=BEARER).json()


@pytest.mark.parametrize(
    ("registered", "sent"),
    [
        *((SINGAPORE, sent) for sent in (
            f"+9165{SG}", f"9165{SG}", f"009165{SG}", f"+91 65 {SG}", f"065{SG}", f"+91065{SG}",
        )),
        (MYANMAR, f"+91{MYANMAR[1:]}"),
    ],
)
def test_an_added_indian_code_still_finds_the_one_worker(client, db, registered, sent):
    client.post("/workers", data=NEW | {"phone": registered})
    assert start(client, sent)["name"] == "Asha"
    assert db.exec(select(Call)).one().phone == registered
    body = {"interaction_id": "1", "phone": sent, "day": "today", "part": "full"}
    assert client.post("/tools/attendance", json=body, headers=BEARER).json()["status"] == "done"


def test_an_added_code_never_picks_between_people(client, db):
    client.post("/workers", data=NEW | {"phone": SINGAPORE})
    client.post("/workers", data=NEW | {"name": "Bina", "phone": SINGAPORE})
    assert start(client, f"+9165{SG}")["known"] is False
    asha, bina = find(db, "Asha"), find(db, "Bina")
    client.post(f"/workers/{bina.id}", data=NEW | {"name": "Bina", "phone": f"+9165{SG}"})
    assert start(client, f"+9165{SG}", "2")["known"] is False
    assert start(client, f"065{SG}", "4")["known"] is False
    assert start(client, SINGAPORE, "3")["employee_id"] == str(asha.number)


@pytest.mark.parametrize("sent", [f"+91{OTHER_SINGAPORE[1:]}", f"+6565{SG}", f"+91{SG}", f"+4465{SG}", SG, f"0{OTHER_SINGAPORE[1:]}"])
def test_nothing_else_is_matched_more_loosely(client, sent):
    client.post("/workers", data=NEW | {"phone": SINGAPORE})
    assert start(client, sent)["known"] is False


def test_an_indian_worker_is_not_mistaken_for_a_foreign_one(client):
    client.post("/workers", data=NEW | {"phone": f"+9165{SG}"})
    assert start(client, f"+9165{SG}")["name"] == "Asha"
    assert start(client, SINGAPORE, "2")["known"] is False


def test_someone_from_abroad_registers_without_the_added_code(client, db):
    """No Indian number starts like this one, so the +91 in front was added on the way."""
    start(client, f"+91{ABROAD[1:]}")
    assert db.exec(select(Call)).one().phone == ABROAD


def test_a_number_that_could_be_indian_is_kept_as_it_came(client, db):
    start(client, INDIA)
    assert db.exec(select(Call)).one().phone == INDIA


def test_the_manager_is_warned_about_a_number_that_fits_two_countries(client, db):
    db.add(Worker(id=90, name="Asha", phone=f"+9165{SG}"))
    db.add(Worker(id=91, name="Bina", phone=INDIA))
    db.add(Worker(id=92, name="Chitra", phone=f"+9165{OTHER_SINGAPORE[3:]}", verified=True))
    db.commit()
    warned = ["could also be a +65 number" in client.get(f"/workers/{worker_id}/edit").text for worker_id in (90, 91, 92)]
    assert warned == [True, False, False]
