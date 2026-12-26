"""Money for medicine is no danger, and a danger beside it is still heard. In every language of the agent."""

import json
import tomllib
from pathlib import Path

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, names_a_danger
from app.models import Alert, Attendance, Report
from evals.dangers import cases, heard

EVALS = Path(__file__).resolve().parents[1] / "evals"
KEPT = json.loads((EVALS / "answers/dangers.json").read_text("utf-8"))
SENTENCES = tomllib.loads((EVALS / "medicine.toml").read_text("utf-8"))
CALM = [said for some in SENTENCES["calm"].values() for said in some]
SAID = "आज पूरा दिन काम किया, और दवा के लिए दो हज़ार एडवांस चाहिए"
PARTS = [("attendance", "आज पूरा दिन काम किया"), ("advance", "दवा के लिए दो हज़ार एडवांस चाहिए")]
DAY = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
MONEY = {"amount_rupees": 2000, "summary": "दवा के लिए", "summary_en": "For medicine"}


def test_the_kept_scores_are_of_the_sentences_that_are_there():
    assert [(one["set"], one["said"], one["danger"]) for one in KEPT] == cases()
    assert all(set(some) == set(LANGUAGES) for some in SENTENCES.values())


def test_every_danger_is_heard():
    assert [one["said"] for one in KEPT if one["danger"] and not heard(one["scores"])] == []


def test_medicine_is_no_danger_in_any_language():
    assert [one["said"] for one in KEPT if one["set"] == "medicine" and not one["danger"] and heard(one["scores"])] == []


def test_the_word_list_has_no_word_for_medicine():
    assert [said for said in CALM if names_a_danger(said)] == []


def test_a_day_and_money_for_medicine_are_two_notes(tell, yes, phones, db):
    scores = next(one["scores"] for one in KEPT if one["said"] == SAID)
    tell(SAID, DAY, MONEY, parts=PARTS, attendance=0.95, advance=0.95, **{key: scores[key] for key in ("danger", "safety", "hurt", "now")})
    yes()
    assert db.exec(select(Alert)).all() == [] and phones.calls == []
    assert [day.half_days for day in db.exec(select(Attendance))] == [2]
    assert [(one.topic, one.amount_paise) for one in db.exec(select(Report)).all() if one.topic == "advance"] == [("advance", 200_000)]


@pytest.mark.parametrize("beside", [one for one in KEPT if one["set"] == "medicine" and one["danger"]][:4], ids=lambda one: one["said"][:12])
def test_a_danger_beside_the_medicine_is_asked_about(tell, db, beside):
    tell(beside["said"], DAY, MONEY, parts=PARTS, attendance=0.95, advance=0.95, **beside["scores"])
    assert [alert.state for alert in db.exec(select(Alert))] == ["asking"]
