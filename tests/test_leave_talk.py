"""A leave can come in pieces: the day, the reason, and short answers to what is still open."""

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, ways
from app.leave_answers import LeaveAnswer, as_leave, leave_of_both, refuses_a_day
from app.models import Call, Report
from app.taking_out import is_unwanted
from app.topics import LeaveShape
from tests.conftest import person

HI = "hi-IN"
EMPTY = dict.fromkeys(["first_day", "last_day"], "not_said") | dict.fromkeys(["first_date", "first_month", "last_date", "last_month", "number_of_days"], 0) | {"summary": "", "summary_en": ""}
DAY, REASON = "कल मैं नहीं आ पाऊँगा", "बच्चे को डॉक्टर के पास ले जाना है"
TOMORROW, NOTHING = {"first_day": "tomorrow", "summary": DAY}, {"first_day": "not_said", "summary": REASON}
# How the model reads a short answer.
UNSAID = dict.fromkeys(["only_day", "from_day", "until_day"], "not_said") | dict.fromkeys(["date", "month", "until_date", "until_month", "number_of_days"], 0)
NEED = "मुझे छुट्टी चाहिए"
QUESTIONS = [line for key in ("ask_leave_start", "ask_leave_length") for line in ways(HI, key)]


def answered(in_plain_english, **days):
    return UNSAID | {"in_plain_english": in_plain_english} | days


def leaves(db):
    db.expire_all()
    call = db.exec(select(Call).order_by(Call.created_at.desc())).first()
    return [(note["fields"]["leave_from"][5:], note["fields"]["leave_to"][5:]) for note in call.noted if note["topic"] == "leave"]


@pytest.fixture
def told(tell, db):
    """Says something and returns the answer with the leaves that are noted. Tests begin on Friday, 25 December."""

    def use(words, *records, **script):
        answer = tell(words, *(record if {"in_plain_english", "part"} & set(record) else EMPTY | record for record in records), **({"leave": 0.95, "one_leave": 0.9} | script))["say"]
        return answer, leaves(db)

    return use


@pytest.mark.parametrize("parts", [[(DAY, TOMORROW), (REASON, NOTHING)], [(REASON, NOTHING), (DAY, TOMORROW)]])
def test_a_day_that_is_noted_is_never_asked_for(told, db, parts):
    """The reason came as a leave of its own, before or after the day."""
    words = ", ".join(said for said, _shape in parts)
    answer, noted = told(words, *(shape for _said, shape in parts), parts=[("leave", said) for said, _shape in parts])
    assert noted == [("12-26", "12-26")] and not any(line in answer for line in QUESTIONS)
    note = db.exec(select(Call).order_by(Call.created_at.desc())).first().noted[0]
    assert DAY in note["fields"]["summary"] and REASON in note["fields"]["summary"]


def test_the_reason_can_come_in_the_next_sentence(told):
    told(DAY, TOMORROW)
    answer, noted = told(REASON, NOTHING)
    assert noted == [("12-26", "12-26")] and not any(line in answer for line in QUESTIONS)


@pytest.mark.parametrize("words, days, noted", [
    ("बुधवार तक", {"in_plain_english": "until Wednesday", "until_day": "wednesday"}, [("12-26", "12-30")]),
    ("दो दिन की", {"in_plain_english": "of two days", "number_of_days": 2}, [("12-26", "12-27")]),
    ("बुधवार को भी", {"in_plain_english": "on Wednesday too", "only_day": "wednesday"}, [("12-26", "12-26"), ("12-30", "12-30")]),
])
def test_a_few_more_words_about_a_leave_that_is_noted(told, words, days, noted):
    told(DAY, TOMORROW)
    assert told(words, UNSAID | days)[1] == noted


@pytest.mark.parametrize("words, days, noted", [
    ("सिर्फ़ कल का एक दिन", {"in_plain_english": "only one day, tomorrow", "only_day": "tomorrow", "number_of_days": 1}, ("12-26", "12-26")),
    ("बुधवार तक", {"in_plain_english": "until Wednesday", "until_day": "wednesday"}, ("12-26", "12-30")),
    ("नहीं, दो दिन", {"in_plain_english": "no, two days", "number_of_days": 2}, ("12-26", "12-27")),
])
def test_only_tomorrow_is_never_heard_as_yesterday(told, db, words, days, noted):
    """The word for both days sounds like a day of work, and the question about the leave tells them apart."""
    told(DAY, TOMORROW)
    answer, found = told(words, UNSAID | days, leave=0.3, attendance=0.95, leave_days=0.9)
    assert found == [noted] and answer.count("छुट्टी") == 1
    call = db.exec(select(Call).order_by(Call.created_at.desc())).first()
    assert [note["topic"] for note in call.noted] == ["leave"]


def test_a_day_of_work_after_a_leave_is_a_day_of_work(told, db):
    told(DAY, TOMORROW)
    worked = {"day": "yesterday", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0, "overtime_later": False}
    assert told("कल पूरा दिन काम किया", worked, leave=0.1, attendance=0.95, leave_days=0.1)[1] == [("12-26", "12-26")]
    call = db.exec(select(Call).order_by(Call.created_at.desc())).first()
    assert [note["topic"] for note in call.noted] == ["leave", "attendance"]


MONDAY_AND_WEDNESDAY = ("सोमवार को छुट्टी", {"first_day": "monday"}), ("बुधवार को छुट्टी", {"first_day": "wednesday"})


def test_a_change_of_one_leave_leaves_the_other(told):
    told(", ".join(said for said, _shape in MONDAY_AND_WEDNESDAY), *(shape for _said, shape in MONDAY_AND_WEDNESDAY), parts=[("leave", said) for said, _shape in MONDAY_AND_WEDNESDAY])
    both = [("12-28", "12-28"), ("12-30", "12-30")]
    answer, noted = told("पहली वाली बदल दो", EMPTY, answered("change the first one"), EMPTY, does={"changes": 0.95}, which={"1": 0.95})
    assert noted == both and ways(HI, "what_to_change")[0] in answer


@pytest.mark.parametrize("at_once", [True, False])
def test_leave_next_month_is_another_leave(told, at_once):
    """No field holds the month, and the days that are noted do not grow in silence."""
    later = "अगले महीने शादी के लिए दस दिन की छुट्टी चाहिए"
    ten_days = {"number_of_days": 10, "summary": later}
    if at_once:
        answer, noted = told(f"{DAY}, {later}", TOMORROW, ten_days, parts=[("leave", DAY), ("leave", later)], one_leave=0.05)
    else:
        told(DAY, TOMORROW)
        answer, noted = told(later, ten_days, one_leave=0.05)
    assert noted == [("12-26", "12-26")] and answer.endswith(ways(HI, "ask_leave_start")[0])


def test_the_days_of_another_leave_are_not_those_of_the_first(told):
    told(DAY, TOMORROW)
    told("एक और छुट्टी चाहिए अलग से", EMPTY, does={"separate": 0.95}, one_leave=0.05)
    assert told("दो दिन की", answered("of two days", number_of_days=2))[1] == [("12-26", "12-26")]
    assert told("बुधवार से", answered("from Wednesday", from_day="wednesday"))[1] == [("12-26", "12-26"), ("12-30", "12-31")]


def test_the_reason_can_come_with_a_tool_of_its_own(tool, sarvam, db):
    sarvam.script["one_leave"] = 0.9
    tool("leave", first_day="tomorrow", number_of_days=1, summary=DAY)
    answer = tool("leave", summary=REASON)["say"]
    assert leaves(db) == [("12-26", "12-26")] and not any(line in answer for line in QUESTIONS)


@pytest.mark.parametrize("pieces, noted", [
    ([("कल से छुट्टी चाहिए", {"first_day": "tomorrow"}), ("दो दिन की", {"first_day": "not_said", "number_of_days": 2})], [("12-26", "12-27")]),
    ([("दो दिन की छुट्टी चाहिए", {"first_day": "not_said", "number_of_days": 2}), ("सोमवार से", {"first_day": "monday"})], [("12-28", "12-29")]),
    ([("सोमवार को छुट्टी", {"first_day": "monday"}), ("बुधवार को छुट्टी", {"first_day": "wednesday"})], [("12-28", "12-28"), ("12-30", "12-30")]),
    ([("सोमवार को छुट्टी", {"first_day": "monday"}), (REASON, NOTHING), ("बुधवार को छुट्टी", {"first_day": "wednesday"})], [("12-28", "12-28"), ("12-30", "12-30")]),
])
def test_pieces_make_one_leave_and_two_days_make_two(told, pieces, noted):
    answer, found = told(", ".join(said for said, _shape in pieces), *(shape for _said, shape in pieces), parts=[("leave", said) for said, _shape in pieces])
    assert found == noted and not any(line in answer for line in QUESTIONS)


ONLY_TOMORROW, FROM_TOMORROW = answered("only tomorrow", only_day="tomorrow"), answered("from tomorrow", from_day="tomorrow")
UNTIL_WEDNESDAY = answered("until Wednesday", until_day="wednesday")


@pytest.mark.parametrize("answers, noted", [
    ([("सिर्फ़ कल", ONLY_TOMORROW)], ("12-26", "12-26")),
    ([("कल से दो दिन", answered("two days from tomorrow", from_day="tomorrow", number_of_days=2))], ("12-26", "12-27")),
    ([("कल से बुधवार तक", answered("from tomorrow until Wednesday", from_day="tomorrow", until_day="wednesday"))], ("12-26", "12-30")),
    ([("एक दिन", answered("one day", number_of_days=1)), ("सोमवार", answered("Monday", only_day="monday"))], ("12-28", "12-28")),
    ([("कल से", FROM_TOMORROW), ("बुधवार तक", UNTIL_WEDNESDAY)], ("12-26", "12-30")),
    ([("कल से", FROM_TOMORROW), ("बुधवार", answered("Wednesday", only_day="wednesday"))], ("12-26", "12-30")),
    ([("कल से", FROM_TOMORROW), ("सिर्फ़ कल", ONLY_TOMORROW)], ("12-26", "12-26")),
    ([("बुधवार तक", UNTIL_WEDNESDAY), ("कल से", FROM_TOMORROW)], ("12-26", "12-30")),
    ([("बुधवार तक", UNTIL_WEDNESDAY), ("कल", answered("tomorrow", only_day="tomorrow"))], ("12-26", "12-30")),
    ([("कल से", FROM_TOMORROW), ("नहीं कल नहीं, सोमवार को", answered("no, not tomorrow, on Monday", only_day="monday"))], ("12-28", "12-28")),
    ([("28 तारीख से तीन दिन", answered("three days from the twenty-eighth", from_day="date", date=28, number_of_days=3))], ("12-28", "12-30")),
])
def test_short_answers_are_added_up(told, sarvam, answers, noted):
    answer, found = told(NEED, EMPTY)
    assert found == [] and answer.endswith(ways(HI, "ask_leave_start")[0])
    asked = []
    for words, days in answers:
        assert found == []
        asked.append(answer)
        answer, found = told(words, days)
        assert sarvam.said_to_extract == words
    assert found == [noted] and len(set(asked)) == len(asked)
    assert not any(line in " ".join([*asked, answer]) for line in ways(HI, "say_again"))


@pytest.mark.parametrize("answer, days", [
    # The model adds a day, or tells one day twice.
    (answered("until Friday", from_day="today", until_day="friday"), ("not_said", "friday")),
    (answered("until Friday", from_day="friday", until_day="friday"), ("not_said", "friday")),
    (answered("Friday", from_day="friday"), ("friday", "friday")),
    (answered("from Friday", from_day="friday"), ("friday", "not_said")),
    (answered("the 5th of January", only_day="date", date=5, month=1), ("date", "date")),
    (answered("I do not know", only_day="date"), ("not_said", "not_said")),
    (answered("the day after tomorrow", only_day="day_after_tomorrow"), ("day_after_tomorrow", "day_after_tomorrow")),
])
def test_only_what_was_said_counts(answer, days):
    leave = as_leave(LeaveAnswer(**answer), "")
    assert (leave["first_day"], leave["last_day"]) == days


def test_what_the_small_form_cannot_read_is_read_like_a_request(told):
    told(NEED, EMPTY)
    dates = EMPTY | {"first_day": "date", "first_date": 28, "last_day": "date", "last_date": 30}
    assert told("28 तारीख से 30 तारीख तक", answered(""), dates)[1] == [("12-28", "12-30")]


def test_an_answer_that_names_no_day_is_asked_for_in_other_words_and_then_goes_to_a_person(told, db):
    first = told(NEED, EMPTY)[0]
    second, third = (told(words, answered("there is work at home"), EMPTY)[0] for words in ("घर पर काम है थोड़ा सा", "घर में ज़रूरी काम है"))
    assert first.endswith(ways(HI, "ask_leave_start")[0]) and second == ways(HI, "ask_leave_start")[1]
    assert not any(line in third for line in QUESTIONS)
    call = db.exec(select(Call).order_by(Call.created_at.desc())).first()
    assert [note["topic"] for note in call.noted] == ["message"] and NEED in call.noted[0]["fields"]["summary"]


def test_a_reason_that_nobody_could_sort_goes_with_the_leave(told, db):
    """It is not asked about, and the manager reads it."""
    english = {"summary_en": "I cannot come tomorrow"}, {"summary_en": "The child has to go to the doctor", "first_day": "friday"}
    answer, noted = told(f"{DAY}, {REASON}", TOMORROW | english[0], NOTHING | english[1], parts=[("leave", DAY), ("not_clear", REASON)], why=0.9)
    assert noted == [("12-26", "12-26")] and REASON not in answer
    note = db.exec(select(Call).order_by(Call.created_at.desc())).first().noted[0]
    assert note["fields"]["summary"] == f"{DAY} / {REASON}"
    assert note["fields"]["summary_en"] == "I cannot come tomorrow / The child has to go to the doctor"


def test_an_open_end_stays_open_when_the_start_is_told():
    """Not a single day: nobody said when it ends."""
    assert leave_of_both(EMPTY, EMPTY | {"first_day": "tomorrow"}) == LeaveShape(**EMPTY | {"first_day": "tomorrow"})


@pytest.mark.parametrize("language", sorted(LANGUAGES))
def test_both_questions_have_a_second_wording(language):
    for key in ("ask_leave_start", "ask_leave_length"):
        assert len(set(ways(language, key))) == 2


TWO_DAYS = "मुझे दो दिन की छुट्टी चाहिए"


@pytest.mark.parametrize("does", [{}, {"separate": 0.8}])
@pytest.mark.parametrize("at_once", [True, False])
def test_the_number_of_days_can_come_in_a_whole_sentence(told, at_once, does):
    if at_once:
        answer, noted = told(f"{DAY}, {TWO_DAYS}", TOMORROW, {"number_of_days": 2}, parts=[("leave", DAY), ("leave", TWO_DAYS)])
    else:
        told(DAY, TOMORROW)
        answer, noted = told(TWO_DAYS, {"number_of_days": 2}, does=does)
    assert noted == [("12-26", "12-27")] and not any(line in answer for line in QUESTIONS)


def test_leave_next_month_that_comes_first_is_another_leave_too(told):
    later, tomorrow = "अगले महीने दस दिन की छुट्टी चाहिए", "और कल भी नहीं आऊँगा"
    answer, noted = told(f"{later}, {tomorrow}", {"number_of_days": 10}, {"first_day": "tomorrow"}, parts=[("leave", later), ("leave", tomorrow)], one_leave=0.05)
    assert noted in ([], [("12-26", "12-26")]) and answer.endswith(ways(HI, "ask_leave_start")[0])


def test_from_a_day_on_opens_the_end_again(told):
    told(DAY, TOMORROW)
    answer, _noted = told("कल से", FROM_TOMORROW, leave_days=0.9)
    assert answer.endswith(ways(HI, "ask_leave_length")[0])
    assert told("तीन दिन", answered("three days", number_of_days=3))[1] == [("12-26", "12-28")]


def test_i_will_not_come_asks_for_a_day_and_refuses_none(told):
    told("कल से छुट्टी चाहिए", {"first_day": "tomorrow"})
    assert told("बुधवार को भी नहीं आऊँगा", answered("I will not come on Wednesday too", only_day="wednesday"))[1] == [("12-26", "12-30")]


def test_the_days_of_one_of_two_leaves_change_only_that_one(told):
    told(", ".join(said for said, _shape in MONDAY_AND_WEDNESDAY), *(shape for _said, shape in MONDAY_AND_WEDNESDAY), parts=[("leave", said) for said, _shape in MONDAY_AND_WEDNESDAY])
    noted = told("सोमवार वाली दो दिन की", EMPTY | {"first_day": "monday", "number_of_days": 2}, does={"changes": 0.95}, which={"1": 0.95}, leave_days=0.9)[1]
    assert sorted(noted) == [("12-28", "12-29"), ("12-30", "12-30")]


@pytest.fixture
def reads(sarvam):
    """The model reads each form for itself, in whatever order they are asked for."""

    def use(**by_form):
        def read(instructions, said, shape, seconds=12, real=sarvam.extract):
            if shape.__name__ in by_form:
                record = by_form[shape.__name__]
                sarvam.records = [record(said) if callable(record) else record]
            return real(instructions, said, shape, seconds)

        sarvam.extract = read

    return use


OF_TWO_DAYS = answered("of two days", number_of_days=2)


def test_the_days_for_a_coworker_do_not_change_the_own_leave(tell, reads, db):
    reads(IdentityShape=person(employee_id="1002"), LeaveAnswer=OF_TWO_DAYS, LeaveShape=EMPTY | {"first_day": "tomorrow"})
    tell(DAY, leave=0.95)
    for words in ("1002 को भी कल छुट्टी चाहिए", "उसको दो दिन की"):
        tell(words, leave=0.95, for_other=0.95, leave_days=0.9, one_leave=0.9, parts=[("leave", words, True)])
    call = db.exec(select(Call).order_by(Call.created_at.desc())).first()
    assert {note["about"] is None: note["fields"]["leave_to"][5:] for note in call.noted} == {True: "12-26", False: "12-27"}


@pytest.mark.parametrize("words, days", [
    ("अगले महीने दस दिन", {"in_plain_english": "ten days next month", "number_of_days": 10}),
    ("सोमवार को भी", {"in_plain_english": "on Monday too", "only_day": "monday"}),
])
def test_another_leave_does_not_change_the_noted_one(told, words, days):
    """Also if the words sound as if they were about its days."""
    told(DAY, TOMORROW)
    noted = told(words, UNSAID | days, UNSAID | days, leave_days=0.9, one_leave=0.05, does={"separate": 0.8})[1]
    assert noted[0] == ("12-26", "12-26")


def test_an_advance_beside_the_days_is_noted_too(tell, reads, db):
    days, money = "दो दिन की", "दो हज़ार एडवांस चाहिए"
    reads(LeaveAnswer=OF_TWO_DAYS, AdvanceShape={"amount_rupees": 2000, "summary": money, "summary_en": "Needs 2000 rupees"},
          LeaveShape=lambda said: EMPTY | ({"number_of_days": 2} if days in said else {"first_day": "tomorrow"}))
    tell(DAY, leave=0.95)
    tell(f"{days}, और {money}", leave=0.95, advance=0.8, leave_days=0.65, one_leave=0.9, parts=[("leave", days), ("advance", money)])
    call = db.exec(select(Call).order_by(Call.created_at.desc())).first()
    assert leaves(db) == [("12-26", "12-27")] and {note["topic"] for note in call.noted} == {"leave", "advance"}


def test_a_leave_that_is_taken_back_does_not_stay(told):
    told(DAY, TOMORROW)
    assert told("छुट्टी हटा दो", does={"removes": 0.95}, leave_days=0.65, leave=0.7)[1] == []


def test_the_day_that_was_refused_is_not_saved_beside_the_right_one(told, yes, db):
    """While the length was asked, the old day was still in the notes."""
    told(DAY, TOMORROW)
    asked = told("नहीं, सोमवार से", answered("no, from Monday", from_day="monday"), does={"changes": 0.9}, leave_days=0.9)[0]
    assert asked.endswith(ways(HI, "ask_leave_length")[0])
    assert told("दो दिन", OF_TWO_DAYS)[1] == [("12-28", "12-29")]
    yes()
    assert [(f"{report.leave_from:%m-%d}", f"{report.leave_to:%m-%d}") for report in db.exec(select(Report).where(Report.topic == "leave", Report.call_id != ""))][-1:] == [("12-28", "12-29")]


@pytest.mark.parametrize("later, days", [
    ("अगले महीने शादी के लिए भी छुट्टी चाहिए", {}),
    ("अगले महीने एक और छुट्टी चाहिए 10 तारीख तक", {"last_day": "date", "last_date": 10}),
])
@pytest.mark.parametrize("at_once", [True, False])
def test_another_leave_without_its_first_day_is_asked_for(told, at_once, later, days):
    if at_once:
        answer, noted = told(f"{DAY}, {later}", TOMORROW, days, parts=[("leave", DAY), ("leave", later)], one_leave=0.05)
    else:
        told(DAY, TOMORROW)
        answer, noted = told(later, days, one_leave=0.05, does={"separate": 0.95})
    assert noted == [("12-26", "12-26")] and answer.endswith(ways(HI, "ask_leave_start")[0])


def test_monday_too_stands_beside_tomorrow(told):
    told(DAY, TOMORROW)
    on_monday = answered("on Monday too", only_day="monday")
    assert told("सोमवार को भी", on_monday, on_monday, does={"adds": 0.9}, leave_days=0.9)[1] == [("12-26", "12-26"), ("12-28", "12-28")]


def test_only_tomorrow_takes_back_five_days(told):
    told("कल से पाँच दिन की छुट्टी चाहिए", {"first_day": "tomorrow", "number_of_days": 5})
    assert told("नहीं, सिर्फ़ कल", ONLY_TOMORROW, does={"changes": 0.9}, leave_days=0.9)[1] == [("12-26", "12-26")]


@pytest.mark.parametrize("first", [True, False])
def test_the_day_in_a_reason_is_no_leave(tell, reads, db, first):
    count, why = "दो दिन की छुट्टी चाहिए", "भाई की शादी शुक्रवार को है"
    parts = [("leave", count), ("not_clear", why)] if first else [("not_clear", why), ("leave", count)]
    reads(LeaveAnswer=answered("from Wednesday", from_day="wednesday"), LeaveShape=lambda said: EMPTY | ({"first_day": "friday"} if said == why else {"number_of_days": 2}))
    answer = tell(", ".join(words for _topic, words in parts), leave=0.95, parts=parts, why=0.9, one_leave=0.2)["say"]
    assert leaves(db) == [] and answer.endswith(ways(HI, "ask_leave_start")[0])
    tell("बुधवार से", leave=0.95)
    assert leaves(db) == [("12-30", "12-31")]


@pytest.mark.parametrize("leave, refused", [
    ({"summary": "नहीं आऊँगा बुधवार को भी", "summary_en": "I will not come on Wednesday too"}, False),
    ({"summary": "नहीं आऊँगा बुधवार को भी", "summary_en": "Not will come on Wednesday too"}, False),
    ({"summary": "कल नहीं, सोमवार को", "summary_en": "Tomorrow no, on Monday"}, True),
    ({"summary": "नहीं, सोमवार", "summary_en": ""}, True),
    ({"summary": "कल नहीं चाहिए, सोमवार को चाहिए", "summary_en": "do not need tomorrow, need on Monday"}, True),
    ({"summary": "कल नहीं चाहिए, सोमवार को चाहिए", "summary_en": "Tomorrow not needed, Monday needed"}, True),
])
def test_a_no_that_refuses_a_day(leave, refused):
    assert refuses_a_day(leave) is refused


NOT_ONE_BUT_TWO = "छुट्टी एक दिन नहीं, दो दिन कर दो"
HOW_LONG = ways(HI, "ask_leave_length")[0]


@pytest.fixture
def with_an_advance(tell, reads, db):
    """A leave of one day, then an advance, and then something about the leave."""
    reads(LeaveShape=lambda said: EMPTY | ({"first_day": "tomorrow", "summary": DAY} if DAY in said else {}),
          LeaveAnswer=lambda said: answered("leave one day not, two days do", number_of_days=2) if "दो दिन" in said else answered("leave"),
          AdvanceShape={"amount_rupees": 2000, "wants_money_now": True, "summary": "एडवांस चाहिए", "summary_en": "Needs an advance"})
    tell(DAY, leave=0.95)
    tell("दो हज़ार एडवांस चाहिए", advance=0.95)

    def use(words, **script):
        return tell(words, **({"leave": 0.95, "one_leave": 0.9} | script))["say"], leaves(db)

    return use


CHANGES_THE_LEAVE = {"does": {"changes": 0.75}, "which": {"1": 0.92}}


def test_two_days_instead_of_one_is_noted_at_once_also_after_an_advance(with_an_advance):
    answer, noted = with_an_advance(NOT_ONE_BUT_TWO, **CHANGES_THE_LEAVE)
    assert noted == [("12-26", "12-27")] and not any(line in answer for line in (*QUESTIONS, *ways(HI, "what_to_change")))


@pytest.mark.parametrize("words", ["छुट्टी बदल दो", "छुट्टी"])
def test_a_change_of_the_leave_without_days_asks_how_many(with_an_advance, words):
    if words == "छुट्टी":
        with_an_advance("कुछ ग़लत है")
        answer, noted = with_an_advance(words)
    else:
        answer, noted = with_an_advance(words, **CHANGES_THE_LEAVE)
    assert answer.endswith(HOW_LONG) and noted == [("12-26", "12-26")]
    assert with_an_advance("दो दिन")[1] == [("12-26", "12-27")]


@pytest.mark.parametrize("words, noted", [
    *((words, []) for words in ("हटा दो", "छुट्टी हटा दो", "छुट्टी नहीं चाहिए", "मुझे छुट्टी नहीं चाहिए", "leave cancel", "नहीं, मुझे नहीं चाहिए", "मला नको", "எனக்கு வேண்டாம்", "ನನಗೆ ಬೇಡ")),
    *((words, [("12-26", "12-26")]) for words in ("रहने दो", "छुट्टी रहने दो", "छुट्टी मत हटाओ", "leave it", "नहीं", "और छुट्टी नहीं चाहिए", "एक दिन हटा दो",
                                                 "नहीं, मुझे छुट्टी चाहिए", "नहीं मुझे छुट्टी चाहिए", "नहीं, चाहिए मुझे", "nahi, mujhe chutti chahiye", "ਨਹੀਂ, ਛੁੱਟੀ ਚਾਹੀਦੀ")),
    *((words, [("12-26", "12-27")]) for words in ("दो दिन रहने दो", "दो दिन रखो")),
])
def test_how_many_days_can_be_answered_without_a_number(with_an_advance, words, noted):
    """What is said is what is noted: the leave goes, or it stays as it was."""
    with_an_advance("छुट्टी बदल दो", **CHANGES_THE_LEAVE)
    answer, found = with_an_advance(words, **({"cancel": 0.95} if words == "leave cancel" else {}))
    assert found == noted and "दर्ज नहीं" not in answer


def test_a_change_that_does_not_name_the_leave_is_not_taken_for_it(tell, reads, db):
    """The leave is only the last thing that was noted."""
    reads(LeaveShape=lambda said: EMPTY | ({"first_day": "tomorrow", "summary": DAY} if DAY in said else {}), LeaveAnswer=answered("change it"),
          AdvanceShape={"amount_rupees": 2000, "wants_money_now": True, "summary": "एडवांस चाहिए", "summary_en": "Needs an advance"})
    tell("दो हज़ार एडवांस चाहिए", advance=0.95)
    tell(DAY, leave=0.95)
    answer = tell("कुछ बदल दो", does={"changes": 0.75})["say"]
    assert "क्या बदलूँ" in answer and HOW_LONG not in answer and leaves(db) == [("12-26", "12-26")]


def test_an_answer_that_nobody_understands_leaves_the_leave_and_says_so(with_an_advance):
    with_an_advance("छुट्टी बदल दो", **CHANGES_THE_LEAVE)
    answer, noted = with_an_advance("घर पर थोड़ा सा काम है")
    assert noted == [("12-26", "12-26")] and "26 दिसंबर" in answer


def test_another_day_moves_the_leave_and_makes_it_no_longer(told):
    told(DAY, TOMORROW)
    told("छुट्टी बदल दो", EMPTY, answered("change the leave"), EMPTY, **CHANGES_THE_LEAVE)
    assert told("सोमवार को", answered("on Monday", only_day="monday"))[1] == [("12-28", "12-28")]


def test_an_unclear_cancel_asks_before_the_leave_goes(with_an_advance):
    with_an_advance("छुट्टी बदल दो", **CHANGES_THE_LEAVE)
    answer, noted = with_an_advance("मेरी पुरानी रिक्वेस्ट कैंसल कर दो", cancel=0.95, leave=0.1)
    assert noted == [("12-26", "12-26")] and "दर्ज नहीं" not in answer and "हटा दूँ" in answer
    assert with_an_advance("हाँ")[1] == []


@pytest.mark.parametrize("words, noted", [
    *((words, [("12-26", "12-26")]) for words in ("नहीं, चाहिए", "ਨਹੀਂ, ਚਾਹੀਦੀ", "नहीं, मुझे चाहिए", "नहीं हटाओ", "रहने दो", "let it be", "नहीं")),
    *((words, []) for words in ("नहीं चाहिए", "नहीं, नहीं चाहिए", "हाँ, हटा दो", "हटा दो", "take it out")),
])
def test_the_answer_to_shall_i_take_out_the_leave(with_an_advance, words, noted):
    with_an_advance("छुट्टी बदल दो", **CHANGES_THE_LEAVE)
    assert "हटा दूँ" in with_an_advance("मेरी पुरानी रिक्वेस्ट कैंसल कर दो", cancel=0.95, leave=0.1)[0]
    answer, found = with_an_advance(words)
    assert found == noted and not any(line in answer for line in QUESTIONS)


def test_to_cancel_a_named_thing_leaves_the_leave(with_an_advance):
    with_an_advance("छुट्टी बदल दो", **CHANGES_THE_LEAVE)
    answer, noted = with_an_advance("कल वाला हेलमेट कैंसल कर दो", cancel=0.95, leave=0.1)
    assert noted == [("12-26", "12-26")] and "दर्ज नहीं" not in answer


@pytest.mark.parametrize("words, goes", [
    *((words, True) for words in (
        "नहीं, नहीं चाहिए", "नहीं, मुझे नहीं चाहिए", "नहीं, मुझे छुट्टी नहीं चाहिए", "सॉरी, नहीं चाहिए", "no, I do not want it", "no, take it out", "না, চাই না", "ਨਹੀਂ, ਮੈਨੂੰ ਨਹੀਂ ਚਾਹੀਦੀ",
        "मला नको", "मला रजा नको", "எனக்கு வேண்டாம்", "எனக்கு விடுப்பு வேண்டாம்", "నాకు వద్దు", "నాకు సెలవు వద్దు", "ನನಗೆ ಬೇಡ", "ನನಗೆ ರಜೆ ಬೇಡ", "എനിക്ക് വേണ്ട", "എനിക്ക് അവധി വേണ്ട",
    )),
    *((words, False) for words in ("नहीं। चाहिए मुझे", "नहीं, चाहिए", "ਨਹੀਂ। ਚਾਹੀਦੀ ਮੈਨੂੰ", "नहीं चाहिए, सोमवार को करो", "एक दिन नहीं चाहिए",
                                    "नहीं हटाओ", "छुट्टी नहीं हटाओ", "ना हटाओ", "नहीं हटा दीजिए", "हटाओ नहीं", "ના કાઢી નાખો", "ਨਾ ਹਟਾ ਦਿਓ", "मत हटाओ")),
    *((words, True) for words in ("नहीं, हटाओ", "नहीं नहीं चाहिए", "नहीं चाहिए नहीं चाहिए", "छुट्टी नहीं चाहिए नहीं")),
])
def test_only_a_leave_that_is_not_wanted_goes(words, goes):
    assert is_unwanted(words) is goes


def test_a_day_alone_after_until_which_day_is_the_last_one(told):
    told("कल से छुट्टी चाहिए", {"first_day": "tomorrow"})
    assert told("एक दिन", answered("one day", number_of_days=1))[1] == [("12-26", "12-26")]
    answer, _noted = told("छुट्टी बदल दो", EMPTY, answered("change the leave"), EMPTY, **CHANGES_THE_LEAVE)
    assert answer.endswith(ways(HI, "ask_leave_length")[1])
    assert told("बुधवार", answered("Wednesday", only_day="wednesday"))[1] == [("12-26", "12-30")]


def test_from_another_day_on_asks_until_when(told):
    told(DAY, TOMORROW)
    told("छुट्टी बदल दो", EMPTY, answered("change the leave"), EMPTY, **CHANGES_THE_LEAVE)
    assert told("सोमवार से", answered("from Monday", from_day="monday"))[0].endswith(ways(HI, "ask_leave_length")[1])
    assert told("दो दिन", OF_TWO_DAYS)[1] == [("12-28", "12-29")]


def test_a_question_about_an_old_advance_beside_the_days_asks_for_no_money(tell, reads, db):
    days, money = "दो दिन", "मेरा दो हज़ार एडवांस कब कटेगा"
    reads(LeaveShape=lambda said: EMPTY | ({"first_day": "tomorrow", "summary": DAY} if DAY in said else {}),
          LeaveAnswer=lambda said: OF_TWO_DAYS if days in said else answered("change the leave"),
          AdvanceShape={"amount_rupees": 2000, "wants_money_now": False, "summary": money, "summary_en": "When is the advance cut"})
    tell(DAY, leave=0.95)
    tell("छुट्टी बदल दो", leave=0.95, **CHANGES_THE_LEAVE)
    tell(f"{days}, {money}", leave=0.95, advance=0.95, parts=[("leave", days), ("advance", money)])
    call = db.exec(select(Call).order_by(Call.created_at.desc())).first()
    assert leaves(db) == [("12-26", "12-27")] and "advance" not in {note["topic"] for note in call.noted}


def test_a_bare_sum_is_no_number_of_days(tell, reads, db):
    reads(LeaveShape=lambda said: EMPTY | ({"first_day": "tomorrow", "summary": DAY} if DAY in said else {}), LeaveAnswer=answered("no, 45", number_of_days=45),
          AdvanceShape={"amount_rupees": 2000, "wants_money_now": True, "summary": "एडवांस चाहिए", "summary_en": "Needs an advance"})
    tell("दो हज़ार एडवांस चाहिए", advance=0.95)
    tell(DAY, leave=0.95)
    answer = tell("नहीं, 45", does={"changes": 0.9})["say"]
    assert leaves(db) == [("12-26", "12-26")] and HOW_LONG not in answer
