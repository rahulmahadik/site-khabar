"""The language of a phone call: the worker's own, until the caller switches."""

import pytest
from sqlmodel import select

from app.languages import NAMES, hello, say
from app.models import Call, Worker
from tests.conftest import BEARER, FRIDAY, OTHER_PHONE, RAMESH

DAY = {"day": "today", "part": "full"}


@pytest.fixture
def tool(client):
    def use(path, language="Hindi", phone=RAMESH, **fields):
        body = {"interaction_id": "1", "phone": phone, "language_name": language, **fields}
        response = client.post(f"/tools/{path}", json=body, headers=BEARER)
        assert response.status_code == 200, response.text
        return response.json()

    return use


@pytest.fixture
def speaks(db):
    def change(code):
        worker = db.get(Worker, 1)
        worker.language = code
        db.add(worker)
        db.commit()

    return change


def is_day(reply, code):
    return say(code, "full") in reply["say"]


@pytest.mark.parametrize("code", NAMES)
def test_a_known_worker_is_greeted_and_answered_in_their_language(tool, speaks, code, yes):
    speaks(code)
    start = tool("caller")
    assert (start["first_language"], start["language"]) == (NAMES[code], code)
    assert start["greeting"] == f"{hello(code, FRIDAY, 'Ramesh Yadav')} {say(code, 'ask_topic')}"
    noted = tool("attendance", **DAY)
    assert is_day(noted, code) and say(code, "wrote", about="").strip(" .:।,") in noted["say"]
    assert say(code, "all_saved") in yes(noted)["say"]


def test_the_names_are_the_ones_sarvam_uses():
    assert set(NAMES.values()) == {"Hindi", "Bengali", "Gujarati", "Kannada", "Marathi", "Odia", "Tamil", "Telugu", "Punjabi", "Malayalam", "English"}


@pytest.mark.parametrize("sent", ["Hindi", "", "null", "French", "Marathi", " marathi "])
def test_the_workers_language_stays_without_a_switch(tool, speaks, sent):
    speaks("mr-IN")
    tool("caller")
    assert is_day(tool("attendance", sent, **DAY), "mr-IN")


def test_the_replies_follow_a_caller_who_switches(tool, speaks):
    speaks("mr-IN")
    tool("caller")
    for language, part in (("Tamil", "full"), ("English", "half"), ("Hindi", "full")):
        code = next(code for code, name in NAMES.items() if name == language)
        assert say(code, part) in tool("attendance", language, day="today", part=part)["say"]


def test_hindi_counts_as_a_switch_once_the_call_was_in_marathi(tool, speaks):
    speaks("mr-IN")
    tool("caller")
    assert is_day(tool("attendance", "Marathi", **DAY), "mr-IN")
    assert say("hi-IN", "half") in tool("attendance", "Hindi", day="today", part="half")["say"]


def test_another_starting_language_is_a_default_too(tool, speaks):
    speaks("mr-IN")
    assert tool("caller", "Telugu")["first_language"] == "Marathi"
    assert is_day(tool("attendance", "Telugu", **DAY), "mr-IN")


def test_a_call_whose_start_was_missed(tool, speaks):
    speaks("mr-IN")
    assert is_day(tool("attendance", **DAY), "mr-IN")
    assert is_day(tool("attendance", "Tamil", interaction_id="2", **DAY), "ta-IN")


def test_an_unknown_caller_starts_in_hindi_and_gets_the_language_they_speak(tool, db):
    start = tool("caller", phone=OTHER_PHONE)
    assert start["first_language"] == "Hindi" and start["greeting"].startswith(hello("hi-IN", FRIDAY))
    assert start["greeting"].endswith(say("hi-IN", "greet_unknown"))
    signed_up = tool("identity", "Tamil", OTHER_PHONE, name="ஆஷா", name_en="Asha", site="நீம் டவர்")
    assert signed_up["say"] == say("ta-IN", "identity_saved", name="ஆஷா", site="நீம் டவர்")
    assert db.exec(select(Worker).order_by(Worker.id.desc())).first().language == "ta-IN"


@pytest.mark.parametrize(("spoken", "answered"), [(["Hindi"], "mr-IN"), (["Tamil"], "ta-IN"), (["Tamil", "Hindi"], "hi-IN")])
def test_an_id_brings_the_workers_language_unless_the_caller_switched(tool, speaks, spoken, answered):
    speaks("mr-IN")
    tool("caller", phone=OTHER_PHONE)
    for language in spoken:
        known = tool("identity", language, OTHER_PHONE, employee_id="1001" if language == spoken[-1] else "")
    assert say(answered, "other_phone") in known["say"]
    assert is_day(tool("attendance", spoken[-1], OTHER_PHONE, **DAY), answered)


def test_a_question_is_not_repeated_in_the_language_before_the_switch(tool, speaks):
    speaks("mr-IN")
    tool("caller")
    tool("attendance", **DAY)
    asked = tool("request", finished=True)
    assert is_day(asked, "mr-IN")
    assert tool("confirm", "Tamil", draft_id=asked["draft_id"])["say"] == say("ta-IN", "say_yes")


def test_a_failure_is_told_in_the_language_of_the_call(tool, speaks, monkeypatch):
    speaks("mr-IN")
    tool("caller")

    def broken(*_args, **_more):
        raise RuntimeError

    monkeypatch.setattr("app.tools.prepare", broken)
    assert tool("attendance", **DAY)["say"] == say("mr-IN", "try_again")
    monkeypatch.setattr("app.tools.greet", broken)
    assert tool("caller")["first_language"] == "Marathi"


def test_two_calls_keep_their_own_language(tool, speaks, db):
    speaks("mr-IN")
    tool("caller")
    tool("caller", interaction_id="2")
    tool("attendance", "Tamil", interaction_id="2", **DAY)
    assert is_day(tool("attendance", **DAY), "mr-IN")
    assert {call.id: call.language for call in db.exec(select(Call))} == {"1": "mr-IN", "2": "ta-IN"}


def test_an_english_caller_on_an_unknown_phone_is_answered_in_english(tool):
    assert tool("caller", phone=OTHER_PHONE)["first_language"] == "Hindi"
    tool("identity", "English", OTHER_PHONE, words="My employee ID is one zero zero one", employee_id="1001")
    danger = tool("safety", "English", OTHER_PHONE, words="Someone has fallen, he is hurt", danger=True, hurt=True, summary="Someone has fallen")
    assert danger["say"].startswith("Call 1 1 2 now.") and danger["say"].isascii()


@pytest.mark.parametrize("code", ["mr-IN", "hi-IN"])
def test_a_word_of_english_changes_nothing(tool, speaks, code):
    speaks(code)
    language = {"mr-IN": "Marathi", "hi-IN": "Hindi"}[code]
    tool("caller", language)
    tool("attendance", language, **DAY)
    asked = tool("request", "English", words="ok", finished=True)
    assert is_day(asked, code)
    assert not tool("confirm", "English", draft_id=asked["draft_id"], answer="yes")["say"].isascii()


def test_a_short_cry_for_help_in_english_is_answered_in_english(tool, speaks):
    speaks("mr-IN")
    tool("caller")
    assert tool("safety", "English", danger=True, hurt=True, summary="Fire, help")["say"].isascii()


def test_a_sentence_in_english_changes_the_language(tool, speaks):
    speaks("mr-IN")
    tool("caller")
    assert is_day(tool("attendance", "English", words="I worked the full day today", **DAY), "en-IN")
