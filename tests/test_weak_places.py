"""Places that the coverage run showed as not tested, and that decide what is saved."""

import threading

import pytest
from sqlmodel import select

from app import noting
from app.languages import say
from app.models import Alert, Report
from app.sarvam import Sarvam
from app.site_words import names_more_than_a_day
from app.topics import SHAPES
from tests.test_own_words import ADVANCE, CEMENT, FULL, LEAVE
from tests.test_tools import rows

WIRE = "चौथी मंज़िल पर तार खुला है"
NAMED = {
    "hi-IN": ("कल की छुट्टी चाहिए", "कल से छुट्टी चाहिए"), "mr-IN": ("उद्या सुट्टी पाहिजे", "उद्यापासून सुट्टी पाहिजे"),
    "bn-IN": ("কাল ছুটি লাগবে", "কাল থেকে ছুটি লাগবে"), "od-IN": ("କାଲି ଛୁଟି ଦରକାର", "କାଲିଠାରୁ ଛୁଟି ଦରକାର"),
    "ta-IN": ("நாளைக்கு லீவு வேண்டும்", "நாளையிலிருந்து லீவு வேண்டும்"), "te-IN": ("రేపు సెలవు కావాలి", "రేపటినుంచి సెలవు కావాలి"),
    "kn-IN": ("ನಾಳೆ ರಜೆ ಬೇಕು", "ನಾಳೆಯಿಂದ ರಜೆ ಬೇಕು"), "pa-IN": ("ਕੱਲ੍ਹ ਛੁੱਟੀ ਚਾਹੀਦੀ ਹੈ", "ਕੱਲ੍ਹ ਤੋਂ ਛੁੱਟੀ ਚਾਹੀਦੀ ਹੈ"),
    "gu-IN": ("કાલે રજા જોઈએ છે", "કાલથી રજા જોઈએ છે"), "ml-IN": ("നാളെ ലീവ് വേണം", "നാളെമുതൽ ലീവ് വേണം"),
    "en-IN": ("I need tomorrow off", "I need leave from tomorrow"),
}


@pytest.mark.parametrize("one_day, longer", NAMED.values(), ids=NAMED)
def test_one_named_day_of_leave_is_one_day(tell, yes, db, one_day, longer):
    open_end = LEAVE | {"number_of_days": 0}
    assert (names_more_than_a_day(one_day), names_more_than_a_day(longer)) == (False, True)
    assert tell(longer, open_end, topic="leave")["status"] == "ask"
    assert tell(one_day, open_end, topic="leave", interaction="2")["status"] == "done"
    yes(interaction="2")
    [report] = [report for report in rows(db, Report) if report.topic == "leave" and report.leave_from]
    assert report.leave_from == report.leave_to


FROM_MONDAY = {
    "hi-IN": "सोमवार से छुट्टी चाहिए", "mr-IN": "सोमवारपासून सुट्टी पाहिजे", "bn-IN": "সোমবার থেকে ছুটি লাগবে",
    "od-IN": "ସୋମବାରଠାରୁ ଛୁଟି ଦରକାର", "ta-IN": "திங்கட்கிழமையிலிருந்து லீவு வேண்டும்", "te-IN": "సోమవారం నుంచి సెలవు కావాలి",
    "kn-IN": "ಸೋಮವಾರದಿಂದ ರಜೆ ಬೇಕು", "pa-IN": "ਸੋਮਵਾਰ ਤੋਂ ਛੁੱਟੀ ਚਾਹੀਦੀ ਹੈ", "gu-IN": "સોમવારથી રજા જોઈએ છે",
    "ml-IN": "തിങ്കളാഴ്ച മുതൽ ലീവ് വേണം", "en-IN": "I need leave from Monday", "kn-IN date": "ಡಿಸೆಂಬರ್ 28ರಿಂದ ರಜೆ ಬೇಕು",
}


@pytest.mark.parametrize("words", FROM_MONDAY.values(), ids=FROM_MONDAY)
def test_leave_from_a_named_day_on_is_asked_how_long(tell, words):
    assert tell(words, LEAVE | {"first_day": "monday", "number_of_days": 0}, topic="leave")["status"] == "ask"


@pytest.mark.parametrize("words, state", [("हाँ", "live"), ("नहीं", "taken_back")])
def test_a_plain_answer_about_a_danger_needs_no_model(tell, tool, sarvam, db, words, state):
    tell(WIRE, danger=0.9, safety=0.9)
    sarvam.fail_on = {"decide", "extract", "split"}
    tell(words)
    [alert] = rows(db, Alert)
    assert (alert.state == "live") == (state == "live")


def test_more_about_a_danger_is_kept_when_no_model_answers(tell, sarvam, db):
    tell(WIRE, danger=0.9, safety=0.9)
    sarvam.fail_on = {"decide", "extract", "split"}
    answer = tell("नीचे आग लग गई है")
    assert answer["status"] == "confirm"
    assert "आग" in db.exec(select(Alert)).one().said or "आग" in answer["say"]


def test_several_things_in_one_breath_are_read_at_the_same_time(tell, sarvam, db):
    """All four have to be asked before the first one answers. One by one this would wait forever."""
    parts = [("attendance", "आज पूरा दिन"), ("advance", "दो हज़ार एडवांस चाहिए"), ("leave", "कल छुट्टी चाहिए"), ("material", "बीस बोरी सीमेंट")]
    records = {"attendance": FULL, "advance": ADVANCE | {"wants_money_now": True}, "leave": LEAVE, "material": {"items": [CEMENT]}}
    together, plain = threading.Barrier(len(parts), timeout=5), sarvam.extract

    def extract(instructions, said, shape, seconds=0):
        topic = next((topic for topic in records if SHAPES[topic] is shape), None)
        if topic is None:
            return plain(instructions, said, shape)
        together.wait()
        return shape(**records[topic])

    sarvam.extract, sarvam.at_once = extract, Sarvam.at_once
    answer = tell(" और ".join(words for _, words in parts), parts=parts, **{topic: 0.9 for topic, _ in parts})
    assert answer["status"] == "done"
    assert all(word in answer["say"] for word in ("2000", say("hi-IN", "full")))


def note(topic, said, **fields):
    return {"id": said, "of": said, "danger": False, "about": None, "topic": topic, "fields": {"summary": said, "summary_en": said} | fields, "said": [said], "shown": {}}


@pytest.mark.parametrize("new, old, same", [
    (note("transport", "a", way="to_site"), note("transport", "b", way="from_site"), False),
    (note("transport", "a", way="to_site"), note("transport", "b", way="to_site"), True),
    (note("leave", "a", leave_from="2026-12-27", leave_to="2026-12-28"), note("leave", "b", leave_from="2026-12-28", leave_to="2026-12-30"), True),
    (note("leave", "a", leave_from="2026-12-27", leave_to="2026-12-27"), note("leave", "b", leave_from="2026-12-28", leave_to="2026-12-28"), False),
    (note("tools", "a", item="Helmet"), note("tools", "b", item="helmet"), True),
    (note("tools", "a", item="Helmet"), note("tools", "b", item="Rope"), False),
])
def test_which_notes_are_about_the_same_thing(new, old, same):
    assert noting.same_place(new, old) is same


@pytest.mark.parametrize("new, old, kept", [
    (note("times", "a", came=None, left="18:00"), note("times", "b", came="08:30", left=None), {"came": "08:30", "left": "18:00"}),
    (note("tools", "a", item="Helmet", item_count=0), note("tools", "b", item="Helmet", item_count=3), {"item_count": 3}),
    (
        note("material", "a", item="Cement", quantity="", spoken="सीमेंट", summary_en="Cement"),
        note("material", "b", item="Cement", quantity="5 bags", spoken="सीमेंट, 5 बोरी", summary_en="5 bags of cement"),
        {"quantity": "5 bags", "spoken": "सीमेंट, 5 बोरी"},
    ),
])
def test_a_detail_that_was_not_said_again_stays(new, old, kept):
    fields = noting.put_together(new, old)["fields"]
    assert {key: fields[key] for key in kept} == kept
