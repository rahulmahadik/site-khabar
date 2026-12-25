"""What can you do, and what have I told: questions a caller asks about the line and their own records."""

from datetime import timedelta

import pytest

from app.languages import NAMES, language_of, say
from app.models import Call, Report, Review, Worker
from tests.conftest import FRIDAY, OTHER_PHONE, RAMESH
from tests.test_own_words import ADVANCE, FULL, HELMET, LEAVE, known
from tests.test_tools import rows

HELP = {"help": 0.95}


def ask(tell, words, what, day="today", **more):
    return tell(words, {"what": what, "day": day}, topic="my_records", **more)


@pytest.mark.parametrize("code", NAMES)
def test_every_language_tells_what_the_line_can_do(tool, tell, db, code):
    worker = db.get(Worker, 1)
    worker.language = code
    db.add(worker)
    db.commit()
    tool("caller")
    first = tell("what can you do", **HELP)
    assert first["status"] == "done"
    for key in ("help_own", "help_try_day", "help_offer", "ask_topic"):
        assert say(code, key) in first["say"]
    more = tell("tell me more", more=0.95, wages=0.7)
    assert say(code, "help_more_own") in more["say"] and say(code, "help_offer") not in more["say"]
    assert language_of(more["say"], code) == code


def test_the_example_fits_what_is_still_missing(tell, yes, db):
    yes(tell("आज पूरा दिन काम किया", FULL, topic="attendance"))
    assert "एक दिन की छुट्टी चाहिए" in tell("तुम क्या कर सकते हो", **HELP)["say"]


def test_an_unknown_caller_hears_what_the_line_is_for_and_is_asked_who_they_are(tool, tell, db):
    answer = tell("यह क्या है", phone=OTHER_PHONE, **HELP)
    assert answer["status"] == "ask"
    assert say("hi-IN", "help_unknown") in answer["say"] and answer["say"].endswith(say("hi-IN", "ask_identity"))
    known(tool)
    after = tell("तुम क्या कर सकते हो", phone=OTHER_PHONE, **HELP)
    assert say("hi-IN", "help_other") in after["say"] and "मज़दूरी" not in after["say"]
    more = tell("और बताइए", phone=OTHER_PHONE, more=0.95)
    assert say("hi-IN", "help_more_other") in more["say"]


def test_an_unknown_caller_can_ask_on_the_browser_line_too(stranger, sarvam):
    reply = stranger.speak("यह क्या है", help=0.95)
    assert say("hi-IN", "help_unknown") in reply and "कर्मचारी आईडी" in reply
    assert "extract" not in sarvam.calls


def test_a_cry_for_help_is_a_danger_and_not_a_question(tell, tool, db):
    answer = tell("मदद करो, आग लगी है", phone=OTHER_PHONE, danger=0.95, **HELP)
    assert answer["say"].startswith(say("hi-IN", "danger_to_check")) and say("hi-IN", "help_unknown") not in answer["say"]


def test_help_does_not_push_out_a_report_that_waits_for_a_yes(tell, yes, db):
    draft = tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    asked = tell("तुम क्या कर सकते हो", **HELP)
    assert asked["draft_id"] == draft["draft_id"]
    assert say("hi-IN", "help_own") in yes(draft)["say"]


def test_was_my_leave_approved(tell, yes, db):
    assert ask(tell, "मेरी छुट्टी मंज़ूर हुई क्या", "leave")["say"].startswith(say("hi-IN", "request_none"))
    yes(tell("कल छुट्टी चाहिए", LEAVE, topic="leave"))
    assert "मैनेजर का जवाब अभी नहीं आया" in ask(tell, "छुट्टी का क्या हुआ", "leave")["say"]
    [report] = rows(db, Report)
    report.status = "approved"
    db.add(report)
    db.commit()
    assert "26 दिसंबर से 26 दिसंबर तक आपकी छुट्टी मंज़ूर हो गई है" in ask(tell, "और अब", "leave")["say"]
    report.status = "refused"
    db.add(report)
    db.commit()
    assert "मंज़ूर नहीं हुई" in ask(tell, "फिर से बताओ", "leave")["say"]


def test_is_my_attendance_recorded(tell, yes, db):
    assert "25 दिसंबर की हाज़िरी दर्ज नहीं है" in ask(tell, "हाज़िरी लगी क्या", "attendance")["say"]
    yes(tell("आज पूरा दिन काम किया", FULL, topic="attendance"))
    assert "पूरा दिन, ओवरटाइम नहीं। यह पहले से" in ask(tell, "अब लगी क्या", "attendance")["say"].replace(". ", "। ")
    assert "24 दिसंबर की हाज़िरी दर्ज नहीं है" in ask(tell, "और कल की", "attendance", "yesterday")["say"]


def test_a_question_about_a_request_is_not_a_new_request(tell, db):
    asked = {"parts": [("advance", "मेरा एडवांस मंज़ूर हुआ")], "advance": 0.84, "my_records": 0.96}
    answer = tell("मेरा एडवांस मंज़ूर हुआ", {"what": "advance", "day": "today"}, **asked)
    assert answer["status"] == "done" and say("hi-IN", "request_none") in answer["say"]


def test_what_did_i_report_today(tell, yes, db):
    assert say("hi-IN", "records_none") in ask(tell, "आज मैंने क्या बताया", "everything")["say"]
    yes(tell("आज पूरा दिन काम किया", FULL, topic="attendance"))
    yes(tell("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance"))
    told = ask(tell, "आज मैंने क्या क्या बताया", "everything")["say"]
    assert "पूरा दिन" in told and "2000 रुपये का एडवांस" in told


def test_what_waits_for_a_check_is_told_as_that(tool, tell, yes, db):
    known(tool)
    yes(tell("आज पूरा दिन काम किया", FULL, topic="attendance", phone=OTHER_PHONE), phone=OTHER_PHONE)
    assert len(rows(db, Review)) == 1
    own = ask(tell, "हाज़िरी लगी क्या", "attendance", phone=RAMESH, interaction="own")
    assert "सुपरवाइज़र की जाँच अभी बाकी है" in own["say"] and "पूरा दिन" in own["say"]


@pytest.mark.parametrize(
    ("status", "words"),
    [("open", "अभी निपटा नहीं है"), ("in_progress", "काम चल रहा है"), ("closed", "यह निपट गया")],
)
def test_a_problem_is_told_with_where_it_stands(tell, yes, db, status, words):
    yes(tell("दो हेलमेट चाहिए", HELMET, topic="tools"))
    [report] = rows(db, Report)
    report.status = status
    db.add(report)
    db.commit()
    answer = ask(tell, "मेरे हेलमेट का क्या हुआ", "tools")["say"]
    assert words in answer and "हेलमेट" in answer


def test_records_are_told_only_to_the_persons_own_phone(tool, tell, sarvam, db):
    db.add(Report(draft_id="1", worker_id=1, topic="advance", routed_to="manager", amount_paise=500_00, said="", created_at=FRIDAY - timedelta(days=2)))
    db.commit()
    known(tool)
    sarvam.calls.clear()
    answer = ask(tell, "मेरा एडवांस मंज़ूर हुआ क्या", "advance", phone=OTHER_PHONE)
    assert say("hi-IN", "private") in answer["say"] and "500" not in answer["say"]
    assert "extract" not in sarvam.calls
    own = ask(tell, "मेरा एडवांस मंज़ूर हुआ क्या", "advance", phone=RAMESH, interaction="own")
    assert "500 रुपये का एडवांस" in own["say"]


def test_the_browser_line_answers_the_same(call, db):
    phone = call()
    assert say("hi-IN", "help_own") in phone.speak("तुम क्या कर सकते हो", topic="help")
    assert say("hi-IN", "help_more_own") in phone.speak("और बताइए", more=0.95)
    asked = phone.speak("आज मैंने क्या बताया", {"what": "everything", "day": "today"}, topic="my_records")
    assert say("hi-IN", "records_none") in asked
    assert db.get(Call, phone.path.split("/")[3]).state == "listening"
