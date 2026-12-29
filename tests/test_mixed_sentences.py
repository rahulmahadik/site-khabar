"""Several things in one sentence, spoken or typed: nothing is guessed, nothing is lost, and only what is not clear is asked."""

import json
from datetime import date

import pytest
from sqlmodel import select

from app import round_words, samples, two_days
from app.clock_words import hours_said, surely_said, was_said
from app.languages import LANGUAGES, say, say_date
from app.models import Alert, Attendance, Call, DayTimes, Report, Ride
from app.sarvam import Heard, time_left
from app.typed import SECONDS, in_own_letters
from tests.conftest import PIN, sign_in_as
from tests.test_hours import at, clock, ride, set_hours, told  # noqa: F401
from tests.test_work_round import kept, work  # noqa: F401
from tests.test_worker_line import ADVANCE, HALF, TOOLS, rows

WHOLE_DAY = {**HALF, "part": "full"}
TOMORROW = {"first_day": "tomorrow", "first_date": 0, "first_month": 0, "last_day": "not_said", "last_date": 0, "last_month": 0, "number_of_days": 1, "summary": "छुट्टी", "summary_en": "Leave"}
CAME_LATE = [
    ("mr-IN", "मी आज जेवणानंतर आलो", "सव्वा दोनला", "2:15"),
    ("ta-IN", "இன்னைக்கு மதியத்துக்கு அப்புறம் தான் வந்தேன்", "மூணு மணிக்கு", "3:00"),
    ("bn-IN", "আজ দুপুরের পরে এসেছি", "আড়াইটায়", "2:30"),
    ("en-IN", "I only came after lunch today", "at half past one", "1:30"),
]


@pytest.mark.parametrize(("typed", "letters", "code"), [
    ("aaj hathoda toot gaya naya chahiye", "आज हथौड़ा टूट गया नया चाहिए", "hi-IN"),
    ("udya mala sutti pahije", "उद्या मला सुट्टी पाहिजे", "mr-IN"),
    ("enakku 2 kaiyurai venum", "எனக்கு 2 கையுறை வேணும்", "ta-IN"),
])
def test_words_typed_in_english_letters_are_read_in_their_own(sarvam, typed, letters, code):
    sarvam.script = {"letters": Heard(letters, code)}
    assert in_own_letters(sarvam, typed, "hi-IN") == Heard(letters, code)


@pytest.mark.parametrize(("typed", "letters"), [
    # The number is different, or half of the sentence is missing.
    ("mujhe 200 rupaye advance chahiye", "मुझे 2000 रुपये एडवांस चाहिए"),
    ("mujhe kal chhutti chahiye aur ek naya helmet bhi chahiye", "मुझे कल छुट्टी चाहिए"),
    ("mujhe kal chhutti chahiye", "I need leave tomorrow"),
])
def test_letters_that_change_the_words_are_not_taken(sarvam, typed, letters):
    sarvam.script = {"letters": Heard(letters, "hi-IN")}
    assert in_own_letters(sarvam, typed, "hi-IN").text == typed


@pytest.mark.parametrize("typed", ["I need two pairs of gloves", "मुझे दस्ताने चाहिए", "haan ji", "1001"])
def test_words_that_need_no_other_letters_cost_nothing(sarvam, typed):
    assert in_own_letters(sarvam, typed, "hi-IN").text == typed and sarvam.calls == []


def test_without_the_letters_the_words_stay_as_typed(sarvam):
    sarvam.fail_on = {"letters"}
    assert in_own_letters(sarvam, "mujhe kal chhutti chahiye", "hi-IN") == Heard("mujhe kal chhutti chahiye", "en-IN")


@pytest.mark.parametrize(("time", "words"), [
    ("8:30", "साढ़े आठ बजे आया"), ("8:45", "पौने नौ बजे पहुँचा"), ("10:15", "सव्वा दहाला आलो"), ("8:30", "எட்டரை மணிக்கு வந்தேன்"),
    ("7:00", "ఏడు గంటలకు వచ్చాను"), ("9:00", "ಒಂಬತ್ತು ಗಂಟೆಗೆ ಬಂದೆ"), ("6:30", "came at 6.30"), ("17:00", "পাঁচটায় বেরিয়েছি"), ("8:00", "સવારે આઠ વાગ્યે આવ્યો"),
    ("9:00", "ਨੌਂ ਵਜੇ ਆਇਆ"), ("10:00", "പത്ത് മണിക്ക് വന്നു"), ("7:00", "ସାତଟାରେ ଆସିଲି"), ("17:30", "left at 1730"),
])
def test_a_clock_time_that_was_said_counts(time, words):
    assert was_said(time, words)


@pytest.mark.parametrize(("time", "words"), [
    ("14:00", "दोपहर के बाद आया"), ("14:00", "जेवणानंतर आलो"), ("13:00", "மதியத்துக்கு அப்புறம் வந்தேன்"), ("18:00", "సాయంత్రం వెళ్ళాను"), ("18:00", "ಸಂಜೆ ಹೋದೆ"),
    ("10:00", "I came late"), ("2:00", "after lunch"), ("9:00", "সকালে দেরিতে এসেছি"), ("18:00", "સાંજે નીકળ્યો"), ("6:00", "ਸਵੇਰੇ ਜਲਦੀ ਆਇਆ"), ("12:00", "ഉച്ചയ്ക്ക് വന്നു"),
])
def test_a_part_of_the_day_is_no_clock_time(time, words):
    assert not was_said(time, words)


def test_no_hour_is_read_into_other_words():
    assert hours_said("दोपहर के बाद आया, दोनों दस्ताने फट गए") == set()


@pytest.mark.parametrize(("language", "words", "answer", "time"), CAME_LATE)
def test_after_noon_is_asked_and_never_becomes_an_hour(call, db, clock, language, words, answer, time):  # noqa: F811
    clock(at(18))
    set_hours(db)
    phone = call()
    asked = phone.speak(words, told("2:00", came_part="afternoon"), times=0.96, attendance=0.2, parts=[("attendance", words)], language=language)
    assert say(language, "ask_times") in asked and say(language, "bad_time") not in asked
    phone.speak(answer, told(time, came_part="afternoon"), times=0.9, came=0.95, language=language)
    phone.yes(language=language)
    hour, minute = map(int, time.split(":"))
    assert [row.came for row in rows(db, DayTimes)] == [(hour + 12) * 60 + minute]
    assert rows(db, Attendance) == []


@pytest.mark.parametrize(("words", "language", "half", "half_past"), [
    ("आज देर से आया पर काम किया", "hi-IN", "आधा दिन", "साढ़े दस बजे"),
    ("I came late today but I worked", "en-IN", "half a day", "half past ten"),
])
def test_a_full_day_that_nobody_told_is_asked(call, db, words, language, half, half_past):
    question = say(language, "ask_part")
    phone = call()
    asked = phone.speak(words, WHOLE_DAY, topic="attendance", times=0.95, parts=[("attendance", words)], language=language)
    assert question in asked and rows(db, Attendance) == []
    asked = phone.speak(half, HALF, told("10:00"), topic="attendance", half=0.95, language=language)
    assert say(language, "ask_times") in asked
    phone.speak(half_past, told("10:30"), times=0.9, came=0.95, language=language)
    phone.yes(language=language)
    assert [row.half_days for row in rows(db, Attendance)] == [1] and [row.came for row in rows(db, DayTimes)] == [630]


def test_a_full_day_that_was_told_is_noted_also_with_a_time(call, db):
    phone = call()
    words = "देर से आया पर पूरा दिन काम किया"
    phone.speak(words, WHOLE_DAY, topic="attendance", times=0.7, parts=[("attendance", words)])
    phone.yes()
    assert [row.half_days for row in rows(db, Attendance)] == [2]


@pytest.mark.parametrize(("words", "yesterday", "today"), [
    ("काल मी आलो नाही, आज फक्त दुपारपर्यंत काम केलं", "काल मी आलो नाही", "आज फक्त दुपारपर्यंत काम केलं"),
    ("আজ অর্ধেক দিন করেছি", "", ""),
    ("গতকাল আসিনি আর আজ অর্ধেক দিন করেছি", "গতকাল আসিনি আর", "আজ অর্ধেক দিন করেছি"),
    ("நேற்று வரல, இன்று அரை நாள் வேலை செய்தேன்", "நேற்று வரல", "இன்று அரை நாள் வேலை செய்தேன்"),
    ("I was sick yesterday, today I worked until noon", "I was sick yesterday", "today I worked until noon"),
])
def test_yesterday_and_today_are_told_apart(words, yesterday, today):
    assert two_days.by_day(words) == ({"yesterday": yesterday, "today": today} if today else {})


@pytest.mark.parametrize(("language", "words"), [
    ("hi-IN", "कल बुखार था, नहीं आया, आज आधा दिन किया"),
    ("ta-IN", "நேற்று வரல, இன்று அரை நாள் வேலை செய்தேன்"),
    ("en-IN", "I did not come yesterday, today I worked half a day"),
])
def test_two_days_in_one_sentence_are_two_records(call, db, language, words):
    """Even when the model makes one part of them and takes the wrong day for one."""
    phone = call()
    phone.speak(words, {**WHOLE_DAY, "part": "absent"}, {**HALF, "day": "yesterday"}, topic="attendance", two_days=0.95, parts=[("attendance", words)], language=language)
    phone.yes(language=language)
    assert [(row.day.day, row.half_days) for row in rows(db, Attendance)] == [(25, 1)]
    assert [(report.topic, report.leave_from.day, report.leave_to.day) for report in rows(db, Report)] == [("leave", 24, 24)]


@pytest.mark.parametrize(("language", "words", "asked"), [
    ("hi-IN", "ओवरटाइम का पैसा नहीं आया, घर पे शादी है इसलिए दो हज़ार एडवांस चाहिए", ("advance", ADVANCE)),
    ("bn-IN", "গত মাসের মজুরি পাইনি, আর দুটো হেলমেট লাগবে", ("tools", TOOLS)),
    ("en-IN", "My overtime money has not come, and I need two helmets", ("tools", TOOLS)),
])
def test_pay_that_did_not_come_reaches_the_manager_beside_a_request(call, db, language, words, asked):
    topic, record = asked
    told_of = words.split(",")[0]
    phone = call()
    note = {"title_en": "Missing pay", "summary_en": "Pay has not come", "read_back": told_of}
    phone.speak(words, record, note, topic=topic, unpaid=0.95, parts=[(topic, words.split(", ")[1])], language=language)
    phone.yes(language=language)
    assert {report.topic for report in rows(db, Report)} == {topic, "wish"}


def test_the_sum_alone_does_not_settle_missing_pay(call, db):
    phone = call()
    words = "मेरी पगार अब तक नहीं आई"
    phone.speak(words, {"title_en": "Missing pay", "summary_en": "My pay has not come", "read_back": words}, topic="wages", unpaid=0.96, parts=[("wages", words)])
    phone.yes()
    assert [report.topic for report in rows(db, Report)] == ["wish"]


MIXED_DANGERS = [
    ("hi-IN", "आज जल्दी निकलना है, गाड़ी भी लेट है, और मिक्सर का तार कटा हुआ है", "मिक्सर का तार कटा हुआ है"),
    ("te-IN", "నాకు రేపు సెలవు కావాలి, మరియు పరంజా ఊగుతోంది", "పరంజా ఊగుతోంది"),
    ("en-IN", "I need leave tomorrow, and the drill sparks when I start it", "the drill sparks when I start it"),
]


@pytest.mark.parametrize(("language", "words", "danger"), MIXED_DANGERS)
def test_the_alert_shows_the_danger_first_and_all_words_below(call, db, client, language, words, danger):
    """The model that splits took the danger for a broken tool."""
    first = words.removesuffix(danger).strip(" ,")
    parts = [("leave", first), ("tools", danger)]
    phone = call()
    phone.speak(words, topic="safety", danger=0.95, which={"2": 0.95}, needs=0.05, parts=parts, language=language)
    [alert] = rows(db, Alert)
    assert alert.said.strip(" .।").casefold() == danger.casefold()
    page = client.get("/live").text
    english = alert.said if language == "en-IN" else f"[en-IN] {alert.said}"
    assert 0 < page.index(english) < page.index(words)
    assert "tools" not in {report.topic for report in rows(db, Report)}


def test_a_danger_with_a_real_need_keeps_both(call, db):
    words = "मेरी सेफ़्टी बेल्ट कट गई है, नई चाहिए"
    phone = call()
    phone.speak(words, topic="safety", danger=0.95, needs=0.95, parts=[("tools", words)])
    phone.yes(TOOLS)
    phone.yes()
    assert {report.topic for report in rows(db, Report)} == {"safety", "tools"}


@pytest.mark.parametrize(("language", "words"), [
    ("mr-IN", "आज माझी गाडी चुकली आहे"), ("kn-IN", "ಇವತ್ತು ಬಸ್ ತಪ್ಪಿತು"), ("en-IN", "I missed the bus today"),
])
@pytest.mark.parametrize("hour", [8, 17])
def test_a_ride_without_a_way_is_asked_at_any_hour(call, db, clock, language, words, hour):  # noqa: F811
    clock(at(hour))
    set_hours(db)
    phone = call()
    assert say(language, "ask_way") in phone.speak(words, ride("missed", way="not_said"), topic="transport", language=language)
    phone.speak("1", ride("missed"), transport=0.9, language=language)
    phone.yes(language=language)
    assert [row.way for row in rows(db, Ride)] == ["to_site"]


HALF_CLEAR = [
    ("hi-IN", "रमेश तार हटाएगा, वो छत साफ़ करेगा", ("रमेश", "Ramesh", "", "तार हटाना", "Remove the wire"), ("", "", "", "छत साफ़ करना", "Clean the roof")),
    ("mr-IN", "रमेश तारा काढेल, आणि सलीम फरशी धुवेल", ("रमेश", "Ramesh", "", "तारा काढणे", "Remove the wires"), ("सलीम", "Salim", "", "फरशी धुणे", "Wash the floor")),
    ("en-IN", "Ramesh will stack bricks, and Salim will wash the floor", ("Ramesh", "Ramesh", "", "stack bricks", "Stack bricks"), ("Salim", "Salim", "", "wash the floor", "Wash the floor")),
]


@pytest.mark.parametrize(("language", "words", "clear", "unclear"), HALF_CLEAR)
def test_the_clear_part_of_the_work_is_kept_and_the_other_one_asked(work, language, words, clear, unclear):  # noqa: F811
    page = work.gives(words, clear, unclear, language=language)
    about = round_words.line(language, "give_unknown", name=unclear[0]) if unclear[0] else round_words.line(language, "give_who", task=unclear[3])
    assert about in page and round_words.line(language, "give_clear_part") in page
    assert [(one["worker"], one["english"]) for one in json.loads(kept(page)["pending"])] == [(1, clear[4])]


def test_work_typed_in_english_letters(work, sarvam):  # noqa: F811
    letters = Heard("रमेश और सुनीता मिलके रेत उठाएंगे", "hi-IN")
    tasks = [("रमेश", "Ramesh", "", "रेत उठाना", "Carry sand"), ("सुनीता", "Sunita", "", "रेत उठाना", "Carry sand")]
    page = work.gives("ramesh aur sunita milke ret uthayenge", *tasks, script={"letters": letters}, language="hi-IN")
    assert sarvam.said_to_extract == letters.text
    assert [one["worker"] for one in json.loads(kept(page)["pending"])] == [1, 2]


def test_a_number_in_the_task_is_no_id_beside_a_name(work):  # noqa: F811
    page = work.gives("Ramesh brings 20 bags up", ("Ramesh", "Ramesh", "20", "bring 20 bags up", "Bring 20 bags up"), language="en-IN")
    assert [one["worker"] for one in json.loads(kept(page)["pending"])] == [1]


# More mixed and unclear sentences


@pytest.mark.parametrize(("time", "words"), [
    ("8:30", "साढ़े आठ बजे आया"), ("8:45", "पौने नौ बजे पहुँचा"), ("17:00", "পাঁচটায় বেরিয়েছি"), ("9:00", "ஒன்பது மணிக்கு வந்தேன்"), ("7:00", "ସାତଟାରେ ଆସିଲି"), ("6:30", "came at 6.30"), ("8:00", "I came at 8 am"),
])
def test_an_hour_of_the_clock_needs_no_model(time, words):
    assert surely_said(time, words)


@pytest.mark.parametrize(("language", "time", "words"), [
    ("hi-IN", "14:00", "दो दिन से बुखार था, आज दोपहर के बाद आया"), ("hi-IN", "2:00", "दो घंटे लेट आया"), ("bn-IN", "2:00", "দুটো বাস গেল, দুপুরের পরে এসেছি"),
    ("ta-IN", "2:00", "ரெண்டு மணி நேரம் லேட்டா வந்தேன்"), ("en-IN", "12:00", "I brought twelve people with me and we came after lunch"),
    ("hi-IN", "14:30", "आज 2.30 घंटे लेट आया"), ("bn-IN", "3:15", "আজ 3:15 ঘণ্টা দেরিতে এসেছি"), ("en-IN", "1:30", "I came 1.30 hours late today"),
])
def test_a_number_of_something_else_is_no_hour_of_the_clock(call, db, clock, language, time, words):  # noqa: F811
    assert not surely_said(time, words)
    clock(at(18))
    set_hours(db)
    assert say(language, "ask_times") in call().speak(words, told(time, came_part="afternoon"), topic="times", came=0.05, language=language)


@pytest.mark.parametrize(("language", "words", "time", "minutes"), [
    ("ta-IN", "ஒம்பது மணிக்கு வந்தேன்", "9:00", 540), ("te-IN", "ఒంటి గంటకు వచ్చాను", "1:00", 780), ("bn-IN", "নটায় এসেছি", "9:00", 540), ("en-IN", "I came at noon today", "12:00", 720),
])
def test_an_hour_that_only_the_model_knows_is_taken(call, db, clock, language, words, time, minutes):  # noqa: F811
    clock(at(18))
    set_hours(db)
    phone = call()
    phone.speak(words, told(time, came_part="morning" if minutes < 600 else "afternoon"), topic="times", came=0.95, language=language)
    phone.yes(language=language)
    assert [row.came for row in rows(db, DayTimes)] == [minutes]


@pytest.mark.parametrize(("time", "words"), [("2:00", "आज दोपहर के बाद आया"), ("14:00", "मी आज जेवणानंतर आलो")])
def test_the_phone_agent_guesses_no_hour_either(tool, sarvam, db, time, words):
    sarvam.script = {"roughly": 0.95}
    given = {"day": "today", "came": time, "came_part": "afternoon", "left": "", "left_part": "not_said", "for_another_worker": False, "for_employee_id": ""}
    assert "?" in tool("times", words=words, **given)["say"]
    assert db.get(Call, db.exec(select(Call.id)).first()).noted == []


@pytest.mark.parametrize(("words", "script", "noted"), [
    ("आज देर से आया पर काम किया", {"not_all_day": 0.95}, False), ("आज जल्दी निकल गया पर काम किया", {"not_all_day": 0.95}, False),
    ("आज काम किया, सब ठीक रहा", {}, True), ("देर से आया पर पूरा दिन किया", {"not_all_day": 0.95}, True), ("हाँ", {"not_all_day": 0.95}, True),
])
def test_the_phone_agent_notes_no_full_day_that_was_not_said(tool, sarvam, db, words, script, noted):
    sarvam.script = script
    given = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0, "for_another_worker": False, "for_employee_id": ""}
    reply = tool("attendance", words=words, **given)["say"]
    assert (say("hi-IN", "ask_part") in reply) != noted
    assert bool(db.get(Call, db.exec(select(Call.id)).first()).noted) == noted


def test_a_time_told_before_still_counts_for_the_day(call, db, clock):  # noqa: F811
    clock(at(18))
    set_hours(db)
    phone = call()
    phone.speak("आज देर से आया, ग्यारह बजे", told("11:00", came_part="morning"), topic="times")
    assert say("hi-IN", "ask_part") in phone.speak("हाज़िरी लगा दो", WHOLE_DAY, topic="attendance")


@pytest.mark.parametrize("answer", ["दिन भर काम किया", "आठ घंटे काम किया", "रोज़ की तरह सुबह से शाम तक"])
def test_a_full_day_in_other_words_is_an_answer(call, db, answer):
    phone = call()
    words = "आज आठ बजे आया और काम किया"
    records = WHOLE_DAY, told("8:00", came_part="morning")
    asked = phone.speak(words, *records, topic="attendance", times=0.95, parts=[("attendance", "आज काम किया"), ("times", "आठ बजे आया")])
    assert say("hi-IN", "ask_part") in asked
    phone.speak(answer, *records, attendance=0.9, full=0.95)
    phone.yes()
    assert [row.half_days for row in rows(db, Attendance)] == [2]


@pytest.mark.parametrize(("language", "words"), [("hi-IN", "कल आठ बजे आया और काम किया"), ("mr-IN", "काल आठ वाजता आलो आणि काम केलं"), ("en-IN", "Yesterday I came at eight o'clock and worked")])
def test_another_day_is_asked_with_its_date(call, db, language, words):
    records = {**WHOLE_DAY, "day": "yesterday"}, told("8:00", came_part="morning", day="yesterday")
    phone = call()
    asked = phone.speak(words, *records, topic="attendance", times=0.95, parts=[("attendance", words)], language=language)
    assert say(language, "ask_part_on", day=say_date(language, date(2026, 12, 24))) in asked
    db.expire_all()
    draft = db.exec(select(Call)).one().draft
    assert samples.asks_full_or_half(language, draft["read_back"]) and not samples.asks_full_or_half(language, say(language, "ask_times"))


@pytest.mark.parametrize(("language", "words"), [
    ("hi-IN", "आज पूरा दिन काम किया, कल नहीं आऊँगा"), ("bn-IN", "আজ পুরো দিন কাজ করেছি, কাল আসব না"), ("gu-IN", "આજે આખો દિવસ કામ કર્યું, કાલે નહીં આવું"), ("hi-IN", "कल से बुखार है, आज पूरा दिन काम किया"),
])
def test_tomorrow_or_a_reason_is_no_report_about_yesterday(call, db, language, words):
    phone = call()
    phone.speak(words, WHOLE_DAY, topic="attendance", two_days=0.05, parts=[("attendance", words)], language=language)
    phone.yes(language=language)
    assert [(row.day.day, row.half_days) for row in rows(db, Attendance)] == [(25, 2)] and rows(db, Report) == []


def test_one_part_without_the_danger_does_not_become_the_alert(call, db):
    words = "मुझे बुधवार से छुट्टी चाहिए, तार कटा है"
    call().speak(words, topic="safety", danger=0.95, which={"none": 0.9}, parts=[("leave", "मुझे बुधवार से छुट्टी चाहिए")])
    assert [alert.said.strip(" ।") for alert in rows(db, Alert)] == [words]


def test_a_danger_without_any_part_is_still_asked_about(call, db):
    words = "अरे जल्दी आओ जल्दी"
    assert words in call().speak(words, danger=0.95, parts=[("small_talk", words)])
    assert len(rows(db, Alert)) == 1


@pytest.mark.parametrize("answer", ["हाँ", "नहीं"])
def test_a_day_of_work_beside_a_danger_is_noted_after_any_answer(call, db, answer):
    phone = call()
    phone.speak("आज आधा दिन किया, धूल बहुत थी", HALF, topic="attendance", danger=0.95)
    phone.speak(answer, HALF)
    phone.yes()
    assert [row.half_days for row in rows(db, Attendance)] == [1]


@pytest.mark.parametrize(("language", "words", "no"), [
    ("hi-IN", "मुझे कल छुट्टी चाहिए, और ड्रिल से चिंगारी निकलती है", "नहीं"), ("en-IN", "I need leave tomorrow, and the drill sparks when I start it", "no"),
])
def test_no_danger_is_still_a_broken_tool(call, db, language, words, no):
    phone = call()
    first, second = words.split(", ")
    phone.speak(words, topic="safety", danger=0.95, which={"2": 0.95}, parts=[("leave", first), ("tools", second)], language=language)
    phone.speak(no, TOMORROW, TOOLS, language=language)
    phone.yes(language=language)
    assert {report.topic for report in rows(db, Report)} == {"leave", "tools"}


def test_a_guest_reads_only_the_danger(call, db, client):
    words = "दो हज़ार एडवांस चाहिए, और मिक्सर का तार कटा हुआ है"
    call().speak(words, topic="safety", danger=0.95, parts=[("advance", "दो हज़ार एडवांस चाहिए"), ("safety", "मिक्सर का तार कटा हुआ है")])
    assert words in client.get("/live").text
    sign_in_as(client, PIN)
    page = client.get("/live").text
    assert "मिक्सर का तार कटा हुआ है" in page and "एडवांस" not in page


def test_missing_pay_reaches_the_manager_beside_another_wish(call, db):
    words = "पगार नहीं आई, और सुपरवाइज़र गाली देता है"
    phone = call()
    notes = [{"title_en": title, "summary_en": title, "read_back": said} for title, said in zip(("Abuse", "Missing pay"), reversed(words.split(", ")), strict=True)]
    phone.speak(words, *notes, topic="wages", unpaid=0.95, wish=0.9, which={"1": 0.95}, parts=[("wages", words.split(", ")[0]), ("wish", words.split(", ")[1])])
    phone.yes()
    [wish] = rows(db, Report)
    assert wish.topic == "wish" and all(part.removeprefix("और ") in wish.said for part in words.split(", "))


def test_letters_may_not_hold_up_a_danger(sarvam, monkeypatch):
    left = []
    monkeypatch.setattr(sarvam, "in_letters", lambda typed: left.append(time_left()) or Heard(typed, "en-IN"))
    in_own_letters(sarvam, "aag lag gayi hai jaldi aao", "hi-IN")
    assert 0 < left[0] <= SECONDS


@pytest.mark.parametrize(("language", "words"), [("hi-IN", "आज दोपहर के बाद आया"), ("mr-IN", "मी आज जेवणानंतर आलो"), ("en-IN", "I came after lunch today")])
def test_a_half_day_that_nobody_told_is_asked_too(call, db, language, words):
    asked = call().speak(words, HALF, topic="attendance", times=0.95, half=0.05, parts=[("attendance", words)], language=language)
    assert say(language, "ask_part") in asked and rows(db, Attendance) == []


def test_only_words_about_two_days_are_read_for_one():
    assert two_days.only("today", "ఈ రోజు ఒంట్లో బాగాలేక రాలేదు") == "" == two_days.only("", "कल और आज काम किया")
    assert "today" in two_days.only("today", "कल और आज काम किया")


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_answer_half_a_day_is_never_doubted(call, db, language):
    phone = call()
    words = "मी आज जेवणानंतर आलो"
    phone.speak(words, HALF, topic="attendance", times=0.95, half=0.05, parts=[("attendance", words)], language=language)
    phone.speak(say(language, "half"), HALF, told("10:00"), topic="attendance", half=0.0, language=language)
    assert [one["fields"]["half_days"] for one in rows(db, Call)[-1].noted if one["topic"] == "attendance"] == [1]
