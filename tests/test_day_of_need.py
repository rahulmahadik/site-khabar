"""The day material is needed: heard, read back, changed, saved and shown."""

from datetime import date

import pytest
from sqlmodel import select

from app.models import Report

CEMENT = {
    "material": "Cement", "name_said": "सीमेंट", "quantity": 50, "unit": "bags", "unit_said": "बोरी",
    "summary": "सीमेंट चाहिए", "summary_en": "Cement is needed",
}
TOMORROW, SATURDAY = date(2026, 12, 26), date(2026, 12, 26)


def asked(db):
    db.expire_all()
    return [(one.item, one.quantity, one.needed_on) for one in db.exec(select(Report).where(Report.status == "open")).all()]


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        ({"needed_day": "tomorrow"}, TOMORROW), ({"needed_day": "today"}, date(2026, 12, 25)), ({}, None),
        # Said on a Friday, "on Friday" is the next one.
        ({"needed_day": "friday"}, date(2027, 1, 1)), ({"needed_day": "saturday"}, SATURDAY),
        ({"needed_day": "date", "needed_date": 3, "needed_month": 1}, date(2027, 1, 3)),
    ],
)
def test_the_day_is_worked_out_by_code(tell, yes, db, day, expected):
    tell("सीमेंट चाहिए", CEMENT | day, topic="material")
    yes()
    assert asked(db) == [("Cement", "50 bags", expected)]


def test_the_day_is_read_back_and_shown(client, tell, yes, db):
    reply = tell("कल तक पचास बोरी सीमेंट चाहिए", CEMENT | {"needed_day": "tomorrow"}, topic="material")
    assert "सीमेंट, 50 बोरी, 26 दिसंबर" in reply["say"]
    yes()
    assert "Cement, 50 bags, needed 26 Dec" in client.get("/requests").text


def test_a_day_told_later_goes_to_the_same_request(tell, yes, db):
    tell("पचास बोरी सीमेंट चाहिए", CEMENT, topic="material")
    tell("सीमेंट कल तक चाहिए", CEMENT | {"quantity": 0, "unit": "", "unit_said": "", "needed_day": "tomorrow"}, topic="material")
    yes()
    assert asked(db) == [("Cement", "50 bags", TOMORROW)]


def test_a_new_quantity_on_another_call_keeps_the_day(tell, yes, db):
    tell("कल तक पचास बोरी सीमेंट", CEMENT | {"needed_day": "tomorrow"}, topic="material")
    yes()
    other = {"interaction": "20261225/abc-12:00:00"}
    tell("सीमेंट साठ बोरी कर दो", CEMENT | {"quantity": 60}, topic="material", **other)
    yes(**other)
    assert asked(db) == [("Cement", "60 bags", TOMORROW)]


def test_the_phone_agent_can_send_the_day(tool, db):
    fields = {key: str(value) for key, value in CEMENT.items()}
    reply = tool("material", **fields, needed_day="tomorrow", needed_date="0", needed_month="0")
    assert "26 दिसंबर" in reply["say"]
    # An agent without the day in its tool still works.
    assert tool("material", interaction="20261225/abc-13:00:00", **fields)["status"] in ("confirm", "ask", "done")
