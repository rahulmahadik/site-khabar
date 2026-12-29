from datetime import timedelta

import pytest
from sqlmodel import Session, SQLModel

from app.languages import LANGUAGES, say
from app.models import (
    Alert,
    Attendance,
    Call,
    CallEnd,
    Change,
    Payment,
    Report,
    Review,
    Site,
    StockUpdate,
    Translation,
    Turn,
    Visit,
    Worker,
    utc_now,
)
from app.noting import end_quiet_calls
from app.old_records import remove_old
from tests.conftest import FRIDAY, OTHER_PHONE, PIN, RAMESH, SUPERVISOR, person, sign_in_as
from tests.test_tools import rows

SAND = {
    "name": "राजू ट्रांसपोर्ट", "name_en": "Raju Transport", "site": "", "about": "delivery", "rating": 4,
    "summary": "रेत का ट्रक पहुँचाया", "summary_en": "Brought a truck of sand",
}


@pytest.fixture
def tell(tool, sarvam):
    """The phone agent passes on what a visitor says."""

    def use(words, record=None, visitor=0.9, phone=OTHER_PHONE, interaction="v", **answers):
        sarvam.script = {"visitor": visitor, **answers}
        sarvam.records = [record] if record else []
        return tool("request", phone=phone, interaction=interaction, words=words)

    return use


@pytest.fixture
def answer(tool):
    def use(draft, yes="yes"):
        return tool("confirm", phone=OTHER_PHONE, interaction="v", draft_id=draft["draft_id"], answer=yes)

    return use


@pytest.fixture
def visit(db):
    def add(**fields):
        given = {"draft_id": str(len(rows(db, Visit))), "name": "राजू", "name_en": "Raju", "said": "रेत लाया", "summary": "रेत लाया"}
        db.add(Visit(**given | {"summary_en": "Brought sand", "site_id": 1, "phone": OTHER_PHONE} | fields))
        db.commit()
        return rows(db, Visit)[-1].id

    return add


def step(client, visit_id, name):
    return client.post(f"/visitors/{visit_id}", data={"step": name})


def test_the_greeting_tells_a_visitor_what_to_do(tool):
    assert tool("caller", phone=OTHER_PHONE)["greeting"].endswith(say("hi-IN", "greet_unknown"))
    assert say("hi-IN", "greet_unknown") not in tool("caller", phone=RAMESH, interaction="2")["greeting"]


def test_a_delivery_is_read_back_and_saved_after_a_yes(tell, answer, client, db):
    draft = tell("मैं राजू ट्रांसपोर्ट से, रेत का ट्रक पहुँचाया, पाँच में से चार", SAND | {"read_back": "आप रेत का ट्रक लाए हैं"})
    assert draft["status"] == "confirm" and "राजू ट्रांसपोर्ट, आप रेत का ट्रक लाए हैं। पाँच में से 4 नंबर। सही है?" in draft["say"]
    assert rows(db, Visit) == []
    saved = answer(draft)
    assert (saved["status"], saved["say"]) == ("saved", say("hi-IN", "visit_saved"))
    assert answer(draft)["status"] == "saved"
    [visit] = rows(db, Visit)
    assert (visit.name, visit.about, visit.rating, visit.site_id, visit.phone) == ("राजू ट्रांसपोर्ट", "delivery", 4, 1, OTHER_PHONE)
    assert not visit.follow_up and visit.status == "open"
    for table in (Worker, Attendance, Payment, StockUpdate, Report, Review, Alert):
        assert not any(getattr(row, "phone", "") == OTHER_PHONE for row in rows(db, table)), table
    assert rows(db, Report) == rows(db, Review) == rows(db, StockUpdate) == []
    page = client.get("/visitors").text
    assert "Brought a truck of sand" in page and "रेत का ट्रक पहुँचाया" in page and "4.0" in page and OTHER_PHONE not in page


def test_only_what_is_missing_is_asked(tell, sarvam):
    first = tell("गेट के बाहर बहुत धूल है", SAND | {"name": "", "name_en": "", "about": "complaint", "rating": 0})
    assert (first["status"], first["say"]) == ("ask", say("hi-IN", "visit_ask_name"))
    second = tell("कमला", SAND | {"name": "कमला", "about": "complaint", "rating": 0}, visitor=0.1)
    assert second["status"] == "confirm" and "नंबर।" not in second["say"]
    assert sarvam.said_to_extract == "गेट के बाहर बहुत धूल है\nकमला"


def test_words_are_asked_for_when_only_the_name_was_said(tell):
    first = tell("मैं राजू ट्रांसपोर्ट से हूँ", SAND | {"about": "not_said", "summary": "", "summary_en": "", "rating": 0})
    assert first["say"] == say("hi-IN", "visit_ask_words")


def test_a_correction_is_read_back_again(tell, answer, db):
    tell("रेत का ट्रक", SAND)
    again = tell("नहीं, सीमेंट का", SAND | {"summary": "सीमेंट का ट्रक पहुँचाया"}, visitor=0.2)
    assert "सीमेंट" in again["say"] and again["status"] == "confirm"
    answer(again)
    assert [visit.summary for visit in rows(db, Visit)] == ["सीमेंट का ट्रक पहुँचाया"]


def test_a_no_saves_nothing_and_asks_again(tell, answer, db):
    reply = answer(tell("रेत का ट्रक", SAND), "no")
    assert reply["status"] == "not_saved" and say("hi-IN", "visit_ask_words") in reply["say"]
    assert rows(db, Visit) == []
    assert answer(tell("रेत का ट्रक", SAND, visitor=0.1))["status"] == "saved"


def test_a_visitor_without_a_name_is_asked_once_and_goes_on(tell, answer, client, db):
    nameless = SAND | {"name": "", "name_en": ""}
    assert tell("रेत का ट्रक", nameless)["say"] == say("hi-IN", "visit_ask_name")
    draft = tell("पता नहीं", nameless, visitor=0.1)
    assert draft["status"] == "confirm" and draft["say"].startswith("रेत का ट्रक")
    assert answer(draft)["status"] == "saved" and rows(db, Visit)[0].name == ""
    assert "No name given" in client.get("/visitors").text


@pytest.mark.parametrize(("words", "worker"), [("मैं यहीं काम करता हूँ", 0.9), ("एक शून्य शून्य एक", 0.3)])
def test_a_worker_taken_for_a_visitor_is_asked_who_they_are(tell, db, words, worker):
    tell("रेत का ट्रक", SAND | {"name": ""})
    reply = tell(words, visitor=0.1, worker=worker)
    # An ID in the words is taken at once, and the truck is not forgotten.
    assert reply["status"] == "ask" and ("रेत का ट्रक" in reply["say"]) is ("एक" in words)
    assert ("Ramesh Yadav" if "एक" in words else "कर्मचारी आईडी") in reply["say"]
    assert rows(db, Call)[0].state != "visiting" and rows(db, Visit) == []


def test_the_browser_line_lets_a_worker_leave_a_visit(call):
    phone = call("unknown")
    phone.speak("रेत का ट्रक", SAND | {"name": ""}, visitor=0.9)
    assert "Ramesh Yadav" in phone.speak("एक शून्य शून्य एक", person())


def test_a_danger_from_a_visitor_waits_and_comes_first(tell, phones, db):
    reply = tell("बाहर से आया हूँ, गेट पर तार खुला है", danger=0.9)
    assert reply["say"].startswith(say("hi-IN", "danger_to_check"))
    assert [alert.state for alert in rows(db, Alert)] == ["to_confirm"] and phones.calls == [] and rows(db, Visit) == []


def test_a_visitor_hears_nothing_about_the_site(tool, tell, answer):
    answer(tell("रेत का ट्रक", SAND))
    for path in ("todays-work", "wages", "attendance", "advance"):
        reply = tool(path, phone=OTHER_PHONE, interaction="v")
        assert reply["status"] == "ask" and "कर्मचारी आईडी" not in reply["say"] and "₹" not in reply["say"]


def test_a_registered_worker_is_never_a_visitor(tool, tell, db):
    reply = tell("आज पूरा दिन", SAND, phone=RAMESH, attendance=0.95)
    if reply["status"] == "confirm":
        tool("confirm", phone=RAMESH, interaction="v", draft_id=reply["draft_id"], answer="yes")
    assert rows(db, Visit) == [] and "राजू" not in reply["say"]


def test_the_browser_line_takes_a_visitor(call, db):
    phone = call("unknown")
    assert "राजू ट्रांसपोर्ट" in phone.speak("राजू ट्रांसपोर्ट से रेत लाया", SAND | {"rating": 1}, visitor=0.9)
    assert say("hi-IN", "visit_saved") in phone.yes()
    [visit] = rows(db, Visit)
    assert (visit.rating, visit.source, visit.follow_up) == (1, "browser", True)


def test_a_call_with_an_unsaved_visit_still_opens(tell, client):
    tell("रेत का ट्रक", SAND)
    assert "not saved before the last yes" in client.get("/calls/v").text


@pytest.mark.parametrize(("name", "site"), [("Peepal House", 2), ("somewhere else", None)])
def test_with_more_sites_the_named_one_gets_it(tell, answer, client, db, name, site):
    db.add(Site(name="Peepal House"))
    db.commit()
    answer(tell("रेत", SAND | {"site": name}))
    with Session(client.app.state.engine) as everywhere:
        assert rows(everywhere, Visit)[0].site_id == site
    assert ("Brought a truck of sand" in client.get("/visitors").text) == (site is None)


def test_closing_and_following_up(client, visit, db):
    first = visit(about="complaint", follow_up=True, rating=2)
    visit(rating=5)
    page = client.get("/visitors").text
    assert "Open 2" in page and "To follow up 1" in page and "3.5" in page
    step(client, first, "close")
    page = client.get("/visitors?show=closed").text
    assert "Closed 1" in page and "Closed by Manager" in page
    assert "Open 2" in step(client, first, "reopen").text
    assert "To follow up 1" in step(client, first, "follow_up").text


def test_one_tap_makes_an_issue_once(client, visit, db):
    first = visit(about="complaint")
    assert "Raju" in step(client, first, "issue").text
    step(client, first, "issue")
    [report] = rows(db, Report)
    assert (report.worker_id, report.from_outside, report.summary_en, report.danger) == (None, "Raju", "Brought sand", False)
    assert rows(db, Visit)[0].status == "closed"
    assert "Raju" in client.get("/issues/export.csv").text


def test_one_tap_notes_a_delivery_and_leaves_stock_alone(client, visit, db):
    first = visit(about="delivery")
    page = step(client, first, "delivery").text
    assert "Deliveries that visitors told about" in page and "Brought sand" in page
    step(client, first, "delivery")
    assert rows(db, StockUpdate) == [] and [change.what for change in rows(db, Change)] == ["Noted a delivery from visitor 1"]


def test_deleting_removes_the_words_of_the_call_too(tell, answer, client, db):
    answer(tell("रेत का ट्रक", SAND))
    db.add(CallEnd(call_id="v", seconds=9, ended_at=FRIDAY, transcript=[{"who": "worker", "text": "रेत का ट्रक"}]))
    db.add(Translation(said="रेत का ट्रक पहुँचाया", language="en-IN", text="Sand"))
    db.commit()
    assert "Nothing from visitors is open" in client.post("/visitors/1/delete").text
    assert rows(db, Visit) == rows(db, CallEnd) == rows(db, Translation) == []
    assert {(turn.said, turn.reply, turn.record) for turn in rows(db, Turn)} == {("", "", None)}
    assert "राजू" not in client.get("/calls/v").text and "Deleted what visitor 1 told" in client.get("/changes").text


def test_deleting_leaves_nothing_of_a_call_that_ended_without_a_yes(tell, client, db):
    assert tell("मैं राजू, रेत का ट्रक लाया", SAND)["status"] == "confirm"
    end_quiet_calls(db, utc_now() + timedelta(days=1))
    client.post("/visitors/1/delete")
    db.rollback()
    kept = {table.name: repr(db.connection().execute(table.select()).all()) for table in SQLModel.metadata.sorted_tables}
    assert [name for name, words in kept.items() if "राजू" in words or "का ट्रक" in words] == []


def test_who_may_see_and_delete(client, visit):
    first = visit()
    sign_in_as(client, SUPERVISOR)
    assert "Brought sand" in client.get("/visitors").text and "Delete for good" not in client.get("/visitors").text
    assert client.post(f"/visitors/{first}/delete").status_code == 403
    assert step(client, first, "close").status_code == 200
    sign_in_as(client, PIN)
    assert client.get("/visitors").status_code == 403 and "/visitors" not in client.get("/").text


def test_visits_count_for_the_daily_limit_and_can_be_blocked(tool, visit, client, db):
    db.get(Site, 1).unknown_calls = 1
    db.commit()
    first = visit(created_at=FRIDAY)
    assert tool("caller", phone=OTHER_PHONE)["greeting"] == say("hi-IN", "too_many_calls")
    client.post("/blocked", data={"seen_in": "visit", "record": str(first)})
    assert tool("caller", phone=OTHER_PHONE)["greeting"] == say("hi-IN", "blocked")


def test_old_closed_visits_are_removed(client, visit, db):
    old = FRIDAY - timedelta(days=200)
    db.add(Call(id="kept", phone=OTHER_PHONE, created_at=old))
    db.commit()
    visit(status="closed", created_at=old)
    visit(status="open", created_at=old, call_id="kept")
    visit(status="closed", created_at=FRIDAY)
    db.get(Site, 1).keep_months = 3
    db.commit()
    remove_old(client.app.state.engine, FRIDAY)
    assert [row.id for row in rows(db, Visit)] == [2, 3] and [row.id for row in rows(db, Call)] == ["kept"]


@pytest.mark.parametrize("code", LANGUAGES)
def test_every_language_reads_it_back_with_a_yes_or_no_question(code):
    text = say(code, "confirm_visit", name="A", words="B", rating=f" {say(code, 'visit_rating', rating=4)}")
    assert "A" in text and "B" in text and "4" in text


def test_a_visit_is_among_what_was_saved_from_the_call(call, client, db):
    phone = call("unknown")
    phone.speak("रेत का ट्रक पहुँचाया", SAND, visitor=0.9)
    page = client.get(f"/calls/{rows(db, Call)[0].id}").text
    assert "Brought a truck of sand" not in page.split("Saved from this call")[1]
    last = phone.yes()
    for page in (last, client.get(f"/calls/{rows(db, Call)[0].id}").text):
        saved = page.split("Saved from this call")[1]
        assert "Nothing yet." not in saved and all(words in saved for words in ("Delivery", "Raju Transport", "Brought a truck of sand"))
