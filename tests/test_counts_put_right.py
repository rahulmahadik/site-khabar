"""A count that is put right in any language. The models are faked with the mistakes they really made."""

import pytest

from app.languages import ENGLISH, LANGUAGES
from app.models import Call, Report, Worker
from app.site_words import count_said, numbers_in
from tests.test_tools import rows

# Two helmets first, and then: not two, three helmets.
HELMETS = {
    "hi-IN": ("मुझे दो हेलमेट चाहिए", "दो नहीं, तीन हेलमेट"),
    "mr-IN": ("मला दोन हेलमेट पाहिजेत", "दोन नाही, तीन हेलमेट"),
    "bn-IN": ("আমার দুটো হেলমেট লাগবে", "দুই না, তিন হেলমেট"),
    "od-IN": ("ମୋର ଦୁଇଟି ହେଲମେଟ ଦରକାର", "ଦୁଇ ନୁହେଁ, ତିନି ହେଲମେଟ"),
    "ta-IN": ("எனக்கு இரண்டு ஹெல்மெட் வேண்டும்", "இரண்டு இல்லை, மூன்று ஹெல்மெட்"),
    "te-IN": ("నాకు రెండు హెల్మెట్లు కావాలి", "రెండు కాదు, మూడు హెల్మెట్లు"),
    "kn-IN": ("ನನಗೆ ಎರಡು ಹೆಲ್ಮೆಟ್ ಬೇಕು", "ಎರಡು ಅಲ್ಲ, ಮೂರು ಹೆಲ್ಮೆಟ್"),
    "pa-IN": ("ਮੈਨੂੰ ਦੋ ਹੈਲਮੇਟ ਚਾਹੀਦੇ ਨੇ", "ਦੋ ਨਹੀਂ, ਤਿੰਨ ਹੈਲਮੇਟ"),
    "gu-IN": ("મને બે હેલ્મેટ જોઈએ છે", "બે નહીં, ત્રણ હેલ્મેટ"),
    "ml-IN": ("എനിക്ക് രണ്ട് ഹെൽമറ്റ് വേണം", "രണ്ട് അല്ല, മൂന്ന് ഹെൽമറ്റ്"),
    ENGLISH: ("I need two helmets", "Not two, three helmets"),
}
CHANGES = {"changes": 0.95}


def helmets(count, said, english="Helmets are needed"):
    return {"item": "Helmet", "name_said": "helmet", "count": count, "summary": said, "summary_en": english}


def bags(quantity, said):
    return {
        "material": "Cement", "name_said": "cement", "quantity": quantity, "unit": "bags", "unit_said": "bags",
        "summary": said, "summary_en": "Cement is needed",
    }


@pytest.fixture
def speaks(db):
    def use(language):
        worker = db.get(Worker, 1)
        worker.language = language
        db.add(worker)
        db.commit()

    return use


def test_every_language_is_here():
    assert HELMETS.keys() == set(LANGUAGES)


@pytest.mark.parametrize("understood", [1, 2, 0, 3])
@pytest.mark.parametrize("language", HELMETS)
def test_not_two_three_helmets_is_three(tell, yes, tool, speaks, db, language, understood):
    speaks(language)
    first, second = HELMETS[language]
    tell(first, helmets(2, first), topic="tools")
    told = tell(second, helmets(understood, "x", "One helmet is needed"), topic="tools", does=CHANGES)
    [note] = rows(db, Call)[-1].noted
    assert note["fields"]["item_count"] == 3 and note["shown"]["Count"] == "3"
    assert second in told["say"] or understood == 3
    assert "One helmet" not in note["fields"]["summary_en"] or understood == 3
    end = tool("request", finished=True)
    assert first not in end["say"]
    yes(end)
    [report] = rows(db, Report)
    assert (report.item, report.item_count) == ("Helmet", 3)


@pytest.mark.parametrize("understood", [1, 2, 3])
@pytest.mark.parametrize("language", HELMETS)
def test_not_two_three_bags_is_three(tell, speaks, db, language, understood):
    speaks(language)
    first, second = HELMETS[language]
    tell(first, bags(2, first), topic="material")
    tell(second, bags(understood, second), topic="material", does=CHANGES)
    [note] = rows(db, Call)[-1].noted
    assert note["fields"]["quantity"] == "3 bags"


@pytest.mark.parametrize("language", HELMETS)
def test_not_two_three_hours_of_overtime_is_three(tool, tell, speaks, db, language):
    speaks(language)
    tool("attendance", day="today", part="full", overtime_hours=2)
    change = {"day": "not_said", "part": "not_said", "overtime_said": True, "overtime_hours": 2, "overtime_minutes": 0}
    tell(HELMETS[language][1], change, topic="attendance", does=CHANGES)
    [note] = rows(db, Call)[-1].noted
    assert (note["fields"]["half_days"], note["fields"]["overtime_minutes"]) == (2, 180)


@pytest.mark.parametrize(
    ("words", "understood", "noted", "right"),
    [
        ("three, not two", 2, 2, 3),
        ("no, one helmet", 1, 2, 1),
        ("not one, two", 1, 1, 2),
        ("not 2, 3", 1, 2, 3),
        ("दो नहीं, ३", 2, 2, 3),
        ("not two, three hundred", 300, 2, 300),
        ("not two, twelve", 12, 2, 12),
        ("not two, twelve", 1, 2, 0),
        ("no, helmets", 1, 2, 0),
        ("no, a helmet", 1, 2, 1),
        ("no, gloves", 0, 2, 0),
        ("not two helmets, three helmets and four gloves", 3, 2, 3),
        ("not two helmets, three helmets and four gloves", 1, 2, 0),
        ("two helmets", 2, 2, 2),
    ],
)
def test_only_a_count_that_was_said_counts(words, understood, noted, right):
    assert count_said(words, understood, noted) == right


@pytest.mark.parametrize("language", HELMETS)
def test_both_numbers_are_heard(language):
    assert numbers_in(HELMETS[language][1]) == {2, 3}
