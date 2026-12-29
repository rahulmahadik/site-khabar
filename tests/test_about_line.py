"""Someone who is not registered and only wants to know what this is, or to try it, such as a judge."""

import re
from datetime import timedelta

import pytest
from sqlmodel import Session as Database

from app import alarms, own_words
from app.about_line import EMPTY
from app.languages import LANGUAGES, say, ways
from app.models import Alert, Attendance, Call, Payment, Report, Review, Site, Turn, Visit, Worker, utc_now
from app.noting import end_quiet_calls
from app.overtime import NO_MORE, last_told
from app.putting_right import what_goes
from app.site_words import nothing_more, plain_no, plain_yes, wants_to_try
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
FULL = EMPTY | {"worked": "full"}
DAY = FULL | {"overtime_hours": 2}
KEYS = [key for key in LANGUAGES["en-IN"]["say"] if key.startswith(("tour", "try_"))] + ["practise_again"]
ASKS = {"tour": 0.95, "help": 0.9}
# "What can you do?" without a word about trying it.
HELPS = {"help": 0.9}
ADVANCE = FULL | {"advance_rupees": 2000}
# To try it, in one or two words, and to take out the overtime. / I need an advance of two thousand rupees.
TRY = {
    "hi-IN": ("आज़माना है", "नहीं, ओवरटाइम हटा दो", "मुझे दो हज़ार रुपये एडवांस चाहिए"),
    "mr-IN": ("करून बघायचे आहे", "नाही, ओव्हरटाइम काढून टाका", "मला दोन हजार रुपये ॲडव्हान्स हवा आहे"),
    "en-IN": ("try", "no, take out the overtime", "I need an advance of two thousand rupees"),
    "bn-IN": ("চেষ্টা করব", "না, ওভারটাইম বাদ দিন", "আমার দুই হাজার টাকা অগ্রিম চাই"),
    "gu-IN": ("અજમાવવું છે", "ના, ઓવરટાઇમ કાઢી નાખો", "મને બે હજાર રૂપિયા એડવાન્સ જોઈએ છે"),
    "pa-IN": ("ਅਜ਼ਮਾਉਣਾ ਹੈ", "ਨਹੀਂ, ਓਵਰਟਾਈਮ ਹਟਾ ਦਿਓ", "ਮੈਨੂੰ ਦੋ ਹਜ਼ਾਰ ਰੁਪਏ ਐਡਵਾਂਸ ਚਾਹੀਦੇ ਹਨ"),
    "od-IN": ("ଚେଷ୍ଟା କରିବି", "ନା, ଓଭରଟାଇମ୍ କାଢ଼ି ଦିଅନ୍ତୁ", "ମୋର ଦୁଇ ହଜାର ଟଙ୍କା ଆଡଭାନ୍ସ ଦରକାର"),
    "ta-IN": ("முயற்சி", "இல்லை, ஓவர்டைமை நீக்குங்கள்", "எனக்கு இரண்டாயிரம் ரூபாய் அட்வான்ஸ் வேண்டும்"),
    "te-IN": ("ప్రయత్నిస్తాను", "వద్దు, ఓవర్‌టైమ్ తీసేయండి", "నాకు రెండు వేల రూపాయల అడ్వాన్స్ కావాలి"),
    "kn-IN": ("ಪ್ರಯತ್ನಿಸುತ್ತೇನೆ", "ಬೇಡ, ಓವರ್‌ಟೈಮ್ ತೆಗೆದುಹಾಕಿ", "ನನಗೆ ಎರಡು ಸಾವಿರ ರೂಪಾಯಿ ಅಡ್ವಾನ್ಸ್ ಬೇಕು"),
    "ml-IN": ("പരീക്ഷിക്കാം", "വേണ്ട, ഓവർടൈം ഒഴിവാക്കൂ", "എനിക്ക് രണ്ടായിരം രൂപ അഡ്വാൻസ് വേണം"),
}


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
    db.expire_all()
    assert [rows(db, table) for table in (Attendance, Payment, Report, Review, Alert)] == [[]] * 5
    assert len(rows(db, Visit)) == visits and len(rows(db, Worker)) == 8
    assert all(turn.record is None for turn in rows(db, Turn))
    return True


def sentences(text):
    return [part for part in re.split(r"[.।?!]\s*", text) if part]


def all_of_it(call, reply):
    """After the day the agent invites them to go on. Silence brings what was told so far, with its question."""
    return reply if reply["status"] == "confirm" else call.use("request", finished=True)


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_whole_practice_in_every_language(line, db, code):
    (_, worked, yes, _), (tries, take_out, advance) = WORDS[code], TRY[code]
    call = line(code)
    assert call.greeting.endswith(call.line("greet_unknown")) and "say: try." in call.greeting.replace("Say:", "say:")
    start = call.says(tries)
    assert (start["status"], start["say"]) == ("ask", ways(code, "try_start")[0])
    told = call.says(worked, DAY, kind={"attendance": 0.95})
    assert told["status"] == "ask" and "2" in told["say"] and told["say"].endswith(ways(code, "try_correct")[0].split("{about}")[1])
    # The model still hears the two hours, and plain code takes them out.
    changed = call.says(take_out, DAY, kind={"attendance": 0.95})
    day = call.line('full')
    assert changed["status"] == "ask" and day in changed["say"] and "2" not in changed["say"]
    assert changed["say"].endswith(ways(code, "try_advance")[0].split("{about}")[1])
    read = call.says(advance, ADVANCE, kind={"advance": 0.95})
    assert read["status"] == "confirm" and read["draft_id"] and day in read["say"] and "2000" in read["say"] and read["say"].endswith("?")
    done = call.yes(read)
    assert done["status"] == "ask" and done["say"].endswith(f"{ways(code, 'try_done')[0]} {call.line('tour_after')}")
    first, second = (ways(code, key)[0].split("{about}")[0] for key in ("try_news", "try_asks"))
    assert done["say"].startswith(first) and second in done["say"] and done["say"].index(day) < done["say"].index("2000")
    more = call.says(yes)
    assert more["say"].startswith(call.line("tour"))
    assert is_clean(db)


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_example_of_each_line_is_understood_by_plain_code(code):
    """What the agent tells them to say has to work, whatever a model makes of it."""
    assert wants_to_try(TRY[code][0]) == ("try", code)
    assert TRY[code][0].lower() in say(code, "greet_unknown").lower() and TRY[code][1] in ways(code, "try_correct")[0] and TRY[code][2] in ways(code, "try_advance")[0]
    assert last_told(TRY[code][1]) == NO_MORE or "overtime" in what_goes(TRY[code][1])[0]
    assert plain_yes(WORDS[code][2]) and plain_no(WORDS[code][3])


@pytest.mark.parametrize("words", [
    "try", "Try.", "I just want to try it", "No, I want to try it.", "Sorry, yes, I'm here. Let me try it.", "demo", "test", "I am a judge", "hello, I'm a judge from the hackathon", "Sarvam", "I am from Sarvam",
    "hackathon", "ट्राई", "what is this?", "What's this?", "The caller wants to try it",
])
def test_an_english_judge_hears_english_from_the_first_answer(line, db, words):
    call = line()
    start = call.says(words)
    what = f"{say('en-IN', 'try_what')} " if "wh" in words.lower() else ""
    assert (start["status"], start["say"]) == ("ask", f"{what}{ways('en-IN', 'try_start')[0]}")
    assert "decide" not in call.sarvam.calls and is_clean(db)


@pytest.mark.parametrize("words, code", [
    ("मैं बस टेस्ट कर रहा हूँ", "hi-IN"), ("मैं जज हूँ", "hi-IN"), ("main bas demo dekhna chahta hoon", "hi-IN"), ("हैकाथॉन", "hi-IN"), ("यह क्या है?", "hi-IN"),
    ("நான் ஒரு நடுவர்", "ta-IN"), ("டெமோ", "ta-IN"), ("இது என்ன?", "ta-IN"), ("ఇది ఏమిటి?", "te-IN"), ("আমি শুধু টেস্ট করছি", "bn-IN"), ("ഇത് എന്താണ്?", "ml-IN"),
])
def test_the_same_in_the_other_languages(line, words, code):
    assert line().says(words)["say"].endswith(ways(code, "try_start")[0])


@pytest.mark.parametrize("words", [
    "I want to test the concrete", "the judge from the court is at the gate", "I tried to call the supervisor", "yes", "hello", "", "मैंने सीमेंट टेस्ट किया, वह ख़राब है",
    "try to send the cement today", "आज पूरा दिन काम किया", "what is the rate of cement", "I am here for the test", "I am trying to call", "trial",
    "हेलो, कौन बोल रहा है?", "who is this?", "आप कौन हैं", "मुझे ट्रायल चाहिए", "హలో, నేను సాధన",
])
def test_other_words_start_no_practice(words):
    assert wants_to_try(words) == ("", "")


@pytest.mark.parametrize("path, fields", [("identity", {"name": "Try"}), ("identity", {"words": "try"}), ("message", {"summary": "try"})])
def test_try_is_no_name_and_no_message(line, db, path, fields):
    start = line().use(path, **fields)
    assert start["say"] == ways("en-IN", "try_start")[0] and is_clean(db)


def test_a_judge_who_says_nothing_gets_an_example(line, db):
    call = line("en-IN")
    call.says("try")
    example = call.use("request", finished=True)
    assert (example["status"], example["say"]) == ("ask", call.line("try_help"))
    call.says("I worked the full day today", FULL, kind={"attendance": 0.95})
    read = call.use("request", finished=True)
    assert read["status"] == "confirm" and "full day today" in read["say"]
    end = call.use("request", finished=True)
    assert end["status"] == "done" and ways("en-IN", "try_done")[0] in end["say"] and is_clean(db)


def test_an_unclear_word_gets_the_example_too(line):
    call = line("en-IN")
    call.says("demo")
    assert call.says("what should I say now", kind={"unclear": 0.9})["say"] == call.line("try_help")


def test_a_change_goes_to_what_it_is_about(line, db):
    call = line("en-IN")
    call.says("try")
    call.says("full day today", FULL, kind={"attendance": 0.95})
    call.says("I need two thousand rupees", ADVANCE, kind={"advance": 0.95})
    changed = call.says("no, three thousand", ADVANCE | {"advance_rupees": 3000}, kind={"other": 0.9}, answer={"change": 0.9})
    assert "full day" in changed["say"] and "3000" in changed["say"] and "2000" not in changed["say"]
    gone = call.says("take out the advance", kind={"advance": 0.9}, answer={"change": 0.9})
    assert "3000" not in gone["say"] and "full day" in gone["say"] and is_clean(db)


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
    assert all(ways(code, key)[0].count("{about}") == 1 for key in ("try_correct", "try_advance", "try_news", "try_asks"))


def test_the_site_is_offered_only_if_the_manager_has_written_about_it(line, db):
    call = line()
    assert call.says("आप क्या कर सकते हो", **HELPS)["say"].endswith(call.line("tour_offer_short"))


def test_the_site_is_told_in_the_words_of_the_manager_and_then_the_tour_goes_on(line, db):
    for_visitors(db, what="आठ मंज़िल के फ़्लैट", place="पानी की टंकी के पीछे", deliver="गेट 2 पर रुकिए")
    call = line()
    assert call.says("आप क्या कर सकते हो", **HELPS)["say"].endswith(call.line("tour_offer"))
    told = call.says("साइट के बारे में बताइए", **wants("site"))
    assert told["say"] == f"आठ मंज़िल के फ़्लैट। पानी की टंकी के पीछे। {call.line('tour_try')}"
    assert is_clean(db)


def test_never_the_same_line_twice_however_often_they_ask(line, db):
    call = line()
    # The Line helper fails when a reply comes twice.
    said = [call.says(f"आप क्या कर सकते हो {word}", **HELPS)["say"] for word in ("भाई", "जी", "बताओ")]
    assert call.line("tour_more") in said[1] and call.line("visitor_can") in said[2]
    parts = [part for text in said for part in sentences(text)]
    assert len(parts) == len(set(parts)) and is_clean(db)


def test_a_no_ends_politely_and_leaves_nothing_behind(line, db):
    call = line()
    call.says("मुझे क्या बोलना है", **HELPS)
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


def test_a_friend_who_is_a_visitor_can_try_it_too(line):
    call = line()
    assert call.says("मैं एक दोस्त हूँ, बस देख रहा हूँ", visitor=0.8, **ASKS)["say"] == f"{call.line('try_what')} {ways('hi-IN', 'try_start')[0]}"


def test_the_tour_goes_on_in_the_new_language(line, db):
    call = line()
    call.says("आप क्या-क्या कर सकते हो", **HELPS)
    again = call.says("தமிழில் சொல்லுங்கள் எனக்கு", **wants("again"))
    assert again["say"] == f"{say('ta-IN', 'tour')} {say('ta-IN', 'tour_offer_short')}"
    start = call.says("சரி முயற்சி செய்து பார்க்கிறேன்", **wants("try"))
    assert start["say"] == ways("ta-IN", "try_start")[0]
    read = all_of_it(call, call.says("I worked the full day today and that is what I did", DAY, kind={"attendance": 0.95}))
    assert read["say"] == say("en-IN", "try_read", about="full day today, overtime 2 hours")
    done = call.yes(read)
    assert ways("en-IN", "try_done")[0] in done["say"] and is_clean(db)


def test_another_language_can_be_asked_for_by_its_name(line, db):
    call = line()
    call.says("आप क्या-क्या कर सकते हो", **HELPS)
    asked = call.says("तमिल में बताइए", language={"Tamil": 0.95}, **wants("again"))
    assert asked["say"] == f"{say('ta-IN', 'tour')} {say('ta-IN', 'tour_offer_short')}"
    call.says("ஆம்")
    again = call.says("మీరు", language={"Telugu": 0.95}, kind={"again": 0.9})
    assert again["say"] == ways("te-IN", "try_start")[0] and is_clean(db)


def in_practice(call):
    call.says("आज़माना है")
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
    record = {"attendance": FULL, "advance": EMPTY | {"advance_rupees": 2000}}.get(path, EMPTY | {"others": [about]})
    read = all_of_it(call, call.use(path, record, {"kind": {path if path in ("attendance", "advance") else "other": 0.95}}, **fields))
    assert read["status"] == "confirm" and about in read["say"]
    if ending in ("yes", "no"):
        reply = call.yes(read, ending)
        line_key = ways("hi-IN", "try_done")[0] if ending == "yes" else call.line("practise_again")
        assert reply["status"] == "ask" and line_key in reply["say"]
    else:
        end = call.use("request", finished=True) if ending == "silence" else call.says("बस इतना ही")
        assert end["status"] == "done" and ways("hi-IN", "try_done")[0] in end["say"]
    assert is_clean(db)
    # A call that goes quiet later leaves no note to check either.
    with Database(db.get_bind()) as later:
        end_quiet_calls(later, utc_now() + timedelta(days=1))
    [over] = rows(db, Call)
    assert over.noted == [] and is_clean(db)


@pytest.mark.parametrize("path", ["request", "safety"])
@pytest.mark.parametrize("told_before", [True, False])
@pytest.mark.parametrize("ending", ["yes", "no", "practice", "silence", "unclear", "more", "made up", "same words", "please"])
def test_a_danger_in_a_practice_counts_until_a_clear_no(line, db, path, told_before, ending):
    call = in_practice(line())
    if told_before:
        call.says("आज पूरा दिन काम किया", DAY, kind={"attendance": 0.95})
    words = "तीसरी मंज़िल पर आग लग गई है"
    if path == "request":
        asked = call.says(words, danger=0.97, now={"now": 0.97}, safety=0.95, kind={"other": 0.9})
    else:
        asked = call.use("safety", summary=words, danger=True)
    assert asked["status"] == "confirm" and asked["say"].endswith(call.line("try_danger"))
    assert asked["say"].startswith(call.line("danger_to_check" if path == "request" else "hurt_to_check"))
    # The site has it at once, before anybody has answered.
    [alert] = rows(db, Alert)
    assert (alert.said, alert.state) == (words, "to_confirm")
    reply = {
        "yes": lambda: call.yes(asked), "no": lambda: call.yes(asked, "no"), "practice": lambda: call.says("बस अभ्यास है"),
        "silence": lambda: call.use("request", finished=True), "unclear": lambda: (call.says("पता नहीं भाई", is_real={"unclear": 0.9}), call.says("क्या पता", is_real={"unclear": 0.9}))[1],
        "more": lambda: call.says("नहीं नहीं, सच में आग है, दूसरी मंज़िल पर भी", is_real={"real": 0.9}),
        "made up": lambda: call.says("अरे नहीं, मैंने बस ऐसे ही बोला था", is_real={"made_up": 0.95}),
        "same words": lambda: (call.says("नहीं, यह आग है भाई", is_real={"made_up": 0.95}), call.says("please try to send somebody, yes", is_real={"real": 0.9}))[1],
        "please": lambda: call.says("please try", is_real={"real": 0.9}),
    }[ending]()
    db.expire_all()
    if ending in ("no", "practice", "made up"):
        assert reply["say"].startswith(call.line("try_danger_no")) and is_clean(db)
        assert (reply["status"] == "confirm") == told_before
        return
    assert alert.id in [row.id for row in rows(db, Alert)] and all(row.state == "to_confirm" for row in rows(db, Alert))
    assert ending != "more" or alert.said.endswith(" / नहीं नहीं, सच में आग है, दूसरी मंज़िल पर भी")
    # A real danger ends the practice. A yes after it saves nothing that was practised.
    [stands] = rows(db, Call)
    assert stands.guest["tour"] in ("", "over") and stands.guest["parts"] == {} and stands.draft is None
    assert call.line("noted") in reply["say"]


def test_a_correction_in_the_practice_is_read_back_again(line, db):
    call = in_practice(line())
    call.says("आज पूरा दिन काम किया", FULL, kind={"attendance": 0.95})
    half = call.says("नहीं, आधा दिन", FULL | {"worked": "half"}, kind={"attendance": 0.95}, answer={"change": 0.9})
    assert half["status"] == "confirm" and call.line("half") in half["say"] and is_clean(db)


@pytest.mark.parametrize("words, is_all", [
    ("no thanks, that is all", True), ("no, that is all, thank you", True), ("नहीं, बस, धन्यवाद", True), ("thank you, bye", True),
    ("no thanks", False), ("no", False), ("that is all wrong", False), ("no, that is all cement", False), ("", False),
])
def test_the_end_can_be_said_in_several_words(words, is_all):
    assert nothing_more(words) == is_all


def test_a_report_right_after_the_offer_counts_as_practice_and_says_so(line, db):
    call = line()
    call.says("आप क्या कर सकते हो", **HELPS)
    told = call.says("आज पूरा दिन काम किया", DAY, worker=0.95, kind={"attendance": 0.95})
    assert told["say"].startswith(call.line("try_only")) and call.yes(all_of_it(call, told))["status"] == "ask" and is_clean(db)


def test_a_real_worker_can_leave_the_practice_with_an_id(line, db):
    call = in_practice(line())
    reply = call.says("यह सच है, मेरी आईडी 1001 है", {"name": "", "name_en": "", "site": "", "employee_id": "1001"}, kind={"real": 0.95})
    assert reply["status"] == "identified"


def test_the_message_from_the_tour_is_real(line, db):
    call = line()
    call.says("आप क्या कर सकते हो", **HELPS)
    assert call.says("मैनेजर के लिए संदेश है", **wants("message"))["say"] == call.line("tour_your_message")
    call.says("कल मिलना चाहता हूँ", visit("कल मिलना चाहते हैं", about="other"), visitor=0.7)
    read = call.says("सोनू", visit("कल मिलना चाहते हैं", "सोनू", about="other"))
    assert read["status"] == "confirm" and call.yes(read)["status"] == "saved"
    [told] = rows(db, Visit)
    assert (told.name, told.summary) == ("सोनू", "कल मिलना चाहते हैं")


def test_the_browser_line_gives_the_tour_and_the_practice_too(stranger, sarvam, db):
    start = stranger.speak("यह क्या है", **ASKS)
    assert say("hi-IN", "try_what") in start and ways("hi-IN", "try_start")[0] in start
    assert "आज पूरा दिन" in stranger.speak("आज पूरा दिन काम किया", DAY, kind={"attendance": 0.95})
    assert "2000" in stranger.speak("मुझे दो हज़ार रुपये एडवांस चाहिए", ADVANCE, kind={"advance": 0.95})
    assert ways("hi-IN", "try_done")[0] in stranger.speak("हाँ") and is_clean(db)
    assert db.get(Site, 1) is not None


@pytest.mark.parametrize("words", ["Uh, try.", "Sorry? I said try. In English please.", "um, okay, try it", "hello? oh, demo"])
def test_a_small_word_beside_the_try_does_no_harm(line, words):
    assert line().says(words)["say"] == ways("en-IN", "try_start")[0]


@pytest.mark.parametrize("words", ["", "hmm", "hello?", "हेलो", "is anybody there?"])
def test_who_has_not_begun_hears_the_ways_to_begin_once_more(line, db, words):
    call = line()
    told = call.says(words) if words else call.use("request", finished=True)
    assert told["status"] == "ask" and "try" in told["say"].lower()
    end = call.use("request", finished=True)
    assert end["status"] == "done" and is_clean(db)


def test_a_complaint_or_a_question_is_no_note(line, db):
    call = line("en-IN")
    call.says("try")
    call.says("half a day today and leave tomorrow", FULL | {"worked": "half", "wants_leave": True, "leave_first_day": "tomorrow"}, kind={"attendance": 0.9})
    asked = call.says("how does the manager see it?", asks_too=0.95, kind={"question": 0.9})
    assert asked["say"] == f"{call.line('try_app')} {call.line('yes_or_no')}"
    wrong = call.says("oh come on, that is wrong", kind={"wrong": 0.9})
    assert wrong["say"] == call.line("practise_again")
    read = call.says("only the half day, nothing else, please", FULL | {"worked": "half", "only_this": True}, kind={"other": 0.7})
    assert "half day today" in read["say"] and "leave" not in read["say"] and "come on" not in read["say"]


def test_many_things_in_one_breath_are_all_heard(line, db):
    call = line("en-IN")
    call.says("try")
    all_told = DAY | {"advance_rupees": 5000, "wants_leave": True, "leave_first_day": "tomorrow", "others": ["ten bags of cement came"]}
    read = call.says("full day, two hours extra, five thousand advance, leave tomorrow, and ten bags of cement came", all_told, kind={"advance": 0.9})
    assert read["status"] == "confirm"
    assert all(part in read["say"] for part in ("full day today, overtime 2 hours", "5000 rupees", "leave", "ten bags of cement came"))
    done = call.says("finally, yes, that is it", answer={"yes": 0.7}, kind={"unclear": 0.6})
    assert ways("en-IN", "try_done")[0] in done["say"] and is_clean(db)


def test_a_leave_without_a_day_and_a_lone_overtime(line, db):
    call = line("en-IN")
    call.says("try")
    read = call.says("some days off, and two hours extra", EMPTY | {"wants_leave": True, "overtime_hours": 2}, kind={"leave": 0.9})
    read = all_of_it(call, read)
    assert "some days off" in read["say"] and "overtime 2 hours" in read["say"] and is_clean(db)


FIRE = "तीसरी मंज़िल पर आग लग गई है"


@pytest.mark.parametrize("path, fields", [
    ("attendance", {"words": f"आज पूरा दिन काम किया, {FIRE}", "day": "today", "part": "full"}),
    ("leave", {"summary": f"कल छुट्टी चाहिए, {FIRE}", "first_day": "tomorrow", "number_of_days": 1}),
    ("advance", {"summary": f"एडवांस चाहिए, {FIRE}", "amount_rupees": 2000}),
])
def test_a_danger_of_a_worker_who_began_with_a_practice_is_real(line, db, path, fields):
    call = in_practice(line())
    assert call.use("identity", employee_id="1001")["status"] == "identified"
    assert rows(db, Call)[-1].guest["tour"] == ""
    call.use(path, None, {"danger": 0.97, "now": {"now": 0.97}, "safety": 0.95}, **fields)
    assert [alert.state for alert in rows(db, Alert)] == ["asking"]


@pytest.mark.parametrize("fields", [
    {"path": "identity", "employee_id": "9999", "words": FIRE},
    {"path": "message", "summary": "ऊपर कुछ हो रहा है", "summary_en": "There is a fire on the upper floor"},
])
def test_a_danger_beside_the_words_of_a_practice_is_heard(line, db, fields):
    call = in_practice(line())
    call.use(fields.pop("path"), EMPTY, {"danger": 0.97, "now": {"now": 0.97}, "safety": 0.95}, **fields)
    assert len(rows(db, Alert)) == 1


def test_a_no_takes_back_every_danger_of_the_practice_and_nothing_else(line, db):
    call = line()
    call.use("safety", summary="गेट के पास बिजली का तार टूटा है", danger=True)
    [real] = [alert.id for alert in rows(db, Alert)]
    call.says("आज़माना है")
    call.says(FIRE, danger=0.97, now={"now": 0.97}, safety=0.95)
    asked = call.use("safety", summary="दूसरी मंज़िल पर भी आग है", danger=True)
    assert len(rows(db, Alert)) == 3 and asked["status"] == "confirm"
    assert call.yes(asked, "no")["say"].startswith(call.line("try_danger_no"))
    db.expire_all()
    assert [alert.id for alert in rows(db, Alert)] == [real]


def test_the_same_danger_with_two_tools_is_asked_about_once_more(line, db):
    call = in_practice(line())
    asked = call.says(FIRE, danger=0.97, now={"now": 0.97}, safety=0.95)
    again = call.use("safety", summary=FIRE, danger=True)
    assert again["status"] == "confirm" and again["draft_id"] and len(rows(db, Alert)) == 1
    assert call.yes(again, "no")["say"].startswith(call.line("try_danger_no")) and is_clean(db) and asked


def test_a_danger_that_a_person_has_confirmed_is_not_taken_back(line, db):
    call = in_practice(line())
    asked = call.says(FIRE, danger=0.97, now={"now": 0.97}, safety=0.95)
    [alert] = rows(db, Alert)
    alarms.confirm(db, alert, utc_now(), "manager")
    db.commit()
    assert call.line("noted") in call.yes(asked, "no")["say"]
    db.expire_all()
    assert [alert.state for alert in rows(db, Alert)] == ["live"]


def test_a_driver_who_first_asks_what_this_is_is_heard(line, db):
    call = line("en-IN")
    call.says("what is this?")
    call.says("I have brought fifty bags of cement", visit("brought fifty bags of cement"), visitor=0.95)
    read = call.says("Sonu", visit("brought fifty bags of cement", "Sonu"))
    assert call.yes(read)["status"] == "saved" and len(rows(db, Visit)) == 1


def test_a_driver_who_asks_in_other_words_is_heard_too(line, db):
    call = line("en-IN")
    start = call.says("and what might you be good for", tour=0.95)
    assert start["say"].endswith(ways("en-IN", "try_start")[0])
    call.says("I have brought fifty bags of cement", visit("brought fifty bags of cement"), visitor=0.95)
    read = call.says("Sonu", visit("brought fifty bags of cement", "Sonu"))
    assert call.yes(read)["status"] == "saved" and len(rows(db, Visit)) == 1


@pytest.mark.parametrize("is_away", [False, True])
def test_the_practice_is_the_same_when_two_models_are_asked_at_once(line, sarvam, db, is_away):
    sarvam.at_once = 2
    call = line("en-IN")
    call.says("try")
    if is_away:
        sarvam.fail_on = {"extract"}
    told = call.says("I worked the full day today and two hours of overtime", DAY, kind={"attendance": 0.95})
    assert told["status"] == ("confirm" if is_away else "ask") and "two hours" in told["say"].replace("2 hours", "two hours") and is_clean(db)


@pytest.mark.parametrize("words", ["हाँ भई, अब ठीक है, यही लिखो।", "हो हो, आता बरोबर आहे, तेच ठेवा.", "yes yes, that is fine now, keep it"])
def test_a_longer_yes_ends_the_practice(line, db, words):
    call = in_practice(line())
    call.says("आज पूरा दिन काम किया, एडवांस चाहिए", ADVANCE, kind={"advance": 0.9})
    done = call.says(words, kind={"advance": 0.7}, answer={"yes": 0.94})
    assert done["say"].endswith(tuple(ways(code, "tour_after")[0] for code in LANGUAGES)) and is_clean(db)


@pytest.mark.parametrize("words, asks_too", [("यह किसको दिखेगा?", 0.2), ("मैनेजर को कैसे पता चलेगा", 0.7)])
def test_a_question_in_the_practice_is_answered_each_time(line, db, words, asks_too):
    call = in_practice(line())
    read = call.says("आज पूरा दिन काम किया, एडवांस चाहिए", ADVANCE, kind={"advance": 0.9})
    for after in (call.line("yes_or_no"), read["say"]):
        # A question sounds a little like a yes.
        told = call.says(words, EMPTY, asks_too=asks_too, answer={"yes": 0.78})
        assert (told["say"], told["status"]) == (f"{call.line('try_app')} {after}", "confirm")
    assert is_clean(db)


def test_who_only_tells_a_real_danger_is_not_asked_for_a_name(line, db):
    call = in_practice(line())
    asked = call.says(FIRE, danger=0.97, now={"now": 0.97}, safety=0.95)
    told = call.yes(asked)
    assert told["status"] == "ask" and told["say"].startswith(call.line("noted")) and any(told["say"].endswith(more) for more in ways("hi-IN", "more"))
    assert call.says("नहीं")["status"] == "done" and len(rows(db, Alert)) == 1


@pytest.mark.parametrize("words", ["this is no test", "no test", "this is no practice", "no, this is no demo", "this is not a test", "यह टेस्ट नहीं है"])
def test_no_test_is_a_real_danger(line, db, words):
    call = in_practice(line())
    call.says(FIRE, danger=0.97, now={"now": 0.97}, safety=0.95)
    call.says(words, is_real={"real": 0.9})
    assert len(rows(db, Alert)) == 1


def test_only_two_hours_is_the_overtime(line):
    call = line("en-IN")
    call.says("try")
    call.says("full day and three hours overtime", FULL | {"overtime_hours": 3}, kind={"attendance": 0.95})
    assert "overtime 2 hours" in call.says("no, only two hours", FULL | {"overtime_hours": 3}, kind={"attendance": 0.95})["say"]


@pytest.mark.parametrize("words", ["गलती से, धन्यवाद", "मत भेजो, धन्यवाद", "by mistake, thank you", "do not send it, thanks"])
def test_taking_back_with_a_thank_you_is_not_the_end(words):
    assert not nothing_more(words)


def test_a_test_in_a_message_is_kept_and_a_no_is_not(line, db):
    call = line()
    assert call.use("message", summary="कल क्यूब टेस्ट की रिपोर्ट चाहिए, मैनेजर को बता दो")["status"] == "saved"
    other = line("en-IN")
    assert other.use("message", summary="no thanks")["status"] == "done"


@pytest.mark.parametrize(("given", "next_line"), [("yes", "try_start"), ("no", "tour_more")])
def test_the_agent_can_send_a_yes_or_no_to_the_offer_to_try_it(line, db, given, next_line):
    call = line()
    call.says("आप क्या कर सकते हो", **HELPS)
    reply = call.use("confirm", draft_id="", answer=given)
    assert reply["status"] == "ask" and reply["say"] in ways("hi-IN", next_line) + [call.line("tour_your_message"), call.line("more")]
    assert (rows(db, Call)[0].guest["tour"] == "over") == (given == "no") and is_clean(db)


def test_the_agent_can_send_a_yes_in_the_middle_of_the_practice(line, db):
    call = in_practice(line())
    before = len(call.replies)
    reply = call.use("confirm", draft_id="", answer="yes")
    assert reply["status"] in ("ask", "confirm") and len(call.replies) == before + 1 and is_clean(db)
