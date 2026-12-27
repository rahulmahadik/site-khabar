"""Whose it is, which day it was, and what stands beside a danger."""

from datetime import timedelta

import pytest
from sqlmodel import select

from app.models import Alert, Change, Report
from tests.conftest import PIN, sign_in_as

TAKEN_BACK = "Taken back by the worker, please have a look"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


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


def test_a_danger_that_came_without_a_call_hides_no_other(client, tell, db):
    tell("तार खुला पड़ा है", danger=0.97, safety=0.95)
    tell("नहीं")
    rows(db, Alert)[0].call_id = ""
    db.add(Alert(turn_id="t", call_id="", phone="", said="रेलिंग टूटी है", state="live"))
    db.commit()
    assert TAKEN_BACK in client.get("/").text
