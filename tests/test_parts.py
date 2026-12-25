import pytest

from app.languages import LANGUAGES
from app.models import Alert, Attendance, Report
from app.parts import NOT_CLEAR, SMALL_TALK, PartShape, PartsShape, split, without_repeats
from app.sarvam import SarvamUnavailable
from tests.test_worker_line import ADVANCE, HALF, TOOLS, rows

HALF_DAY, LADDER = "आज आधा दिन काम किया", "दूसरी मंज़िल की सीढ़ी टूटी हुई है"
BROKEN = {"summary": LADDER, "summary_en": "The ladder on the second floor is broken"}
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
    reply = phone.speak(", और ".join(order), BROKEN, parts=parts, **SAFETY_AND_WORK)
    assert "ख़तरे से दूर" in reply and f"आपने बताया: {LADDER}" in reply
    assert [alert.said for alert in rows(db, Alert)] == [LADDER]

    reply = phone.yes_then(HALF)
    assert "आज की हाज़िरी: आधा दिन" in reply and f"आपने बताया: {LADDER}" not in reply
    assert texts(db) == [LADDER] and rows(db, Attendance) == []

    assert "और कुछ बताना है" in phone.yes()
    assert [row.half_days for row in rows(db, Attendance)] == [1]
    assert texts(db) == [LADDER] and len(rows(db, Alert)) == 1


@pytest.mark.parametrize("language", LANGUAGES)
def test_two_things_at_once_in_every_language(call, db, sarvam, language):
    half_day, ladder = BOTH[language]
    phone = call()
    summary = {"summary": ladder, "summary_en": BROKEN["summary_en"]}
    parts = [("attendance", half_day), ("safety", ladder)]
    phone.speak(f"{half_day}, {ladder}", summary, parts=parts, language=language, **SAFETY_AND_WORK)
    assert [alert.said for alert in rows(db, Alert)] == [ladder]
    phone.yes_then(HALF, language=language)
    assert sarvam.said_to_extract == half_day
    phone.yes(language=language)
    assert texts(db) == [ladder]
    assert [row.half_days for row in rows(db, Attendance)] == [1]


def test_three_things_at_once(call, db):
    money = "दो हज़ार एडवांस चाहिए"
    parts = [("attendance", HALF_DAY), ("safety", LADDER), ("advance", money)]
    phone = call()
    phone.speak(f"{HALF_DAY}, {LADDER}, {money}", BROKEN, parts=parts, advance=0.9, **SAFETY_AND_WORK)
    assert "आधा दिन" in phone.yes_then(HALF)
    assert "2000 रुपये" in phone.yes_then(ADVANCE)
    phone.yes()
    assert {report.topic: report.said for report in rows(db, Report)} == {"safety": LADDER, "advance": money}
    assert len(rows(db, Attendance)) == 1


def test_two_dangers_are_two_reports_and_one_alert(call, db):
    wire = "नीचे तार खुला है"
    phone = call()
    reply = phone.speak(f"{LADDER} और {wire}", BROKEN, parts=[("safety", LADDER), ("safety", wire)], safety=0.95)
    assert LADDER in reply and wire not in reply.partition("आपने बताया")[2].partition("।")[0]
    assert wire in phone.yes_then({"summary": wire, "summary_en": "A wire is open below"})
    phone.yes()
    assert texts(db) == [LADDER, wire]
    assert [alert.said for alert in rows(db, Alert)] == [f"{LADDER}, {wire}"]


def test_two_items_of_the_same_topic_are_two_reports(call, db):
    phone = call()
    helmets, drill = "दो हेलमेट चाहिए", "ड्रिल मशीन ख़राब है"
    phone.speak(f"{helmets} और {drill}", TOOLS, parts=[("tools", helmets), ("tools", drill)], tools=0.95)
    assert drill in phone.yes_then({"summary": drill, "summary_en": "The drill is broken", "item": "Drill", "name_said": "ड्रिल", "count": 1})
    phone.yes()
    assert texts(db) == [helmets, drill] and rows(db, Alert) == []


def test_a_danger_heard_in_the_whole_sentence_is_kept_as_one(call, db):
    phone = call()
    dangers = {HALF_DAY: 0.0, LADDER: 0.9}
    parts = [("attendance", HALF_DAY), ("work_update", LADDER)]
    reply = phone.speak(f"{HALF_DAY}, {LADDER}", BROKEN, parts=parts, danger=0.95, dangers=dangers, attendance=0.9)
    assert "ख़तरे से दूर" in reply and LADDER in reply
    assert [alert.said for alert in rows(db, Alert)] == [LADDER]


def test_words_that_fit_nothing_are_asked_about_at_the_end(call, db):
    phone = call()
    odd = "वो नीले वाले का क्या हुआ"
    phone.speak(f"{HALF_DAY}, {odd}", HALF, parts=[("attendance", HALF_DAY)], attendance=0.95)
    reply = phone.yes()
    assert odd in reply and "फिर से" in reply
    assert "आपने बताया" in phone.speak("दो हेलमेट चाहिए", TOOLS, topic="tools")
    assert len(rows(db, Attendance)) == 1


def test_a_failed_split_offers_one_report_of_a_problem_and_keeps_the_rest(call, db, sarvam):
    phone = call()
    sarvam.fail_on = {"split"}
    phone.speak(f"{HALF_DAY}, {LADDER}", BROKEN, **SAFETY_AND_WORK)
    assert "आज की हाज़िरी: आधा दिन" in phone.yes_then(HALF)
    assert "और कुछ बताना है" in phone.yes()
    assert len(rows(db, Report)) == len(rows(db, Attendance)) == 1


def test_a_yes_with_something_new_keeps_both(call, db):
    phone = call()
    phone.speak("आधा दिन", HALF, topic="attendance")
    more = "मुझे दो हज़ार एडवांस चाहिए"
    parts = [("attendance", "आधा दिन"), ("advance", more)]
    assert "2000 रुपये" in phone.speak(f"हाँ आधा दिन और {more}", ADVANCE, answer={"yes": 0.97}, parts=parts)
    phone.yes()
    assert len(rows(db, Attendance)) == 1 and texts(db) == [more]


def test_the_danger_is_read_back_before_asking_who_the_rest_is_about(call, db):
    phone = call()
    theirs = "सुरेश ने आधा दिन काम किया"
    said = f"{LADDER}, {theirs}"
    nobody = {"name": "", "name_en": "", "site": "", "employee_id": ""}
    parts = [("safety", LADDER), ("attendance", theirs, True)]
    reply = phone.speak(said, nobody, BROKEN, parts=parts, safety=0.95, attendance=0.9, for_other=0.9)
    assert f"आपने बताया: {LADDER}" in reply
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
    phone.speak(f"{cement}, {full_day} और {LADDER}", BROKEN, parts=parts, material=0.9, **SAFETY_AND_WORK)
    reply = phone.yes_then(material)
    assert "सामान की माँग: सीमेंट।" in reply and "सामान की माँग: Cement" not in reply
    reply = phone.yes_then({**HALF, "part": "full"})
    assert reply.count("आज की हाज़िरी पहले से दर्ज है: पूरा दिन, ओवरटाइम नहीं।") == 1
    assert [report.item for report in rows(db, Report) if report.topic == "material"] == ["Cement"]


def test_a_clearly_heard_topic_without_a_part_is_still_read_back(call, db, sarvam):
    phone = call()
    said = f"{HALF_DAY} और {LADDER}"
    phone.speak(said, BROKEN, parts=[("safety", said)], safety=0.95, attendance=0.94)
    assert sarvam.calls.count("split") == 2
    assert "आज की हाज़िरी: आधा दिन" in phone.yes_then(HALF)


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
