"""Workers take one thing back, or only say that something is wrong. They mix their language with English words.
The model in these tests always reads the wrong thing, so that plain code has to find out by itself."""

import tomllib
from pathlib import Path

import pytest

from app import putting_right
from app.languages import LANGUAGES, say, ways
from app.meaning import Meaning
from app.models import Call
from app.overtime import NO_MORE, last_told
from app.samples import to_say
from tests.test_plain_talk import speaks
from tests.test_tools import rows

SENTENCES = tomllib.loads((Path(__file__).parent / "putting_right.toml").read_text("utf-8"))
HI = "hi-IN"
NOTHING = {"day": "not_said", "part": "not_said", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
TWO_HOURS = NOTHING | {"day": "today", "part": "full", "overtime_said": True, "overtime_hours": 2}
NOTES = {
    "day": ("attendance", {"day": "today", "part": "full", "overtime_said": True, "overtime_hours": 2}),
    "half": ("attendance", {"day": "today", "part": "half", "overtime_said": True, "overtime_hours": 2}),
    "advance": ("advance", {"amount_rupees": 2000}),
    "leave": ("leave", {"first_day": "tomorrow", "last_day": "tomorrow"}),
    "helmets": ("equipment", {"item": "Helmet", "count": 2, "summary": "2 helmets", "summary_en": "Two helmets are needed"}),
}
DAY = {"attendance": (2, 120)}
NO_OVERTIME = {"attendance": (2, 0)}


def noted(db):
    found = {}
    for note in rows(db, Call)[-1].noted:
        fields = note["fields"]
        found[note["topic"]] = (fields["half_days"], fields["overtime_minutes"]) if note["topic"] == "attendance" else fields.get("amount_rupees", True)
    return found


@pytest.fixture
def hear(tool, tell, db):
    """Notes what stands before the plus signs, and then hears the words."""
    def use(before, words, *records, language=HI, at_end=False, **script):
        speaks(db, language)
        for name in before.split("+") if before else []:
            tool(NOTES[name][0], **NOTES[name][1])
        if at_end:
            tool("request", finished=True)
        return tell(words, *(records or [TWO_HOURS] * 4), **({"attendance": 0.95, "does": {"changes": 0.95}} | script))

    return use


def in_every_language(*kinds):
    return pytest.mark.parametrize(("language", "words"), [(language, words) for kind in kinds for language, words in SENTENCES[kind].items()])


def test_every_language_has_every_kind_of_sentence():
    assert all(set(sentences) == set(LANGUAGES) for sentences in SENTENCES.values())


@in_every_language("loan_first", "loan_last", "own")
def test_the_overtime_goes_and_the_day_stays(hear, db, language, words):
    reply = hear("day+advance", words, language=language)
    assert noted(db) == NO_OVERTIME | {"advance": 2000}
    assert reply["status"] == "done" and say(language, "full") in reply["say"]
    assert not any(line in reply["say"] for line in ways(language, "bad_overtime"))


@in_every_language("same_breath")
def test_the_last_words_of_a_sentence_count(hear, db, language, words):
    hear("", words, language=language)
    assert noted(db) == NO_OVERTIME


@in_every_language("other_hours")
def test_the_last_number_counts(hear, db, language, words):
    hear("", words, language=language)
    assert noted(db) == {"attendance": (2, 180)}


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("at_end", [True, False])
def test_only_wrong_is_asked_about_and_never_read_back(hear, tell, db, language, at_end):
    """Each time in other words, and nothing is saved or lost."""
    first, second = (SENTENCES[kind][language] for kind in ("wrong", "wrong2"))
    asked = [hear("day", first, language=language, at_end=at_end)["say"]]
    assert asked[0] == say(language, "which_to_change", things=say(language, "or").join([say(language, "the_day"), say(language, "the_overtime")]))
    asked.append(tell(second)["say"])
    assert len(set(asked)) == 2 and noted(db) == DAY


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_answers_to_tap_fit_the_question(hear, tell, db, language):
    """In the demo, with the English line below each question."""
    def shown(question):
        assert language == "en-IN" or Meaning(language, "en-IN").of(question)
        db.expire_all()
        return dict(to_say(rows(db, Call)[-1]))

    asked = hear("day", SENTENCES["wrong"][language], language=language, at_end=True)["say"]
    ready = shown(asked)
    assert ready == {"The day": say(language, "the_day"), "The overtime": say(language, "the_overtime")}
    assert list(shown(tell(ready["The overtime"])["say"])) == ["Yes", "No"]
    asked = hear("day", SENTENCES["wrong"][language], language=language, at_end=True)["say"]
    assert shown(tell(shown(asked)["The day"])["say"]) == {"Full day": say(language, "full"), "Half day": say(language, "half")}


@pytest.mark.parametrize("words", ["day", "the day please", "दिन", "वो दिन"])
def test_the_short_name_of_the_day_is_an_answer(hear, tell, words):
    language = "en-IN" if words.isascii() else HI
    hear("day", SENTENCES["wrong"][language], language=language, at_end=True)
    assert tell(words)["say"] in ways(language, "ask_part")


def test_no_capital_letter_inside_a_sentence(hear, tell):
    told = hear("day+advance", "make the advance 3000", {"amount_rupees": 3000, "summary": "", "summary_en": ""}, language="en-IN", advance=0.95, attendance=0.01)["say"]
    assert ", now it is an advance of 3000 rupees." in told
    assert Meaning("en-IN", HI).of(told)


@in_every_language("advance")
def test_the_advance_goes_and_nothing_else(hear, db, language, words):
    hear("day+advance", words, language=language)
    assert noted(db) == DAY


@in_every_language("leave")
def test_a_leave_that_is_cancelled_is_no_day_that_is_cancelled(hear, db, language, words):
    hear("day+leave", words, language=language, leave=0.95)
    assert noted(db) == DAY


@in_every_language("helmets")
def test_the_helmets_go_and_nothing_else(hear, db, language, words):
    hear("day+helmets", words, language=language)
    assert noted(db) == DAY


@in_every_language("keep")
def test_do_not_cancel_takes_nothing_out(hear, db, language, words):
    hear("day", words, NOTHING | {"overtime_said": True}, language=language, does={"removes": 0.95}, cancel=0.95)
    assert noted(db) == DAY


@in_every_language("whole_day")
def test_the_whole_day_goes_and_the_advance_stays(hear, db, language, words):
    hear("day+advance", words, language=language)
    assert noted(db) == {"advance": 2000}


# In the middle of a call

def test_a_call_with_many_corrections(tool, tell, db):
    """Two languages, and the overtime is told and taken back again and again."""
    speaks(db, "mr-IN")
    script = {"attendance": 0.95, "does": {"changes": 0.95}}
    told = [
        ("आज दिवसभर काम केलं, दोन तास ओव्हरटाइम", (2, 120)),
        ("तो ओव्हरटाइम कॅन्सल कर ना", (2, 0)),
        ("अरे थांब, ओव्हरटाइम दोन तास होता", (2, 120)),
        ("डिलीट करा ओव्हर टाइम", (2, 0)),
        ("आज फुल डे था, दो घंटे ओवर टाइम, अरे ना ना, ओवर टाइम नहीं था", (2, 0)),
    ]
    said = []
    for words, day in told:
        said.append(tell(words, *[TWO_HOURS] * 4, **script)["say"])
        assert noted(db) == {"attendance": day}, words
    said.append(tell("ये रॉन्ग है", *[TWO_HOURS] * 4, **script)["say"])
    assert "बदल" in said[-1] and noted(db) == NO_OVERTIME
    assert not any(line in reply for reply in said for line in [*ways("mr-IN", "bad_overtime"), *ways(HI, "bad_overtime")])


# Told, taken out in two ways, told again and taken back in the same breath, and then only that something is wrong.
TAKEN_BACK = {
    "mr-IN": ("आज पूर्ण दिवस काम केलंय. दोन तास ओव्हरटाईम.", "नाही, कॅन्सल ओव्हरटाईम.", "कॅन्सल करा ओव्हरटाईम.", "आज पूरा दिन काम किया। दो घंटा ओवर टाइम। नहीं, ओवर टाइम नहीं।", "नहीं, रॉन्ग।"),
    "hi-IN": ("आज पूरा दिन काम किया। दो घंटे ओवरटाइम।", "नहीं, कैंसल ओवरटाइम।", "कैंसल करो ओवर टाइम।", "आज पूरा दिन काम किया, दो घंटे ओवरटाइम, नहीं, ओवरटाइम नहीं।", "नहीं, गलत।"),
    "en-IN": ("I worked the full day today. Two hours of overtime.", "No, cancel overtime.", "Cancel the overtime.", "I worked the full day today. Two hours overtime. No, no overtime.", "No, wrong."),
    "ta-IN": ("இன்னைக்கு முழு நாள் வேலை செஞ்சேன். ரெண்டு மணி நேரம் ஓவர்டைம்.", "இல்ல, கேன்சல் ஓவர்டைம்.", "கேன்சல் பண்ணுங்க ஓவர்டைம்.", "இன்னைக்கு முழு நாள் வேலை செஞ்சேன். ரெண்டு மணி நேரம் ஓவர்டைம். இல்ல, ஓவர்டைம் இல்ல.", "இல்ல, தப்பு."),
    "bn-IN": ("আজ পুরো দিন কাজ করেছি। দুই ঘণ্টা ওভারটাইম।", "না, ক্যান্সেল ওভারটাইম।", "ক্যান্সেল করুন ওভারটাইম।", "আজ পুরো দিন কাজ করেছি। দুই ঘণ্টা ওভারটাইম। না, ওভারটাইম না।", "না, ভুল।"),
    "te-IN": ("ఈ రోజు పూర్తి రోజు పని చేశాను. రెండు గంటలు ఓవర్‌టైమ్.", "లేదు, క్యాన్సిల్ ఓవర్‌టైమ్.", "క్యాన్సిల్ చేయండి ఓవర్‌టైమ్.", "ఈ రోజు పూర్తి రోజు పని చేశాను. రెండు గంటలు ఓవర్‌టైమ్. లేదు, ఓవర్‌టైమ్ లేదు.", "లేదు, తప్పు."),
}


@pytest.mark.parametrize("language", TAKEN_BACK)
@pytest.mark.parametrize("before", ["", "half", "saved"])
def test_overtime_taken_back_in_one_call_after_the_other_words(tool, tell, yes, db, language, before):
    """As the phone agent sends it: the first words as a day of work with all details, and the others as they were said."""
    first, cancels, once_more, same_breath, wrong = TAKEN_BACK[language]
    speaks(db, language)
    if before:
        tool(NOTES["half"][0], **NOTES["half"][1])
    if before == "saved":
        yes()
    script = {"attendance": 0.95, "does": {"changes": 0.95}}
    told = [tool("attendance", words=first, for_another_worker=False, for_employee_id="", **NOTES["day"][1])["say"]]
    assert noted(db) == DAY
    for words in (cancels, once_more, same_breath):
        told.append(tell(words, *[TWO_HOURS] * 4, **script)["say"])
        assert noted(db) == NO_OVERTIME, words
        assert any(say(one, "full") in told[-1] for one in (language, HI)), told[-1]
    told.append(tell(wrong, *[TWO_HOURS] * 4, **script)["say"])
    assert "?" in told[-1] and noted(db) == NO_OVERTIME
    assert not any(line in reply for reply in told for one in (language, HI) for line in ways(one, "bad_overtime"))


@pytest.mark.parametrize(("words", "after"), [
    ("ओवर टाइम कॅन्सल करो", NO_OVERTIME), ("Cancel karo overtime", NO_OVERTIME), ("overtime cancel करो", NO_OVERTIME),
    ("ओवरटाइम गलत है, ओवरटाइम नहीं था", NO_OVERTIME), ("no overtime sir", NO_OVERTIME), ("Please delete over time", NO_OVERTIME),
    ("वो जो दो घंटे ऊपर के लिखे हैं ना वो हटा दो", NO_OVERTIME), ("that two hours extra you have written, that please take out", NO_OVERTIME),
    ("ओवरटाइम मत लिखो", NO_OVERTIME), ("ओवरटाइम दो नहीं, तीन घंटे", {"attendance": (2, 180)}),
    ("not two hours, three hours overtime", {"attendance": (2, 180)}), ("ओवरटाइम दो घंटे नहीं, डेढ़ घंटा", {"attendance": (2, 90)}),
    ("ଓଭରଟାଇମ ଦୁଇ ଘଣ୍ଟା ନୁହେଁ, ଦେଢ଼ ଘଣ୍ଟା ଲେଖ", {"attendance": (2, 90)}), ("Take out the two hours of overtime and make it three hours", {"attendance": (2, 180)}),
])
def test_mixed_words_about_the_overtime(hear, db, words, after):
    hear("day", words)
    assert noted(db) == after


def test_a_half_day_stays_half_without_its_overtime(hear, db):
    """The model reads a full day here, and nobody has said so."""
    hear("half", "ओवरटाइम हटा दो, मैं तो दोपहर में ही घर चला गया")
    assert noted(db) == {"attendance": (1, 0)}


@pytest.mark.parametrize("words", [
    "सब कैंसिल करो", "सगळं चुकलं, सगळं काढून टाका", "সব ভুল হয়েছে, সব বাদ দিন", "ସବୁ ଭୁଲ ହେଲା, ସବୁ ଡିଲିଟ କର", "எல்லாம் தப்பு, எல்லாத்தையும் கேன்சல் பண்ணுங்க, எல்லாம் நீக்குங்க",
    "అంతా తప్పు, అన్నీ తీసేయండి", "ಎಲ್ಲಾ ತಪ್ಪು, ಎಲ್ಲಾ ಕ್ಯಾನ್ಸಲ್ ಮಾಡಿ", "ਸਾਰਾ ਗਲਤ ਹੋ ਗਿਆ, ਸਾਰਾ ਕੁਝ ਹਟਾ ਦਿਓ", "બધું ખોટું છે, બધું કાઢી નાખો", "എല്ലാം തെറ്റി, എല്ലാം ഡിലീറ്റ് ചെയ്തോ",
    "All wrong, please cancel everything",
])
def test_everything_goes_at_once(hear, db, words):
    hear("day+advance+leave", words)
    assert noted(db) == {}


def test_one_goes_and_the_other_is_named_to_stay(hear, db):
    hear("day+advance+leave", "लीव कैंसिल, एडवांस रखो")
    assert noted(db) == DAY | {"advance": 2000}


@pytest.mark.parametrize("words", ["ते हेल्मेट काढून टाका, हेल्मेट नको, आता एडव्हान्स राहू द्या", "ക്യാൻസൽ ചെയ്തോ ആ ഹെൽമെറ്റ് ഇപ്പോ വേണ്ട അഡ്വാൻസ് മതി", "helmets cancel, advance I need"])
def test_the_name_after_it_begins_something_new(hear, db, words):
    hear("advance+helmets", words, attendance=0)
    assert noted(db) == {"advance": 2000}


@pytest.mark.parametrize("words", ["ओवरटाइम कैंसिल, अरे नहीं नहीं, कैंसिल मत करो", "ಓವರ್ ಟೈಮ್ ಕ್ಯಾನ್ಸಲ್ ಅಯ್ಯೋ ಬೇಡ ಬೇಡ ಕ್ಯಾನ್ಸಲ್ ಮಾಡಬೇಡಿ"])
def test_a_cancel_that_is_taken_back(hear, db, words):
    hear("day", words)
    assert noted(db) == DAY


@pytest.mark.parametrize("words", [
    "सारा माल हटा दो", "हमने सब रेत निकाल दी", "सब ठीक है, लिफ्ट कैंसिल", "remove all the sand from the gate", "सब लोग को हटाओ, यहाँ आग लगी है", "बारिश से सब काम कैंसिल हो गया",
])
def test_all_of_something_else(words):
    assert not putting_right.takes_out_everything(words)


# Nothing gets lost

@pytest.mark.parametrize("words", [
    "राशन कार्ड कैंसिल हो गया", "My train ticket was cancelled", "రేషన్ కార్డు క్యాన్సిల్ అయింది సార్, అందుకే అడ్వాన్స్ అడిగాను",
    "अडवांस कैंसिल मत करो", "அட்வான்ஸ் கேன்சல் பண்ணாதீங்க, எனக்கு அது வேணும்", "Do not cancel the advance", "don't remove my overtime",
])
def test_what_nobody_took_out_stays(hear, db, words):
    hear("day+advance", words, NOTHING, NOTHING, {"what": "advance"}, {"what": "advance"}, does={"removes": 0.95}, cancel=0.95, attendance=0, advance=0)
    assert noted(db) == DAY | {"advance": 2000}


@pytest.mark.parametrize("words", [
    "पिछले महीने का ओवरटाइम नहीं मिला", "ओवरटाइम का पैसा नहीं मिला", "Yesterday there was no overtime", "ओवरटाइम किया और खाना नहीं मिला",
    "तीसरी मंज़िल का तार हटा दो", "कोई ख़तरा नहीं है, सब ठीक है", "I did two hours of overtime, the food did not come",
])
def test_a_no_about_something_else_takes_out_no_overtime(words):
    assert last_told(words) != NO_MORE and "overtime" not in putting_right.what_goes(words)[0]


@pytest.mark.parametrize("words", [
    "आज रेत निकाली और दो घंटे ओवरटाइम किया", "ओवरटाइम में शटरिंग हटाई दो घंटे", "ओवरटाइम करके माल निकाल दिया", "ओव्हरटाइममध्ये प्लास्टर काढलं",
    "ওভারটাইমে বালি সরিয়ে দিয়েছি দুই ঘণ্টা", "ଓଭରଟାଇମରେ ମାଟି କାଢ଼ିଲି", "ஓவர்டைம்ல ஷட்டரிங் எடுத்துட்டோம்", "ఓవర్‌టైమ్‌లో షట్టరింగ్ తీసేశాం",
    "ಓವರ್‌ಟೈಮ್‌ನಲ್ಲಿ ಶಟರಿಂಗ್ ತೆಗೆದುಹಾಕಿದೆವು", "ਓਵਰਟਾਈਮ ਵਿੱਚ ਮਿੱਟੀ ਕੱਢੀ", "ઓવરટાઇમમાં માટી કાઢી", "ഓവർടൈമിൽ മണ്ണ് നീക്കി",
    "Today we removed the old plaster and did two hours overtime", "We removed shuttering in overtime, two hours",
])
def test_to_remove_something_is_work_too(words):
    assert last_told(words) in ("", 2.0) and not putting_right.what_goes(words)[0]


@pytest.mark.parametrize("words", (Path(__file__).parent / "not_taken_out.txt").read_text("utf-8").splitlines())
def test_plain_code_is_never_sure_of_these(words):
    """Questions, work, pay, other days, and "do not cancel it". They are left to the whole sentence or to a question."""
    assert last_told(words) != NO_MORE and not putting_right.what_goes(words)[0] and not putting_right.takes_out_everything(words)


@pytest.mark.parametrize(("words", "gone"), [
    ("एडवांस तो चाहिए पर छुट्टी कैंसिल कर दो", {"leave"}), ("आज की हाज़िरी सही है ओवरटाइम कैंसिल करो", {"overtime"}), ("छुट्टी के बाद वाला ओवरटाइम हटा दो", {"overtime"}),
    ("my attendance is correct but remove the overtime", {"overtime"}), ("Cancel my leave but I want the advance", {"leave"}),
    ("लीव कैंसिल करो, नहीं नहीं, एडवांस कैंसिल करो", {"advance"}), ("एडवांस कैंसिल ओवरटाइम रखो", {"advance"}), ("cancel the leave and the advance", {"leave", "advance"}),
])
def test_only_what_stands_beside_it_goes(words, gone):
    assert putting_right.what_goes(words)[0] == gone


def test_cancel_after_how_many_hours_leaves_the_day(tool, tell, db):
    unclear = TWO_HOURS | {"overtime_hours": 0}
    tell("आज पूरा दिन काम किया, ओवरटाइम किया", *[unclear] * 4, attendance=0.95)
    tell("कैंसिल करो", cancel=0.95)
    assert noted(db) == NO_OVERTIME


@pytest.mark.parametrize("words", ["हाँ, दो घंटे किया था", "हाँ, ओवरटाइम दो घंटे किया था"])
def test_yes_with_the_hours_is_no_yes_to_take_it_out(tool, tell, db, words):
    ask_for_the_hours(tool, tell)
    tell(words, *[TWO_HOURS] * 4, attendance=0.95)
    assert noted(db) == DAY


def test_the_offer_and_let_it_stay(hear, tell, db):
    hear("day", "अरे नहीं, रॉन्ग है", at_end=True)
    tell("ओवरटाइम")
    tell("नहीं, रहने दो")
    assert noted(db) == DAY


@pytest.mark.parametrize("words", ["गलत नहीं है", "no mistake", "தப்பு இல்ல", "తప్పు లేదు", "something is wrong here", "कोई ख़तरा नहीं है", "रॉन्ग नंबर", "गलत सीमेंट आया है", "Wrong cement came", "नहीं, 3000", "ओवरटाइम गलत है"])
def test_more_than_only_wrong(words):
    assert not putting_right.only_wrong(words)


# No question twice in the same words

def ask_for_the_hours(tool, tell):
    """Overtime without a number, two times. The model finds none either."""
    unclear = TWO_HOURS | {"overtime_hours": 0}
    said = [tell(words, *[unclear] * 4, attendance=0.95)["say"] for words in ("आज पूरा दिन काम किया, ओवरटाइम किया", "ओवरटाइम किया था")]
    assert said == [say(HI, "bad_overtime"), "ओवरटाइम हटा दूँ, हाँ या नहीं?"]


@pytest.mark.parametrize("words", ["हाँ", "हाँ जी, हटा दो", "कैंसिल", "नहीं था"])
def test_the_offer_to_take_it_out_is_accepted(tool, tell, db, words):
    ask_for_the_hours(tool, tell)
    assert say(HI, "full") in tell(words, *[TWO_HOURS] * 4, attendance=0.95)["say"]
    assert noted(db) == NO_OVERTIME


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_the_offer_can_be_answered_with_the_confirm_tool(tool, tell, db, answer):
    ask_for_the_hours(tool, tell)
    said = tool("confirm", draft_id="", answer=answer)["say"]
    if answer == "yes":
        assert noted(db) == NO_OVERTIME
    else:
        assert said == ways(HI, "bad_overtime")[1] and noted(db) == {}
        tell("तीन घंटे", TWO_HOURS | {"overtime_hours": 3}, attendance=0.95)
        assert noted(db) == {"attendance": (2, 180)}


def test_after_wrong_the_name_alone_leads_to_the_offer(hear, tell, tool, db):
    hear("day", "अरे नहीं, रॉन्ग है", at_end=True)
    assert tell("ओवरटाइम")["say"] == "ओवरटाइम हटा दूँ, हाँ या नहीं?" and noted(db) == DAY
    tool("confirm", draft_id="", answer="yes")
    assert noted(db) == NO_OVERTIME


def test_a_yes_to_what_shall_i_change_saves_nothing(hear, tell, db):
    hear("day", "अरे नहीं, रॉन्ग है", at_end=True)
    again = tell("हाँ")
    assert again["status"] == "confirm" and say(HI, "full") in again["say"] and noted(db) == DAY
