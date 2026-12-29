"""Enquiries of buyers about a flat. Every project and buyer here is a sample, and nobody is called."""

import re
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path
from uuid import uuid4

import pytest
from sqlmodel import select

from app import adverts, old_records, sales_partner, sales_review, sales_talk, samples
from app.languages import LANGUAGES
from app.languages import say as spoken
from app.models import Ad, Blocked, BuyerReview, Campaign, Change, Enquiry, Paper, Partner, SalesProject, SalesTalk, Site
from app.sample_numbers import ONLY_SAMPLES
from app.sample_site import fill
from tests.conftest import BEARER, FRIDAY, PIN, SUPERVISOR, sign_in_as
from tests.test_hindi import left_in_english, words_of_people

PHONE = "+910000100081"
ALL = {"bedrooms": 2, "budget_rupees": 6000000, "area": "Sample Road", "day": "sunday", "hour": 4, "name": "Asha", "source": "friend"}
EVERYTHING = "मैं आशा, 2 BHK, 60 लाख, सैंपल रोड, रविवार चार बजे, दोस्त से पता चला"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


@pytest.fixture
def project(db):
    one = SalesProject(name="Neem Tower", place="Sample Nagar", flats={"1": 380_000_000, "2": 620_000_000}, possession=date(2028, 3, 1), rera="SAMPLE-0001")
    db.add(one)
    db.commit()
    return one


@pytest.fixture
def talk(client, project, sarvam):
    """What the buyer says, with the model's reading of it."""
    client.app.state.demo = True

    def start(language="hi-IN", phone=PHONE):
        return client.post("/sales/talk", data={"language": language, "phone": phone}, follow_redirects=False).headers["location"]

    class Buyer:
        path = start()

        def __call__(self, words, turn=None, **reads):
            sarvam.records = [reads]
            return client.post(f"{self.path}/turns", data={"turn_id": turn or str(uuid4()), "words": words})

        def again(self, **more):
            self.path = start(**more)

    return Buyer()


def in_hindi(client, path):
    return client.post(f"{path}/language", data={"language": "hi-IN"}, follow_redirects=False).headers["location"]


def line(key, **values):
    return sales_talk.line("hi-IN", key, **values)


# The talk


def test_the_whole_way(talk, client, db):
    page = talk(EVERYTHING, **ALL)
    assert "क्या मैं इसे सेव कर लूँ" in page.text and "60 लाख रुपये" in page.text and "27 दिसंबर, शाम 4 बजे" in page.text
    assert rows(db, Enquiry) == []
    page = talk("हाँ")
    assert line("saved") in page.text and "data-ended" in page.text
    one = rows(db, Enquiry)[0]
    assert (one.name, one.phone, one.bedrooms, one.budget_paise, one.area, one.source, one.status) == ("Asha", PHONE, 2, 600_000_000, "Sample Road", "friend", "new")
    assert (one.wants_on, one.wants_at) == (date(2026, 12, 27), 16 * 60)
    assert "Asha" in client.get("/sales").text and "27 Dec, 16:00" in client.get(f"/sales/enquiries/{one.id}").text


def test_one_question_at_a_time(talk):
    for words, reads, asks in [
        ("दो BHK", {"bedrooms": 2}, "budget"), ("60 लाख", {"budget_rupees": 6000000}, "area"), ("सैंपल रोड", {"area": "Sample Road"}, "day"),
        ("कल", {"day": "tomorrow"}, "name"), ("आशा", {"name": "Asha"}, "source"),
    ]:
        assert line(asks) in talk(words, **reads).text


@pytest.mark.parametrize(
    ("asks", "expected"),
    [
        ({"asks_price": True}, "1 BHK का दाम 38 लाख रुपये से शुरू है"),
        ({"asks_price": True, "price_of": 4}, "मेरी सूची में 4 BHK नहीं है"), ({"asks_which_flats": True}, "हमारे पास 1 BHK, 2 BHK हैं"),
        ({"asks_possession": True}, "मार्च 2028"), ({"asks_rera": True}, "SAMPLE-0001"), ({"asks_place": True}, "Sample Nagar"),
        ({"asks_better_price": True}, "वादा नहीं कर सकती"), ({"asks_something_else": True}, "यह मुझे नहीं पता"),
    ],
)
def test_it_answers_only_from_the_facts(talk, asks, expected):
    page = talk("एक सवाल है", **asks).text
    assert expected in page and line("flat") in page and line("not_clear") not in page


@pytest.mark.parametrize("asked", ["price", "which_flats", "possession", "rera", "place"])
def test_what_is_not_on_the_sheet_is_not_known(talk, db, project, asked):
    project.flats, project.possession, project.rera, project.place = {}, None, "", ""
    db.add(project)
    db.commit()
    assert line("unknown") in talk("बताइए", **{f"asks_{asked}": True}).text


def test_no_line_can_promise():
    """Every sum and date comes with the words that it is only the start or a plan."""
    assert "starts from" in sales_talk.WORDS["say"]["en-IN"]["price"] and "not a promise" in sales_talk.WORDS["say"]["en-IN"]["possession"]


def test_an_open_question_goes_to_the_sales_person(talk, client, db):
    talk("लोन मिलेगा क्या?", asks_something_else=True)
    talk(EVERYTHING, **ALL)
    talk("हाँ")
    one = rows(db, Enquiry)[0]
    assert one.questions == ["लोन मिलेगा क्या?"] and "लोन मिलेगा क्या?" in client.get(f"/sales/enquiries/{one.id}").text


def test_after_a_no_nothing_is_kept(talk, db):
    talk(EVERYTHING, **ALL)
    assert line("what_wrong") in talk("नहीं").text
    page = talk("नहीं").text
    assert line("not_saved") in page and "Nothing was saved." in page
    kept = rows(db, SalesTalk)[0]
    assert (rows(db, Enquiry), kept.phone, kept.noted, len(kept.talk)) == ([], "", {}, 1)


def test_a_correction_is_read_back_again(talk, db):
    talk(EVERYTHING, **ALL)
    page = talk("नहीं, 3 BHK", right="no", bedrooms=3).text
    assert "3 BHK" in page and "क्या मैं इसे सेव कर लूँ" in page and rows(db, Enquiry) == []
    talk("हाँ")
    assert rows(db, Enquiry)[0].bedrooms == 3


def test_after_a_correction_the_noes_are_counted_anew(talk, db):
    talk(EVERYTHING, **ALL)
    for words, rupees in (("बजट 70 लाख है", 7000000), ("बजट 75 लाख है", 7500000)):
        assert line("what_wrong") in talk("नहीं").text
        assert "क्या मैं इसे सेव कर लूँ" in talk(words, budget_rupees=rupees).text
    talk("हाँ")
    assert rows(db, Enquiry)[0].budget_paise == 750_000_000


def test_an_answer_that_could_not_be_read_is_not_a_no(talk, sarvam, db):
    talk(EVERYTHING, **ALL)
    sarvam.fail_on = {"extract"}
    for _ in range(3):
        assert line("not_clear") in talk("हाँ जी सेव कर लीजिए आप").text
    talk("हाँ")
    assert len(rows(db, Enquiry)) == 1


@pytest.mark.parametrize(("hour", "told", "at"), [(4, "शाम 4 बजे", 16 * 60), (6, "सुबह 6 बजे", 6 * 60), (7, "सुबह 7 बजे", 7 * 60)])
def test_a_visit_early_in_the_morning_stays_in_the_morning(talk, db, hour, told, at):
    assert told in talk(EVERYTHING, **ALL | {"hour": hour}).text
    talk("हाँ")
    assert rows(db, Enquiry)[0].wants_at == at


@pytest.mark.parametrize("answer", [{}, {"right": "no"}])
def test_only_the_time_of_the_visit_is_put_right(talk, db, answer):
    talk(EVERYTHING, **ALL | {"hour": 6})
    assert "27 दिसंबर, शाम 6 बजे" in talk("नहीं, शाम 6 बजे", hour=18, **answer).text
    talk("हाँ")
    assert (rows(db, Enquiry)[0].wants_on.day, rows(db, Enquiry)[0].wants_at) == (27, 18 * 60)


def test_a_flat_that_is_not_on_the_list_is_told_and_still_noted(talk, db):
    page = talk("मुझे 4 BHK चाहिए", bedrooms=4).text
    assert f"{line('no_flat', flat='4 BHK')} हमारे पास 1 BHK, 2 BHK हैं। {line('budget')}" in page
    page = talk(EVERYTHING, **ALL | {"bedrooms": 4}).text
    assert line("no_flat", flat="4 BHK") not in page and "क्या मैं इसे सेव कर लूँ" in page
    talk("हाँ, 4 BHK", right="yes", bedrooms=4)
    assert rows(db, Enquiry)[0].bedrooms == 4


def test_a_yes_with_a_question_is_answered_first(talk, db):
    talk(EVERYTHING, **ALL)
    page = talk("हाँ, और RERA नंबर क्या है", right="yes", asks_rera=True).text
    assert "SAMPLE-0001" in page and rows(db, Enquiry) == []


@pytest.mark.parametrize("words", [
    "दो बीएचके चाहिए, बजट पैंसठ लाख। शनिवार को देखने आएँगे।", "बजेट पासष्ट लाख", "বাজেট পঁয়ষট্টি লাখ", "ବଜେଟ୍ ପଇଁଷଠି ଲକ୍ଷ", "பட்ஜெட் அறுபத்தைந்து லட்சம்",
    "బడ్జెట్ అరవై ఐదు లక్షలు", "ಬಜೆಟ್ ಅರವತ್ತೈದು ಲಕ್ಷ", "ਬਜਟ ਪੈਂਹਠ ਲੱਖ", "બજેટ પાંસઠ લાખ", "ബജറ്റ് അറുപത്തിയഞ്ച് ലക്ഷം", "my budget is sixty five lakh",
])
def test_a_budget_in_words_is_understood(words):
    assert sales_talk.budget_said(sales_talk.BuyerShape.model_construct(budget_rupees=6_500_000), words) == 650_000_000
    assert sales_talk.budget_said(sales_talk.BuyerShape.model_construct(budget_rupees=7_500_000), words) is None


def test_a_sum_nobody_said_is_not_taken(talk):
    page = talk("50 लाख तक", budget_rupees=6000000).text
    assert "₹60 lakh" not in page


def test_what_is_not_clear_is_asked_once_more_and_then_left(talk):
    assert "हमारे पास 1 BHK, 2 BHK हैं" in talk("अरे सुनो").text
    assert line("budget") in talk("अरे सुनो").text
    assert line("not_clear") in talk("अरे सुनो").text


def test_a_yes_to_a_question_is_heard_and_the_question_comes_again(talk):
    talk("2 BHK", bedrooms=2)
    talk("60 लाख", budget_rupees=6000000)
    page = talk("हाँ").text
    assert line("go_ahead") in page and line("area") in page and line("not_clear") not in page
    assert line("day") in talk("हाँ").text


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_buyer_can_do_the_whole_talk_with_ready_sentences(talk, client, db, language):
    talk.again(language=language)
    first = client.get(talk.path).text
    everything, price = samples.BUYER
    assert everything["words"][language] in unescape(first) and price["words"][language] in unescape(first)
    assert samples.buyer_saying(everything["words"][language])["record"]["bedrooms"] == 2
    page = unescape(talk(everything["words"][language], **everything["record"]).text)
    assert everything["words"][language] not in page.partition('id="samples"')[2] and samples.SAYINGS["yes"]["words"][language] in page.partition('id="samples"')[2]
    talk(samples.SAYINGS["yes"]["words"][language], right="yes")
    assert rows(db, Enquiry)[0].budget_paise == 650_000_000


def test_who_asks_the_price_of_a_flat_is_not_asked_for_the_flat_again(talk, db):
    page = talk("2 BHK कितने का है", asks_price=True, price_of=2).text
    assert "62 लाख रुपये" in page and line("budget") in page and line("flat") not in page
    assert rows(db, SalesTalk)[0].noted["flat"] == 2


@pytest.mark.parametrize(
    ("rupees", "said", "shown"),
    [(11_250_000, "1.125 करोड़", "₹1.125 crore"), (10_050_000, "1.005 करोड़", "₹1.005 crore"), (11_250_050, "1.125005 करोड़", "₹1.125005 crore"), (6_245_500, "62.455 लाख", "₹62.455 lakh"), (10_000_000, "1 करोड़", "₹1 crore")],
)
def test_a_price_is_told_as_it_stands_on_the_sheet(talk, client, db, project, rupees, said, shown):
    project.flats = {"2": rupees * 100}
    db.add(project)
    db.commit()
    assert f"2 BHK का दाम {said}" in talk("2 BHK कितने का है", asks_price=True, price_of=2).text
    assert f"{shown}<" in client.get("/sales").text


def test_the_same_turn_sent_twice_counts_once(talk, db):
    turn = str(uuid4())
    talk("2 BHK", turn=turn, bedrooms=2)
    talk("2 BHK", turn=turn, bedrooms=2)
    assert len(rows(db, SalesTalk)[0].talk) == 3


@pytest.mark.parametrize("same_turn", [True, False])
def test_a_yes_sent_twice_at_the_same_moment_is_saved_once(talk, db, monkeypatch, same_turn):
    talk(EVERYTHING, **ALL)
    turn, hear = str(uuid4()), sales_talk.hear

    def after_the_other_one(*given):
        monkeypatch.setattr(sales_talk, "hear", hear)
        assert line("saved") in talk("हाँ", turn=turn if same_turn else None).text
        return hear(*given)

    monkeypatch.setattr(sales_talk, "hear", after_the_other_one)
    page = talk("हाँ", turn=turn)
    assert page.status_code == 200 and line("saved") in page.text and "data-ended" in page.text
    assert len(rows(db, Enquiry)) == 1 and len(rows(db, SalesTalk)[0].talk) == 5


def test_when_sarvam_is_down_nothing_is_lost(talk, client, sarvam, db):
    client.app.state.demo = False
    sarvam.fail_on = {"transcribe"}
    page = client.post(f"{talk.path}/turns", data={"turn_id": str(uuid4())}, files={"audio": ("speech", b"x", "audio/webm")})
    assert page.status_code == 200 and len(rows(db, SalesTalk)[0].talk) == 1


def test_by_voice(talk, client, sarvam, db):
    client.app.state.demo = False
    sarvam.script, sarvam.records = {"said": "दो BHK चाहिए"}, [{"bedrooms": 2}]
    page = client.post(f"{talk.path}/turns", data={"turn_id": str(uuid4())}, files={"audio": ("speech", b"x", "audio/webm")})
    assert "दो BHK चाहिए" in page.text and rows(db, SalesTalk)[0].noted["flat"] == 2


def speak(client, sarvam, path, said, **reads):
    sarvam.script, sarvam.records = {"said": said}, [reads]
    return client.post(f"{path}/turns", data={"turn_id": str(uuid4())}, files={"audio": ("speech", b"x", "audio/webm")}).text


def test_a_long_answer_is_heard_to_its_end(talk, client, sarvam, db):
    page = speak(client, sarvam, talk.path, "हम अभी किराए के घर में रहते हैं और जगह कम पड़ती है। " * 8 + "हमें 2 BHK चाहिए", bedrooms=2)
    assert sarvam.said_to_extract.endswith("हमें 2 BHK चाहिए") and "हमें 2 BHK चाहिए" in page


@pytest.mark.parametrize("language", list(LANGUAGES))
def test_every_language_has_every_line(talk, client, language):
    talk.again(language=language)
    assert sales_talk.line(language, "flat") in client.get(talk.path).text
    english = sales_talk.WORDS["say"]["en-IN"]
    for key, words in sales_talk.WORDS["say"][language].items():
        assert set(re.findall(r"{\w+}", words)) == set(re.findall(r"{\w+}", english[key])), key


# The pages


def test_the_facts_sheet(client, db):
    assert "The facts sheet is empty" in client.get("/sales").text
    given = {"name": "Neem Tower", "place": "Sample Nagar", "price_2": "62,00,000", "possession": "2028-03", "rera": "SAMPLE-0001"}
    client.post("/sales/project", data=given)
    client.post("/sales/project", data=given | {"price_1": "3800000"})
    one = rows(db, SalesProject)[0]
    assert (len(rows(db, SalesProject)), one.flats, one.possession) == (1, {"1": 380_000_000, "2": 620_000_000}, date(2028, 3, 1))
    assert "₹62 lakh" in client.get("/sales").text and 'value="6200000"' in client.get("/sales/project").text


@pytest.mark.parametrize("wrong", [{"price_1": "cheap"}, {"price_1": "62"}, {"possession": "soon"}, {"name": ""}])
def test_wrong_facts_are_not_saved(client, db, wrong):
    assert client.post("/sales/project", data={"name": "A", "place": "B"} | wrong).status_code == 422
    assert rows(db, SalesProject) == []


def test_who_may_see_it(client, project):
    sign_in_as(client, SUPERVISOR)
    assert client.get("/sales").status_code == 200 and client.get("/sales/project").status_code == 403
    sign_in_as(client, PIN)
    assert client.get("/sales").status_code == 403 and 'href="/sales"' not in client.get("/help").text


def test_the_sales_person_moves_an_enquiry(client, db, project):
    db.add(Enquiry(name="Asha", phone=PHONE, language="hi-IN"))
    db.commit()
    page = client.get("/sales").text
    assert re.search(r'data-count="/sales" +class="[^"]+"><span>1<', page) and re.search(r">New</dt><dd[^>]*>1<", page)
    client.post("/sales/enquiries/1", data={"status": "called"})
    assert rows(db, Enquiry)[0].status == "called" and rows(db, Change)[-1].what == "Moved the enquiry of Asha to called"
    assert client.post("/sales/enquiries/1", data={"status": "sold"}).status_code == 422


def test_another_site_does_not_see_it(client, db, project):
    other = Site(name="Second")
    db.add(other)
    db.flush()
    db.add(Enquiry(site_id=other.id, name="Hidden", phone=PHONE, language="hi-IN"))
    db.commit()
    assert "Hidden" not in client.get("/sales").text and client.get("/sales/enquiries/1").status_code == 404


def test_old_ones_are_removed(client, db, engine, project):
    then = FRIDAY - timedelta(days=200)
    for number, status in enumerate(["closed", "new"]):
        db.add(SalesTalk(id=str(number), language="hi-IN", phone=PHONE))
        db.flush()
        db.add(Enquiry(talk_id=str(number), name=status, phone=PHONE, language="hi-IN", status=status, created_at=then))
    db.add(BuyerReview(enquiry_id=1, language="hi-IN", said="x", summary="x"))
    db.add(SalesTalk(id="after", kind="review", about=1, language="hi-IN", phone=PHONE))
    db.get(Site, 1).keep_months = 3
    db.commit()
    old_records.remove_old(engine, FRIDAY)
    assert [one.name for one in rows(db, Enquiry)] == ["new"] and [one.id for one in rows(db, SalesTalk)] == ["1"]
    assert rows(db, BuyerReview) == []


# The phone line


def test_by_phone(client, db, sarvam, project):
    def say(words="", **reads):
        sarvam.records = [reads]
        return client.post("/tools/sales", json={"interaction_id": "a/1", "phone": PHONE, "language_name": "Hindi", "words": words}, headers=BEARER).json()

    assert line("hello", project="Neem Tower", place="Sample Nagar") in say()["say"]
    assert say(EVERYTHING, **ALL)["status"] == "ask"
    assert say("हाँ") | {"say": ""} == {"status": "done", "say": "", "draft_id": "", "next_draft_id": ""}
    assert rows(db, Enquiry)[0].phone == PHONE and rows(db, SalesTalk)[0].line == "phone"
    assert say("हाँ")["status"] == "done" and len(rows(db, Enquiry)) == 1


def test_a_no_that_is_sent_twice_by_phone_counts_once(client, db, sarvam, project):
    def say(words, **reads):
        sarvam.records = [reads]
        return client.post("/tools/sales", json={"interaction_id": "a/1", "phone": PHONE, "language_name": "Hindi", "words": words}, headers=BEARER).json()

    say(EVERYTHING, **ALL)
    asked = say("नहीं")
    assert say("नहीं") == asked and asked["status"] == "ask"
    [talk] = rows(db, SalesTalk)
    assert talk.step == "right" and talk.noted["name"]
    at, _, words = talk.last_turn.partition(" ")
    talk.last_turn = f"{(datetime.fromisoformat(at) - timedelta(seconds=10)).isoformat()} {words}"
    db.add(talk)
    db.commit()
    assert say("नहीं") == {"status": "done", "say": line("not_saved"), "draft_id": "", "next_draft_id": ""}


def test_a_blocked_number_hears_one_line_on_the_sales_line_too(client, db, project):
    db.add(Blocked(phone=PHONE, blocked_by="Manager"))
    db.commit()
    given = {"interaction_id": "a/1", "phone": PHONE, "language_name": "Hindi"}
    for words in ("", EVERYTHING):
        heard = client.post("/tools/sales", json=given | {"words": words}, headers=BEARER).json()
        assert (heard["status"], heard["say"]) == ("done", spoken("hi-IN", "blocked"))
    assert rows(db, SalesTalk) == rows(db, Enquiry) == []


def test_the_phone_line_without_facts_or_secret(client):
    given = {"interaction_id": "a/1", "phone": PHONE, "language_name": "Hindi"}
    assert client.post("/tools/sales", json=given, headers=BEARER).json()["status"] == "failed"
    assert client.post("/tools/sales", json=given).status_code == 401


# The visit


@pytest.fixture
def buyer(db, project):
    one = Enquiry(name="Asha Patil", phone=PHONE, language="hi-IN", wants_on=date(2026, 12, 27), wants_at=16 * 60)
    db.add(one)
    db.commit()
    return one


def test_a_visit_is_booked_and_seen(client, db, buyer):
    page = client.get("/sales/enquiries/1").text
    assert 'value="2026-12-27"' in page and 'value="16:00"' in page and "Ask the buyer" not in page
    client.post("/sales/enquiries/1/visit", data={"day": "2026-12-26", "at": "11:30"})
    one = rows(db, Enquiry)[0]
    assert (one.status, one.visit_on, one.visit_at) == ("visit", date(2026, 12, 26), 690)
    assert "26 Dec, 11:30" in client.get("/sales").text and rows(db, Change)[-1].what == "Booked the visit of Asha Patil for 26 Dec, 11:30"


def test_a_visit_cannot_be_in_the_past(client, db, buyer):
    answer = client.post("/sales/enquiries/1/visit", data={"day": "2026-12-25", "at": "17:59"})
    assert answer.status_code == 422 and "This time is over" in answer.text and rows(db, Enquiry)[0].status == "new"


def test_todays_and_missed_visits_stand_out(client, db, buyer):
    db.add(Enquiry(name="Late", phone=PHONE, language="hi-IN", status="visit", visit_on=date(2026, 12, 24), visit_at=600))
    db.add(Enquiry(name="Now", phone=PHONE, language="hi-IN", status="visit", visit_on=date(2026, 12, 25), visit_at=1140))
    db.commit()
    page = client.get("/sales").text
    assert "Did they come?" in page and ">Today</span>" in page


@pytest.fixture
def after(client, db, buyer, sarvam):
    """The buyer speaks after the visit."""
    client.app.state.demo = True
    assert client.post("/sales/enquiries/1/feedback").status_code == 409
    client.post("/sales/enquiries/1", data={"status": "visited"})
    path = in_hindi(client, client.post("/sales/enquiries/1/feedback", follow_redirects=False).headers["location"])

    def say(words, **reads):
        sarvam.records = [reads]
        return client.post(f"{path}/turns", data={"turn_id": str(uuid4()), "words": words}).text

    return say


TOLD = {"summary": "आपको रसोई पसंद आई, पर इंतज़ार करना पड़ा।", "feels": "mixed", "problem": "बहुत रुकना पड़ा"}


def test_feedback_by_voice(after, client, db):
    assert TOLD["summary"].rstrip("।") in after("रसोई अच्छी है पर बहुत रुकना पड़ा", **TOLD)
    assert line("review_agree") in after("हाँ") and rows(db, BuyerReview) == []
    page = after("हाँ")
    assert line("review_saved") in page and "data-ended" in page
    one = rows(db, BuyerReview)[0]
    assert (one.name, one.said, one.feels, one.fix, one.agreed, one.approved_by) == ("Asha", "रसोई अच्छी है पर बहुत रुकना पड़ा", "mixed", "रसोई अच्छी है पर बहुत रुकना पड़ा", True, "")
    assert "Partly happy" in client.get("/sales").text


def test_a_long_review_is_kept_to_its_end(after, client, sarvam, db):
    path = f"/sales/talk/{rows(db, SalesTalk)[-1].id}"
    speak(client, sarvam, path, "रसोई बड़ी है और रोशनी अच्छी आती है। " * 20 + "पार्किंग बहुत छोटी है", **TOLD)
    assert sarvam.said_to_extract.endswith("पार्किंग बहुत छोटी है") and rows(db, SalesTalk)[-1].noted["said"].endswith("पार्किंग बहुत छोटी है")


@pytest.mark.parametrize("yes", ["हाँ, बिल्कुल सही", "हाँ जी, बिल्कुल सही है", "हाँ, सही समझा", "Yes, all correct", "Yes, that's right", "Yes, that’s right", "Yes, you got it right", "Yes, exactly"])
def test_a_longer_yes_is_not_added_to_the_review(after, db, yes):
    after("रसोई अच्छी है", **TOLD)
    assert line("review_agree") in after(yes, **TOLD) and rows(db, BuyerReview) == []
    after("हाँ")
    assert rows(db, BuyerReview)[0].said == "रसोई अच्छी है"


def test_a_yes_with_something_to_improve_is_read_back_again(after, db):
    after("रसोई अच्छी है", **TOLD)
    assert line("review_agree") not in after("हाँ पर पार्किंग छोटी है", **TOLD)
    assert rows(db, SalesTalk)[-1].noted["said"] == "रसोई अच्छी है हाँ पर पार्किंग छोटी है"


@pytest.mark.parametrize(
    ("words", "reads", "kept"),
    [
        ("जगह अच्छी है पर कमरे बहुत छोटे हैं", {"feels": "mixed", "problem": "कमरे बहुत छोटे हैं"}, "कमरे बहुत छोटे हैं"),
        # A piece that is too short is shown with its whole sentence.
        ("जगह अच्छी है। ऑफ़िस के बोर्ड पर पुराने दाम थे।", {"feels": "mixed", "problem": "पुराने दाम"}, "ऑफ़िस के बोर्ड पर पुराने दाम थे।"),
        # The model wrote something that was never said.
        ("कमरे छोटे हैं, पसंद नहीं आया", {"feels": "not_happy", "problem": "बहुत इंतज़ार करना पड़ा"}, "कमरे छोटे हैं, पसंद नहीं आया"),
    ],
)
def test_what_to_improve_is_what_the_buyer_said(after, db, words, reads, kept):
    assert line("review_better") not in after(words, summary="कमरे छोटे लगे", **reads)
    after("हाँ")
    after("नहीं")
    assert rows(db, BuyerReview)[0].fix == kept


GOOD = {"summary": "आपको बालकनी पसंद आई", "feels": "happy"}


@pytest.mark.parametrize("no", ["नहीं", "कुछ नहीं", "बस", "", "सब अच्छा था"])
def test_what_could_be_better_is_asked_once_and_never_made_up(after, db, no):
    assert line("review_better") in after("बालकनी बहुत अच्छी है", **GOOD)
    page = after(no, **GOOD) if no else after("हम्म", **GOOD)
    assert line("review_better") not in page and "बालकनी पसंद आई" in page
    after("हाँ")
    after("नहीं")
    assert rows(db, BuyerReview)[0].fix == ""


def test_an_invented_problem_of_a_happy_buyer_is_not_taken(after, db):
    assert line("review_better") in after("बालकनी बहुत अच्छी है", **GOOD | {"problem": "बहुत इंतज़ार"})
    after("गेट पर लाइट लगाओ", **GOOD | {"problem": "गेट पर लाइट लगाओ"})
    after("हाँ")
    after("हाँ")
    one = rows(db, BuyerReview)[0]
    assert (one.fix, one.said) == ("गेट पर लाइट लगाओ", "बालकनी बहुत अच्छी है गेट पर लाइट लगाओ")


def test_a_summary_in_english_is_not_read_to_someone_who_speaks_hindi(after):
    page = after("कमरा बड़ा है पर शोर बहुत है", summary="You said the room is big but noisy", feels="mixed", problem="शोर बहुत है")
    assert "You said" not in page and "मैंने समझा: कमरा बड़ा है पर शोर बहुत है" in page


def test_an_unhappy_buyer_who_names_nothing_keeps_their_words(after, db):
    assert line("review_better") in after("मज़ा नहीं आया", summary="आपको मज़ा नहीं आया", feels="not_happy")
    after("पता नहीं", summary="आपको मज़ा नहीं आया", feels="not_happy")
    after("हाँ")
    after("नहीं")
    assert rows(db, BuyerReview)[0].fix == "मज़ा नहीं आया"


def test_the_answer_is_kept_when_the_model_is_away(after, db, sarvam):
    after("बालकनी बहुत अच्छी है", **GOOD)
    sarvam.fail_on = {"extract"}
    assert "बालकनी पसंद आई" in after("पार्किंग बड़ी करो")
    after("हाँ")
    after("नहीं")
    assert rows(db, BuyerReview)[0].fix == "पार्किंग बड़ी करो"


def test_only_agreed_and_approved_words_are_public(after, client, visitor, db):
    for words in ("रसोई अच्छी है", "हाँ", "हाँ"):
        after(words, **TOLD)
    assert "रसोई अच्छी है" not in client.get("/reviews/demo").text
    client.post("/sales/reviews/1", data={"show": "true"})
    client.post("/logout")
    page = client.get("/reviews/demo").text
    assert "रसोई अच्छी है" in page and "Asha" in page and "SAMPLE-0001" in page and "Patil" not in page and PHONE not in page


@pytest.mark.parametrize("last", ["नहीं", "पता नहीं यार देखेंगे"])
def test_without_a_clear_yes_it_stays_private(after, client, db, last):
    for words in ("रसोई अच्छी है", "हाँ", last, last):
        if not rows(db, BuyerReview):
            after(words, **TOLD)
    assert rows(db, BuyerReview)[0].agreed is False
    assert client.post("/sales/reviews/1", data={"show": "true"}).status_code == 409


def test_a_wrong_summary_is_told_again(after, db):
    after("रसोई अच्छी है", **TOLD)
    assert line("review_again") in after("नहीं")
    assert line("not_clear") in after("हाँ")
    after("बाथरूम छोटा है", **TOLD)
    after("हाँ")
    after("नहीं")
    assert rows(db, BuyerReview)[0].said == "बाथरूम छोटा है"


def test_the_manager_takes_a_review_down_and_a_supervisor_cannot(client, db, buyer):
    db.add(BuyerReview(enquiry_id=1, name="Asha", language="hi-IN", said="x", summary="x", agreed=True, approved_by="Manager"))
    db.commit()
    client.post("/sales/reviews/1", data={"show": "false"})
    assert rows(db, BuyerReview)[0].approved_by == ""
    sign_in_as(client, SUPERVISOR)
    assert client.post("/sales/reviews/1", data={"show": "true"}).status_code == 403


def test_the_public_page_is_shut_without_a_code_or_project(client, db):
    assert client.get("/reviews/").status_code in (303, 404) and client.get("/reviews/guess").status_code == 404
    client.app.state.demo = True
    assert client.get("/reviews/demo").status_code == 404


# The partners

BUYER = {"buyer_name": "Meena", "bedrooms": 2}
BROUGHT = "ग्राहक मीना, 0000 100 297, 2 BHK"


@pytest.fixture
def partner(client, db, project):
    client.post("/sales/partners/new", data={"name": "Example Homes", "phone": "+910000100110", "language": "hi-IN", "percent": "1.5"})
    return rows(db, Partner)[0]


@pytest.fixture
def register(client, partner, sarvam):
    client.app.state.demo = True

    def say(*turns, by=1):
        page = path = in_hindi(client, client.post(f"/sales/partners/{by}/talk", follow_redirects=False).headers["location"])
        for words, reads in turns:
            sarvam.records = [reads]
            page = client.post(f"{path}/turns", data={"turn_id": str(uuid4()), "words": words}).text
        return page

    return say


def test_a_partner_registers_a_buyer(register, client, db):
    page = register((BROUGHT, BUYER))
    assert "0 0 0 0 1 0 0 2 9 7" in page and "क्या ग्राहक इसके लिए राज़ी हैं" in page and rows(db, Enquiry) == []
    page = register((BROUGHT, BUYER), ("हाँ", {}))
    one = rows(db, Enquiry)[0]
    assert (one.name, one.phone, one.bedrooms, one.partner_id, one.source) == ("Meena", "+910000100297", 2, 1, "partner")
    assert line("partner_saved", when="25 दिसंबर, शाम 6 बजे") in page and "data-ended" in page
    assert "Example Homes" in client.get(f"/sales/enquiries/{one.id}").text and "Meena" in client.get("/sales/partners/1").text


def test_the_first_one_stays(register, client, db):
    client.post("/sales/partners/new", data={"name": "Sample Realty", "phone": "+910000100120", "language": "hi-IN", "percent": "2"})
    register((BROUGHT, BUYER), ("हाँ", {}))
    page = register((BROUGHT, BUYER | {"buyer_name": "Mina"}), ("हाँ", {}), by=2)
    assert line("partner_before", when="25 दिसंबर, शाम 6 बजे") in page and "Nothing was saved." in page
    assert [(one.name, one.partner_id) for one in rows(db, Enquiry)] == [("Meena", 1)]
    kept = rows(db, SalesTalk)[-1]
    assert kept.noted == {} and len(kept.talk) == 1


def test_a_buyer_who_asked_alone_is_registered_before(register, db):
    db.add(Enquiry(name="Meena", phone="+910000100297", language="hi-IN", created_at=FRIDAY - timedelta(days=1)))
    db.commit()
    assert "24 दिसंबर" in register((BROUGHT, BUYER), ("हाँ", {})) and len(rows(db, Enquiry)) == 1


def test_a_registered_buyer_who_asks_again_stays_with_the_partner(register, talk, db):
    register((BROUGHT, BUYER), ("हाँ", {}))
    talk.again(phone="+910000100297")
    talk(EVERYTHING, **ALL)
    talk("हाँ")
    assert [one.partner_id for one in rows(db, Enquiry)] == [1, 1]


def test_a_real_number_that_a_partner_says_in_the_demo_is_not_kept(register, client, sarvam, db):
    path = register()
    sarvam.script = {"said": "ग्राहक मीना, 98000" + " 12345"}
    page = client.post(f"{path}/turns", data={"turn_id": str(uuid4())}, files={"audio": ("speech", b"sound", "audio/webm")}).text
    db.expire_all()
    assert line("partner_sample") in page and rows(db, Enquiry) == [] and "extract" not in sarvam.calls
    assert [one["text"] for one in rows(db, SalesTalk)[-1].talk][1:] == ["…", line("partner_sample")] and "98000" not in page


def test_a_partner_talk_ends_after_too_many_turns(register, db):
    names = ("Meena", "Mina")
    page = register(*[(f"नहीं, नाम {names[turn % 2]} है", {"buyer_name": names[turn % 2]}) for turn in range(sales_talk.MOST_TURNS // 2)])
    assert "data-ended" not in page
    page = register(*[(f"नहीं, नाम {names[turn % 2]} है", {"buyer_name": names[turn % 2]}) for turn in range(sales_talk.MOST_TURNS // 2 + 1)])
    assert "data-ended" in page and rows(db, Enquiry) == [] and rows(db, SalesTalk)[-1].noted == {}


def test_without_a_model_the_partner_is_asked_again(register, sarvam, db):
    sarvam.fail_on = {"extract"}
    page = register(("ग्राहक का नाम मीना है", {}))
    assert line("partner_who") in page and "data-ended" not in page
    sarvam.fail_on = set()
    assert "0 0 0 0 1 0 0 2 9 7" in register((BROUGHT, BUYER)) and rows(db, Enquiry) == []


def test_what_is_missing_is_asked(register):
    assert line("partner_flat") in register(("मीना", {"buyer_name": "Meena"}))
    page = register(("मीना", {"buyer_name": "Meena"}), ("शून्य शून्य शून्य शून्य एक शून्य शून्य दो नौ सात", {}), ("2 BHK", {"bedrooms": 2}))
    assert "0 0 0 0 1 0 0 2 9 7" in page


@pytest.mark.parametrize(("said", "flat"), [("त्यांना 3 BHK हवा आहे.", 3), ("३ बीएचके", 3), ("2bhk", 2), ("2 BHK या 3 BHK", None), ("0000 100 203 BHK", None), ("तीन", None)])
def test_a_flat_that_the_model_misses_is_read_by_code(said, flat):
    assert sales_partner.flat_in(said) == flat


@pytest.mark.parametrize("said", ["3", "3.", "३"])
def test_a_bare_number_answers_which_flat(register, sarvam, said):
    page = register(("मीना", {"buyer_name": "Meena"}), (said, {}))
    assert "3 BHK" in page and "क्या ग्राहक इसके लिए राज़ी हैं" in page and sarvam.calls.count("extract") == 1


def test_the_reviews_get_no_example_that_could_be_copied():
    assert "waited long" not in sales_review.INSTRUCTIONS and "kitchen" not in sales_review.INSTRUCTIONS


def test_a_partner_can_correct_and_can_say_no(register, db):
    page = register((BROUGHT, BUYER), ("नहीं, नंबर 0000 100 298 है", {"says_wrong": True}))
    assert "0 0 0 0 1 0 0 2 9 8" in page and rows(db, Enquiry) == []
    assert line("not_saved") in register((BROUGHT, BUYER), ("नहीं", {}), ("नहीं", {})) and rows(db, Enquiry) == []


def test_the_demo_takes_and_keeps_no_real_number(register, db):
    real = "9" + "8" * 9
    page = register((f"ग्राहक मीना, {real}", BUYER))
    assert ONLY_SAMPLES in page and real not in page
    assert real not in str([one.talk for one in rows(db, SalesTalk)]) + str([one.noted for one in rows(db, SalesTalk)])


@pytest.mark.parametrize(
    ("said", "number"),
    [("0000 100 297", "+910000100297"), ("+91 0000 100297", "+910000100297"), ("0000 100 297, 2 BHK", "+910000100297"), ("0000 100 297 2 BHK", "+910000100297"), ("0000, 100297", "+910000100297"), ("0000 1002", ""), ("0000 100 297 55", ""), ("2 BHK", "")],
)
def test_only_a_full_number_is_taken(said, number):
    assert sales_partner.number_in(said) == number


def test_booking_and_commission(register, client, db):
    register((BROUGHT, BUYER), ("हाँ", {}))
    client.post("/sales/enquiries/1", data={"status": "visited"})
    assert client.post("/sales/enquiries/1/booked", data={"price": "cheap"}).status_code == 422
    client.post("/sales/enquiries/1/booked", data={"price": "63,50,000"})
    one = rows(db, Enquiry)[0]
    assert (one.status, one.price_paise, one.commission_paise) == ("booked", 635_000_000, 9_525_000)
    assert "₹95,250" in client.get("/sales").text and "₹95,250" in client.get("/sales/partners/1").text
    client.post("/sales/partners/1/paid", data={"enquiry_id": 1})
    assert "₹0<" in client.get("/sales").text and client.post("/sales/enquiries/1", data={"status": "closed"}).status_code == 409


def test_a_booking_that_is_undone_owes_nothing(register, client, db):
    register((BROUGHT, BUYER), ("हाँ", {}))
    client.post("/sales/enquiries/1/booked", data={"price": "6350000"})
    client.post("/sales/enquiries/1", data={"status": "closed"})
    one = rows(db, Enquiry)[0]
    assert (one.price_paise, one.commission_paise, one.came) == (None, None, True)


def test_a_supervisor_sees_partners_but_no_commission(register, client, db):
    register((BROUGHT, BUYER), ("हाँ", {}))
    client.post("/sales/enquiries/1/booked", data={"price": "6350000"})
    sign_in_as(client, SUPERVISOR)
    pages = "".join(client.get(page).text for page in ("/sales", "/sales/partners/1", "/sales/enquiries/1"))
    assert "Example Homes" in pages and "95,250" not in pages and "Commission" not in pages and "63,50,000" not in pages
    for path, given in [("/sales/partners/new", {}), ("/sales/partners/1/remove", {}), ("/sales/partners/1/paid", {"enquiry_id": 1}), ("/sales/enquiries/1/booked", {"price": "6350000"})]:
        assert client.post(path, data=given).status_code == 403


def test_a_removed_partner(partner, client, db):
    client.post("/sales/partners/1/remove")
    assert rows(db, Partner)[0].phone == "" and "Example Homes" not in client.get("/sales").text
    assert client.post("/sales/partners/1/talk").status_code == 409


@pytest.mark.parametrize("wrong", [{"percent": "11"}, {"percent": "two"}, {"phone": "12"}, {"name": ""}, {"phone": "+910000100110"}])
def test_a_wrong_partner_is_not_saved(partner, client, db, wrong):
    given = {"name": "A", "phone": "+910000100130", "language": "hi-IN", "percent": "2"} | wrong
    assert client.post("/sales/partners/new", data=given).status_code == 422 and len(rows(db, Partner)) == 1


def test_a_partner_who_calls_the_sales_line_can_register(client, db, sarvam, partner):
    def say(words="", **reads):
        sarvam.records = [reads]
        given = {"interaction_id": "a/2", "phone": "+910000100110", "language_name": "Hindi", "words": words}
        return client.post("/tools/sales", json=given, headers=BEARER).json()

    assert line("partner_who") in say()["say"]
    assert line("partner_number") in say("मीना", buyer_name="Meena")["say"]
    again = say("0000 1002")["say"]
    assert line("not_clear") in again and line("partner_number") in again
    say(BROUGHT, **BUYER)
    assert say("हाँ")["status"] == "done" and rows(db, Enquiry)[0].partner_id == 1


# The documents

FULL = "1234 5678 9012"


class Read:
    def __init__(self, sure=0.95, **result):
        self.result = result
        self.annotations = {key: {"confidence": sure} for key in result}


@pytest.fixture
def paper(client, db, buyer, sarvam):
    """One document that was sent, and what stands on it."""

    def send(kind="aadhaar", agreed="true", demo=False, **answer):
        client.app.state.demo = demo
        sarvam.challan = Read(**answer) if answer else None
        files = None if demo else {"photo": ("a.png", b"\x89PNG\r\n\x1a\nx", "image/png")}
        return client.post("/sales/enquiries/1/documents", data={"kind": kind, "agreed": agreed}, files=files)

    return send


def test_an_aadhaar_number_is_cut_before_it_is_saved(paper, client, db):
    page = paper(name="Asha Patil", number=FULL, address=f"12 Example Road, {FULL.replace(' ', '')}").text
    one = rows(db, Paper)[0]
    assert "XXXX XXXX 9012" in page and (one.state, one.job_id, one.agreed_with) == ("check", "", "Manager")
    kept = str(one.read) + page + str([change.what for change in rows(db, Change)])
    assert not re.search(r"1234.?5678|56789012", kept)


@pytest.mark.parametrize("typed", [FULL, "123456789012", "9012", "१२३४ ५६७८ ९०१२"])
def test_a_full_aadhaar_number_that_someone_types_is_cut_too(paper, client, db, typed):
    paper(name="Asha Patil", number=FULL, address="12 Example Road")
    client.post(f"/sales/documents/{rows(db, Paper)[0].id}", data={"name": "Asha Patil", "number": typed, "address": f"Example Road {typed}"})
    one = rows(db, Paper)[0]
    assert one.state == "kept" and one.read["number"]["value"] == "XXXX XXXX 9012" and "5678" not in str(one.read) and "५६७८" not in str(one.read)


def test_the_wrong_kind_of_document_does_not_keep_the_number(paper, db):
    paper(kind="pan", name="Asha", number="1234-5678-9012")
    assert rows(db, Paper)[0].read["number"]["value"] == "XXXX XXXX 9012"


def test_unsure_fields_are_marked_and_a_person_confirms(paper, client, db):
    page = paper(kind="pan", sure=0.5, name="Asha Patil", number="AAAAA0000A").text
    assert page.count("check this") == 2 and "Please check" in client.get("/sales/enquiries/1").text
    path = f"/sales/documents/{rows(db, Paper)[0].id}"
    assert client.post(path, data={"name": "Asha Patil", "number": ""}).status_code == 422
    client.post(path, data={"name": "Asha Patil", "number": "AAAAA0000A"})
    assert rows(db, Paper)[0].checked_by == "Manager" and "does not check with the government" in client.get(path).text
    assert client.post(path, data={"name": "x", "number": "x"}).status_code == 409


def test_no_reading_without_consent(paper, db, sarvam):
    assert paper(agreed="false").status_code == 422
    assert rows(db, Paper) == [] and "read_paper" not in sarvam.calls


@pytest.mark.parametrize("demo", [True, False])
def test_the_buyer_is_told_where_the_picture_goes_before_it_is_sent(paper, client, demo):
    paper(demo=demo, name="Asha")
    page = client.get("/sales/enquiries/1/documents/new").text
    told = [page.index(line) for line in ("The picture goes to Sarvam to be read.", "We delete our copy after reading.", "We cannot delete it at Sarvam.")]
    assert told == sorted(told) and told[-1] < page.index('name="agreed"') < page.index("Read it</button>")
    guide = (Path(__file__).parents[1] / "docs/privacy-and-security.md").read_text()
    assert "The picture goes to Sarvam to be read. We delete our copy after reading. We cannot delete it at Sarvam." in guide


def test_the_demo_reads_only_its_own_documents(paper, client, db, sarvam):
    page = paper(demo=True, name="LAKSHMI IYER", number="0000 0000 0123", address="12 Example Road").text
    assert "not the name of the buyer" in page and "read_paper" in sarvam.calls
    files = {"photo": ("a.png", b"\x89PNG\r\n\x1a\nx", "image/png")}
    assert client.post("/sales/enquiries/1/documents", data={"kind": "pan", "agreed": "true"}, files=files).status_code == 403
    assert 'type="file"' not in client.get("/sales/enquiries/1/documents/new").text and len(rows(db, Paper)) == 1


def test_a_document_that_is_still_read_waits(paper, client, db, sarvam):
    assert "Reading the document" in paper().text
    sarvam.challan = Read(name=None, number=None, address=None)
    assert "Nothing could be read" in client.get(f"/sales/documents/{rows(db, Paper)[0].id}").text


def test_no_file_and_no_reader(paper, client, db, sarvam):
    assert client.post("/sales/enquiries/1/documents", data={"kind": "pan", "agreed": "true"}).status_code == 422
    sarvam.fail_on = {"read_paper"}
    assert paper().status_code == 503 and rows(db, Paper) == []


def test_a_document_can_be_deleted_and_goes_with_the_enquiry(paper, client, db, engine):
    paper(kind="pan", name="Asha", number="AAAAA0000A")
    client.post(f"/sales/documents/{rows(db, Paper)[0].id}/delete")
    assert rows(db, Paper) == []
    paper(kind="pan", name="Asha", number="AAAAA0000A")
    one = rows(db, Enquiry)[0]
    one.status, one.created_at = "closed", FRIDAY - timedelta(days=200)
    db.get(Site, 1).keep_months = 3
    db.commit()
    old_records.remove_old(engine, FRIDAY)
    assert rows(db, Paper) == [] and rows(db, Enquiry) == []


def test_guests_and_other_sites_see_no_documents(paper, client, db):
    paper(kind="pan", name="Asha", number="AAAAA0000A")
    path = f"/sales/documents/{rows(db, Paper)[0].id}"
    sign_in_as(client, PIN)
    assert client.get(path).status_code == 403
    one = rows(db, Paper)[0]
    other = Site(name="Second")
    db.add(other)
    db.flush()
    one.site_id = other.id
    db.commit()
    client.post("/logout")
    sign_in_as(client, SUPERVISOR)
    assert client.get(path).status_code == 404


# The advertisements

GIVEN = {"name": "Radio", "company": "Example Radio", "place": "Sample City", "language": "hi-IN", "starts": "2026-12-20", "ends": "2026-12-29", "cost": "45,000"}
TEXT = "New flats at Neem Tower. 2 BHK from 62 lakh rupees."


@pytest.fixture
def campaign(client, db, project):
    client.post("/sales/adverts/new", data=GIVEN)
    return rows(db, Campaign)[0]


def test_a_campaign_and_the_cost_of_one_enquiry(client, db, campaign):
    assert (campaign.code, campaign.cost_paise) == ("201", 4_500_000) and "None yet" in client.get("/sales/adverts/1").text
    db.add_all([Enquiry(phone=phone, language="hi-IN", campaign_id=1, came=came) for phone, came in [(PHONE, True), (PHONE, False), ("+910000100082", False)]])
    db.commit()
    assert "₹22,500" in client.get("/sales").text and "₹22,500" in client.get("/sales/adverts/1").text


@pytest.mark.parametrize("wrong", [{"cost": "cheap"}, {"starts": "soon"}, {"name": ""}, {"language": "xx"}])
def test_a_wrong_campaign_is_not_saved(client, db, project, wrong):
    assert client.post("/sales/adverts/new", data=GIVEN | wrong).status_code == 422 and rows(db, Campaign) == []


SAW = {
    "en-IN": ["I heard it on the radio", "saw a board", "in the newspaper", "on a poster", "from a loudspeaker", "Facebook", "on Instagram"],
    "hi-IN": ["रेडियो पर सुना", "बोर्ड देखा", "अख़बार में पढ़ा", "पोस्टर देखा", "लाउडस्पीकर पर सुना", "फ़ेसबुक पर", "इंस्टाग्राम पर देखा"],
    "mr-IN": ["रेडिओवर ऐकलं", "बोर्डवर पाहिलं", "वर्तमानपत्रात वाचलं", "पोस्टरवर", "लाऊडस्पीकरवर ऐकलं", "फेसबुकवर", "इन्स्टाग्रामवर"],
    "bn-IN": ["রেডিওতে শুনেছি", "বোর্ডে দেখেছি", "খবরের কাগজে", "পোস্টারে", "মাইকে শুনেছি", "ফেসবুকে", "ইনস্টাগ্রামে"],
    "od-IN": ["ରେଡିଓରେ ଶୁଣିଲି", "ବୋର୍ଡରେ ଦେଖିଲି", "ଖବରକାଗଜରେ", "ପୋଷ୍ଟରରେ", "ମାଇକରେ ଶୁଣିଲି", "ଫେସବୁକରେ", "ଇନଷ୍ଟାଗ୍ରାମରେ"],
    "ta-IN": ["ரேடியோவில் கேட்டேன்", "போர்டில் பார்த்தேன்", "பேப்பரில் படித்தேன்", "போஸ்டரில்", "ஒலிபெருக்கியில்", "பேஸ்புக்கில்", "இன்ஸ்டாகிராமில்"],
    "te-IN": ["రేడియోలో విన్నాను", "బోర్డు చూశాను", "పేపర్లో చదివాను", "పోస్టర్‌లో", "లౌడ్‌స్పీకర్‌లో", "ఫేస్‌బుక్‌లో", "ఇన్‌స్టాగ్రామ్‌లో"],
    "kn-IN": ["ರೇಡಿಯೋದಲ್ಲಿ ಕೇಳಿದೆ", "ಬೋರ್ಡ್ ನೋಡಿದೆ", "ಪೇಪರ್‌ನಲ್ಲಿ", "ಪೋಸ್ಟರ್‌ನಲ್ಲಿ", "ಧ್ವನಿವರ್ಧಕದಲ್ಲಿ", "ಫೇಸ್‌ಬುಕ್‌ನಲ್ಲಿ", "ಇನ್‌ಸ್ಟಾಗ್ರಾಮ್‌ನಲ್ಲಿ"],
    "pa-IN": ["ਰੇਡੀਓ ਤੇ ਸੁਣਿਆ", "ਬੋਰਡ ਦੇਖਿਆ", "ਅਖ਼ਬਾਰ ਵਿੱਚ", "ਪੋਸਟਰ ਤੇ", "ਲਾਊਡਸਪੀਕਰ ਤੇ", "ਫੇਸਬੁੱਕ ਤੇ", "ਇੰਸਟਾਗ੍ਰਾਮ ਤੇ"],
    "gu-IN": ["રેડિયો પર સાંભળ્યું", "બોર્ડ જોયું", "છાપામાં વાંચ્યું", "પોસ્ટર પર", "લાઉડસ્પીકર પર", "ફેસબુક પર", "ઇન્સ્ટાગ્રામ પર"],
    "ml-IN": ["റേഡിയോയിൽ കേട്ടു", "ബോർഡിൽ കണ്ടു", "പത്രത്തിൽ വായിച്ചു", "പോസ്റ്ററിൽ", "ഉച്ചഭാഷിണിയിൽ", "ഫേസ്ബുക്കിൽ", "ഇൻസ്റ്റാഗ്രാമിൽ"],
}
KINDS = ["radio", "board", "newspaper", "poster", "loudspeaker", "facebook", "instagram"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_kind_of_advertisement_is_known_in_every_language(language):
    assert [sales_talk.advertised(words) for words in SAW[language]] == [{kind} for kind in KINDS]


@pytest.mark.parametrize("words", ["मेरे भाई ने बताया", "a friend told me", "I was passing by", "I need a loan", "नोएडा से", "யாரோ சொன்னார்கள்", "addition to the family", "मेरे ऑफ़िस से"])
def test_other_answers_name_no_advertisement(words):
    assert sales_talk.advertised(words) == set()


def add_campaign(client, name, company="Example Media"):
    client.post("/sales/adverts/new", data=GIVEN | {"name": name, "company": company})


UNTOLD = {key: value for key, value in ALL.items() if key != "source"}


@pytest.mark.parametrize(("model", "kept"), [("other", "advertisement"), ("not_said", "advertisement"), ("passing_by", "advertisement"), ("friend", "friend"), ("partner", "partner")])
def test_radio_counts_as_an_advertisement_whatever_the_model_says(talk, db, model, kept):
    talk(EVERYTHING, **UNTOLD)
    talk("रेडियो पर सुना", source=model)
    talk("हाँ")
    assert rows(db, Enquiry)[0].source == kept


def test_a_board_somewhere_else_in_the_talk_is_no_advertisement(talk, db):
    page = talk("बोर्ड ऑफ़िस में काम करता हूँ, बजट 60 लाख", **UNTOLD).text
    assert re.findall(r"<p class=.bubble[^>]*>(.*?)</p>", page)[-1] == line("source")


@pytest.mark.parametrize(("words", "ad"), [("रेडियो पर सुना", 1), ("विज्ञापन देखा", 1), ("पोस्टर देखा", None)])
def test_with_one_campaign_nothing_more_is_asked(talk, client, db, words, ad):
    add_campaign(client, "Local radio")
    talk(EVERYTHING, **UNTOLD)
    assert "क्या मैं इसे सेव कर लूँ" in talk(words, source="other").text
    talk("हाँ")
    assert (rows(db, Enquiry)[0].source, rows(db, Enquiry)[0].campaign_id) == ("advertisement", ad)


@pytest.mark.parametrize(
    ("answer", "ad"), [("दो शून्य दो", 2), ("लाउडस्पीकर वाला", 2), ("local radio", 1), ("याद नहीं", None), ("999", None), ("रेडियो या लाउडस्पीकर", None)]
)
def test_with_more_campaigns_it_asks_once_which_one(talk, client, db, answer, ad):
    add_campaign(client, "Local radio")
    add_campaign(client, "Market loudspeaker")
    talk(EVERYTHING, **UNTOLD)
    assert line("which_ad", names="Local radio, Market loudspeaker") in talk("विज्ञापन से", source="advertisement").text
    assert "क्या मैं इसे सेव कर लूँ" in talk(answer).text
    talk("हाँ")
    assert (rows(db, Enquiry)[0].source, rows(db, Enquiry)[0].campaign_id) == ("advertisement", ad)


def test_many_campaigns_are_not_read_out(talk, client):
    for name in ("Local radio", "Market loudspeaker", "City board", "Poster"):
        add_campaign(client, name)
    talk(EVERYTHING, **UNTOLD)
    assert line("ad") in talk("विज्ञापन से", source="advertisement").text


def test_texts_are_drafts_until_the_manager_approves(client, db, campaign, sarvam):
    sarvam.records = [{"text": TEXT}]
    page = client.post("/sales/adverts/1/texts", data={"languages": ["en-IN", "hi-IN"]}).text
    assert page.count(">Draft<") == 2 and "SAMPLE-0001" in page and "नंबर 2 0 1 बोलिए" in page
    client.post("/sales/adverts/texts/1", data={"text": TEXT, "approve": "true"})
    assert [one.approved_by for one in rows(db, Ad)] == ["Manager", ""]
    client.post("/sales/adverts/texts/1", data={"text": "Come and see."})
    assert [one.approved_by for one in rows(db, Ad)] == ["", ""]


def test_a_text_with_a_wrong_price_cannot_be_approved(client, db, campaign):
    db.add(Ad(campaign_id=1, language="ta-IN", text="2 BHK 6", english=TEXT, numbers_differ=True))
    db.commit()
    assert client.post("/sales/adverts/texts/1", data={"text": "2 BHK 6 லட்சம்", "approve": "true"}).status_code == 422
    assert rows(db, Ad)[0].approved_by == ""
    client.post("/sales/adverts/texts/1", data={"text": "2 BHK 62 லட்சம்", "approve": "true"})
    assert rows(db, Ad)[0].approved_by == "Manager"


@pytest.mark.parametrize(("told", "same"), [("3 BHK 1.2 crore.", True), ("3 BHK १.२ करोड़", True), ("3 BHK 12 crore", False), ("3 BHK 1 crore", False), ("3 BHK 1,20,00,000", False)])
def test_a_price_keeps_its_decimal_point(client, db, campaign, told, same):
    english = "3 BHK flats from 1.2 crore rupees."
    assert adverts.is_true(told, english) == same
    db.add(Ad(campaign_id=1, language="hi-IN", text="3 BHK", english=english, numbers_differ=True))
    db.commit()
    assert client.post("/sales/adverts/texts/1", data={"text": told, "approve": "true"}).status_code == (200 if same else 422)


def test_every_spoken_text_has_the_rera_number(client, db, campaign, sarvam):
    db.add(Ad(campaign_id=1, language="hi-IN", text="आइए।", english="Come."))
    db.commit()
    assert client.get("/sales/adverts/texts/1.mp3").headers["content-type"] == "audio/mpeg"
    assert "SAMPLE-0001" in sarvam.spoken[0] and "2 0 1" in sarvam.spoken[0]


@pytest.mark.parametrize("told", ["2 BHK from 55 lakh rupees.", "The best flats in town.", "Guaranteed returns at Neem Tower.", ""])
def test_a_text_that_is_not_true_is_thrown_away(client, db, campaign, sarvam, told):
    sarvam.records = [{"text": told}, {"text": told}]
    answer = client.post("/sales/adverts/1/texts", data={"languages": "hi-IN"})
    assert answer.status_code == 422 and "thrown away" in answer.text and rows(db, Ad) == []


def test_without_a_rera_number_there_is_no_advertisement(client, db, campaign, project):
    project.rera = ""
    db.add(project)
    db.commit()
    assert client.post("/sales/adverts/1/texts", data={"languages": "hi-IN"}).status_code == 409


def test_new_facts_need_a_new_approval(client, db, campaign):
    db.add(Ad(campaign_id=1, language="hi-IN", text="x", english="x", approved_by="Manager", sound="eA=="))
    db.commit()
    same = {"name": "Neem Tower", "place": "Sample Nagar", "price_1": "3800000", "price_2": "6200000", "possession": "2028-03", "rera": "SAMPLE-0001"}
    client.post("/sales/project", data=same)
    assert rows(db, Ad)[0].approved_by == "Manager"
    client.post("/sales/project", data=same | {"price_2": "6500000"})
    assert (rows(db, Ad)[0].approved_by, rows(db, Ad)[0].sound) == ("", "")


def test_a_supervisor_sees_no_cost_and_decides_nothing(client, db, campaign):
    db.add(Ad(campaign_id=1, language="hi-IN", text="x", english="x"))
    db.commit()
    sign_in_as(client, SUPERVISOR)
    assert "45,000" not in client.get("/sales").text + client.get("/sales/adverts/1").text
    for path, given in [("new", GIVEN), ("1/texts", {"languages": "hi-IN"}), ("texts/1", {"text": "x"}), ("1/delete", {})]:
        assert client.post(f"/sales/adverts/{path}", data=given).status_code == 403


def test_a_deleted_campaign_leaves_the_buyers(client, db, campaign):
    db.add_all([Enquiry(phone=PHONE, language="hi-IN", campaign_id=1), Ad(campaign_id=1, language="hi-IN", text="x", english="x")])
    db.commit()
    client.post("/sales/adverts/1/delete")
    assert (rows(db, Campaign), rows(db, Ad), rows(db, Enquiry)[0].campaign_id) == ([], [], None)


def test_every_sales_page_is_in_hindi(client, db):
    client.app.state.demo = True
    fill(db, FRIDAY)
    db.expire_all()
    client.post("/language", data={"language": "hi"})
    seen, pages = set(), ["/sales", "/sales?show=closed", "/sales/project", "/sales/talk", "/sales/partners/new", "/sales/partners/1", "/sales/adverts/new", "/sales/adverts/1", "/sales/adverts/2"]
    pages += [f"/sales/enquiries/{one.id}" for one in rows(db, Enquiry)] + ["/sales/enquiries/1/documents/new"]
    known = words_of_people(db)
    for page in pages:
        answer = client.get(page)
        seen |= {(page, words) for words in left_in_english(answer.text, known)}
        assert answer.status_code == 200, page
    assert not seen
