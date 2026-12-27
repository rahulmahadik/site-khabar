"""Someone who is not registered and only wants to know what this is, or to try it."""

import re
from datetime import timedelta

import pytest
from sqlmodel import Session as Database

from app import own_words
from app.languages import LANGUAGES, say, ways
from app.models import Alert, Attendance, Call, Payment, Report, Review, Site, Turn, Visit, Worker, utc_now
from app.noting import end_quiet_calls
from tests.conftest import OTHER_PHONE
from tests.test_outside_calls import Line, for_visitors, visit
from tests.test_tools import rows

# What is this? I am only trying it. / I worked the full day and two hours of overtime. / Yes. / No.
WORDS = {
    "hi-IN": ("यह क्या है और क्या कर सकता है?", "मैंने आज पूरा दिन काम किया और दो घंटे ओवरटाइम", "हाँ", "नहीं"),
    "mr-IN": ("हे काय आहे आणि काय करू शकते?", "मी आज पूर्ण दिवस काम केले आणि दोन तास ओव्हरटाइम", "हो", "नाही"),
    "en-IN": ("what is this and what can you do?", "I worked the full day today and two hours of overtime", "yes", "no"),
    "bn-IN": ("এটা কী আর কী করতে পারে?", "আজ পুরো দিন কাজ করেছি আর দুই ঘণ্টা ওভারটাইম", "হ্যাঁ", "না"),
    "gu-IN": ("આ શું છે અને શું કરી શકે છે?", "આજે આખો દિવસ કામ કર્યું અને બે કલાક ઓવરટાઇમ", "હા", "ના"),
    "pa-IN": ("ਇਹ ਕੀ ਹੈ ਅਤੇ ਕੀ ਕਰ ਸਕਦਾ ਹੈ?", "ਅੱਜ ਪੂਰਾ ਦਿਨ ਕੰਮ ਕੀਤਾ ਅਤੇ ਦੋ ਘੰਟੇ ਓਵਰਟਾਈਮ", "ਹਾਂ", "ਨਹੀਂ"),
    "od-IN": ("ଏହା କଣ ଆଉ କଣ କରିପାରେ?", "ଆଜି ପୂରା ଦିନ କାମ କଲି ଆଉ ଦୁଇ ଘଣ୍ଟା ଓଭରଟାଇମ୍", "ହଁ", "ନା"),
    "ta-IN": ("இது என்ன, என்ன செய்ய முடியும்?", "இன்று முழு நாள் வேலை செய்தேன், இரண்டு மணி நேரம் ஓவர்டைம்", "ஆம்", "இல்லை"),
    "te-IN": ("ఇది ఏమిటి, ఏమి చేయగలదు?", "ఈ రోజు పూర్తి రోజు పని చేశాను, రెండు గంటలు ఓవర్‌టైమ్", "అవును", "కాదు"),
    "kn-IN": ("ಇದು ಏನು, ಏನು ಮಾಡಬಹುದು?", "ಇಂದು ಪೂರ್ತಿ ದಿನ ಕೆಲಸ ಮಾಡಿದೆ, ಎರಡು ಗಂಟೆ ಓವರ್‌ಟೈಮ್", "ಹೌದು", "ಇಲ್ಲ"),
    "ml-IN": ("ഇത് എന്താണ്, എന്ത് ചെയ്യാൻ കഴിയും?", "ഇന്ന് മുഴുവൻ ദിവസം ജോലി ചെയ്തു, രണ്ട് മണിക്കൂർ ഓവർടൈം", "അതെ", "ഇല്ല"),
}
DAY = {"day": "today", "part": "full", "overtime_said": True, "overtime_hours": 2, "overtime_minutes": 0}
KEYS = [key for key in LANGUAGES["en-IN"]["say"] if key.startswith(("tour", "try_"))] + ["practise_again"]
ASKS = {"tour": 0.95, "help": 0.9}


def wants(what):
    return {"next": {what: 0.95}}


@pytest.fixture(autouse=True)
def nobody_waits(monkeypatch):
    """A second yes comes as fast as the test can say it."""
    monkeypatch.setattr(own_words, "IN_ONE_BREATH", own_words.IN_ONE_BREATH * 0)
    monkeypatch.setattr(own_words, "STILL_SPEAKING", own_words.STILL_SPEAKING * 0)


@pytest.fixture
def line(tool, sarvam):
    return lambda code="hi-IN": Line(tool, sarvam, code)


def is_clean(db, visits=0):
    """Nothing for attendance, pay, requests, checks, visitors or Today, and no new worker."""
    db.expire_all()
    assert [rows(db, table) for table in (Attendance, Payment, Report, Review, Alert)] == [[]] * 5
    assert len(rows(db, Visit)) == visits and len(rows(db, Worker)) == 8
    assert all(turn.record is None for turn in rows(db, Turn))
    return True


def sentences(text):
    return [part for part in re.split(r"[.।?!]\s*", text) if part]


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_whole_talk_in_every_language(line, db, code):
    asked, worked, yes, _ = WORDS[code]
    call = line(code)
    tour = call.says(asked, **ASKS)
    assert (tour["status"], tour["say"]) == ("ask", f"{call.line('tour')} {call.line('tour_offer_short')}")
    start = call.says(yes)
    assert (start["status"], start["say"]) == ("ask", ways(code, "try_start")[0])
    read = call.says(worked, DAY, kind={"attendance": 0.95})
    assert read["status"] == "confirm" and read["draft_id"]
    assert call.line("full") in read["say"] and "2" in read["say"] and read["say"].endswith("?")
    done = call.yes(read)
    assert done["status"] == "ask" and done["say"] == f"{ways(code, 'try_done')[0]} {call.line('tour_after')}"
    more = call.says(yes)
    assert more["say"] == f"{call.line('tour_more')} {call.line('tour_message')}"
    assert call.says(yes)["say"] == call.line("tour_your_message")
    assert is_clean(db)


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_lines_are_short_whole_and_give_nothing_away(code):
    assert len(sentences(say(code, "tour"))) <= 3
    lines = [text for key in KEYS for text in ways(code, key)]
    assert len(set(lines)) == len(lines)
    for text in lines:
        assert not re.search(r"\d", text) and text == text.strip() and text[-1] in ".।?"
    assert "{about}" in say(code, "try_read", about="{about}")
    # The practice is told apart from a real report before it and after it.
    assert len(ways(code, "try_start")) == len(ways(code, "try_done")) == 2


def test_the_site_is_offered_only_if_the_manager_has_written_about_it(line, db):
    call = line()
    assert call.says("यह क्या है", **ASKS)["say"].endswith(call.line("tour_offer_short"))


def test_the_site_is_told_in_the_words_of_the_manager_and_then_the_tour_goes_on(line, db):
    for_visitors(db, what="आठ मंज़िल के फ़्लैट", place="पानी की टंकी के पीछे", deliver="गेट 2 पर रुकिए")
    call = line()
    assert call.says("यह क्या है", **ASKS)["say"].endswith(call.line("tour_offer"))
    told = call.says("साइट के बारे में बताइए", **wants("site"))
    assert told["say"] == f"आठ मंज़िल के फ़्लैट। पानी की टंकी के पीछे। {call.line('tour_try')}"
    assert is_clean(db)


def test_never_the_same_line_twice_however_often_they_ask(line, db):
    call = line()
    # Line itself refuses a reply that came before.
    said = [call.says(f"यह क्या है {word}", **ASKS)["say"] for word in ("भाई", "जी", "बताओ")]
    assert call.line("tour_more") in said[1] and call.line("visitor_can") in said[2]
    parts = [part for text in said for part in sentences(text)]
    assert len(parts) == len(set(parts)) and is_clean(db)


def test_a_no_ends_politely_and_leaves_nothing_behind(line, db):
    call = line()
    call.says("मैं सिर्फ़ देख रहा हूँ", **ASKS)
    assert call.says("नहीं")["say"] == ways("hi-IN", "more")[0]
    end = call.says("नहीं")
    assert (end["status"], end["say"]) == ("done", call.line("goodbye", who="")) and is_clean(db)


@pytest.mark.parametrize("said, script", [
    ("मैं ड्राइवर हूँ, यह क्या है", {"visitor": 0.9, "help": 0.9, "tour": 0.3}),
    ("मैं सीमेंट लेके आया हूँ, आप क्या कर सकते हो", {"visitor": 0.9} | ASKS),
])
def test_a_driver_who_said_why_gets_no_tour(line, said, script):
    call = line()
    first = call.says(said, visit("सीमेंट लाया"), **script)
    assert first["say"] == call.line("visit_ask_name")
    call.says("सोनू", visit("सीमेंट लाया", "सोनू"))
    after = call.says("आप क्या कर सकते हो", visit("सीमेंट लाया", "सोनू"), **ASKS)
    assert call.line("tour") not in after["say"]


def test_a_new_worker_gets_no_tour(line, db):
    call = line()
    first = call.says("मैं नया हूँ, आज मेरा पहला दिन है, मेरा नाम सोनू है", {"name": "सोनू", "name_en": "Sonu", "site": "", "employee_id": ""}, starts=0.95, **ASKS)
    assert call.line("tour") not in first["say"] and len(rows(db, Worker)) == 9


def test_a_friend_who_is_a_visitor_still_hears_the_tour(line):
    call = line()
    assert call.says("मैं एक दोस्त हूँ, बस देख रहा हूँ", visitor=0.8, **ASKS)["say"].startswith(call.line("tour"))


def test_the_tour_goes_on_in_the_new_language(line, db):
    call = line()
    call.says("यह क्या है और क्या करता है", **ASKS)
    again = call.says("தமிழில் சொல்லுங்கள் எனக்கு", **wants("again"))
    assert again["say"] == f"{say('ta-IN', 'tour')} {say('ta-IN', 'tour_offer_short')}"
    start = call.says("சரி முயற்சி செய்து பார்க்கிறேன்", **wants("try"))
    assert start["say"] == ways("ta-IN", "try_start")[0]
    read = call.says("I worked the full day today and that is what I did", DAY, kind={"attendance": 0.95})
    assert read["say"] == say("en-IN", "try_read", about="full day today, overtime 2 hours")
    done = call.yes(read)
    assert ways("en-IN", "try_done")[0] in done["say"] and is_clean(db)


def test_another_language_can_be_asked_for_by_its_name(line, db):
    call = line()
    call.says("यह क्या है और क्या करता है", **ASKS)
    asked = call.says("तमिल में बताइए", language={"Tamil": 0.95}, **wants("again"))
    assert asked["say"] == f"{say('ta-IN', 'tour')} {say('ta-IN', 'tour_offer_short')}"
    call.says("ஆம்")
    again = call.says("మీరు", language={"Telugu": 0.95}, kind={"again": 0.9})
    assert again["say"] == ways("te-IN", "try_start")[0] and is_clean(db)


def in_practice(call):
    call.says("यह क्या है", **ASKS)
    call.says("आज़माकर देखते हैं", **wants("try"))
    return call


@pytest.mark.parametrize("path, fields, about", [
    ("attendance", {"words": "आज पूरा दिन काम किया", "day": "today", "part": "full"}, "आज पूरा दिन"),
    ("attendance", {"day": "today", "part": "full", "overtime_hours": 2}, "आज पूरा दिन"),
    ("advance", {"summary": "दो हज़ार एडवांस चाहिए", "amount_rupees": 2000}, "2000 रुपये"),
    ("advance", {"amount_rupees": 2000}, "2000 रुपये"),
    ("leave", {"first_day": "tomorrow", "number_of_days": 1}, "छुट्टी"),
    ("material", {"summary": "दस बोरी सीमेंट चाहिए", "material": "cement", "quantity": 10}, "दस बोरी सीमेंट चाहिए"),
    ("message", {"summary": "आज पूरा दिन काम किया"}, "आज पूरा दिन काम किया"),
    ("identity", {"words": "दस बोरी सीमेंट आई"}, "दस बोरी सीमेंट आई"),
])
@pytest.mark.parametrize("ending", ["yes", "no", "silence", "goodbye"])
def test_no_tool_saves_a_practice(line, db, path, fields, about, ending):
    call = in_practice(line())
    record = {"attendance": DAY, "advance": {"wants_money_now": True, "amount_rupees": 2000, "summary": "", "summary_en": ""}}.get(path)
    read = call.use(path, record, {"kind": {path if record else "other": 0.95}}, **fields)
    assert read["status"] == "confirm" and about in read["say"]
    if ending in ("yes", "no"):
        reply = call.yes(read, ending)
        line_key = ways("hi-IN", "try_done")[0] if ending == "yes" else call.line("practise_again")
        assert reply["status"] == "ask" and line_key in reply["say"]
    else:
        end = call.use("request", finished=True) if ending == "silence" else call.says("बस इतना ही")
        assert end["status"] == "done" and ways("hi-IN", "try_done")[0] in end["say"]
    assert is_clean(db)
    # The call going quiet later makes no note for a person to check either.
    with Database(db.get_bind()) as later:
        end_quiet_calls(later, utc_now() + timedelta(days=1))
    [over] = rows(db, Call)
    assert over.noted == [] and is_clean(db)


@pytest.mark.parametrize("path", ["request", "safety"])
@pytest.mark.parametrize("open_yes", [True, False])
def test_a_danger_told_in_a_practice_is_real(line, db, path, open_yes):
    call = in_practice(line())
    if open_yes:
        call.says("आज पूरा दिन काम किया", DAY, kind={"attendance": 0.95})
    words = "तीसरी मंज़िल पर आग लग गई है"
    if path == "request":
        call.sarvam.script, call.sarvam.records = {"danger": 0.97, "now": {"now": 0.97}, "safety": 0.95, "kind": {"other": 0.9}}, []
        reply = call.tool("request", phone=OTHER_PHONE, interaction="out", words=words)
    else:
        reply = call.tool("safety", phone=OTHER_PHONE, interaction="out", summary=words, danger=True)
    assert reply["say"].startswith(call.line("danger_to_check" if path == "request" else "hurt_to_check"))
    [alert] = rows(db, Alert)
    assert alert.said == words
    # The practice is over with it. A yes now is about nothing that was practised.
    [stands] = rows(db, Call)
    assert stands.guest["tour"] == "" and stands.draft is None


def test_a_correction_in_the_practice_is_read_back_again(line, db):
    call = in_practice(line())
    call.says("आज पूरा दिन काम किया", DAY, kind={"attendance": 0.95})
    half = call.says("नहीं, आधा दिन", DAY | {"part": "half", "overtime_said": False, "overtime_hours": 0}, kind={"attendance": 0.95}, answer={"change": 0.9})
    assert half["status"] == "confirm" and call.line("half") in half["say"] and is_clean(db)


def test_a_report_right_after_the_offer_counts_as_practice_and_says_so(line, db):
    call = line()
    call.says("बस टेस्ट कर रहा हूँ", **ASKS)
    read = call.says("आज पूरा दिन काम किया", DAY, worker=0.95, kind={"attendance": 0.95})
    assert read["say"].startswith(call.line("try_only")) and call.yes(read)["status"] == "ask" and is_clean(db)


def test_a_real_worker_can_leave_the_practice_with_an_id(line, db):
    call = in_practice(line())
    reply = call.says("यह सच है, मेरी आईडी 1001 है", {"name": "", "name_en": "", "site": "", "employee_id": "1001"}, kind={"real": 0.95})
    assert reply["status"] == "identified"


def test_the_message_from_the_tour_is_real(line, db):
    call = line()
    call.says("यह क्या है", **ASKS)
    assert call.says("मैनेजर के लिए संदेश है", **wants("message"))["say"] == call.line("tour_your_message")
    call.says("कल मिलना चाहता हूँ", visit("कल मिलना चाहते हैं", about="other"), visitor=0.7)
    read = call.says("सोनू", visit("कल मिलना चाहते हैं", "सोनू", about="other"))
    assert read["status"] == "confirm" and call.yes(read)["status"] == "saved"
    [told] = rows(db, Visit)
    assert (told.name, told.summary) == ("सोनू", "कल मिलना चाहते हैं")


def test_the_browser_line_gives_the_tour_and_the_practice_too(stranger, sarvam, db):
    assert say("hi-IN", "tour") in stranger.speak("यह क्या है", **ASKS)
    assert ways("hi-IN", "try_start")[0] in stranger.speak("हाँ")
    assert "आज पूरा दिन" in stranger.speak("आज पूरा दिन काम किया", DAY, kind={"attendance": 0.95})
    assert ways("hi-IN", "try_done")[0] in stranger.speak("हाँ") and is_clean(db)
    assert db.get(Site, 1) is not None
