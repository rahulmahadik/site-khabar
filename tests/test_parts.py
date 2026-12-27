import pytest

from app.languages import LANGUAGES
from app.models import Alert, Attendance, Report
from app.own_records import as_sentence
from app.parts import NOT_CLEAR, SMALL_TALK, PartShape, PartsShape, split, without_repeats
from app.sarvam import SarvamUnavailable
from tests.test_worker_line import ADVANCE, HALF, TOOLS, rows

HALF_DAY, LADDER = "आज आधा दिन काम किया", "दूसरी मंज़िल की सीढ़ी टूटी हुई है"
SAFETY_AND_WORK = {"danger": 0.5, "safety": 0.95, "tools": 0.95, "work_update": 0.93, "attendance": 0.77}
# Half a day of work, and a broken ladder.
BOTH = {
    "en-IN": ("I worked half a day today", "the ladder on the second floor is broken"),
    "hi-IN": (HALF_DAY, LADDER),
    "bn-IN": ("আজ আধা দিন কাজ করেছি", "দোতলার মই ভাঙা"),
    "gu-IN": ("આજે અડધો દિવસ કામ કર્યું", "બીજા માળની સીડી તૂટેલી છે"),
    "kn-IN": ("ಇಂದು ಅರ್ಧ ದಿನ ಕೆಲಸ ಮಾಡಿದೆ", "ಎರಡನೇ ಮಹಡಿಯ ಏಣಿ ಮುರಿದಿದೆ"),
    "ml-IN": ("ഇന്ന് പകുതി ദിവസം ജോലി ചെയ്തു", "രണ്ടാം നിലയിലെ ഏണി പൊട്ടിയിരിക്കുന്നു"),
    "mr-IN": ("आज अर्धा दिवस काम केलं", "दुसऱ्या मजल्याची शिडी तुटली आहे"),
    "od-IN": ("ଆଜି ଅଧା ଦିନ କାମ କଲି", "ଦ୍ୱିତୀୟ ମହଲାର ସିଡ଼ି ଭାଙ୍ଗିଛି"),
    "pa-IN": ("ਅੱਜ ਅੱਧਾ ਦਿਨ ਕੰਮ ਕੀਤਾ", "ਦੂਜੀ ਮੰਜ਼ਿਲ ਦੀ ਪੌੜੀ ਟੁੱਟੀ ਹੋਈ ਹੈ"),
    "ta-IN": ("இன்று அரை நாள் வேலை செய்தேன்", "இரண்டாம் மாடி ஏணி உடைந்திருக்கிறது"),
    "te-IN": ("ఈ రోజు సగం రోజు పని చేశాను", "రెండో అంతస్తు నిచ్చెన విరిగిపోయింది"),
}


def texts(db):
    return [report.said for report in rows(db, Report)]


@pytest.mark.parametrize("order", [(HALF_DAY, LADDER), (LADDER, HALF_DAY)])
def test_danger_comes_first_and_each_report_has_only_its_own_words(call, db, order):
    phone = call()
    parts = [("attendance" if words == HALF_DAY else "safety", words) for words in order]
    reply = phone.speak(", और ".join(order), parts=parts, **SAFETY_AND_WORK)
    assert f"{LADDER}। अभी मैनेजर को अलर्ट भेज दूँ?" in reply
    assert [alert.said for alert in rows(db, Alert)] == [LADDER]

    reply = phone.yes(HALF)
    assert "लिख लिया: आज आधा दिन" in reply
    assert texts(db) == [LADDER] and rows(db, Attendance) == []

    phone.yes()
    assert [row.half_days for row in rows(db, Attendance)] == [1]
    assert texts(db) == [LADDER] and len(rows(db, Alert)) == 1


@pytest.mark.parametrize("language", LANGUAGES)
def test_two_things_at_once_in_every_language(call, db, sarvam, language):
    half_day, ladder = BOTH[language]
    phone = call()
    parts = [("attendance", half_day), ("safety", ladder)]
    phone.speak(f"{half_day}, {ladder}", parts=parts, language=language, **SAFETY_AND_WORK)
    ladder = as_sentence(ladder)
    assert [alert.said for alert in rows(db, Alert)] == [ladder]
    phone.yes(HALF, language=language)
    assert sarvam.said_to_extract == half_day
    phone.yes(language=language)
    assert texts(db) == [ladder]
    assert [row.half_days for row in rows(db, Attendance)] == [1]


def test_three_things_at_once(call, db):
    money = "दो हज़ार एडवांस चाहिए"
    parts = [("attendance", HALF_DAY), ("safety", LADDER), ("advance", money)]
    phone = call()
    phone.speak(f"{HALF_DAY}, {LADDER}, {money}", parts=parts, advance=0.9, **SAFETY_AND_WORK)
    reply = phone.yes(HALF, ADVANCE)
    assert "आधा दिन" in reply and "2000 रुपये" in reply
    phone.yes()
    assert {report.topic: report.said for report in rows(db, Report)} == {"safety": LADDER, "advance": money}
    assert len(rows(db, Attendance)) == 1


def test_two_dangers_in_one_sentence_are_one_question(call, db):
    wire = "नीचे तार खुला है"
    phone = call()
    reply = phone.speak(f"{LADDER} और {wire}", parts=[("safety", LADDER), ("safety", wire)], safety=0.95)
    assert f"{LADDER}, {wire}। अभी मैनेजर को अलर्ट भेज दूँ?" in reply
    phone.yes()
    assert texts(db) == [alert.said for alert in rows(db, Alert)] == [f"{LADDER}, {wire}"]


def test_two_items_of_the_same_topic_are_read_back_together_and_saved_as_two(call, db):
    phone = call()
    helmets, drill = "दो हेलमेट चाहिए", "ड्रिल मशीन ख़राब है"
    broken = {"summary": drill, "summary_en": "The drill is broken", "item": "Drill", "name_said": "ड्रिल", "count": 1}
    both = {"items": [TOOLS, broken]}
    reply = phone.speak(f"{helmets} और {drill}", both, parts=[("tools", helmets), ("tools", drill)], tools=0.95)
    assert helmets in reply and drill in reply
    phone.yes()
    assert [report.item for report in rows(db, Report)] == ["Helmet", "Drill"] and rows(db, Alert) == []


def test_a_danger_that_the_split_calls_work_is_still_asked_about(call, db):
    phone = call()
    parts = [("attendance", HALF_DAY), ("work_update", LADDER)]
    reply = phone.speak(f"{HALF_DAY}, {LADDER}", parts=parts, danger=0.95, attendance=0.9)
    assert f"{LADDER}। अभी मैनेजर को अलर्ट भेज दूँ?" in reply
    assert len(rows(db, Alert)) == 1


def test_words_that_fit_nothing_are_asked_about_at_the_end(call, db):
    phone = call()
    odd = "वो नीले वाले का क्या हुआ"
    reply = phone.speak(f"{HALF_DAY}, {odd}", HALF, parts=[("attendance", HALF_DAY)], attendance=0.95)
    assert "आज आधा दिन" in reply and odd in reply and "फिर से" in reply
    assert "दो हेलमेट चाहिए" in phone.speak("दो हेलमेट चाहिए", TOOLS, topic="tools")
    phone.yes()
    assert len(rows(db, Attendance)) == len(rows(db, Report)) == 1


def test_a_failed_split_asks_about_the_danger_and_keeps_the_rest(call, db, sarvam):
    phone = call()
    sarvam.fail_on = {"split"}
    phone.speak(f"{HALF_DAY}, {LADDER}", **SAFETY_AND_WORK)
    assert "आज आधा दिन" in phone.yes(HALF)
    phone.yes()
    assert len(rows(db, Report)) == len(rows(db, Attendance)) == 1


def test_a_yes_with_something_new_keeps_both(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    phone.that_is_all()
    more = "मुझे दो हज़ार एडवांस चाहिए"
    reply = phone.speak(f"हाँ, और {more}", ADVANCE, answer={"yes": 0.97}, advance=0.95, parts=[("advance", more)])
    assert "2000 रुपये" in reply and len(rows(db, Attendance)) == 1
    phone.yes()
    assert texts(db) == [more]


def test_the_danger_is_asked_about_before_who_the_rest_is_about(call, db):
    phone = call()
    theirs = "सुरेश ने आधा दिन काम किया"
    said = f"{LADDER}, {theirs}"
    nobody = {"name": "", "name_en": "", "site": "", "employee_id": ""}
    parts = [("safety", LADDER), ("attendance", theirs, True)]
    reply = phone.speak(said, nobody, parts=parts, safety=0.95, attendance=0.9, for_other=0.9)
    assert f"{LADDER}। अभी मैनेजर को अलर्ट भेज दूँ?" in reply
    assert "आईडी" in phone.yes()
    assert texts(db) == [LADDER] and rows(db, Attendance) == []


class Model:
    def __init__(self, *parts):
        self.parts = parts

    def extract(self, instructions, said, shape):
        if not self.parts:
            raise SarvamUnavailable("chat")
        return PartsShape(things=len(self.parts), parts=[{"topic": topic, "words": words, "for_other": False} for topic, words in self.parts])


def test_a_split_is_used_only_with_words_that_were_said():
    said = f"नमस्ते, {HALF_DAY}, और {LADDER}।"
    assert split(Model(), said) is None
    assert split(Model(("safety", "तीसरी मंज़िल पर आग लगी है")), said) is None
    repeated = Model((SMALL_TALK, "नमस्ते"), ("attendance", HALF_DAY), ("safety", LADDER), ("work_update", LADDER))
    assert [(part.topic, part.words) for part in split(repeated, said)] == [("attendance", HALF_DAY), ("safety", LADDER)]
    whole = Model(("safety", said), ("attendance", HALF_DAY))
    assert [(part.topic, HALF_DAY in part.words, LADDER in part.words) for part in split(whole, said)] == [
        ("safety", False, True), ("attendance", True, False)
    ]
    dropped = split(Model(("attendance", HALF_DAY)), said)
    assert [part.topic for part in dropped] == ["attendance", NOT_CLEAR]


def test_a_full_day_that_is_already_recorded_is_told_and_not_passed_over(call, db):
    phone = call()
    phone.speak("आज पूरा दिन काम किया", {**HALF, "part": "full"}, topic="attendance")
    phone.yes()
    material = {
        "material": "Cement", "name_said": "सीमेंट", "quantity": 0, "unit": "", "unit_said": "",
        "summary": "सीमेंट ख़त्म हो गया है", "summary_en": "Cement has run out",
    }
    cement, full_day = "सीमेंट ख़त्म हो गया है", "आज पूरा दिन काम किया"
    parts = [("material", cement), ("attendance", full_day), ("safety", LADDER)]
    phone.speak(f"{cement}, {full_day} और {LADDER}", parts=parts, material=0.9, **SAFETY_AND_WORK)
    reply = phone.yes(material, {**HALF, "part": "full"})
    assert "लिख लिया: सीमेंट।" in reply
    assert reply.count("आज की हाज़िरी पहले से दर्ज है: पूरा दिन, ओवरटाइम नहीं।") == 1
    phone.yes()
    assert [report.item for report in rows(db, Report) if report.topic == "material"] == ["Cement"]


def test_a_clearly_heard_topic_without_a_part_is_still_noted(call, db, sarvam):
    phone = call()
    said = f"{HALF_DAY} और {LADDER}"
    phone.speak(said, parts=[("safety", said)], safety=0.95, attendance=0.94)
    assert sarvam.calls.count("split") == 2
    assert "आज आधा दिन" in phone.yes(HALF)


def test_the_fuller_of_two_splits_counts():
    said = f"{HALF_DAY} और {LADDER}"

    class Hasty(Model):
        def extract(self, *asked):
            self.parts, self.later = self.later, self.parts
            return super().extract(*asked)

    model = Hasty(("attendance", HALF_DAY), ("safety", LADDER))
    model.later = [("safety", said)]
    assert [part.topic for part in split(model, said, ["safety", "attendance"])] == ["attendance", "safety"]


def test_what_to_cancel_stays_with_the_word_cancel():
    parts = [PartShape(words=words, topic=topic, for_other=False) for topic, words in
             [("advance", "एडवांस"), ("cancel", "एडवांस रद्द कर दो"), ("leave", "कल छुट्टी चाहिए")]]
    assert [(part.topic, part.words) for part in without_repeats(parts)] == [
        ("cancel", "एडवांस रद्द कर दो"), ("leave", "कल छुट्टी चाहिए"),
    ]
