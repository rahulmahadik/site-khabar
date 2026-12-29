"""What a visitor brought is read back in one natural sentence, and no amount and no thing gets lost on the way."""

import pytest

from app.amounts import amounts, brings_something, got_lost, numbers, things
from app.languages import LANGUAGES, say
from app.models import Visit
from app.topics import LATER
from tests.conftest import OTHER_PHONE
from tests.test_tools import rows

# "I came with twenty bags of cement", the sentence for them, the same without the amount, and without the thing.
TOLD = {
    "hi-IN": ("सोनू", "मैं बीस बोरी सीमेंट लाया हूँ", "आप बीस बोरी सीमेंट लाए हैं", "आप सीमेंट लाए हैं", "आप बीस बोरी लाए हैं"),
    "mr-IN": ("सोनू", "मी वीस गोण्या सिमेंट घेऊन आलो आहे", "तुम्ही वीस गोण्या सिमेंट आणलं आहे", "तुम्ही सिमेंट आणलं आहे", "तुम्ही वीस गोण्या आणल्या आहेत"),
    "en-IN": ("Sonu", "I brought twenty bags of cement", "you brought twenty bags of cement", "you brought cement", "you brought twenty bags"),
    "bn-IN": ("সোনু", "আমি বিশ বস্তা সিমেন্ট এনেছি", "আপনি বিশ বস্তা সিমেন্ট এনেছেন", "আপনি সিমেন্ট এনেছেন", "আপনি বিশ বস্তা এনেছেন"),
    "od-IN": ("ସୋନୁ", "ମୁଁ କୋଡ଼ିଏ ବସ୍ତା ସିମେଣ୍ଟ ଆଣିଛି", "ଆପଣ କୋଡ଼ିଏ ବସ୍ତା ସିମେଣ୍ଟ ଆଣିଛନ୍ତି", "ଆପଣ ସିମେଣ୍ଟ ଆଣିଛନ୍ତି", "ଆପଣ କୋଡ଼ିଏ ବସ୍ତା ଆଣିଛନ୍ତି"),
    "ta-IN": ("சோனு", "நான் இருபது மூட்டை சிமெண்ட் கொண்டு வந்தேன்", "நீங்கள் இருபது மூட்டை சிமெண்ட் கொண்டு வந்தீர்கள்", "நீங்கள் சிமெண்ட் கொண்டு வந்தீர்கள்", "நீங்கள் இருபது மூட்டை கொண்டு வந்தீர்கள்"),
    "te-IN": ("సోను", "నేను ఇరవై బస్తాల సిమెంట్ తెచ్చాను", "మీరు ఇరవై బస్తాల సిమెంట్ తెచ్చారు", "మీరు సిమెంట్ తెచ్చారు", "మీరు ఇరవై బస్తాలు తెచ్చారు"),
    "kn-IN": ("ಸೋನು", "ನಾನು ಇಪ್ಪತ್ತು ಚೀಲ ಸಿಮೆಂಟ್ ತಂದಿದ್ದೇನೆ", "ನೀವು ಇಪ್ಪತ್ತು ಚೀಲ ಸಿಮೆಂಟ್ ತಂದಿದ್ದೀರಿ", "ನೀವು ಸಿಮೆಂಟ್ ತಂದಿದ್ದೀರಿ", "ನೀವು ಇಪ್ಪತ್ತು ಚೀಲ ತಂದಿದ್ದೀರಿ"),
    "pa-IN": ("ਸੋਨੂ", "ਮੈਂ ਵੀਹ ਬੋਰੀਆਂ ਸੀਮਿੰਟ ਲਿਆਇਆ ਹਾਂ", "ਤੁਸੀਂ ਵੀਹ ਬੋਰੀਆਂ ਸੀਮਿੰਟ ਲਿਆਏ ਹੋ", "ਤੁਸੀਂ ਸੀਮਿੰਟ ਲਿਆਏ ਹੋ", "ਤੁਸੀਂ ਵੀਹ ਬੋਰੀਆਂ ਲਿਆਏ ਹੋ"),
    "gu-IN": ("સોનુ", "હું વીસ થેલી સિમેન્ટ લાવ્યો છું", "તમે વીસ થેલી સિમેન્ટ લાવ્યા છો", "તમે સિમેન્ટ લાવ્યા છો", "તમે વીસ થેલી લાવ્યા છો"),
    "ml-IN": ("സോനു", "ഞാൻ ഇരുപത് ചാക്ക് സിമന്റ് കൊണ്ടുവന്നു", "നിങ്ങൾ ഇരുപത് ചാക്ക് സിമന്റ് കൊണ്ടുവന്നു", "നിങ്ങൾ സിമന്റ് കൊണ്ടുവന്നു", "നിങ്ങൾ ഇരുപത് ചാക്ക് കൊണ്ടുവന്നു"),
}


@pytest.fixture
def brings(tool, sarvam):
    def use(code, said, summary, read_back, **more):
        record = {"name": TOLD[code][0], "name_en": "Sonu", "site": "", "about": "delivery", "rating": 0, "summary": summary, "summary_en": "Brought it"}
        sarvam.script, sarvam.records = {"visitor": 0.95, "asks": 0.1}, [record | {"read_back": read_back} | more]
        return tool("request", phone=OTHER_PHONE, interaction="v", language_name=LANGUAGES[code]["name"], words=said)

    return use


def test_every_language_is_here():
    assert set(TOLD) == set(LANGUAGES)


@pytest.mark.parametrize("code", TOLD)
def test_one_natural_sentence_with_the_name_the_amount_and_the_thing(brings, code):
    name, said, told, *_ = TOLD[code]
    reply = brings(code, said, told, told)
    assert reply["status"] == "confirm"
    assert reply["say"] == say(code, "confirm_visit", name=name, words=told, rating="")
    assert ":" not in reply["say"] and amounts(reply["say"]) == {20} and things(reply["say"]) == {"cement"}


@pytest.mark.parametrize("code", TOLD)
@pytest.mark.parametrize("lost", [3, 4])
def test_what_the_model_loses_comes_back_in_their_own_words(brings, tool, db, code, lost):
    name, said, _, *_ = TOLD[code]
    short = TOLD[code][lost]
    reply = brings(code, said, short, short)
    assert reply["say"] == say(code, "confirm_visit_words", name=name, words=said, rating="")
    tool("confirm", phone=OTHER_PHONE, interaction="v", draft_id=reply["draft_id"], answer="yes")
    [visit] = rows(db, Visit)
    # The English was made from the short sentence, so it is emptied and made again when somebody reads it.
    assert said in visit.summary and visit.summary_en == ""


@pytest.mark.parametrize("code", TOLD)
def test_a_number_as_a_word_and_in_digits_is_the_same(code):
    _, said, told, *_ = TOLD[code]
    word = next(word for word in told.split() if amounts(word))
    assert not got_lost([said], told.replace(word, "20"))
    assert got_lost([said], told.replace(word, "30"))


def test_a_mark_is_no_lost_amount(brings):
    reply = brings("en-IN", "I brought twenty bags of cement, I give four out of five", "you brought twenty bags of cement", "You brought twenty bags of cement", rating=4)
    assert reply["say"] == "Sonu, you brought twenty bags of cement. 4 out of five. Is that right?"


def test_after_a_correction_only_the_new_amount_has_to_stay():
    said = ["I brought twenty bags of cement", f"{LATER}not twenty, thirty"]
    assert not got_lost(said, "you brought thirty bags of cement")
    assert got_lost(said, "you brought bags of cement") and got_lost(said, "you brought thirty bags")


@pytest.mark.parametrize(
    ("words", "found"),
    [
        ("two hundred fifty bricks", [250]), ("twenty five bags", [25]), ("दो सौ ईंटें", [200]), ("दो हज़ार पाँच सौ ईंट", [2500]),
        ("two or three", [2, 3]), ("ஐம்பது மூட்டை", [50]), ("20 bags and 5 pipes", [20, 5]), ("no number", []),
    ],
)
def test_numbers_are_put_together(words, found):
    assert numbers(words) == found


def test_a_phone_number_and_a_plain_one_are_no_amounts():
    assert amounts("call nine eight seven six five") == amounts("one truck") == amounts("0000000001") == set()


@pytest.mark.parametrize("code", TOLD)
def test_who_brings_something_is_a_visitor_also_when_the_model_is_not_sure(tool, sarvam, code):
    name, said, told, *_ = TOLD[code]
    sarvam.script = {"visitor": 0.4, "asks": 0.1}
    sarvam.records = [{"name": name, "name_en": "Sonu", "site": "", "about": "delivery", "rating": 0, "summary": told, "summary_en": "", "read_back": told}]
    reply = tool("request", phone=OTHER_PHONE, interaction="v", language_name=LANGUAGES[code]["name"], words=said)
    assert reply["status"] == "confirm" and told in reply["say"]


def test_a_worker_who_needs_cement_brings_nothing():
    assert not brings_something("सीमेंट खत्म हो गया, बीस बोरी चाहिए") and not brings_something("we need twenty bags of cement")
