"""Things are noted in one breath, can be changed at any time, and one yes at the end saves them all."""

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, say
from app.models import Attendance, Call, Report, Review, Worker
from app.topics import changed
from tests.test_hooks import send

CALL = "20261225/abc-10:00:00"
FULL = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
ALL = "बस, इतना ही"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


def noted(db):
    return [note["topic"] for note in rows(db, Call)[-1].noted]


def advance(amount):
    return {"amount_rupees": amount, "summary": f"{amount} रुपये एडवांस", "summary_en": f"Advance of {amount}"}


def item(name, said, quantity=0, unit="", unit_said=""):
    return {"material": name, "name_said": said, "quantity": quantity, "unit": unit, "unit_said": unit_said, "summary": said, "summary_en": name}


CEMENT, NAILS = item("Cement", "सीमेंट", 5, "bags", "बोरी"), item("Nails", "कीलें")


def sentences(said):
    return [part.strip() for text in said for part in text.replace("?", "?।").split("।") if len(part.split()) > 2]


def test_the_first_call_needs_one_yes_and_says_nothing_twice(tell, db):
    """Nails and cement, a question about pay with their own numbers, and that was all."""
    said = [tell("5 बोरी सीमेंट और कीलें चाहिए", {"items": [CEMENT, NAILS]}, topic="material")]
    assert said[0]["status"] == "done" and "5 बोरी" in said[0]["say"] and "हाँ या नहीं" not in said[0]["say"]
    own = {"pay_rupees": 1500, "advance_taken_rupees": 300, "cut_now_rupees": 100}
    said.append(tell("मेरे 1500 में से 300 एडवांस के 100 काटकर कितने पैसे मिलेंगे", own, topic="wages"))
    assert "1400" in said[1]["say"]
    said.append(tell("2000 एडवांस चाहिए", advance(2000), topic="advance"))
    said.append(tell("नहीं, 3000", advance(3000)))
    assert "3000" in said[3]["say"] and "2000" not in said[3]["say"] and "सीमेंट" not in said[3]["say"]
    said.append(tell(ALL))
    assert said[4]["status"] == "confirm" and rows(db, Report) == []
    said.append(tell("हाँ"))
    assert said[5]["status"] == "saved"
    assert sum(reply["status"] == "confirm" for reply in said) == 1
    spoken = sentences([reply["say"] for reply in said])
    assert len(spoken) == len(set(spoken)), spoken
    saved = [(report.topic, report.amount_paise, report.item) for report in rows(db, Report)]
    assert sorted(saved, key=str) == sorted(
        [("material", None, "Cement"), ("material", None, "Nails"), ("wages", None, ""), ("advance", 300000, "")], key=str
    )
    assert rows(db, Review) == []


def test_a_long_talk_with_a_danger_a_correction_and_a_broken_line(client, tell, phones, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    tell("2000 एडवांस चाहिए", advance(2000), topic="advance")
    asked = tell("रेलिंग टूटी है", danger=0.97, safety=0.95)
    assert "रेलिंग टूटी है" in asked["say"] and noted(db) == ["attendance", "material", "advance"]
    assert "2000" not in tell("हाँ")["say"]
    assert len(phones.calls) == 1
    half = tell("हाज़िरी आधा दिन कर दो", FULL | {"part": "half"}, does={"changes": 0.95}, which={"1": 0.95})
    assert say("hi-IN", "half") in half["say"] and "सीमेंट" not in half["say"]
    helmet = {"item": "Helmet", "name_said": "हेलमेट", "count": 1, "summary": "एक हेलमेट चाहिए", "summary_en": "One helmet is needed"}
    tell("एक हेलमेट भी चाहिए", helmet, topic="tools")
    assert noted(db) == ["attendance", "material", "advance", "tools"]
    assert rows(db, Attendance) == [] and [report.topic for report in rows(db, Report)] == ["safety"]
    send(client, interaction_id=CALL)
    held = rows(db, Review)
    assert [review.topic for review in held] == ["attendance", "material", "advance", "tools"]
    assert held[0].draft["fields"]["half_days"] == 1
    assert client.get("/review").text.count("Call ended before the last yes") == 4


@pytest.mark.parametrize("words", ["वह हटा दो", "एडवांस रहने दो"])
def test_something_is_taken_out(tell, db, words):
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    tell("2000 एडवांस चाहिए", advance(2000), topic="advance")
    gone = tell(words, does={"removes": 0.95}, which={"2": 0.9})
    assert gone["status"] == "done" and noted(db) == ["material"]


def test_not_cement_but_sand(tell, db):
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    after = tell("सीमेंट नहीं, रेत", item("Sand", "रेत", 5, "bags", "बोरी"), does={"changes": 0.95})
    assert "रेत" in after["say"] and "सीमेंट" not in after["say"]
    [note] = rows(db, Call)[-1].noted
    assert note["fields"]["item"] == "Sand"


SAID_NOTHING = item("", "")


def test_new_words_change_only_what_they_name(tell, sarvam, db):
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    after = tell("सीमेंट नहीं, रेत", item("Sand", "रेत"), does={"changes": 0.95})
    assert sarvam.said_to_extract == "सीमेंट नहीं, रेत" and "रेत, 5 बोरी" in after["say"]
    after = tell("नहीं, सात", SAID_NOTHING | {"quantity": 7}, does={"changes": 0.95})
    assert "रेत, 7 बोरी" in after["say"] and len(rows(db, Call)[-1].noted) == 1


def test_a_day_becomes_half_and_its_overtime_stays(tell, db):
    tell("पूरा दिन और दो घंटे ओवरटाइम", FULL | {"overtime_said": True, "overtime_hours": 2}, topic="attendance")
    after = tell("हाज़िरी आधा दिन कर दो", FULL | {"day": "not_said", "part": "half"}, does={"changes": 0.95})
    assert "आज आधा दिन, ओवरटाइम 2 घंटे" in after["say"]
    after = tell("ओवरटाइम हटा दो", FULL | {"day": "not_said", "part": "not_said", "overtime_said": True}, does={"changes": 0.95})
    assert "आज आधा दिन" in after["say"] and "ओवरटाइम" not in after["say"]


def test_the_reason_of_an_advance_stays_with_the_new_amount(tell, yes, db):
    tell("दवा के लिए 2000 एडवांस", advance(2000), topic="advance")
    yes(tell("तीन हज़ार कर दो", advance(3000) | {"wants_money_now": False}, does={"changes": 0.95}))
    [report] = rows(db, Report)
    assert report.amount_paise == 300000 and report.summary_en == "Advance of 3000 / Advance of 2000"


def test_the_new_reason_of_an_advance_comes_first(tell, yes, db):
    tell("घर जाने के लिए 500 एडवांस", advance(500) | {"summary_en": "₹500 to go home"}, topic="advance")
    medicine = {"wants_money_now": False, "summary_en": "₹1000 for the son's medicine"}
    yes(tell("नहीं, 1000, बेटे की दवा के लिए", advance(1000) | medicine, does={"changes": 0.95}))
    [report] = rows(db, Report)
    assert report.amount_paise == 100000 and report.summary_en == "₹1000 for the son's medicine / ₹500 to go home"


def test_a_change_that_names_nothing_new_is_asked_about_and_then_noted(tell, db):
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    asked = tell("वो ठीक करो", SAID_NOTHING, CEMENT, does={"changes": 0.95})
    assert asked["say"] == say("hi-IN", "what_to_change")
    asked = tell("अरे वो ठीक करो", SAID_NOTHING, CEMENT, does={"changes": 0.95})
    assert asked["say"] not in ("", say("hi-IN", "what_to_change"))
    tell("वही तो", SAID_NOTHING, CEMENT, does={"changes": 0.95})
    assert noted(db) == ["material", "message"]


@pytest.mark.parametrize(("before", "new", "after"), [
    ({"first_day": "tomorrow", "number_of_days": 2}, {"first_day": "day_after_tomorrow"}, {"first_day": "day_after_tomorrow", "number_of_days": 2}),
    ({"first_day": "tomorrow", "last_day": "tomorrow"}, {"first_day": "monday"}, {"first_day": "monday", "last_day": "monday"}),
    ({"first_day": "tomorrow", "number_of_days": 2}, {"number_of_days": 3}, {"first_day": "tomorrow", "number_of_days": 3}),
    ({"first_day": "tomorrow", "number_of_days": 2}, {"last_day": "friday"}, {"first_day": "tomorrow", "last_day": "friday"}),
])
def test_the_days_of_a_leave_move_together(before, new, after):
    empty = {
        "first_day": "not_said", "first_date": 0, "first_month": 0, "last_day": "not_said", "last_date": 0, "last_month": 0,
        "number_of_days": 0, "summary": "", "summary_en": "",
    }
    assert changed("leave", empty | before, empty | new) == empty | after


def test_a_filler_is_never_noted(tell, db):
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    assert tell("हम्म")["say"] == say("hi-IN", "go_ahead")
    assert tell("हं")["say"] == say("hi-IN", "not_heard")
    assert tell("अं")["status"] == "confirm" and noted(db) == ["material"]


def test_that_is_all_ends_a_question_about_something_unclear(tell, db):
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    tell("वो नीला वाला ऊपर")
    done = tell(ALL)
    assert done["status"] == "confirm" and "सीमेंट, 5 बोरी" in done["say"]
    assert noted(db) == ["material"]


def test_a_correction_after_the_summary_tells_only_that_one(tell, db):
    tell("5 बोरी सीमेंट चाहिए", CEMENT, topic="material")
    tell("2000 एडवांस चाहिए", advance(2000), topic="advance")
    tell(ALL)
    again = tell("नहीं, 3000", advance(3000), answer={"change": 0.95}, which={"2": 0.9})
    assert again["status"] == "confirm" and "3000" in again["say"] and "सीमेंट" not in again["say"]
    assert tell("हाँ")["status"] == "saved"
    assert sorted((report.topic, report.amount_paise) for report in rows(db, Report)) == [("advance", 300000), ("material", None)]


def test_a_no_at_the_end_asks_what_is_wrong_and_nothing_is_lost(tell, db):
    tell("2000 एडवांस चाहिए", advance(2000), topic="advance")
    tell(ALL)
    first = tell("नहीं", answer={"no": 0.97})
    second = tell("नहीं", answer={"no": 0.97})
    third = tell("नहीं", answer={"no": 0.97})
    assert len({first["say"], second["say"], third["say"]}) == 3
    assert rows(db, Report) == [] and [review.topic for review in rows(db, Review)] == ["advance"]


def test_what_is_unclear_is_asked_twice_in_other_words_and_then_noted(tell, db):
    first = tell("एडवांस चाहिए", advance(0), topic="advance")
    second = tell("वो वाला", advance(0), advance=0.7)
    assert first["status"] == second["status"] == "ask" and first["say"] != second["say"]
    third = tell("अरे वही", advance(0), advance=0.7)
    assert third["status"] == "done" and noted(db) == ["message"]
    assert "अरे वही" in rows(db, Call)[-1].noted[0]["fields"]["summary"]


def test_a_question_only_the_site_can_answer_is_noted_once(tell, db):
    asked = tell("सीमेंट की गाड़ी कब आएगी?", asks=0.95)
    assert asked["say"].count("मैनेजर") == 1 and noted(db) == ["message"]


HELMET = {"item": "Helmet", "name_said": "हेलमेट", "count": 1, "summary": "एक हेलमेट चाहिए", "summary_en": "One helmet is needed"}


def test_an_answer_and_one_more_thing_are_both_noted(tell, yes, db):
    tell("एडवांस चाहिए", advance(0), topic="advance")
    parts = [("advance", "पाँच हज़ार एडवांस"), ("tools", "एक हेलमेट भी चाहिए")]
    both = tell("पाँच हज़ार एडवांस, और एक हेलमेट भी चाहिए", advance(5000), HELMET, advance=0.95, tools=0.95, parts=parts)
    assert both["status"] == "done" and "5000" in both["say"] and "हेलमेट" in both["say"]
    yes()
    assert [(report.topic, report.amount_paise) for report in rows(db, Report)] == [("advance", 500000), ("tools", None)]


@pytest.mark.parametrize("topic", ["advance", "not_clear"])
def test_a_sum_next_to_something_new_is_not_asked_for_again(tell, sarvam, db, topic):
    tell("एडवांस चाहिए", advance(0), topic="advance")
    parts = [(topic, "5000 रुपये"), ("tools", "एक हेलमेट भी चाहिए")]
    both = tell("5000 रुपये, और एक हेलमेट भी चाहिए", HELMET, advance(5000), advance=0.2, tools=0.95, parts=parts)
    assert sarvam.said_to_extract == "एडवांस चाहिए\n5000 रुपये"
    assert both["status"] == "done" and noted(db) == ["tools", "advance"]


def test_what_is_taken_out_does_not_take_a_new_request_with_it(tell, db):
    tell("मुझे एक नया हेलमेट चाहिए", HELMET, topic="tools")
    parts = [("cancel", "हेलमेट हटा दो"), ("advance", "3000 एडवांस लिख दो")]
    after = tell("हेलमेट हटा दो और 3000 एडवांस लिख दो", advance(3000), does={"removes": 0.95}, advance=0.95, tools=0.95, parts=parts)
    [note] = rows(db, Call)[-1].noted
    assert (note["topic"], note["fields"]["amount_rupees"]) == ("advance", 3000)
    assert "3000" in after["say"] and "हटा दिया: एक हेलमेट" in after["say"]


def test_a_question_that_is_left_does_not_take_a_new_request_with_it(tell, db):
    tell("एडवांस चाहिए", advance(0), topic="advance")
    parts = [("cancel", "एडवांस रहने दो"), ("tools", "एक हेलमेट चाहिए")]
    after = tell("एडवांस रहने दो, एक हेलमेट चाहिए", HELMET, cancel=0.95, tools=0.95, parts=parts)
    assert after["status"] == "done" and noted(db) == ["tools"]
    assert after["say"].startswith(say("hi-IN", "dropped")) and "हेलमेट" in after["say"]


def test_what_the_manager_shall_not_hear_stays_out_next_to_something_new(tell, db):
    tell("खाना ख़राब है", {"title_en": "Bad food", "summary_en": "The food is bad.", "read_back": "आप कहते हैं कि खाना ख़राब है"}, topic="wish")
    parts = [("wish", "खाने की बात मैनेजर को मत बताओ"), ("attendance", "आज पूरा दिन लिख लो")]
    words = "खाने की बात मैनेजर को मत बताओ, और आज पूरा दिन लिख लो"
    after = tell(words, FULL, does={"removes": 0.95}, wish=0.95, attendance=0.95, trouble=0.8, parts=parts)
    assert after["say"].startswith(say("hi-IN", "not_told")) and noted(db) == ["attendance"]


@pytest.mark.parametrize("wish", [0.7, 0.95])
def test_a_complaint_next_to_what_is_taken_out_is_kept(tell, db, wish):
    tell("मुझे एक नया हेलमेट चाहिए", HELMET, topic="tools")
    hit = {"title_en": "Hit by the supervisor", "summary_en": "The supervisor hit me.", "read_back": "आप कहते हैं कि सुपरवाइज़र ने मारा"}
    parts = [("cancel", "हेलमेट हटा दो"), ("wish", "सुपरवाइज़र ने मुझे मारा")]
    tell("हेलमेट हटा दो, सुपरवाइज़र ने मुझे मारा", hit, does={"removes": 0.95}, wish=wish, trouble=0.95, wronged=0.95, parts=parts)
    assert noted(db) == ["wish"]


def test_a_second_thing_without_a_part_of_its_own_is_not_lost(tell, db):
    tell("एडवांस चाहिए", advance(0), topic="advance")
    both = "पाँच हज़ार एडवांस, और कल छुट्टी भी चाहिए"
    leave = {
        "first_day": "tomorrow", "first_date": 0, "first_month": 0, "last_day": "not_said", "last_date": 0, "last_month": 0,
        "number_of_days": 1, "summary": "कल छुट्टी चाहिए", "summary_en": "Leave tomorrow",
    }
    tell(both, advance(5000), leave, advance=0.95, leave=0.95, parts=[("advance", both)])
    assert "leave" in [*noted(db), *(item["topic"] for item in rows(db, Call)[-1].waiting), (rows(db, Call)[-1].draft or {}).get("topic")]


def test_silence_gets_one_reminder_and_then_the_summary(call, db):
    phone = call()
    phone.speak("2000 एडवांस चाहिए", advance(2000), topic="advance")
    assert say("hi-IN", "not_heard") in phone.speak("")
    assert "सब सही है" in phone.speak("")
    phone.speak("")
    assert rows(db, Report) == [] and [review.topic for review in rows(db, Review)] == ["advance"]


def test_the_agent_can_say_that_the_caller_is_done(tool, tell, db):
    tell("2000 एडवांस चाहिए", advance(2000), topic="advance")
    end = tool("request", words="", finished=True)
    assert end["status"] == "confirm" and end["draft_id"]
    assert tool("confirm", draft_id=end["draft_id"], answer="yes")["status"] == "saved"
    assert len(rows(db, Report)) == 1


def test_what_broke_off_no_longer_waits_once_it_has_its_yes(client, tell, db):
    tell("2000 एडवांस चाहिए", advance(2000), topic="advance")
    send(client, interaction_id=CALL)
    assert len(rows(db, Review)) == 1
    for words, more in [("2000 एडवांस चाहिए", {"topic": "advance"}), (ALL, {}), ("हाँ", {})]:
        tell(words, *([advance(2000)] if more else []), interaction="next", **more)
    assert len(rows(db, Report)) == 1 and rows(db, Review) == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_one_yes_in_every_language(tool, db, language):
    worker = db.get(Worker, 1)
    worker.language = language
    db.add(worker)
    db.commit()
    first = tool("advance", wants_money_now=True, amount_rupees=2000, summary="1", summary_en="Advance")
    second = tool("attendance", day="today", part="full")
    assert [first["status"], second["status"]] == ["done", "done"] and "2000" in first["say"] and "2000" not in second["say"]
    end = tool("request", finished=True)
    assert end["status"] == "confirm" and "2000" in end["say"] and worker.name in end["say"]
    done = tool("confirm", draft_id=end["draft_id"], answer="yes")
    assert done["status"] == "saved" and say(language, "sent") in done["say"] and say(language, "all_saved") in done["say"]
    assert len(rows(db, Report)) == 1 and len(rows(db, Attendance)) == 1


def test_a_bare_yes_or_no_after_anything_else(tell, sarvam):
    """"Anything else?" "Yes" means that more comes, "no" that it was all. Neither needs a model."""
    tell("दो हज़ार एडवांस चाहिए", {"amount_rupees": 2000, "summary": "x", "summary_en": "x"}, topic="advance")
    sarvam.calls.clear()
    assert tell("हाँ")["say"] == say("hi-IN", "go_ahead")
    assert "सब सही है?" in tell("नहीं")["say"] and "decide" not in sarvam.calls
