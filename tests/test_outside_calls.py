"""Two calls from people without an ID, played again with sample names, and what else someone from outside can say."""

import sqlite3

import pytest
from sqlmodel import Session, select

from app import visitor_info
from app.db import make_engine
from app.languages import LANGUAGES, say, ways
from app.models import Call, Report, Review, Site, Translation, Visit, Worker
from tests.conftest import OTHER_PHONE, SUPERVISOR, person, sign_in_as
from tests.test_tools import rows

WORDS = {
    "hi-IN": {
        "driver": "मैं नया हूँ, मैं ड्राइवर हूँ", "named": "मेरा नाम सोनू है", "name": "सोनू", "brought": "मैं सीमेंट की बोरियाँ लेके आया हूँ",
        "bags": "सीमेंट की बोरियाँ लाया", "end": "खत्म करो", "about": "अपनी साइट के बारे में कुछ जानकारी दे सकते हो?",
        "first_day": "मैं नया हूँ, आज मेरा पहला दिन है, मेरा नाम सोनू है", "where": "मुझे कहाँ काम करना है?", "bye": "बस इतना ही",
    },
    "mr-IN": {
        "driver": "मी नवीन आहे, मी ड्रायव्हर आहे", "named": "माझे नाव सोनू आहे", "name": "सोनू", "brought": "मी सिमेंटच्या गोण्या घेऊन आलो आहे",
        "bags": "सिमेंटच्या गोण्या आणल्या", "end": "संपवा", "about": "तुमच्या साइटबद्दल काही माहिती सांगू शकता का?",
        "first_day": "मी नवीन आहे, आज माझा पहिला दिवस आहे, माझे नाव सोनू आहे", "where": "मला कुठे काम करायचे आहे?", "bye": "बस एवढंच",
    },
    "en-IN": {
        "driver": "I am new here, I am a driver", "named": "my name is Sonu", "name": "Sonu", "brought": "I have brought bags of cement",
        "bags": "Brought bags of cement", "end": "end it", "about": "can you give me some information about your site?",
        "first_day": "I am new, today is my first day, my name is Sonu", "where": "where do I have to work?", "bye": "that is all",
    },
}
# The other languages play the shorter calls.
SHORT = {
    "bn-IN": ("সোনু", "আমি সিমেন্টের বস্তা নিয়ে এসেছি", "আমি নতুন, আজ আমার প্রথম দিন, আমার নাম সোনু", "শেষ করুন"),
    "od-IN": ("ସୋନୁ", "ମୁଁ ସିମେଣ୍ଟ ବସ୍ତା ନେଇ ଆସିଛି", "ମୁଁ ନୂଆ, ଆଜି ମୋର ପ୍ରଥମ ଦିନ, ମୋ ନାମ ସୋନୁ", "ଶେଷ କରନ୍ତୁ"),
    "ta-IN": ("சோனு", "நான் சிமெண்ட் மூட்டைகள் கொண்டு வந்தேன்", "நான் புதியவன், இன்று என் முதல் நாள், என் பெயர் சோனு", "முடித்துவிடுங்கள்"),
    "te-IN": ("సోను", "నేను సిమెంట్ బస్తాలు తెచ్చాను", "నేను కొత్త, ఈరోజు నా మొదటి రోజు, నా పేరు సోను", "ముగించండి"),
    "kn-IN": ("ಸೋನು", "ನಾನು ಸಿಮೆಂಟ್ ಚೀಲಗಳನ್ನು ತಂದಿದ್ದೇನೆ", "ನಾನು ಹೊಸಬ, ಇಂದು ನನ್ನ ಮೊದಲ ದಿನ, ನನ್ನ ಹೆಸರು ಸೋನು", "ಮುಗಿಸಿ"),
    "pa-IN": ("ਸੋਨੂ", "ਮੈਂ ਸੀਮਿੰਟ ਦੀਆਂ ਬੋਰੀਆਂ ਲੈ ਕੇ ਆਇਆ ਹਾਂ", "ਮੈਂ ਨਵਾਂ ਹਾਂ, ਅੱਜ ਮੇਰਾ ਪਹਿਲਾ ਦਿਨ ਹੈ, ਮੇਰਾ ਨਾਮ ਸੋਨੂ ਹੈ", "ਖਤਮ ਕਰੋ"),
    "gu-IN": ("સોનુ", "હું સિમેન્ટની થેલીઓ લઈને આવ્યો છું", "હું નવો છું, આજે મારો પહેલો દિવસ છે, મારું નામ સોનુ છે", "પૂરું કરો"),
    "ml-IN": ("സോനു", "ഞാൻ സിമന്റ് ചാക്കുകൾ കൊണ്ടുവന്നു", "ഞാൻ പുതിയ ആളാണ്, ഇന്ന് എന്റെ ആദ്യ ദിവസമാണ്, എന്റെ പേര് സോനു", "അവസാനിപ്പിക്കൂ"),
}
EVERY = {code: (words["name"], words["brought"], words["first_day"], words["end"]) for code, words in WORDS.items()} | SHORT
# "When will it be ready?" and "Who is building it?"
ASKED = {
    "hi-IN": ("यह कब तैयार होगा?", "इसे कौन बना रहा है?"), "mr-IN": ("हे कधी तयार होईल?", "हे कोण बांधत आहे?"),
    "en-IN": ("when will it be ready?", "who is building it?"), "bn-IN": ("এটা কবে তৈরি হবে?", "এটা কে বানাচ্ছে?"),
    "od-IN": ("ଏହା କେବେ ତିଆରି ହେବ?", "ଏହା କିଏ ତିଆରି କରୁଛି?"), "ta-IN": ("இது எப்போது தயாராகும்?", "இதை யார் கட்டுகிறார்கள்?"),
    "te-IN": ("ఇది ఎప్పుడు సిద్ధమవుతుంది?", "దీన్ని ఎవరు కడుతున్నారు?"), "kn-IN": ("ಇದು ಯಾವಾಗ ಸಿದ್ಧವಾಗುತ್ತದೆ?", "ಇದನ್ನು ಯಾರು ಕಟ್ಟುತ್ತಿದ್ದಾರೆ?"),
    "pa-IN": ("ਇਹ ਕਦੋਂ ਤਿਆਰ ਹੋਵੇਗਾ?", "ਇਹ ਕੌਣ ਬਣਾ ਰਿਹਾ ਹੈ?"), "gu-IN": ("આ ક્યારે તૈયાર થશે?", "આ કોણ બનાવે છે?"),
    "ml-IN": ("ഇത് എപ്പോൾ തയ്യാറാകും?", "ഇത് ആരാണ് പണിയുന്നത്?"),
}
ID_LINES = ("not_registered", "ask_identity", "try_again", "app_down", "dropped")


class Line:
    """One call. No line may come twice in it, and after the greeting nobody is sent back to the ID."""

    def __init__(self, tool, sarvam, code):
        self.tool, self.sarvam, self.code = tool, sarvam, code
        self.replies = []
        self.greeting = self.use("caller")["greeting"]

    def use(self, path, record=None, script=None, **fields):
        script = script or {}
        self.sarvam.script, self.sarvam.records = script | {"asks": 0.9 if "wants" in script else 0.1}, [record] if record else []
        reply = self.tool(path, phone=OTHER_PHONE, interaction="out", language_name=LANGUAGES[self.code]["name"], **fields)
        if path != "caller":
            assert reply["status"] not in ("failed", "not_saved"), reply
            assert reply["say"] and reply["say"] not in self.replies, reply["say"]
            assert not any(self.line(key) in reply["say"] for key in ID_LINES), reply["say"]
            self.replies.append(reply["say"])
        return reply

    def says(self, words, record=None, finished=False, **script):
        return self.use("request", record, script, words=words, **({"finished": True} if finished else {}))

    def yes(self, asked, answer="yes"):
        return self.use("confirm", draft_id=asked["draft_id"], answer=answer)

    def line(self, key, **values):
        return say(self.code, key, **values)


@pytest.fixture
def line(tool, sarvam):
    return lambda code="hi-IN": Line(tool, sarvam, code)


def visit(summary="", name="", about="delivery", rating=0, **more):
    return {"name": name, "name_en": "Sonu" if name else "", "site": "", "about": about, "rating": rating, "summary": summary, "summary_en": ""} | more


def for_visitors(db, **words):
    db.get(Site, 1).for_visitors = words
    db.commit()


@pytest.mark.parametrize("code", WORDS)
@pytest.mark.parametrize("ending", ["words", "finished", "both", "confirm", "message"])
def test_the_cement_driver(line, db, code, ending):
    words, call = WORDS[code], line(code)
    # A driver is a visitor at the first word, also if they say that they are new.
    first = call.says(words["driver"], visit(about="not_said"), visitor=0.9, starts=0.6)
    assert first["say"] == call.line("visit_ask_name")
    second = call.says(words["named"], visit(name=words["name"], about="not_said"), visitor=0.1)
    assert second["say"] == call.line("visit_ask_words")
    # The name was told before, so it is not asked again. No rating is asked either.
    third = call.says(words["brought"], visit(words["bags"]), visitor=0.95)
    assert third["status"] == "confirm" and words["name"] in third["say"] and words["bags"].lower() in third["say"].lower()
    assert call.line("visit_ask_rating") not in third["say"]
    saved = call.yes(third)
    assert (saved["status"], saved["say"]) == ("saved", call.line("visit_saved"))
    end = {
        "words": lambda: call.says(words["end"]),
        "finished": lambda: call.use("request", finished=True),
        "both": lambda: call.says(words["end"], finished=True),
        "confirm": lambda: call.use("confirm", answer="no"),
        "message": lambda: call.use("message", summary=words["end"]),
    }[ending]()
    assert (end["status"], end["say"]) == ("done", call.line("goodbye", who=""))
    [told] = rows(db, Visit)
    assert (told.name, told.about, told.rating) == (words["name"], "delivery", None)
    assert len(rows(db, Worker)) == 8 and rows(db, Review) == []


@pytest.mark.parametrize("code", WORDS)
def test_the_delivery_with_a_question_and_a_first_day(line, client, db, code):
    for_visitors(db, what="Eight floors of flats", place="Behind the water tank", hours="Gate 2, from 8 to 6")
    words, call = WORDS[code], line(code)
    call.yes(call.says(f"{words['named']}, {words['brought']}", visit(words["bags"], words["name"]), visitor=0.95))
    told = call.says(words["about"], wants={"general": 0.9})
    assert told["status"] == "done"
    for text in ("Eight floors of flats", "Behind the water tank", "Gate 2, from 8 to 6"):
        assert (text if code == "en-IN" else f"[{code}] {text}") in told["say"]
    new = call.says(words["first_day"], person(words["name"]), starts=0.95)
    assert new["status"] == "identified" and new["say"].startswith(call.line("identity_saved", name=words["name"]))
    assert call.line("work_after_approval") in call.says(words["where"], todays_work=0.95)["say"]
    call.says(words["bye"])
    [worker] = [worker for worker in rows(db, Worker) if not worker.verified]
    assert (worker.name, worker.stated_site) == (words["name"], db.get(Site, 1).name)
    assert "1 new worker waits" in client.get("/").text and "1 new worker waits" in client.get("/board").text


@pytest.mark.parametrize("code", EVERY)
def test_a_short_delivery_in_every_language(line, db, code):
    name, brought, _, end = EVERY[code]
    call = line(code)
    asked = call.says(brought, visit(brought), visitor=0.95)
    assert asked["say"] == call.line("visit_ask_name")
    read = call.says(name, visit(brought, name))
    assert read["status"] == "confirm" and name in read["say"]
    assert call.yes(read)["say"] == call.line("visit_saved")
    assert call.says(end)["say"] == call.line("goodbye", who="")
    assert [row.name for row in rows(db, Visit)] == [name]


@pytest.mark.parametrize("code", EVERY)
def test_a_first_day_in_every_language(line, db, code):
    name, _, first_day, _ = EVERY[code]
    call = line(code)
    signed_up = call.says(first_day, person(name), starts=0.95)
    assert signed_up["say"].startswith(call.line("identity_saved", name=name))
    assert [worker.name for worker in rows(db, Worker) if not worker.verified] == [name]


def test_words_that_ask_nothing_never_get_an_answer(line, db):
    for_visitors(db, work="Come at 9")
    call = line()
    first = call.says("मैं ड्राइवर हूँ", visit(about="not_said"), visitor=0.9)
    assert first["say"] == call.line("visit_ask_name")


@pytest.mark.parametrize("code", LANGUAGES)
def test_a_question_nobody_answered_is_noted_and_a_call_back_offered(line, client, db, code):
    call = line(code)
    asked = call.says(ASKED[code][0], wants={"other": 0.9})
    # Without any words from the manager the agent still says what it can do.
    assert asked["status"] == "confirm" and asked["say"] == f"{call.line('visitor_can')} {call.line('site_not_known')}"
    assert call.yes(asked)["say"] == call.line("call_back_yes")
    [told] = rows(db, Visit)
    assert (told.about, told.call_back, told.follow_up) == ("question", True, True)
    assert "1 visitor wants" in client.get("/").text and "Wants to be called back" in client.get("/visitors").text
    another = call.says(ASKED[code][1], wants={"other": 0.9})
    assert (another["status"], another["say"]) == ("saved", call.line("question_noted"))
    assert [row.call_back for row in rows(db, Visit)] == [True, True]


def test_no_call_back_keeps_the_question(line, client, db):
    call = line()
    asked = call.says("कब तैयार होगा?", wants={"other": 0.9})
    assert call.yes(asked, "no")["status"] == "done"
    [told] = rows(db, Visit)
    assert (told.call_back, told.follow_up, told.summary) == (False, False, "कब तैयार होगा?")
    assert "to be called back" not in client.get("/").text


def test_a_question_left_open_at_the_end_is_kept(line, db):
    call = line()
    call.says("कब तैयार होगा?", wants={"other": 0.9})
    assert call.use("request", finished=True)["status"] == "done"
    assert [row.about for row in rows(db, Visit)] == ["question"]


def test_something_else_instead_of_the_yes_keeps_the_question_too(line, db):
    call = line()
    call.says("कब तैयार होगा?", wants={"other": 0.9})
    assert "रेत लाया" in call.says("मैं रेत लाया हूँ", visit("रेत लाया", "सोनू"), visitor=0.9)["say"]
    assert [row.about for row in rows(db, Visit)] == ["question"]


@pytest.mark.parametrize("sure", [{"yes": 0.95}, {"yes": 0.45, "change": 0.55}])
@pytest.mark.parametrize(
    ("code", "answer", "when"),
    [("en-IN", "Yes, but please after five in the evening", "after five"), ("hi-IN", "हाँ, लेकिन पाँच बजे के बाद", "पाँच बजे के बाद"),
     ("hi-IN", "ठीक है, लेकिन पाँच बजे के बाद", "पाँच बजे के बाद"), ("en-IN", "All right, but after five", "after five")],
)
def test_a_yes_to_the_call_back_keeps_the_time(line, db, code, answer, when, sure):
    call = line(code)
    call.says(ASKED[code][0], wants={"other": 0.9})
    assert call.says(answer, answer=sure)["say"] == call.line("call_back_yes")
    [told] = rows(db, Visit)
    assert told.call_back and ASKED[code][0] in told.summary and when in told.summary and when in told.said


def test_okay_leave_it_is_no_yes_to_the_call_back(line, db):
    call = line("en-IN")
    call.says("when will it be ready?", wants={"other": 0.9})
    call.says("Okay, leave it, thank you", answer={"yes": 0.3, "no": 0.45, "unclear": 0.25})
    assert not any(told.call_back for told in rows(db, Visit))


def test_a_yes_to_the_call_back_with_a_delivery_keeps_both(line, db):
    call = line("en-IN")
    call.says("when will it be ready?", wants={"other": 0.9})
    read = call.says("Yes, and I brought sand", visit("Brought sand", "Sonu"), visitor=0.9, answer={"yes": 0.95})
    assert read["status"] == "confirm" and "brought sand" in read["say"].lower()
    call.yes(read)
    assert [(row.about, row.call_back) for row in rows(db, Visit)] == [("question", True), ("delivery", False)]


def test_a_yes_that_asks_for_the_call_is_no_second_question(line, db):
    call = line("en-IN")
    call.says("when will it be ready?", wants={"other": 0.9})
    assert call.says("Yes, can they call me after five?", wants={"other": 0.9}, answer={"yes": 0.7})["say"] == call.line("call_back_yes")
    assert ["after five" in row.summary for row in rows(db, Visit)] == [True]


@pytest.mark.parametrize(
    ("code", "words", "sure"),
    [("en-IN", "I brought sand", {"change": 0.8, "yes": 0.1}), ("hi-IN", "जी नहीं, मैं रेत लाया हूँ", {"change": 0.6, "no": 0.4})],
)
def test_a_delivery_instead_of_the_yes_is_no_call_back(line, db, code, words, sure):
    call = line(code)
    call.says(ASKED[code][0], wants={"other": 0.9})
    call.says(words, visit("Brought sand", "Sonu"), visitor=0.9, answer=sure)
    assert [(row.about, row.call_back) for row in rows(db, Visit)] == [("question", False)]


def test_more_goods_after_the_yes_are_read_back_first(line, db):
    call = line("en-IN")
    call.says("I am Sonu, I brought sand", visit("Brought sand", "Sonu"), visitor=0.95)
    both = visit("Brought sand and 20 bags of cement", "Sonu")
    read = call.says("Yes, and I also brought twenty bags of cement", both, answer={"yes": 0.95})
    assert read["status"] == "confirm" and "cement" in read["say"]
    call.yes(read)
    [told] = rows(db, Visit)
    assert "cement" in told.summary and "cement" in told.said


def test_a_longer_yes_without_anything_new_saves_at_once(line, db):
    call = line("en-IN")
    call.says("I am Sonu, I brought sand", visit("Brought sand", "Sonu"), visitor=0.95)
    assert call.says("Yes, I brought sand, it is right", answer={"yes": 0.95})["status"] == "saved"
    assert len(rows(db, Visit)) == 1


@pytest.mark.parametrize(
    ("code", "words", "brought"),
    [("en-IN", "I am Sonu, I brought 1001 bricks", "Brought 1001 bricks"), ("hi-IN", "मैं सोनू, 1001 ईंटें लाया हूँ", "1001 ईंटें लाया")],
)
def test_an_amount_that_is_also_an_id_stays_an_amount(line, db, code, words, brought):
    call = line(code)
    read = call.says(words, visit(brought, WORDS[code]["name"]), visitor=0.95)
    assert read["status"] == "confirm" and "1001" in read["say"] and "Ramesh" not in read["say"]
    call.yes(read)
    assert [row.about for row in rows(db, Visit)] == ["delivery"]


def test_a_worker_with_an_id_who_brought_something_is_still_found(line, db):
    told = line("en-IN").says("My ID is 1001, I brought two helmets back", person(employee_id="1001"), worker=0.9, visitor=0.7)
    assert told["status"] == "identified" and "Ramesh" in told["say"]


@pytest.mark.parametrize("asked", ["workers", "wages", "plans", "dangers"])
def test_nothing_about_workers_pay_plans_or_dangers_is_told(line, db, asked):
    for_visitors(db, what="Flats")
    told = line("en-IN").says(f"tell me about the {asked}", wants={"other": 0.9})["say"]
    assert say("en-IN", "site_not_known") in told and "Flats" not in told and "Ramesh" not in told


def test_a_part_the_manager_left_empty_is_not_made_up(line, db):
    for_visitors(db, what="Flats")
    assert say("hi-IN", "site_not_known") in line().says("गेट कब खुलता है?", wants={"hours": 0.9})["say"]


@pytest.mark.parametrize("wants", [{"place": 0.5, "hours": 0.45}, {"place": 0.5, "other": 0.45}])
def test_of_two_questions_the_open_one_is_noted(line, db, wants):
    for_visitors(db, place="Lake road")
    call = line("en-IN")
    told = call.says("where is the site and when does the gate open?", wants=wants)
    assert told["status"] == "saved" and told["say"].startswith(f"Lake road. {call.line('question_noted')}")
    assert [(row.about, row.summary) for row in rows(db, Visit)] == [("question", "where is the site and when does the gate open?")]


def test_a_general_question_needs_no_note(line, db):
    for_visitors(db, what="Flats")
    assert line("en-IN").says("tell me about the site", wants={"general": 0.9})["say"].startswith("Flats. ")
    assert rows(db, Visit) == []


def test_a_delivery_with_a_question_gets_both(line, db):
    for_visitors(db, deliver="Stop at gate 2")
    told = line().says("मैं रेत लाया हूँ, कहाँ उतारूँ?", visit("रेत लाया", "सोनू"), visitor=0.95, wants={"deliver": 0.9})
    assert told["status"] == "confirm" and "[hi-IN] Stop at gate 2।" in told["say"] and "रेत लाया" in told["say"]


def test_a_question_while_the_visit_waits_for_a_yes(line, db):
    for_visitors(db, hours="Until 6")
    call = line()
    read = call.says("मैं रेत लाया हूँ", visit("रेत लाया", "सोनू"), visitor=0.95)
    told = call.says("गेट कब तक खुला है?", wants={"hours": 0.9})
    assert "Until 6" in told["say"] and told["draft_id"] == read["draft_id"]
    call.yes(told)
    assert len(rows(db, Visit)) == 1


def test_only_the_named_site_is_told_and_without_a_name_all_are(line, db):
    for_visitors(db, place="Lake road")
    db.add(Site(name="Peepal House", for_visitors={"place": "Hill road"}))
    db.commit()
    call = line("en-IN")
    assert call.says("where is the site?", wants={"place": 0.9})["say"].startswith("Neem Tower: Lake road. Peepal House: Hill road.")
    assert "Lake road" not in call.says("where is Peepal House please", wants={"place": 0.9})["say"]


def test_the_managers_own_words_are_read_if_they_cannot_be_translated(line, db, sarvam):
    for_visitors(db, place="Lake road")
    sarvam.fail_on = {"translate"}
    assert "Lake road" in line().says("साइट कहाँ है?", wants={"place": 0.9})["say"]


def test_a_translation_is_made_once(line, db, sarvam):
    for_visitors(db, place="Lake road")
    call = line()
    call.says("साइट कहाँ है?", wants={"place": 0.9})
    call.says("पता फिर से बोलो", wants={"place": 0.9})
    assert sarvam.calls.count("translate") == 1


@pytest.mark.parametrize("number", [1, 5, "1", 5.0])
def test_a_bare_number_is_no_mark_and_no_error(line, db, number):
    call = line()
    call.says("सीमेंट लाया हूँ", visit("सीमेंट लाया"), visitor=0.95)
    read = call.says(number, visit("सीमेंट लाया"))
    assert read["status"] == "confirm" and "नंबर" not in read["say"]
    call.yes(read)
    assert rows(db, Visit)[0].rating is None


@pytest.mark.parametrize(("given", "rating"), [(4, 4), ("पाँच", 5), ("नहीं", None)])
def test_only_feedback_is_asked_for_a_mark(line, db, given, rating):
    call = line()
    asked = call.says("काम बढ़िया है", visit("काम बढ़िया है", "सोनू", "feedback"), visitor=0.95)
    assert asked["say"] == call.line("visit_ask_rating")
    call.yes(call.says(given))
    assert rows(db, Visit)[0].rating == rating


def test_someone_looking_for_work_is_a_visitor(line, client, db):
    read = line().says("मुझे काम चाहिए, मेरा नाम सोनू है", visit("काम चाहिए", "सोनू", "work"), visitor=0.95)
    assert "काम चाहिए" in read["say"] and len(rows(db, Worker)) == 8


def test_the_agent_can_send_a_driver_to_the_wrong_tool(line, db):
    """The app tells a driver from a new worker by their words, whatever tool the agent picks."""
    call = line()
    told = call.use("identity", visit("सीमेंट लाया"), {"visitor": 0.95}, words="मैं नया हूँ, ड्राइवर हूँ, सीमेंट लाया", name="सोनू")
    assert told["status"] == "confirm" and "सोनू" in told["say"] and len(rows(db, Worker)) == 8


def test_only_a_name_is_asked_about_once(line, db):
    call = line()
    assert call.use("identity", name="सोनू")["say"] == call.line("ask_here_to_work", name="सोनू")
    assert call.use("identity", name="सोनू")["status"] == "identified"


def test_with_more_sites_a_new_worker_is_asked_for_the_site_once(line, db):
    db.add(Site(name="Peepal House"))
    db.commit()
    call = line()
    assert call.says("मैं नया हूँ, सोनू", person("सोनू"), starts=0.95)["say"] == call.line("ask_site")
    assert call.says("पता नहीं", person(), starts=0.1)["status"] == "identified"


def test_a_worker_without_the_id_goes_on_by_name(line, db):
    call = line()
    assert call.says("आज पूरा दिन काम किया", person(), worker=0.95)["say"] == call.line("ask_name")
    assert call.says("सोनू", person("सोनू"))["status"] == "identified"


def test_what_a_worker_told_is_kept_if_they_end_the_call(line, db):
    call = line()
    call.says("आज पूरा दिन काम किया", person())
    call.says("सोनू", person("सोनू"))
    assert call.line("noted") in call.says("बस")["say"]
    [review] = rows(db, Review)
    assert "आज पूरा दिन काम किया" in review.draft["fields"]["summary"]


@pytest.mark.parametrize("number", [5, "पाँच"])
def test_a_number_instead_of_the_yes_is_no_mark(line, db, number):
    call = line()
    read = call.says("रेत लाया, सोनू", visit("रेत लाया", "सोनू"), visitor=0.95)
    asked = call.says(number, visit("रेत लाया", "सोनू", rating=5))
    assert (asked["status"], asked["draft_id"]) == ("confirm", read["draft_id"])
    call.yes(asked)
    assert rows(db, Visit)[0].rating is None


def test_nobody_is_kept_in_a_circle(line, db):
    """Words that nobody understands: three different lines, and then they are with a person."""
    call = line()
    said = [call.says(words, person()) for words in ("अ आ इ", "क ख ग घ", "च छ ज झ")]
    assert [reply["status"] for reply in said] == ["ask", "message", "saved"]
    [review] = rows(db, Review)
    assert all(words in review.draft["fields"]["summary"] for words in ("अ आ इ", "क ख ग घ", "च छ ज झ"))
    assert call.use("request", finished=True)["status"] == "done"


def test_a_visit_without_the_last_yes_is_kept_for_a_look(line, db):
    call = line()
    call.says("सीमेंट लाया हूँ", visit("सीमेंट लाया"), visitor=0.95)
    end = call.use("request", finished=True)
    assert (end["status"], end["say"]) == ("done", f"{call.line('noted')} {call.line('goodbye', who='')}")
    assert [(row.summary, row.follow_up) for row in rows(db, Visit)] == [("सीमेंट लाया", True)]


def test_a_sentence_that_grows_is_one_visit(line, db):
    call = line()
    call.says("मैं सीमेंट", visit("सीमेंट"), visitor=0.95)
    read = call.says("मैं सीमेंट लाया हूँ, मेरा नाम सोनू है", visit("सीमेंट लाया", "सोनू"), visitor=0.95)
    call.yes(read)
    assert [row.said for row in rows(db, Visit)] == ["मैं सीमेंट लाया हूँ, मेरा नाम सोनू है"]


def test_what_was_told_goes_when_the_visit_is_deleted(line, client, db):
    call = line()
    call.yes(call.says("मैं सोनू, रेत लाया", visit("रेत लाया", "सोनू"), visitor=0.95))
    client.post("/visitors/1/delete")
    with Session(client.app.state.engine) as fresh:
        kept = fresh.exec(select(Call)).one()
    assert "सोनू" not in repr((kept.guest, kept.before, kept.draft, kept.noted))


def test_the_manager_writes_what_visitors_hear(client, db):
    given = {"what": "Flats", "place": " Lake road ", "hours": ""}
    page = client.post("/settings/visitors", data=given).text
    assert "What visitors may hear" in page and "Lake road" in page
    db.expire_all()
    assert db.get(Site, 1).for_visitors == {"what": "Flats", "place": "Lake road"}
    assert "Changed what visitors may hear" in client.get("/changes").text
    # Translated at once, so nobody waits for it in a call.
    assert {row.language for row in rows(db, Translation) if row.said == "Lake road"} == set(LANGUAGES) - {"en-IN"}
    assert client.post("/settings/visitors", data={"what": "x" * 400}).status_code == 422
    sign_in_as(client, SUPERVISOR)
    assert client.post("/settings/visitors", data=given).status_code == 403


def test_every_part_can_be_asked_for():
    assert set(visitor_info.FIELDS) <= set(visitor_info.WANTS["criteria"])
    assert visitor_info.wanted(0.9, {"nothing": 0.9, "place": 0.4}) == []
    assert visitor_info.wanted(0.9, {"place": 0.5, "hours": 0.4, "work": 0.1}) == ["place", "hours"]
    # The model always picks something, even when nobody asked.
    assert visitor_info.wanted(0.2, {"place": 0.9}) == []


def test_visitor_lines_are_told_apart_in_every_language():
    keys = ("visit_ask_name", "visit_ask_words", "visit_ask_rating", "no_id", "ask_here_to_work", "ask_site", "ask_name", "visitor_can", "visitor_private", "site_not_known", "question_noted")
    for code in LANGUAGES:
        assert len({ways(code, key)[0] for key in keys}) == len(keys)


def test_no_report_comes_from_a_visitor(line, db):
    call = line()
    call.yes(call.says("मैं सोनू, रेत लाया", visit("रेत लाया", "सोनू"), visitor=0.95))
    assert rows(db, Report) == rows(db, Review) == []


def test_an_older_database_opens_with_the_settings_page(tmp_path):
    file = tmp_path / "old.db"
    make_engine(f"sqlite:///{file}").dispose()
    with sqlite3.connect(file) as old:
        old.execute("ALTER TABLE site DROP COLUMN for_visitors")
        old.execute("INSERT INTO site (name, pay_day, worker_pins, break_minutes, keep_months, unknown_calls, line_number, feedback_code) VALUES ('Neem', 0, 0, 0, 0, 10, '', '')")
    with Session(make_engine(f"sqlite:///{file}")) as session:
        assert session.exec(select(Site)).one().for_visitors == {}
