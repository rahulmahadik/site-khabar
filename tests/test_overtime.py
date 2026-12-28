"""Overtime that is told after the day is marked: the manager checks it, and it is never passed over in silence."""

from html import unescape

import pytest

from app.languages import LANGUAGES, say, say_overtime, ways
from app.models import Attendance, Call, Review, Worker
from app.overtime import hours_in, says_none, when
from tests.conftest import FRIDAY
from tests.test_tools import rows

HI, MR, EN = "hi-IN", "mr-IN", "en-IN"
NOTHING = {"day": "today", "part": "not_said", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
FULL = NOTHING | {"part": "full"}


def overtime(hours, part="not_said"):
    return NOTHING | {"part": part, "overtime_said": True, "overtime_hours": hours}


@pytest.fixture
def mark(db):
    """The day is on the register, and the worker speaks this language."""

    def use(language=HI, minutes=0, half_days=2):
        worker = db.get(Worker, 1)
        worker.language = language
        db.add_all([worker, Attendance(worker_id=1, day=FRIDAY.date(), half_days=half_days, overtime_minutes=minutes, earned_paise=100)])
        db.commit()

    return use


def register(db):
    return [(row.half_days, row.overtime_minutes, row.earned_paise) for row in rows(db, Attendance)]


def waiting(db):
    return [
        (review.draft["fields"]["half_days"], review.draft["fields"]["overtime_minutes"])
        for review in rows(db, Review)
        if review.status == "waiting"
    ]


LATER = [
    (MR, "मी २ तास ओव्हरटाइम सुद्धा करणार आहे"),
    (HI, "मैं 2 घंटे ओवरटाइम भी करूँगा"),
    (EN, "I will also do 2 hours of overtime"),
]
WORKED = [
    (MR, "मी २ तास ओव्हरटाइम सुद्धा केला"),
    (HI, "मैंने दो घंटे ओवरटाइम भी किया"),
    (EN, "I also did 2 hours of overtime"),
]


@pytest.mark.parametrize("heard", [FULL, NOTHING, overtime(2), overtime(2, "full"), overtime(0)])
@pytest.mark.parametrize(("language", "words"), LATER)
def test_overtime_that_is_still_to_come_is_answered_and_not_noted(mark, call, db, language, words, heard):
    mark(language)
    phone = call()
    told = unescape(phone.speak(words, heard, topic="attendance", language=language))
    assert say(language, "overtime_later") in told
    assert say(language, "attendance_known", part=say(language, "full"), overtime=say(language, "no_overtime")) not in told
    assert rows(db, Call)[-1].noted == [] and register(db) == [(2, 0, 100)] and rows(db, Review) == []


@pytest.mark.parametrize("heard", [FULL, NOTHING, overtime(2), overtime(0)])
@pytest.mark.parametrize(("language", "words"), WORKED)
def test_overtime_after_the_day_is_marked_waits_for_the_manager(mark, call, db, client, language, words, heard):
    mark(language)
    phone = call()
    told = phone.speak(words, heard, topic="attendance", language=language)
    assert say_overtime(language, 120) in told
    assert say_overtime(language, 120) in phone.that_is_all(language=language)
    assert say(language, "checked_later") in phone.yes(language=language)
    assert register(db) == [(2, 0, 100)] and waiting(db) == [(2, 120)]
    assert "Full day on 25 Dec, 2 h overtime, in place of full day, overtime none" in client.get("/review").text


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_new_lines_are_in_every_language(mark, call, language):
    mark(language)
    told = call().speak("OT", overtime(2) | {"overtime_later": True}, topic="attendance", language=language)
    assert say(language, "overtime_later") in told and len(ways(language, "ask_overtime_done")) == 1


STILL_TO_COME = [
    "मैं 2 घंटे ओवरटाइम करूँगा", "दो घंटे ओवर टाइम करुंगी आज", "ओवरटाइम दो घंटे करना है", "मी दोन तास ओव्हरटाईम करणार", "ओव्हरटाइम दोन तास करायचा आहे",
    "আমি ২ ঘণ্টা ওভারটাইম করব", "ମୁଁ ୨ ଘଣ୍ଟା ଓଭରଟାଇମ୍ କରିବି", "நான் 2 மணி நேரம் ஓவர்டைம் செய்வேன்", "నేను 2 గంటలు ఓవర్‌టైమ్ చేస్తాను",
    "ನಾನು 2 ಗಂಟೆ ಓವರ್‌ಟೈಮ್ ಮಾಡುತ್ತೇನೆ", "ਮੈਂ 2 ਘੰਟੇ ਓਵਰਟਾਈਮ ਕਰਾਂਗਾ", "હું 2 કલાક ઓવરટાઇમ કરીશ", "ഞാൻ 2 മണിക്കൂർ ഓവർടൈം ചെയ്യും",
    "I'll do 2 hours of overtime", "I am going to work 2 hours overtime", "आज पूरा दिन काम किया, 2 घंटे ओवरटाइम करूँगा",
]
DONE = [
    "मैंने 2 घंटे ओवरटाइम किया", "2 घंटे ओवरटाइम किया और कल छुट्टी लूँगा", "मी दोन तास ओव्हरटाईम केला", "আমি ২ ঘণ্টা ওভারটাইম করেছি", "ମୁଁ ୨ ଘଣ୍ଟା ଓଭରଟାଇମ୍ କରିଛି",
    "நான் 2 மணி நேரம் ஓவர்டைம் செய்தேன்", "నేను 2 గంటలు ఓవర్‌టైమ్ చేశాను", "ನಾನು 2 ಗಂಟೆ ಓವರ್‌ಟೈಮ್ ಮಾಡಿದೆ", "ਮੈਂ 2 ਘੰਟੇ ਓਵਰਟਾਈਮ ਕੀਤਾ",
    "મેં 2 કલાક ઓવરટાઇમ કર્યો", "ഞാൻ 2 മണിക്കൂർ ഓവർടൈം ചെയ്തു", "I did 2 hours of overtime and will go home now", "I did two hours overtime, going to sleep",
]


@pytest.mark.parametrize("words", STILL_TO_COME)
def test_work_to_come_is_known_in_every_language(words):
    assert (when(words), hours_in(words)) in (("later", 2), ("later", 0))


@pytest.mark.parametrize("words", DONE)
def test_work_that_was_done_is_not_refused_for_one_word(words):
    assert (when(words), hours_in(words), says_none(words)) == ("worked", 2, False)


@pytest.mark.parametrize("words", ["ओवरटाइम नहीं किया", "ओव्हरटाइम केला नाही", "no overtime today", "ओवरटाइम हटा दो", "ଓଭରଟାଇମ୍ ନାହିଁ", "ஓவர்டைம் செய்யவில்லை", "ఓవర్‌టైమ్ చేయలేదు"])
def test_no_overtime_is_understood(words):
    assert says_none(words) and hours_in(words) == 0


def test_a_number_that_is_not_clear_is_asked_about(mark, call, db):
    mark()
    phone = call()
    assert say(HI, "bad_overtime") in phone.speak("ओवरटाइम भी किया", overtime(0), topic="attendance")
    told = phone.speak("दो घंटे", FULL, topic="attendance")
    assert say_overtime(HI, 120) in told
    phone.yes()
    assert waiting(db) == [(2, 120)] and register(db) == [(2, 0, 100)]


@pytest.mark.parametrize("words", ["साढ़े तीन घंटे ओवरटाइम किया", "2 घंटे 30 मिनट ओवरटाइम किया", "2 घंटे नहीं, 3 घंटे ओवरटाइम किया"])
def test_plain_code_does_not_guess_the_hours(words):
    assert hours_in(words) == 0


def test_hours_without_the_word_overtime_are_asked_about_and_never_dropped(mark, call, db):
    mark()
    phone = call()
    assert say(HI, "bad_overtime") in phone.speak("आज 10 घंटे काम किया", FULL, topic="attendance")
    phone.speak("जो पहले कहा", FULL, topic="attendance")
    phone.speak("वही जो बताया", FULL, topic="attendance")
    assert [note["topic"] for note in rows(db, Call)[-1].noted] == ["message"]


@pytest.mark.parametrize(("answer", "came_of_it"), [("हो गया है", 120), ("अभी करना है", None)])
def test_a_worked_day_that_a_model_takes_for_later_is_asked_about(mark, call, db, answer, came_of_it):
    mark()
    phone, unsure = call(), overtime(2) | {"overtime_later": True}
    assert say(HI, "ask_overtime_done") in phone.speak("2 घंटे ओवरटाइम किया", unsure, topic="attendance")
    told = phone.speak(answer, unsure, topic="attendance")
    noted = [note["fields"]["overtime_minutes"] for note in rows(db, Call)[-1].noted]
    assert noted == ([came_of_it] if came_of_it else []) and (say(HI, "overtime_later") in told) == (came_of_it is None)


@pytest.mark.parametrize(
    ("language", "words", "heard", "minutes"),
    [
        (MR, "आज ३ तास ओव्हरटाइम केला", overtime(3), 180), (HI, "3 घंटे ओवरटाइम किया", FULL, 180), (EN, "I did 3 hours of overtime", FULL, 180),
        (MR, "ओव्हरटाइम फक्त १ तास केला", FULL, 60), (HI, "सिर्फ़ एक घंटा ओवरटाइम किया", overtime(1), 60), (EN, "it was only 1 hour of overtime", FULL, 60),
        (MR, "ओव्हरटाइम केला नाही", FULL, 0), (HI, "ओवरटाइम नहीं किया", overtime(0), 0), (EN, "I did no overtime", FULL, 0),
    ],
)
def test_more_fewer_or_no_hours_wait_for_the_manager(mark, call, db, language, words, heard, minutes):
    mark(language, minutes=120)
    phone = call()
    told = phone.speak(words, heard, topic="attendance", language=language)
    assert say_overtime(language, 120) in told
    phone.yes(language=language)
    assert register(db) == [(2, 120, 100)] and waiting(db) == [(2, minutes)]


@pytest.mark.parametrize(("language", "words"), WORKED)
def test_the_same_hours_again_are_told_as_known(mark, call, db, language, words):
    mark(language, minutes=120)
    told = unescape(call().speak(words, FULL, topic="attendance", language=language))
    assert say(language, "attendance_known", part=say(language, "full"), overtime=say_overtime(language, 120)) in told
    assert rows(db, Call)[-1].noted == []


def test_twice_in_one_call_is_one_correction(mark, call, db):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone.speak("नहीं, 3 घंटे ओवरटाइम किया", overtime(3), topic="attendance")
    phone.yes()
    assert waiting(db) == [(2, 180)] and register(db) == [(2, 0, 100)]


def test_a_later_call_puts_the_waiting_correction_right(mark, call, db):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone.yes()
    phone = call()
    again = phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    assert say_overtime(HI, 120) in again and "जाँच अभी बाकी है" in again and rows(db, Call)[-1].noted == []
    phone.speak("3 घंटे ओवरटाइम किया", overtime(3), topic="attendance")
    phone.yes()
    assert waiting(db) == [(2, 180)]
    phone = call()
    assert say(HI, "no_overtime") in phone.speak("ओवरटाइम नहीं किया", overtime(0), topic="attendance")
    phone.yes()
    assert waiting(db) == [] and register(db) == [(2, 0, 100)]


def test_what_is_still_to_come_leaves_the_worked_hours_as_they_are(mark, call, db):
    mark()
    phone = call()
    phone.speak("1 घंटा ओवरटाइम किया", overtime(1), topic="attendance")
    told = phone.speak("और 2 घंटे ओवरटाइम करूँगा", overtime(2), topic="attendance", does={"changes": 0.95})
    assert say(HI, "overtime_later") in told
    assert rows(db, Call)[-1].noted[0]["fields"]["overtime_minutes"] == 60


def test_a_day_that_is_told_with_overtime_to_come_is_noted_without_it(call, db):
    phone = call()
    told = phone.speak("आज पूरा दिन काम किया, 2 घंटे ओवरटाइम करूँगा", overtime(2, "full"), topic="attendance")
    assert say(HI, "overtime_later") in told
    phone.yes()
    assert [(row.half_days, row.overtime_minutes) for row in rows(db, Attendance)] == [(2, 0)] and rows(db, Review) == []


@pytest.mark.parametrize("minutes", [0, 60])
def test_a_day_that_the_manager_has_set_is_not_changed_without_them(call, db, client, minutes):
    client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": str(minutes)})
    before = register(db)
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    assert say(HI, "checked_later") in phone.yes()
    db.expire_all()
    assert register(db) == before and waiting(db) == [(2, 120)]


@pytest.mark.parametrize("decision", ["approved", "refused"])
def test_the_answer_of_the_manager_settles_it(mark, call, db, client, decision):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone.yes()
    [review] = rows(db, Review)
    client.post(f"/review/{review.id}", data={"decision": decision})
    db.expire_all()
    [(half_days, minutes, pay)] = register(db)
    assert (half_days, minutes) == ((2, 120) if decision == "approved" else (2, 0)) and (pay > 100) == (decision == "approved")
    # A day that was approved is not changed by the next call either.
    phone = call()
    phone.speak("4 घंटे ओवरटाइम किया", overtime(4), topic="attendance")
    phone.yes()
    db.expire_all()
    assert register(db) == [(half_days, minutes, pay)] and waiting(db) == [(2, 240)]


def test_a_no_at_the_end_saves_nothing(mark, call, db):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone.that_is_all()
    assert "क्या बदलूँ, दिन या ओवरटाइम?" in phone.no()
    assert register(db) == [(2, 0, 100)] and rows(db, Review) == []


def test_the_phone_agent_does_the_same(mark, tool, tell, yes, db):
    mark()
    later = tool("attendance", day="today", part="full", overtime_said=True, overtime_hours=2, words="मैं 2 घंटे ओवरटाइम करूँगा")
    assert say(HI, "overtime_later") in later["say"] and rows(db, Call)[-1].noted == []
    missed = tool("attendance", day="today", part="full", words="मैंने 2 घंटे ओवरटाइम किया")
    assert say_overtime(HI, 120) in missed["say"]
    assert say_overtime(HI, 180) in tool("attendance", day="today", part="full", overtime_hours=3)["say"]
    yes()
    assert waiting(db) == [(2, 180)] and register(db) == [(2, 0, 100)]
    told = tell("मैं 2 घंटे ओवरटाइम करूँगा", overtime(2), topic="attendance", interaction="2")
    assert say(HI, "overtime_later") in told["say"]


@pytest.mark.parametrize("words", ["आज पूरा दिन काम किया, ओवरटाइम का पैसा नहीं मिला", "Did a full day today, but the overtime money was not given."])
def test_overtime_money_that_did_not_come_changes_no_hours(mark, call, db, words):
    mark(minutes=120)
    phone = call()
    phone.speak(words, FULL, topic="attendance")
    assert not [note for note in rows(db, Call)[-1].noted if note["topic"] == "attendance"] and register(db) == [(2, 120, 100)]


def test_what_waits_for_the_manager_is_told_with_the_day(mark, call):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone.yes()
    told = call().speak("मेरी आज की हाज़िरी क्या है?", {"what": "attendance", "day": "today"}, topic="my_records")
    assert say_overtime(HI, 0) in told and say_overtime(HI, 120) in told and "जाँच अभी बाकी है" in told


@pytest.mark.parametrize(
    ("language", "words"),
    [
        (HI, "2 घंटे ओवरटाइम लिख दीजिएगा"), (HI, "2 घंटे ओवरटाइम था, लिख देंगे क्या"), (MR, "2 तास ओव्हरटाइम होता, लिहून ठेवा"),
        (EN, "I need to add 2 hours of overtime"), (EN, "Will you write 2 hours of overtime"), ("ta-IN", "இல்லை, ஒரு மணி நேரம் தான் ஓவர்டைம்"),
    ],
)
def test_a_request_to_write_it_down_is_no_work_to_come(mark, call, db, language, words):
    mark(language)
    told = unescape(call().speak(words, FULL, topic="attendance", language=language))
    assert say(language, "overtime_later") not in told and "attendance" in [note["topic"] for note in rows(db, Call)[-1].noted]


def test_a_no_beside_work_to_come_is_not_the_whole_answer(mark, call, db):
    mark()
    told = call().speak("आज जाना नहीं है 2 घंटे ओवरटाइम करूँगा", FULL, topic="attendance")
    assert say(HI, "overtime_later") in told and register(db) == [(2, 0, 100)]


def test_a_correction_approved_before_it_is_taken_back_stays_until_the_manager_looks(mark, call, db, client):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone.yes()
    phone = call()
    phone.speak("ओवरटाइम नहीं किया", overtime(0), topic="attendance")
    client.post(f"/review/{rows(db, Review)[0].id}", data={"decision": "approved"})
    phone.yes()
    db.expire_all()
    assert register(db)[0][:2] == (2, 120) and waiting(db) == [(2, 0)]


@pytest.mark.parametrize(
    "words",
    [
        "मी २ तास ओव्हरटाइम करत आहे", "मी २ तास ओव्हरटाइम करतो", "मला २ तास ओव्हरटाइम करावा लागेल", "मैं दो घंटे ओवरटाइम कर रहा हूँ", "2 घंटे ओवरटाइम होने वाला है",
        "I am doing 2 hours of overtime", "I want to do 2 hours of overtime", "நான் 2 மணி நேரம் ஓவர்டைம் செய்கிறேன்", "నేను 2 గంటలు ఓవర్‌టైమ్ చేస్తున్నాను", "আমি ২ ঘণ্টা ওভারটাইম করছি",
    ],
)
def test_work_that_is_not_finished_is_not_written_as_worked(mark, call, db, words):
    mark()
    told = unescape(call().speak(words, overtime(2), topic="attendance"))
    assert when(words) == "later" and any(say(language, "overtime_later") in told for language in LANGUAGES)
    assert rows(db, Call)[-1].noted == []


@pytest.mark.parametrize("words", ["दोन ते तीन तास ओव्हरटाइम केला", "दो तीन घंटे ओवरटाइम किया", "2-3 hours of overtime done", "இரண்டு முதல் மூன்று மணி நேரம் ஓவர்டைம் செய்தேன்"])
def test_two_to_three_hours_is_no_number(words):
    assert when(words) == "worked" and hours_in(words) == 0


@pytest.mark.parametrize(
    ("language", "words", "answer"),
    [(HI, "एक घंटा ओवरटाइम किया और एक घंटा और करूँगा", "एक घंटा हो गया"), (EN, "I did one hour of overtime and will do two more hours", "One hour is done")],
)
def test_some_done_and_some_to_come_is_asked_about(mark, call, db, language, words, answer):
    mark(language)
    phone = call()
    assert say(language, "ask_overtime_done") in phone.speak(words, overtime(1), topic="attendance", language=language)
    assert say_overtime(language, 60) in phone.speak(answer, overtime(1), topic="attendance", language=language)
    phone.yes(language=language)
    assert waiting(db) == [(2, 60)]


def test_a_no_about_something_else_takes_no_overtime_away(mark, call, db):
    mark(minutes=120)
    assert say(HI, "bad_overtime") in call().speak("ओवरटाइम भी किया, खाना नहीं मिला", overtime(0), topic="attendance")
    assert rows(db, Call)[-1].noted == []


def test_worked_hours_stay_when_the_day_changes_after_talk_of_later(mark, call, db):
    mark()
    phone, change = call(), {"does": {"changes": 0.95}}
    phone.speak("1 घंटा ओवरटाइम किया", overtime(1), topic="attendance")
    phone.speak("और 2 घंटे ओवरटाइम करूँगा", overtime(2), topic="attendance", **change)
    told = phone.speak("आज आधा दिन था", NOTHING | {"part": "half"}, topic="attendance", **change)
    assert say(HI, "overtime_later") not in told and say_overtime(HI, 60) in told
    phone.yes()
    assert waiting(db) == [(1, 60)]


@pytest.mark.parametrize("words", ["ओवरटाइम हटा दो", "मेरा 2 घंटे का ओवरटाइम रद्द कर दो", "cancel the overtime"])
@pytest.mark.parametrize("what", ["attendance", "not_said"])
def test_taking_out_the_overtime_never_takes_out_the_day(mark, call, db, words, what):
    mark(minutes=120)
    phone = call()
    told = phone.speak(words, {"what": what}, topic="cancel")
    assert say_overtime(HI, 120) in told and say_overtime(HI, 0) in told
    phone.yes()
    assert register(db) == [(2, 120, 100)] and waiting(db) == [(2, 0)]


def test_a_day_that_is_noted_stays_without_its_overtime(call, db):
    phone = call()
    phone.speak("आज पूरा दिन और 2 घंटे ओवरटाइम किया", overtime(2, "full"), topic="attendance")
    phone.speak("ओवरटाइम हटा दो", overtime(0), topic="attendance", does={"removes": 0.95})
    phone.yes()
    assert [(row.half_days, row.overtime_minutes) for row in rows(db, Attendance)] == [(2, 0)]


def test_a_day_changed_later_takes_back_what_still_waits(mark, call, db):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone.yes()
    phone = call()
    phone.speak("आज आधा दिन ही काम किया", NOTHING | {"part": "half"}, topic="attendance")
    phone.yes()
    assert register(db)[0][:2] == (1, 0) and waiting(db) == []


def test_the_manager_compares_with_the_day_as_it_is_now(mark, call, client, db):
    mark()
    phone = call()
    phone.speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "60"})
    phone.yes()
    assert "2 h overtime, in place of full day, overtime 1 h" in client.get("/review").text
    client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "30"})
    assert "The register was changed after this was told" in client.get("/review").text


def test_a_call_that_breaks_off_and_the_next_one_make_one_correction(mark, call, db):
    mark()
    call().speak("2 घंटे ओवरटाइम किया", overtime(2), topic="attendance")
    phone = call()
    assert waiting(db) == [(2, 120)]
    phone.speak("3 घंटे ओवरटाइम किया", overtime(3), topic="attendance")
    phone.yes()
    db.expire_all()
    assert waiting(db) == [(2, 180)] and register(db) == [(2, 0, 100)]


@pytest.mark.parametrize(("words", "minutes"), [("मैंने 2 घंटे ओवरटाइम किया", 120), ("मैं 2 घंटे ओवरटाइम करूँगा", None)])
def test_overtime_that_a_model_takes_for_a_question_is_still_heard(mark, call, db, words, minutes):
    mark()
    told = call().speak(words, overtime(2), topic="my_records")
    assert (say_overtime(HI, 120) if minutes else say(HI, "overtime_later")) in told
    assert [note["fields"]["overtime_minutes"] for note in rows(db, Call)[-1].noted] == ([minutes] if minutes else [])


def test_a_question_about_overtime_is_answered(mark, call, db):
    mark(minutes=60)
    told = call().speak("आज मैंने कितने घंटे ओवरटाइम किया?", {"what": "attendance", "day": "today"}, topic="my_records")
    assert say_overtime(HI, 60) in told and rows(db, Call)[-1].noted == []
