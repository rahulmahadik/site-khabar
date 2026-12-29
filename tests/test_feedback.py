import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.feedback import A_DAY, FROM_ONE_ADDRESS, WORDS
from app.languages import LANGUAGES
from app.models import Alert, Change, Report, Site, StockUpdate, Visit
from app.sample_numbers import ONLY_SAMPLES
from tests.conftest import FRIDAY, SUPERVISOR, sign_in_as, without_chance
from tests.test_public_demo import clock, records, service, site, stranger  # noqa: F401
from tests.test_tools import rows

# From the range kept for sample numbers.
LINE = "+15550107000"


@pytest.fixture
def code(client, db):
    client.post("/settings/poster", data={"language": "ta-IN", "line_number": LINE})
    return rows(db, Site)[0].feedback_code


@pytest.fixture
def outside(client):
    """Someone with the same app and no sign in."""
    return TestClient(client.app, headers={"accept-language": "hi-IN,hi;q=0.9"})


def fill(**fields):
    return {"draft": str(uuid4()), "name": "राजू ट्रांसपोर्ट", "about": "delivery", "words": "रेत का ट्रक उतारा", "language": "hi-IN"} | fields


def test_the_page_opens_only_with_the_code_on_the_poster(client, outside, code):
    page = outside.get(f"/feedback/{code}")
    assert page.status_code == 200 and WORDS["hi-IN"]["headline"] in page.text
    assert outside.get("/feedback/").status_code == 404 and outside.get("/feedback/1").status_code == 404
    client.post("/settings/poster/off")
    assert outside.get(f"/feedback/{code}").status_code == 404
    assert outside.post(f"/feedback/{code}", data=fill()).status_code == 404


def test_no_page_is_open_before_a_poster_is_made(client, outside, db):
    assert rows(db, Site)[0].feedback_code == ""
    assert client.get("/print/poster", follow_redirects=False).headers["location"] == "/settings#poster"
    assert outside.get("/feedback/%20").status_code == 404


def test_what_is_sent_lands_under_visitors_and_changes_nothing_else(client, outside, code, db):
    page = outside.post(f"/feedback/{code}", data=fill(rating="2"))
    assert WORDS["hi-IN"]["thanks"] in page.text
    [visit] = rows(db, Visit)
    assert (visit.name, visit.about, visit.rating, visit.source, visit.follow_up, visit.phone) == ("राजू ट्रांसपोर्ट", "delivery", 2, "page", True, "")
    assert rows(db, Report) == [] and rows(db, StockUpdate) == [] and rows(db, Alert) == []
    shown = client.get("/visitors").text
    assert "रेत का ट्रक उतारा" in shown and "On the feedback page" in shown and "block this number" not in shown


def test_sending_twice_keeps_it_once(outside, code, db):
    form = fill()
    assert [WORDS["hi-IN"]["thanks"] in outside.post(f"/feedback/{code}", data=form).text for _ in range(2)] == [True, True]
    assert len(rows(db, Visit)) == 1


def test_a_missing_name_is_asked_for_and_the_words_stay(outside, code, db):
    page = outside.post(f"/feedback/{code}", data=fill(name=" "))
    assert page.status_code == 422 and WORDS["hi-IN"]["missing"] in page.text and "रेत का ट्रक उतारा</textarea>" in page.text
    assert rows(db, Visit) == []


def test_a_program_that_fills_in_everything_saves_nothing(outside, code, db):
    assert outside.post(f"/feedback/{code}", data=fill(website="x")).status_code == 200
    assert rows(db, Visit) == []


def test_one_address_can_send_only_a_few_an_hour(outside, code, db):
    answers = [outside.post(f"/feedback/{code}", data=fill()) for _ in range(FROM_ONE_ADDRESS + 1)]
    assert [answer.status_code for answer in answers] == [200] * FROM_ONE_ADDRESS + [429] and len(rows(db, Visit)) == FROM_ONE_ADDRESS
    assert "रेत का ट्रक उतारा</textarea>" in answers[-1].text and 'value="राजू ट्रांसपोर्ट"' in answers[-1].text


def test_a_day_has_a_limit_for_everyone_together(outside, code, db):
    db.add_all(Visit(draft_id=str(n), name="x", said="x", summary="x", source="page", created_at=FRIDAY) for n in range(A_DAY))
    db.commit()
    page = outside.post(f"/feedback/{code}", data=fill())
    assert page.status_code == 429 and WORDS["hi-IN"]["too_many"] in page.text


def test_a_danger_waits_to_be_confirmed(client, outside, code, phones, db):
    outside.post(f"/feedback/{code}", data=fill(words="गेट पर आग लगी है"))
    [alert] = rows(db, Alert)
    assert alert.state == "to_confirm" and phones.calls == [] and rows(db, Report) == []
    assert "Danger to confirm" in client.get("/review").text
    client.post(f"/review/dangers/{alert.id}", data={"decision": "real"})
    assert rows(db, Report)[0].source == "page"


@pytest.mark.parametrize("language", WORDS)
def test_every_language_has_the_whole_page(outside, code, language):
    assert set(WORDS) == {"en-IN", *LANGUAGES} and WORDS[language].keys() == WORDS["en-IN"].keys()
    page = outside.get(f"/feedback/{code}?language={language}").text
    for key in ("headline", "name", "about", "words", "rating", "send", "danger", "kept"):
        assert WORDS[language][key] in page.replace("&#39;", "'"), key
    assert "112" in WORDS[language]["danger"]


def test_a_console_in_hindi_leaves_the_page_and_the_poster_alone(client, outside, code):
    for browser in (client, outside):
        browser.cookies.set("site_khabar_language", "hi")
    assert ">Delivery</label>" in outside.get(f"/feedback/{code}?language=en-IN").text
    page = client.get("/print/poster?language=ta-IN").text
    assert "सेटिंग" in page
    for language in ("en-IN", "hi-IN", "ta-IN"):
        assert WORDS[language]["headline"] in page


def test_the_poster_has_the_number_and_the_code(client, code):
    page = client.get("/print/poster?language=ta-IN").text
    assert "+1 555-010-7000" in page and "<svg" in page.split("data-as-is")[1]


@pytest.mark.parametrize(("host", "warns"), [("khabar.example.com", False), ("localhost:8000", True), ("192.168" + ".1.5", True), ("mac.local", True)])
def test_the_poster_warns_when_other_phones_cannot_open_its_code(client, code, host, warns):
    page = client.get("/print/poster", headers={"host": host, "cookie": "; ".join(f"{name}={value}" for name, value in client.cookies.items())})
    assert page.status_code == 200 and ("only this network knows" in page.text) is warns


def test_a_number_that_is_not_full_is_asked_again(client, db):
    page = client.post("/settings/poster", data={"language": "ta-IN", "line_number": "12"})
    assert page.status_code == 422 and "country code" in page.text
    assert rows(db, Site)[0].line_number == "" and rows(db, Site)[0].feedback_code == ""


def test_the_number_is_not_written_in_the_change_log(client, code, db):
    assert not any("0107000" in change.what for change in rows(db, Change))


def test_only_the_manager_makes_or_closes_it(client, code):
    sign_in_as(client, SUPERVISOR)
    assert client.get("/print/poster").status_code == 200
    assert client.post("/settings/poster", data={"language": "ta-IN"}).status_code == 403
    assert client.post("/settings/poster/off").status_code == 403


def test_each_site_has_its_own_code(client, outside, code, db):
    client.post("/settings/sites", data={"new_name": "Blue Hill"})
    client.post("/settings/poster", data={"language": "ta-IN"})
    first, second = rows(db, Site)
    assert first.feedback_code != second.feedback_code
    assert WORDS["hi-IN"]["thanks"] in outside.post(f"/feedback/{second.feedback_code}", data=fill()).text
    with Session(client.app.state.engine) as every_site:
        assert [visit.site_id for visit in rows(every_site, Visit)] == [second.id]


def test_the_demo_poster_never_has_a_number(site):  # noqa: F811
    visitor = stranger(site)
    assert ONLY_SAMPLES in visitor.post("/settings/poster", data={"language": "ta-IN", "line_number": LINE}).text
    page = visitor.post("/settings/poster", data={"language": "ta-IN"}).text
    assert "your number here" in page and "555" not in without_chance(re.sub(r"<svg.*?</svg>", "", page, flags=re.DOTALL))
    with records(site, visitor) as kept:
        assert rows(kept, Site)[0].line_number == ""


def test_the_demo_page_keeps_nothing_from_strangers(site):  # noqa: F811
    phone = TestClient(site)
    assert phone.get("/feedback/demo").status_code == 200 and "multilingual voice AI agent for construction companies" in phone.get("/feedback/other").text
    page = phone.post("/feedback/demo", data=fill()).text
    assert WORDS["hi-IN"]["demo"] in page and WORDS["hi-IN"]["thanks"] not in page
    visitor = stranger(site)
    before = visitor.get("/visitors").text.count("रेत का ट्रक उतारा")
    assert WORDS["hi-IN"]["thanks"] in visitor.post("/feedback/demo", data=fill()).text
    assert visitor.get("/visitors").text.count("रेत का ट्रक उतारा") > before


def test_words_never_land_in_the_copy_that_everyone_sees(site):  # noqa: F811
    site.new_copies.most = 0
    phone = TestClient(site)
    assert phone.get("/today").status_code == 200 and not site.copies
    page = phone.post("/feedback/demo", data=fill(words="गेट पर आग लगी है")).text
    assert WORDS["hi-IN"]["demo"] in page and WORDS["hi-IN"]["thanks"] not in page
    for path in ("/visitors", "/review", "/issues"):
        assert "गेट पर आग लगी है" not in TestClient(site).get(path).text, path


def test_a_visitor_sees_the_logo_without_a_link(outside, code):
    page = outside.get(f"/feedback/{code}").text
    assert 'class="brand' in page and 'href="/"' not in page
