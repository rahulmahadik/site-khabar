"""In the demo nobody gives a real phone number. A talk starts without one, and one that is typed is refused."""

import re
from uuid import uuid4

import pytest

from app.models import Enquiry, Partner, SalesTalk, Supplier, Worker
from app.sample_numbers import FROM_A_PHONE_LINE, ONLY_SAMPLES, is_sample, real_number_in, sample_phone
from app.templating import STATIC
from tests.test_sales import ALL, EVERYTHING, project, rows  # noqa: F401

REAL = "98765" + "43210"
HX = {"HX-Request": "true"}


@pytest.fixture
def demo(client, project):  # noqa: F811
    client.app.state.demo = True
    return client


@pytest.mark.parametrize(
    "words",
    [
        REAL, f"+91 {REAL[:5]} {REAL[5:]}", f"0{REAL}", f"0091{REAL}", f"call me on {REAL[:3]}-{REAL[3:6]}-{REAL[6:]}, please", f"{REAL[:5]} {REAL[5:]} 2 BHK",
        "+65 9123 " + "4567", "9123" + "4567", "+44 7911 " + "123456", "022-2345" + "6789", "नौ आठ सात छह पाँच चार तीन दो एक शून्य", "९८७६५" + "४३२१०",
        "nine eight seven six five four three two one zero",
    ],
)
def test_real_numbers_are_found(words):
    assert real_number_in(words)


@pytest.mark.parametrize(
    "words",
    [
        "", "+910000100081", "0000 100 297", "+91 0000 100297", "2 BHK, 65 lakh", "62,00,000", "650" + "00000", "9,25,00,000", "27/12/2026 10:30", "2026-12-27 10 am",
        "27-12-2026, 4 to 5", "1001, 1002 and 1003", "1234 5678 9012", "SAMPLE-0001", "10 bags, 53 grade, 380 rupees each", "एक शून्य शून्य एक",
    ],
)
def test_sums_days_ids_and_sample_numbers_are_not_taken_for_one(words):
    assert not real_number_in(words)


def test_sample_numbers_are_of_nobody():
    made = {sample_phone() for _ in range(200)}
    assert all(is_sample(phone) and not real_number_in(phone) and len(phone) == 13 for phone in made) and len(made) > 150


def test_the_language_changes_on_the_page_of_any_call(demo):
    page = "/calls/8dcb36ec-3c77-46e7-89ab-f4919152321c"
    answer = demo.post("/language", data={"language": "hi", "back": page}, follow_redirects=False)
    assert (answer.status_code, answer.headers.get("location")) == (303, page)


# The talks start with one press


@pytest.mark.parametrize(("chosen", "language", "line"), [("hi", "hi-IN", "सैंपल नंबर, कोई फ़ोन नहीं बजता"), ("en", "en-IN", "Sample number, no phone rings")])
def test_a_buyer_talk_starts_at_once_in_the_language_of_the_page(demo, db, chosen, language, line):
    demo.cookies.set("site_khabar_language", chosen)
    answer = demo.post("/sales/talk", follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"].startswith("/sales/talk/")
    talk, page = rows(db, SalesTalk)[0], demo.get(answer.headers["location"]).text
    assert talk.language == language and is_sample(talk.phone)
    assert line in page and f'value="{language}" selected' in page and 'type="tel"' not in page


@pytest.mark.parametrize(("chosen", "language"), [("hi", "hi-IN"), ("en", "en-IN")])
def test_a_partner_and_the_feedback_start_in_the_language_of_the_page_too(demo, db, chosen, language):
    db.add_all([Partner(name="A", phone=sample_phone(), language="mr-IN", commission=100), Enquiry(name="B", phone=sample_phone(), language="mr-IN", status="visited")])
    db.commit()
    demo.cookies.set("site_khabar_language", chosen)
    for path in ("/sales/partners/1/talk", "/sales/enquiries/1/feedback"):
        demo.post(path)
        assert rows(db, SalesTalk)[-1].language == language
    demo.app.state.demo = False
    for path in ("/sales/partners/1/talk", "/sales/enquiries/1/feedback"):
        demo.post(path)
        assert rows(db, SalesTalk)[-1].language == "mr-IN"


def test_the_page_of_the_talk_asks_for_no_number_either(demo):
    page = demo.get("/sales/talk").text
    assert "Sample number, no phone rings" in page and 'name="phone"' not in page


def test_outside_the_demo_the_number_is_still_asked(client, project, db):  # noqa: F811
    assert 'name="phone"' in client.get("/sales/talk").text and 'href="/sales/talk"' in client.get("/sales").text
    assert client.post("/sales/talk", data={"language": "hi-IN"}).status_code == 422
    path = client.post("/sales/talk", data={"language": "hi-IN", "phone": REAL}, follow_redirects=False).headers["location"]
    assert "Sample number" not in client.get(path).text
    assert client.post(f"{path}/language", data={"language": "en-IN"}).status_code == 404 and len(rows(db, SalesTalk)) == 1


def turn(client, path, words, **more):
    return client.post(f"{path}/turns", data={"turn_id": str(uuid4()), "words": words}, **more)


def test_every_talk_can_begin_again_in_another_language(demo, db, sarvam):
    def change(path, language):
        return demo.post(f"{path}/language", data={"language": language}, follow_redirects=False)

    path = demo.post("/sales/talk", follow_redirects=False).headers["location"]
    path = change(path, "ta-IN").headers["location"]
    [talk] = rows(db, SalesTalk)
    assert (talk.language, len(talk.talk)) == ("ta-IN", 1) and change(path, "xx").status_code == 404
    path = change(path, "hi-IN").headers["location"]
    sarvam.records = [ALL]
    turn(demo, path, EVERYTHING)
    turn(demo, path, "हाँ")
    [buyer] = rows(db, Enquiry)
    # What was saved stays, also when the talk begins again.
    change(path, "bn-IN")
    assert len(rows(db, SalesTalk)) == 2 and is_sample(buyer.phone)

    demo.post("/sales/partners/new", data={"name": "Example Homes", "phone": sample_phone(), "language": "hi-IN", "percent": "1.5"})
    path = demo.post("/sales/partners/1/talk", follow_redirects=False).headers["location"]
    assert rows(db, SalesTalk)[-1].noted["number"] and "Sample number, no phone rings" in demo.get(path).text
    path = change(path, "en-IN").headers["location"]
    sarvam.records = [{"buyer_name": "Meena", "bedrooms": 2}]
    assert "I noted: " in turn(demo, path, "Meena wants a 2 BHK").text
    turn(demo, path, "yes")
    assert is_sample(rows(db, Enquiry)[-1].phone) and rows(db, Enquiry)[-1].partner_id == 1

    demo.post(f"/sales/enquiries/{buyer.id}", data={"status": "visited"})
    path = demo.post(f"/sales/enquiries/{buyer.id}/feedback", follow_redirects=False).headers["location"]
    assert "Sample number, no phone rings" in demo.get(path).text
    path = change(path, "mr-IN").headers["location"]
    assert rows(db, SalesTalk)[-1].kind == "review" and rows(db, SalesTalk)[-1].language == "mr-IN"


# A real number is refused everywhere

FORMS = {
    "/workers": ({"name": "A", "language": "hi-IN", "daily_wage": "700", "overtime_hour": "90"}, Worker),
    "/suppliers": ({"name": "A", "language": "hi-IN"}, Supplier),
    "/sales/partners/new": ({"name": "A", "language": "hi-IN", "percent": "1"}, Partner),
    "/sales/talk": ({"language": "hi-IN"}, SalesTalk),
}


@pytest.mark.parametrize("path", FORMS)
@pytest.mark.parametrize("number", [REAL, f"+91 {REAL}", "+65 9123 " + "4567"])
def test_a_form_takes_only_a_sample_number_in_the_demo(demo, db, path, number):
    given, table = FORMS[path]
    before = len(rows(db, table))
    answer = demo.post(path, data=given | {"phone": number})
    assert answer.status_code == 422 and ONLY_SAMPLES in answer.text and len(rows(db, table)) == before
    assert demo.post(path, data=given | {"phone": "0000 200 081"}, follow_redirects=False).status_code == 303
    assert rows(db, table)[-1].phone == "+910000200081"
    demo.app.state.demo = False
    assert demo.post(path, data=given | {"phone": number}, follow_redirects=False).status_code == 303


@pytest.mark.parametrize("path", ["/workers/new", "/suppliers", "/sales/partners/new"])
def test_a_sample_number_is_there_already(demo, path):
    page = demo.get(path).text
    assert re.search(r'name="phone" value="\+910000\d{6}"', page) and "Sample number, no phone rings" in page
    demo.app.state.demo = False
    assert 'name="phone" value=""' in demo.get(path).text and "Sample number" not in demo.get(path).text


def test_changing_someone_takes_no_real_number_either(demo, db):
    worker = rows(db, Worker)[0]
    given = {"name": worker.name, "language": "hi-IN", "daily_wage": "700", "overtime_hour": "90"}
    assert ONLY_SAMPLES in demo.post(f"/workers/{worker.id}", data=given | {"phone": REAL}).text
    assert demo.post(f"/workers/{worker.id}", data=given | {"phone": ""}, follow_redirects=False).status_code == 303
    demo.post("/suppliers", data={"name": "A", "language": "hi-IN", "phone": sample_phone()})
    assert ONLY_SAMPLES in demo.post("/suppliers/1", data={"name": "A", "language": "hi-IN", "phone": REAL}).text


def test_every_field_for_a_number_is_tested_here():
    """A new form with a number has to be added above. The one in the settings is not shown in the demo."""
    files = {file.name for file in (STATIC.parent / "templates").glob("*.html") if 'type="tel"' in file.read_text("utf-8")}
    assert files == {"worker_form.html", "suppliers.html", "sales_partner_new.html", "sales_talk.html", "settings.html"}


def test_a_number_in_the_words_goes_nowhere(demo, db, sarvam):
    path = demo.post("/sales/talk", follow_redirects=False).headers["location"]
    asked = len(sarvam.calls)
    answer = turn(demo, path, f"मुझे {REAL} पर फ़ोन कीजिए", headers=HX)
    assert answer.status_code == 200 and answer.headers["HX-Reswap"] == "beforeend" and ONLY_SAMPLES in answer.text and REAL not in answer.text
    call = re.search(r"/voice/calls/([0-9a-f-]+)/turns", demo.post("/voice/calls", data={"caller": "1"}).text)[1]
    assert ONLY_SAMPLES in turn(demo, f"/voice/calls/{call}", f"my number is {REAL}", headers=HX).text
    assert len(sarvam.calls) - asked <= 1 and len(rows(db, SalesTalk)[0].talk) == 1
    demo.app.state.demo = False
    assert ONLY_SAMPLES not in turn(demo, path, REAL, headers=HX).text


def test_a_number_that_is_spoken_to_the_sales_line_goes_nowhere_either(demo, db, sarvam):
    db.add(Enquiry(name="B", phone=sample_phone(), language="hi-IN", status="visited"))
    db.commit()
    sarvam.script = {"said": f"मुझे {REAL} पर फ़ोन कीजिए"}
    for start in ("/sales/talk", "/sales/enquiries/1/feedback"):
        path = demo.post(start, follow_redirects=False).headers["location"]
        answer = demo.post(f"{path}/turns", data={"turn_id": str(uuid4())}, files={"audio": ("speech", b"x", "audio/webm")}, headers=HX)
        assert ONLY_SAMPLES in answer.text and REAL not in answer.text and len(rows(db, SalesTalk)[-1].talk) == 1
        # The sound went to Sarvam, so the message does not say that nothing was sent.
        assert "Nothing was saved." in answer.text
    assert "extract" not in sarvam.calls


def places(routes):
    for one in routes:
        if inside := getattr(one, "routes", None) or getattr(getattr(one, "original_router", None), "routes", None):
            yield from places(inside)
        elif "POST" in (getattr(one, "methods", None) or ()):
            yield one.path


def test_nothing_in_the_whole_app_takes_one(demo):
    """Every address that something can be sent to, also those that come later."""
    paths = {re.sub(r"\{\w+(:\w+)?\}", "1", route) for route in places(demo.app.routes) if not route.startswith(FROM_A_PHONE_LINE)}
    assert len(paths) > 80 and {"/feedback/demo", "/sales/project", "/issues/1"} & paths
    for path in paths:
        answer = demo.post(path, data={"name": f"Asha 0{REAL}"}, headers={"accept": "text/html"}, follow_redirects=False)
        assert answer.status_code == 422 and ONLY_SAMPLES in answer.text, path


def test_the_app_and_the_search_take_none(demo):
    answer = demo.post("/api/worker-session", json={"worker_id": 1, "phone": f"Phone {REAL}"})
    assert answer.status_code == 422 and answer.json() == {"detail": ONLY_SAMPLES}
    assert demo.post("/api/worker-session", json={"worker_id": 1, "phone": "Android"}).status_code == 200
    assert ONLY_SAMPLES in demo.get(f"/search?q={REAL}").text and ONLY_SAMPLES not in demo.get("/search?q=railing").text
