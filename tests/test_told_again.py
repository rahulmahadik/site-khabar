"""A sample call: a day of work, an advance that is put right while it is still being said, everything told once more,
and the end in two pieces."""

import pytest

from app.languages import LANGUAGES, say, ways
from app.models import Attendance, Call, Report, Review, Worker
from tests.conftest import FRIDAY
from tests.test_tools import rows

HI = "hi-IN"
NOT_SAID = {"day": "not_said", "part": "not_said", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
FULL = NOT_SAID | {"day": "today", "part": "full"}
WITH_OVERTIME = FULL | {"overtime_said": True, "overtime_hours": 2}
CHANGES = {"changes": 0.95}
DAY, ALL_AGAIN = "आज पूरा दिन काम किया, दो घंटे ओवर टाइम", "2000 एडवांस चाहिए। नहीं नहीं, 3000 एडवांस चाहिए"
NO, THAT_IS_ALL = "नहीं।", "नहीं, बस इतना ही।"
LIST = "आज पूरा दिन, ओवरटाइम 2 घंटे; 3000 रुपये का एडवांस"


def advance(amount):
    return {"amount_rupees": amount, "summary": f"{amount} एडवांस चाहिए", "summary_en": f"{amount} advance is needed"}


def noted(db):
    return {note["topic"]: note["fields"] for note in rows(db, Call)[-1].noted}


@pytest.fixture
def worked(tool):
    def use(**more):
        return tool("attendance", day="today", part="full", overtime_hours=2, **more)

    return use


def test_the_whole_call(worked, tell, yes, db):
    assert "ओवरटाइम 2 घंटे" in worked()["say"]
    said = [tell("2000 एडवांस चाहिए।", advance(2000), topic="advance")]
    said.append(tell("2000 एडवांस चाहिए, नहीं।", advance(2000), advance=0.84, does=CHANGES))
    assert noted(db)["advance"]["amount_rupees"] == 2000
    said.append(tell("2000 एडवांस चाहिए, नहीं 3000।", advance(3000), topic="advance", does=CHANGES))
    assert "3000" in said[-1]["say"] and noted(db)["attendance"]["overtime_minutes"] == 120
    said.append(tell("पूरा दिन।", FULL, topic="attendance"))
    assert noted(db)["attendance"]["overtime_minutes"] == 120
    parts = [("attendance", DAY), ("advance", ALL_AGAIN)]
    again = {"attendance": 0.95, "advance": 0.95, "does": CHANGES, "which": {"2": 0.95}}
    said.append(tell(f"{DAY} और {ALL_AGAIN}।", advance(3000), WITH_OVERTIME, parts=parts, **again))
    assert "ओवरटाइम 2 घंटे" in said[-1]["say"] and "3000" in said[-1]["say"]
    said.append(tell("3000 एडवांस चाहिए।", advance(3000), topic="advance"))
    for reply in said:
        assert reply["status"] == "done" and reply["say"]
        assert say(HI, "ask_part") not in reply["say"]
        assert not any(line in reply["say"] for line in ways(HI, "what_to_change"))
    assert LIST in tell(NO)["say"]
    # The rest of the same sentence comes before the list can be heard.
    end = tell(THAT_IS_ALL, finished=0.95)
    assert end["status"] == "confirm" and LIST in end["say"]
    yes(end)
    [day], [report] = rows(db, Attendance), rows(db, Report)
    assert (day.half_days, day.overtime_minutes, report.amount_paise) == (2, 120, 300000)
    assert rows(db, Review) == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_overtime_stays_when_only_the_day_is_told_again(worked, tell, db, language):
    worker = db.get(Worker, 1)
    worker.language = language
    db.add(worker)
    db.commit()
    worked()
    told = tell("पूरा दिन", FULL, topic="attendance")
    assert noted(db)["attendance"]["overtime_minutes"] == 120 and told["say"]


def test_a_day_on_the_register_told_as_half_has_no_overtime_nobody_said(tell, db):
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, overtime_minutes=120, earned_paise=0))
    db.commit()
    told = tell("आज आधा दिन ही काम किया", FULL | {"part": "half"}, topic="attendance")
    assert "पूरा दिन, ओवरटाइम 2 घंटे की जगह आज आधा दिन, ओवरटाइम नहीं।" in told["say"]
    assert (noted(db)["attendance"]["half_days"], noted(db)["attendance"]["overtime_minutes"]) == (1, 0)


def test_a_half_day_that_was_wrong_leaves_the_day_on_the_register(tell, db):
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, overtime_minutes=120, earned_paise=0))
    db.commit()
    tell("आज आधा दिन काम किया", FULL | {"part": "half"}, topic="attendance")
    told = tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    assert "पूरा दिन, ओवरटाइम 2 घंटे" in told["say"] and "attendance" not in noted(db)


def test_overtime_told_later_does_not_ask_for_the_day_again(tool, tell, db):
    tool("attendance", day="today", part="half")
    told = tell("दो घंटे ओवरटाइम भी", WITH_OVERTIME | {"part": "not_said"}, topic="attendance")
    assert told["status"] == "done" and "ओवरटाइम 2 घंटे" in told["say"]
    assert (noted(db)["attendance"]["half_days"], noted(db)["attendance"]["overtime_minutes"]) == (1, 120)


def test_overtime_can_still_be_taken_out(worked, tell, db):
    worked()
    tell("ओवरटाइम नहीं किया", NOT_SAID | {"overtime_said": True}, topic="attendance", does=CHANGES)
    assert noted(db)["attendance"]["overtime_minutes"] == 0


def test_a_change_that_names_no_detail_asks_what_and_not_for_the_day(worked, tell, db):
    worked()
    asked = tell("वो ठीक करो", NOT_SAID, topic="attendance", does=CHANGES)
    assert asked["say"] == "क्या बदलूँ, दिन या ओवरटाइम?" and noted(db)["attendance"]["overtime_minutes"] == 120


def test_the_same_thing_again_never_gets_an_empty_answer(worked, tell, db):
    worked()
    for _ in range(5):
        told = tell("2000 एडवांस चाहिए", advance(2000), topic="advance")
        assert told["say"]
        told = tell("एडवांस 2000 चाहिए मुझे", advance(2000), topic="advance")
        assert told["say"]


def test_the_list_is_read_again_after_something_unclear(worked, tell, db):
    worked()
    tell("3000 एडवांस चाहिए", advance(3000), topic="advance")
    assert LIST in tell("बस, इतना ही")["say"]
    tell("वो वाला ठीक करो", NOT_SAID, advance=0.0, does=CHANGES, which={"1": 0.95}, answer={"change": 0.95})
    after = tell("एडवांस चार हज़ार कर दो", advance(4000), topic="advance", does=CHANGES, which={"2": 0.95})
    assert after["status"] == "confirm"
    assert "आज पूरा दिन, ओवरटाइम 2 घंटे; 4000 रुपये का एडवांस" in after["say"]


def test_a_yes_that_goes_on_is_not_taken_back(worked, tell, yes, db):
    worked()
    tell("बस, इतना ही")
    assert tell("हाँ")["status"] == "saved"
    tell("हाँ, बस इतना ही", finished=0.95)
    assert len(rows(db, Attendance)) == 1 and rows(db, Call)[-1].noted == []
