import re
from datetime import date
from pathlib import Path

import pytest
from sqlmodel import Session, select

from app import rules
from app.languages import DEFAULT, LANGUAGES, say, say_date, say_overtime, ways
from app.models import Worker
from app.seed import WORKERS, seed
from app.topics import SHAPES, WORDS, AttendanceShape, LeaveShape

FRIDAY = date(2026, 12, 25)


def leave(**said):
    blank = dict(
        first_day="not_said", first_date=0, first_month=0, last_day="not_said", last_date=0,
        last_month=0, number_of_days=0, summary="", summary_en="",
    )
    return LeaveShape(**{**blank, **said})


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        (dict(first_day="today", number_of_days=1), (date(2026, 12, 25), date(2026, 12, 25), 1)),
        (dict(first_day="monday", last_day="wednesday"), (date(2026, 12, 28), date(2026, 12, 30), 3)),
        (dict(first_day="friday", number_of_days=2), (date(2027, 1, 1), date(2027, 1, 2), 2)),
        (
            dict(first_day="date", first_date=30, last_day="date", last_date=2),
            (date(2026, 12, 30), date(2027, 1, 2), 4),
        ),
        (
            dict(first_day="date", first_date=5, first_month=2, number_of_days=1),
            (date(2027, 2, 5), date(2027, 2, 5), 1),
        ),
    ],
)
def test_leave_dates(said, expected):
    assert rules.work_out_leave(leave(**said), FRIDAY) == expected


@pytest.mark.parametrize(
    ("said", "question"),
    [
        (dict(), "ask_leave_start"),
        (dict(first_day="date", first_date=31, first_month=2), "ask_leave_start"),
        (dict(first_day="date", first_date=24, first_month=12, number_of_days=1), "ask_leave_start"),
        (dict(first_day="tomorrow"), "ask_leave_length"),
        (dict(first_day="tomorrow", last_day="today"), "ask_leave_length"),
        (dict(first_day="tomorrow", number_of_days=-2), "ask_leave_length"),
    ],
)
def test_leave_asks_for_what_is_missing(said, question):
    with pytest.raises(rules.Missing) as missing:
        rules.work_out_leave(leave(**said), FRIDAY)
    assert missing.value.question == question


@pytest.mark.parametrize(
    ("day", "month", "expected"),
    [
        (24, 12, None), (1, 12, None), (26, 10, None), (25, 10, date(2027, 10, 25)), (25, 12, FRIDAY),
        (3, 1, date(2027, 1, 3)), (24, 0, date(2027, 1, 24)),
    ],
)
def test_a_date_that_has_just_passed_is_not_one_of_next_year(day, month, expected):
    assert rules.resolve_day("date", day, month, FRIDAY, FRIDAY) == expected


@pytest.mark.parametrize(("hours", "minutes"), [(-1, 0), (17, 0)])
def test_impossible_overtime_is_refused(hours, minutes):
    shape = AttendanceShape(
        day="today", part="full", overtime_said=True, overtime_hours=hours, overtime_minutes=minutes
    )
    with pytest.raises(rules.Missing):
        rules.work_out_attendance(shape, None)


@pytest.mark.parametrize("amount", [0, -5, 10**12])
def test_impossible_advance_is_refused(amount):
    with pytest.raises(rules.Missing):
        rules.check_advance(amount)


@pytest.mark.parametrize(
    ("minutes", "text"), [(0, "None"), (30, "30 min"), (120, "2 h"), (150, "2 h 30 min")]
)
def test_hours_text(minutes, text):
    assert rules.hours_text(minutes) == text


@pytest.mark.parametrize(
    ("paise", "shown"),
    [(0, "₹0"), (99_900, "₹999"), (100_000, "₹1,000"), (12_345_678_50, "₹1,23,45,678.50"), (-50_000, "-₹500")],
)
def test_money(paise, shown):
    assert rules.money(paise) == shown


@pytest.mark.parametrize(
    ("pay_day", "today", "expected"),
    [
        (0, FRIDAY, None),
        (25, FRIDAY, FRIDAY),
        (7, FRIDAY, date(2027, 1, 7)),
        (31, date(2027, 2, 3), date(2027, 2, 28)),
        (5, date(2027, 1, 31), date(2027, 2, 5)),
    ],
)
def test_next_pay_day(pay_day, today, expected):
    assert rules.next_pay_day(pay_day, today) == expected


def test_seed_is_eight_workers_once(engine):
    with Session(engine) as session:
        seed(session, FRIDAY)
        seed(session, FRIDAY)
        assert len(session.exec(select(Worker)).all()) == len(WORKERS) == 8


def test_every_language_is_complete():
    assert len(LANGUAGES) == 11
    expected = LANGUAGES[DEFAULT]["say"]
    for code, language in LANGUAGES.items():
        assert language["say"].keys() == expected.keys(), code
        for key in expected:
            lines, same = ways(code, key), ways(DEFAULT, key)
            assert len(lines) == len(same) and all(lines), (code, key)
            for line, other in zip(lines, same, strict=True):
                assert set(re.findall(r"{(\w+)}", line)) == set(re.findall(r"{(\w+)}", other)), (code, key)
        assert len(language["months"].split()) == 12
        assert say_overtime(code, 90)


DATES = {"day": date(2026, 12, 27), "start": date(2026, 12, 27), "end": date(2027, 1, 2)}


@pytest.mark.parametrize("language, line, expected", [
    ("mr-IN", "about_leave_day", "27 डिसेंबरची सुट्टी"),
    ("mr-IN", "not_recorded", "27 डिसेंबरची हजेरी नोंदलेली नाही."),
    ("hi-IN", "about_leave_day", "27 दिसंबर की छुट्टी"),
    ("pa-IN", "about_leave_day", "27 ਦਸੰਬਰ ਦੀ ਛੁੱਟੀ"),
    ("gu-IN", "about_leave_day", "27 ડિસેમ્બરની રજા"),
    ("gu-IN", "about_leave", "27 ડિસેમ્બરથી 2 જાન્યુઆરી સુધીની રજા"),
    ("gu-IN", "pay_day", "આગલો પગાર 27 ડિસેમ્બરના રોજ છે."),
    ("od-IN", "about_leave", "27 ଡିସେମ୍ବରରୁ 2 ଜାନୁଆରୀ ପର୍ଯ୍ୟନ୍ତ ଛୁଟି"),
    ("od-IN", "not_recorded", "27 ଡିସେମ୍ବରର ହାଜିରା ଲେଖା ନାହିଁ।"),
    ("od-IN", "pay_day", "ପରବର୍ତ୍ତୀ ଦରମା 27 ଡିସେମ୍ବରରେ।"),
    ("kn-IN", "about_leave", "ಡಿಸೆಂಬರ್ 27ರಿಂದ ಜನವರಿ 2ರವರೆಗೆ ರಜೆ"),
    ("kn-IN", "not_recorded", "ಡಿಸೆಂಬರ್ 27ರ ಹಾಜರಿ ದಾಖಲಾಗಿಲ್ಲ."),
    ("kn-IN", "pay_day", "ಮುಂದಿನ ಸಂಬಳ ಡಿಸೆಂಬರ್ 27ರಂದು."),
    ("te-IN", "pay_day", "తదుపరి జీతం డిసెంబర్ 27న."),
    ("ml-IN", "pay_day", "അടുത്ത ശമ്പളം ഡിസംബർ 27-ന് ആണ്."),
])  # fmt: skip
def test_a_date_and_its_ending_are_one_word(language, line, expected):
    assert say(language, line, **{name: say_date(language, day) for name, day in DATES.items()}).strip() == expected


ENDINGS = {"mr": "ची|चा|चे|च्या", "gu": "ની|ના|નો|થી", "od": "ର|ରୁ|ରେ", "kn": "ರ|ರಿಂದ|ರಂದು|ವರೆಗೆ|ವರೆಗಿನ", "te": "న", "ml": "ന്|ലെ"}


@pytest.mark.parametrize("language", ENDINGS)
def test_no_ending_of_a_date_stands_alone(language):
    alone = re.compile(rf"\{{(?:day|start|end)\}} (?:{ENDINGS[language]})(?=[ .,।]|$)")
    lines = [(key, line) for key in LANGUAGES[f"{language}-IN"]["say"] for line in ways(f"{language}-IN", key)]
    assert not [key for key, line in lines if alone.search(line)]


def test_words_file_covers_every_topic():
    assert SHAPES.keys() | {"wages", "todays_work", "help"} == WORDS["topics"].keys()
    assert len(WORDS["key_terms"]) <= 50
    assert all(len(term) <= 64 for term in WORDS["key_terms"])


def test_outside_links_open_in_a_new_tab():
    pages = "".join(page.read_text() for page in Path("app/templates").glob("*.html"))
    links = re.findall(r'<a [^>]*href="https?://[^>]*>', pages)
    assert links
    for link in links:
        assert 'target="_blank"' in link and 'rel="noopener"' in link
