"""Whose it is, which day it was, and what stands beside a danger."""

from datetime import timedelta
from pathlib import Path

import pytest
from sqlmodel import select

from app import hours
from app.deps import site_now
from app.languages import LANGUAGES, say
from app.models import Alert, Attendance, Call, Change, Report, Review, Site, Worker
from app.site_words import inside_a_sentence, leaves_open_whose, to_you
from tests.conftest import FRIDAY, PIN, person, sign_in_as

HINDI = "hi-IN"
TODAY, YESTERDAY = FRIDAY.date(), FRIDAY.date() - timedelta(days=1)
FULL = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
ADVANCE = {"amount_rupees": 2000, "summary": "दो हज़ार एडवांस", "summary_en": "Advance of 2000"}
HELMET = {"summary": "एक हेलमेट चाहिए", "summary_en": "Needs a helmet", "item": "Helmet", "name_said": "हेलमेट", "count": 1}
TAKEN_BACK = "Taken back by the worker, please have a look"
MINE = "मुझे दो हज़ार एडवांस चाहिए"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def noted(db):
    return [(note["topic"], note["about"]) for note in rows(db, Call)[-1].noted]


def test_my_own_request_beside_a_coworkers_day_stays_mine(call, db):
    phone = call()
    parts = [("attendance", "1007 कमला का पूरा दिन लगाओ"), ("advance", MINE)]
    phone.speak(f"1007 कमला का पूरा दिन लगाओ, और {MINE}", person(employee_id="1007"), FULL, ADVANCE, attendance=0.95, advance=0.95, for_other=0.9, parts=parts)
    assert noted(db) == [("attendance", 7), ("advance", None)]


def test_my_own_request_after_a_report_for_a_coworker_is_mine(tool, tell, yes, db):
    yes(tool("identity", employee_id="1002"))
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    tell(MINE, ADVANCE, topic="advance")
    assert noted(db) == [("attendance", 2), ("advance", None)]


# "For me" and "for him" in every language.
FOR_ME_OR_THEM = {
    "hi-IN": ("मेरे लिए", "उसके लिए"), "mr-IN": ("माझ्यासाठी", "त्याच्यासाठी"), "bn-IN": ("আমার জন্য", "ওর জন্য"),
    "od-IN": ("ମୋ ପାଇଁ", "ତାଙ୍କ ପାଇଁ"), "ta-IN": ("எனக்காக", "அவருக்கு"), "te-IN": ("నా కోసం", "ఆయన కోసం"),
    "kn-IN": ("ನನಗಾಗಿ", "ಅವರಿಗೆ"), "pa-IN": ("ਮੇਰੇ ਲਈ", "ਉਸਦੇ ਲਈ"), "gu-IN": ("મારા માટે", "એના માટે"),
    "ml-IN": ("എനിക്കുവേണ്ടി", "അയാൾക്ക്"), "en-IN": ("For me", "For him"),
}


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("answer", [0, 1])
def test_what_does_not_tell_whose_it_is_is_asked_about_once(tool, tell, yes, db, language, answer):
    db.get(Worker, 1).language = language
    db.commit()
    yes(tool("identity", employee_id="1002"))
    tell("1002", FULL, topic="attendance")
    asked = tell("helmet", topic="tools")
    assert asked["status"] == "ask" and asked["say"] == say(language, "ask_which", name=db.get(Worker, 2).name)
    tell(FOR_ME_OR_THEM[language][answer], HELMET)
    assert noted(db) == [("attendance", 2), ("tools", [None, 2][answer])]


@pytest.mark.parametrize(("words", "about"), [("सुरेश के लिए", 2), ("हाँ", "asked again"), ("क्या बोला?", "asked again")])
def test_a_name_is_an_answer_and_a_yes_is_none(tool, tell, yes, db, words, about):
    yes(tool("identity", employee_id="1002"))
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    tell("एक हेलमेट चाहिए", topic="tools")
    turn = {"again": 0.9} if "?" in words else {}
    tell(words, HELMET, turn=turn)
    assert (noted(db)[-1] == ("tools", about)) or (about == "asked again" and rows(db, Call)[-1].state == "whose")


def told_for_a_coworker(tool, tell, yes):
    yes(tool("identity", employee_id="1002"))
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")


NEITHER = {
    "hi-IN": ("मुझे नहीं पता", "दोनों के लिए", "मेरे लिए नहीं"), "mr-IN": ("मला माहीत नाही", "दोघांसाठी", "माझ्यासाठी नाही"),
    "bn-IN": ("আমি জানি না", "দুজনের জন্য", "আমার জন্য নয়"), "od-IN": ("ମୁଁ ଜାଣିନି", "ଉଭୟଙ୍କ ପାଇଁ", "ମୋ ପାଇଁ ନୁହେଁ"),
    "ta-IN": ("எனக்குத் தெரியாது", "இருவருக்கும்", "எனக்கு இல்லை"), "te-IN": ("నాకు తెలియదు", "ఇద్దరికీ", "నా కోసం కాదు"),
    "kn-IN": ("ನನಗೆ ಗೊತ್ತಿಲ್ಲ", "ಇಬ್ಬರಿಗೂ", "ನನಗಾಗಿ ಅಲ್ಲ"), "pa-IN": ("ਮੈਨੂੰ ਨਹੀਂ ਪਤਾ", "ਦੋਵਾਂ ਲਈ", "ਮੇਰੇ ਲਈ ਨਹੀਂ"),
    "gu-IN": ("મને ખબર નથી", "બંને માટે", "મારા માટે નહીં"), "ml-IN": ("എനിക്ക് അറിയില്ല", "രണ്ടുപേർക്കും", "എനിക്കുവേണ്ടി അല്ല"),
    "en-IN": ("I don't know", "For both", "Not for me"),
}


@pytest.mark.parametrize("language", LANGUAGES)
def test_i_do_not_know_and_not_for_me_leave_it_open(language):
    assert all(leaves_open_whose(words) for words in NEITHER[language])
    assert not any(leaves_open_whose(words) for words in FOR_ME_OR_THEM[language])


@pytest.mark.parametrize("words", ["पता नहीं", "मेरे लिए नहीं", "उसके लिए नहीं, मेरे लिए", "दोनों के लिए", "एक हेलमेट"])
def test_an_answer_that_leaves_it_open_is_not_guessed(tool, tell, yes, db, words):
    told_for_a_coworker(tool, tell, yes)
    tell("एक हेलमेट चाहिए", topic="tools")
    assert tell(words, HELMET)["say"] == say(HINDI, "ask_which", name=db.get(Worker, 2).name)
    assert noted(db) == [("attendance", 2)]
    tell("नहीं, मेरे लिए", HELMET)
    assert noted(db)[-1] == ("tools", None)


def test_an_id_as_the_answer_is_the_one_with_this_id(tool, tell, yes, db):
    told_for_a_coworker(tool, tell, yes)
    tell("एक हेलमेट चाहिए", topic="tools")
    tell("1007 के लिए", person(employee_id="1007"), HELMET)
    assert noted(db)[-1] == ("tools", 7)


def test_a_day_for_a_third_one_is_not_the_first_coworkers(tool, tell, yes, db):
    told_for_a_coworker(tool, tell, yes)
    tell("1007 का पूरा दिन लगाओ", FULL, topic="attendance", for_other=0.95)
    assert noted(db) == [("attendance", 2), ("attendance", 7)]


def test_he_hit_me_is_asked_about_and_my_friend_is_not(tool, tell, yes, db):
    told_for_a_coworker(tool, tell, yes)
    wish = {"title_en": "Hit", "summary_en": "Was hit", "read_back": "मारा गया"}
    assert tell("उसने मुझे मारा", topic="wish")["say"] == say(HINDI, "ask_which", name=db.get(Worker, 2).name)
    tell("मेरे लिए", wish)
    tell("मेरे साथी को हेलमेट चाहिए", HELMET, topic="tools", for_other=0.95)
    assert noted(db) == [("attendance", 2), ("wish", None), ("tools", 2)]


def test_the_first_report_after_the_id_is_theirs_and_i_is_asked_about(tool, tell, yes, db):
    yes(tool("identity", employee_id="1002"))
    asked = tell("मैंने आज पूरा दिन काम किया", topic="attendance")
    assert asked["say"] == say(HINDI, "ask_which", name=db.get(Worker, 2).name)


def test_words_about_him_go_to_the_coworker_without_a_question(tool, tell, yes, db):
    yes(tool("identity", employee_id="1002"))
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    tell("उसको एक हेलमेट चाहिए", HELMET, topic="tools")
    assert noted(db) == [("attendance", 2), ("tools", 2)]


def test_the_phone_tools_know_my_own_request_too(tool, yes, db):
    yes(tool("identity", employee_id="1002"))
    tool("attendance", day="today", part="full")
    tool("advance", amount_rupees=2000, summary=MINE, summary_en="Advance of 2000")
    assert noted(db) == [("attendance", 2), ("advance", None)]


def test_a_danger_for_a_coworker_does_not_make_the_rest_theirs(tool, tell, yes, db):
    yes(tool("safety", for_another_worker="true", for_employee_id="1002", summary="रेलिंग टूटी है", summary_en="The railing is broken"))
    assert rows(db, Alert)[0].about_id == 2
    tell("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance")
    assert noted(db) == [("advance", None)]


@pytest.mark.parametrize("hour", [0, 3])
def test_today_just_after_midnight_is_the_day_that_has_ended(call, client, db, hour):
    client.app.dependency_overrides[site_now] = lambda: FRIDAY.replace(hour=hour, minute=20)
    phone = call()
    said = phone.speak("आज पूरा दिन काम किया", FULL, topic="attendance")
    assert "लिख लिया: 24 दिसंबर: पूरा दिन" in said
    phone.yes()
    assert [row.day for row in rows(db, Attendance)] == [YESTERDAY] and rows(db, Review) == []


def test_the_demo_has_a_full_day_behind_it_at_any_hour(call, client, db):
    client.app.dependency_overrides[site_now], client.app.state.demo = lambda: FRIDAY.replace(hour=0, minute=20), True
    phone = call()
    phone.speak("आज पूरा दिन काम किया", FULL, topic="attendance")
    phone.yes()
    assert [row.day for row in rows(db, Attendance)] == [TODAY]


@pytest.mark.parametrize(
    ("starts", "ends", "hour", "expected"),
    [
        (None, None, 3, YESTERDAY), (None, None, 4, TODAY), (480, 1020, 0, YESTERDAY), (480, 1020, 4, TODAY),
        # Work from five: who speaks at half past three is up for the new day.
        (300, 840, 2, YESTERDAY), (300, 840, 3, TODAY),
        # A night shift stays with the day it began until halfway to the next one.
        (1200, 300, 5, YESTERDAY), (1200, 300, 13, TODAY),
    ],
)
def test_until_when_the_night_belongs_to_the_day_before(starts, ends, hour, expected):
    site = Site(name="Any", starts_at=starts, ends_at=ends)
    assert hours.told_day(site, FRIDAY.replace(hour=hour, minute=30)) == expected


def test_what_was_told_before_midnight_is_still_told_after_it(call, client, db):
    """A check that waits since the evening is part of what was told today."""
    phone = call()
    phone.speak("1007 का पूरा दिन लगाओ", person(employee_id="1007"), FULL, topic="attendance", for_other=0.9)
    phone.yes()
    for review in rows(db, Review):
        review.worker_id, review.created_at = 1, FRIDAY
        db.add(review)
    db.commit()
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(hours=6, minutes=20)
    said = call().speak("आज मैंने क्या बताया?", {"what": "everything", "day": "today"}, topic="my_records")
    assert say(HINDI, "in_check", about="").strip("। ") in said


def test_a_danger_that_was_taken_back_stays_on_today_as_a_quiet_line(client, tell, db):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    tell("नहीं")
    page = client.get("/").text
    assert TAKEN_BACK in page and page.index("[en-IN] तार खुला पड़ा है") < page.index('lang="hi">तार खुला पड़ा है')
    assert "New danger report" not in client.get("/live").text and "Danger reports" not in page
    [alert] = rows(db, Alert)
    alert.moved_at -= timedelta(days=2)
    db.commit()
    assert TAKEN_BACK not in client.get("/").text


@pytest.mark.parametrize(("decision", "state"), [("real", "live"), ("false_alarm", "false_alarm"), ("handled", "taken_back")])
def test_a_person_decides_about_a_danger_that_was_taken_back(client, tell, db, decision, state):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    tell("नहीं")
    client.post(f"/issues/alerts/{rows(db, Alert)[0].id}", data={"decision": decision})
    assert rows(db, Alert)[0].state == state and len(rows(db, Report)) == (decision == "real")
    # A press on a page from before the "no" changes nothing, and nothing is written down about it.
    assert bool(rows(db, Change)) is (decision != "handled")
    assert (TAKEN_BACK in client.get("/").text) is (state == "taken_back")


def test_a_guest_sees_the_quiet_line_without_buttons(client, tell):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    tell("नहीं")
    assert "Confirm danger" in client.get("/").text
    sign_in_as(client, PIN)
    page = client.get("/").text
    assert TAKEN_BACK in page and "Confirm danger" not in page


def test_a_danger_that_is_told_again_after_a_no_stands_there_once(client, tell, db):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    tell("नहीं")
    tell("तार अभी भी खुला पड़ा है", danger=0.97, safety=0.95)
    tell("हाँ")
    assert sorted(alert.state for alert in rows(db, Alert)) == ["live", "taken_back"]
    assert TAKEN_BACK not in client.get("/").text


def test_another_danger_of_the_same_call_does_not_hide_the_one_taken_back(client, tell, db):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    tell("नहीं")
    tell("सीढ़ी टूटी है", danger=0.97, safety=0.95)
    tell("हाँ")
    assert TAKEN_BACK in client.get("/").text


def test_a_danger_that_came_without_a_call_hides_no_other(client, tell, db):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    tell("नहीं")
    rows(db, Alert)[0].call_id = ""
    db.add(Alert(turn_id="t", call_id="", phone="", said="रेलिंग टूटी है", state="live"))
    db.commit()
    assert TAKEN_BACK in client.get("/").text


def test_the_danger_begins_with_a_capital_letter(tell, db):
    said, wire = "I worked half a day, and the wire is open", "the wire is open"
    asked = tell(said, danger=0.97, safety=0.95, attendance=0.95, language_name="English", parts=[("attendance", "I worked half a day"), ("safety", wire)])
    assert rows(db, Alert)[0].said == "The wire is open", asked
    assert "The wire is open. Shall I send the alert" in asked["say"]


def test_the_agent_says_you_where_the_worker_said_i(tell, db):
    drill = {"summary": "The drill machine is broken, I need a new one", "summary_en": "Needs a drill", "item": "Drill machine", "name_said": "", "count": 1}
    noted_now = tell("The drill machine is broken, I need a new one", drill, topic="tools", language_name="English")["say"]
    assert "I have noted the drill machine is broken, you need a new one." in noted_now
    # The manager reads the words as they were said.
    assert rows(db, Call)[-1].noted[0]["fields"]["summary"] == "The drill machine is broken, I need a new one"


@pytest.mark.parametrize(
    ("said", "told"),
    [
        ("I'm stuck and my hand is cut", "you are stuck and your hand is cut"), ("Kamla hit me", "Kamla hit you"),
        ("I wasn't paid", "you weren't paid"), ("Am I on the list", "are you on the list"),
        ("Can you send us water", "Can you send us water"), ("The mixer in block 2 is stuck", "the mixer in block 2 is stuck"),
        ("TMT bars for the slab", "TMT bars for the slab"),
    ],
)
def test_english_words_of_a_worker_as_the_agent_says_them(said, told):
    assert inside_a_sentence(to_you(said)) == told


def test_a_complaint_beside_the_yes_is_kept(tell, db):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    food = {"title_en": "Bad food", "summary_en": "The food is bad", "read_back": "खाना ख़राब मिल रहा है"}
    parts = [("small_talk", "हाँ भेज दो"), ("wish", "और खाना भी बहुत ख़राब मिल रहा है")]
    tell("हाँ भेज दो, और खाना भी बहुत ख़राब मिल रहा है", food, answer={"yes": 0.97}, wish=0.95, trouble=0.9, parts=parts)
    assert rows(db, Alert)[0].state == "live" and noted(db) == [("wish", None)]


@pytest.mark.parametrize("words", ["हाँ, मैनेजर को जल्दी भेजो", "हाँ, तार खुला पड़ा है, किसी को अभी भेजिए"])
def test_a_long_yes_is_no_wish(tell, db, words):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    rest = words.partition(", ")[2]
    after = tell(words, answer={"yes": 0.97}, wish=0.95, trouble=0.9, parts=[("small_talk", "हाँ"), ("wish", rest)])
    assert rows(db, Alert)[0].state == "live" and after["status"] == "done" and noted(db) == []


def test_a_helmet_named_before_the_yes_waits_for_it(tell, db):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    asked = tell("मुझे एक हेलमेट भी चाहिए", tools=0.95)
    assert asked["status"] == "confirm"
    after = tell("हाँ", HELMET)
    assert after["say"].startswith(say(HINDI, "danger")) and noted(db) == [("tools", None)]


def test_one_day_of_pay_is_one_day(tell, db):
    db.add(Attendance(worker_id=1, day=TODAY, half_days=2, earned_paise=80_000))
    db.commit()
    assert "you have 1 day of attendance, no overtime" in tell("How much is my pay?", wages=0.95, language_name="English")["say"]


def test_the_sentences_about_missing_pay_are_right():
    sample = Path("app/words/sample_site.toml").read_text(encoding="utf-8")
    assert "हफ़्ते का दो घंटे का" not in sample and "हफ़्ते का एक घंटे का" not in sample
    assert all("மேலாளரால் சொல்ல முடியும்" in say("ta-IN", line, pay_day="") for line in ("wages_unknown", "ask_the_manager"))
    assert "300 రూపాయలు అవుతాయి" in say("te-IN", "own_sum", pay=500, cut=200, rest=300, left="")
