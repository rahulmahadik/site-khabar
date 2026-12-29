"""Plain talk: every turn is heard together with what the agent has just said. The scores are what the real models gave."""

from datetime import timedelta

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, say, ways
from app.models import Attendance, Call, Payment, Report, Review, Turn, Worker
from app.site_words import SITE_WORDS, plain_yes, takes_back
from tests.conftest import FRIDAY, OTHER_PHONE, PIN, sign_in_as
from tests.test_own_words import ADVANCE, FULL, known
from tests.test_tools import rows

HI, MR = "hi-IN", "mr-IN"
RAISE = "चालेल, ठीक आहे. जरा पगार वाढवायला सांगा मॅनेजरला."
WISH = {"title_en": "Pay raise", "summary_en": "Wants a raise in pay", "read_back": "तुम्हाला पगारवाढ हवी आहे"}
NO_MEANING, DONE = {"turn": {"no_meaning": 0.9}}, {"turn": {"nothing_more": 0.9}}


def speaks(db, language):
    worker = db.get(Worker, 1)
    worker.language, worker.verified = language, True
    db.add(worker)
    db.commit()


def last_call(db):
    db.expire_all()
    return db.exec(select(Call).order_by(Call.created_at.desc())).first()


def test_a_real_call_from_the_first_word_to_the_last(tool, tell, yes, client, db):
    """A wish for more pay is not answered with the pay again, and a no ends the call without a list of topics."""
    speaks(db, MR)
    tool("caller")
    helped = tell("काय काय करू शकतो आपण?", help=0.95)["say"]
    assert helped == f"{say(MR, 'help_own')} {say(MR, 'help_offer')}" and helped.count(".") <= 2
    pay = tell("माझा पगार सांग।", topic="wages")["say"]
    assert say(MR, "wages", days="", overtime="", earned="", balance="", pay_day="").split()[2] in pay

    noted = tell(RAISE, WISH, wish=0.96, wages=0.7, parts=[("wish", RAISE)])
    assert noted["status"] == "done" and say(MR, "wrote_for_the_manager", about=WISH["read_back"]) in noted["say"]
    assert noted["say"].endswith(ways(MR, "more")[1]) and pay.split(".")[0] not in noted["say"]

    end = tell("नाही.")
    # The phone agent ends the call after "done".
    assert end["status"] == "done" and say(MR, "goodbye", who=say(MR, "to_name", name="Ramesh Yadav")) in end["say"]
    [report] = rows(db, Report)
    assert (report.topic, report.status, report.item) == ("wish", "open", "Pay raise") and report.summary in RAISE
    page = client.get("/requests").text
    assert "Pay raise" in page and "पगार वाढवायला सांगा" in page

    after = tell("नाही, काही चाललंय अजून.", turn={"no_meaning": 0.6})
    assert after["status"] == "done" and say(MR, "goodbye", who=say(MR, "to_name", name="Ramesh Yadav")) in after["say"]
    assert last_call(db).noted == [] and rows(db, Review) == [] and len(rows(db, Report)) == 1


def test_a_vehicle_for_tomorrow_goes_to_the_manager(tool, tell, client, db):
    """The model that splits the sentence calls it a ride, but nobody has been picked up yet."""
    speaks(db, MR)
    tool("caller")
    wish = {"title_en": "Vehicle tomorrow", "summary_en": "You want a vehicle tomorrow", "read_back": "तुम्हाला उद्या गाडी हवी आहे"}
    noted = tell("उद्या गाडी पाठवा", wish, wish=0.95, transport=0.1, parts=[("transport", "उद्या गाडी पाठवा")])
    assert noted["status"] == "done" and say(MR, "wrote_for_the_manager", about=wish["read_back"]) in noted["say"]
    tell("नाही.")
    assert [(report.topic, report.item) for report in rows(db, Report)] == [("wish", "Vehicle tomorrow")]


def test_what_may_be_a_request_is_not_dropped_because_all_is_safe(tool, tell, db):
    """A busy site is no danger. A request the model is only half sure of is kept."""
    speaks(db, "en-IN")
    tool("caller")
    wish = {"title_en": "More helpers", "summary_en": "You want two more helpers", "read_back": "You want two more helpers"}
    words = "Site is on fire with work today sir, please send two more helpers"
    tell(words, wish, wish=0.55, work_update=0.55, now={"safe": 0.95}, parts=[("wish", words)])
    tell("No.")
    assert [report.topic for report in rows(db, Report)] == ["wish"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_no_after_the_pay_ends_the_call_in_every_language(tool, tell, db, language):
    speaks(db, language)
    tool("caller")
    tell("pay", topic="wages")
    for words in (SITE_WORDS["no"][language][0], f"{SITE_WORDS['no'][language][0]} xx yy zz"):
        assert say(language, "goodbye", who="").split()[0].strip(".,।") in tell(words)["say"]
    assert last_call(db).noted == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_unclear_words_are_asked_about_once_then_offered_and_never_a_third_time(tool, tell, db, language):
    speaks(db, language)
    tool("caller")
    first, second, third = tell("aa bb", **NO_MEANING), tell("cc dd", **NO_MEANING), tell("ee ff", **NO_MEANING)
    assert first["say"] == say(language, "unclear", said="aa bb") and first["status"] == "ask"
    assert second["say"] == say(language, "pass_on") and second["status"] == "ask"
    assert third["status"] != "ask" and "ee ff" not in third["say"]
    # Nothing is dropped in silence: the manager reads the words as they were said.
    assert [(note["topic"], note["said"]) for note in last_call(db).noted] == [("message", ["aa bb", "cc dd", "ee ff"])]


def test_an_unclear_sentence_is_kept_when_the_phone_hangs_up(tell, tool, db):
    tell("वो नीचे वाला आदमी रोज़", **NO_MEANING)
    tool("caller", interaction="next")
    [held] = rows(db, Review)
    assert held.topic == "message" and held.draft["said"] == ["वो नीचे वाला आदमी रोज़"]


OVERTIME = "आज आधा दिन किया, और ओवरटाइम का पैसा नहीं मिला"
UNPAID = {"title_en": "Overtime unpaid", "summary_en": "The overtime money has not come.", "read_back": "ओवरटाइम का पैसा नहीं मिला"}
HALF = FULL | {"part": "half"}


def test_what_went_wrong_is_noted_when_the_sentence_was_taken_for_one_thing_only(tell, db):
    """Unpaid money that is told beside a day of work is not passed over."""
    told = tell(OVERTIME, HALF, UNPAID, topic="attendance", trouble=0.9)
    assert told["status"] == "done" and "ओवरटाइम का पैसा नहीं मिला" in told["say"]
    assert [note["topic"] for note in last_call(db).noted] == ["attendance", "wish"]


@pytest.mark.parametrize("more", [DONE, {"turn": {"wait": 0.9}}, {"my_records": 0.95}, {"wages": 0.95}, {"now": {"safe": 0.97}}, {"finished": 0.95}])
def test_what_went_wrong_is_never_answered_without_a_note(tell, db, more):
    """Taken for the end of the call, for a question or for all is well, the complaint still reaches the manager."""
    records = [{"what": "everything", "day": "today"}] if "my_records" in more else []
    tell("नहीं, पीने का पानी नहीं है", *records, UNPAID, trouble=0.9, **more)
    assert "wish" in [note["topic"] for note in last_call(db).noted]


def test_a_complaint_that_was_only_answered_is_still_kept(tell, db):
    """The model can take "my money was stolen" for an old advance and only tell the sum of the pay."""
    old = {"wants_money_now": False, "amount_rupees": 0, "summary": "पैसा", "summary_en": "money"}
    tell("मेरे पैसे चोरी हो गए कमरे से", old, topic="advance", trouble=0.97)
    assert [note["said"] for note in last_call(db).noted] == [["मेरे पैसे चोरी हो गए कमरे से"]]


@pytest.mark.parametrize(("for_other", "asks_whose"), [(0.1, False), (0.9, True)])
def test_the_leave_for_a_sick_child_is_their_own(tell, db, for_other, asks_whose):
    said = "पोरगं आजारी आहे, उद्या येणार नाही"
    tell(said, topic="leave", for_other=for_other, parts=[("leave", said, True)])
    assert (last_call(db).state == "whose") is asks_whose


def test_a_question_that_gets_the_same_words_again_comes_to_an_end(tell, db):
    said, nobody = "कमला का पूरा दिन", {"name": "कमला", "name_en": "Kamla", "site": "", "employee_id": ""}
    asked = tell(said, nobody, topic="attendance", for_other=0.9)
    assert tell(said, nobody) == asked and last_call(db).misses == 1, "an answer that got lost is only sent again"
    for _ in range(2):
        for turn in db.exec(select(Turn)):
            turn.started_at -= timedelta(minutes=1)
        db.commit()
        tell(said, nobody)
    assert last_call(db).state != "whose" and [note["topic"] for note in last_call(db).noted] == ["message"]


@pytest.mark.parametrize(("trouble", "kept"), [(0.56, ["attendance"]), (0.97, ["attendance", "wish"])])
def test_a_day_with_overtime_is_no_complaint(tell, db, trouble, kept):
    said = "आज पूरा दिन, दो घंटे ओवरटाइम"
    tell(said, FULL, *([WISH] if len(kept) > 1 else []), topic="attendance", trouble=trouble)
    assert [note["topic"] for note in last_call(db).noted] == kept


def test_let_it_be_after_anything_else_takes_nothing_out(tell, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    asked = tell("अं... वो अपना... जाने दो", does={"removes": 0.7}, turn={"nothing_more": 0.7})
    assert asked["status"] == "confirm" and [note["topic"] for note in last_call(db).noted] == ["attendance"]
    assert tell("वो हटा दो", does={"removes": 0.95})["status"] == "not_saved" and last_call(db).noted == []


def test_what_went_wrong_is_noted_once(tell, db):
    tell(RAISE, WISH, wish=0.96, trouble=0.9)
    assert [note["topic"] for note in last_call(db).noted] == ["wish"]


def test_unclear_words_beside_a_danger_are_asked_about_after_it(tell, db):
    said = "रेलिंग टूटी है और वो ऊपर वाला सामान उधर"
    tell(said, danger=0.95, safety=0.95, parts=[("safety", "रेलिंग टूटी है"), ("not_clear", "वो ऊपर वाला सामान उधर")])
    assert "वो ऊपर वाला सामान उधर" in tell("हाँ")["say"]


def test_unclear_words_are_not_kept_when_the_phone_hangs_up(tell, tool, db):
    tell("अ ब", **NO_MEANING)
    tool("caller", interaction="next")
    assert rows(db, Review) == []


def test_words_are_passed_on_after_a_yes_and_not_after_a_no(tell, db):
    for answer, kept in (("हाँ", ["message"]), ("नहीं", [])):
        tell("वो उधर", interaction=answer, **NO_MEANING)
        tell("वो वाला", interaction=answer, **NO_MEANING)
        tell(answer, interaction=answer)
        assert [note["topic"] for note in db.exec(select(Call).where(Call.id == answer)).one().noted] == kept


def test_what_was_unclear_can_be_said_better(tell, db):
    tell("वो उधर", **NO_MEANING)
    assert tell("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance")["status"] == "done"
    assert [note["topic"] for note in last_call(db).noted] == ["advance"]


@pytest.mark.parametrize(("turn", "key"), [("wait", "wait"), ("will_tell", "go_ahead")])
def test_holding_the_line_is_nothing_to_note(tell, db, turn, key):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    held = tell("एक मिनट", turn={turn: 0.9})
    assert (held["status"], held["say"]) == ("done", say(HI, key))
    assert [note["topic"] for note in last_call(db).noted] == ["attendance"]


def test_the_last_words_are_said_again(tell, db):
    first = tell("मेरी मज़दूरी कितनी है", topic="wages")
    assert tell("क्या बोला, फिर से बोलो", turn={"again": 0.9}, help=0.95)["say"] == first["say"]


def test_a_question_at_the_end_can_wait_or_be_heard_again(tell, yes, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    asked = tell("बस")
    waits = tell("एक मिनट", answer={"wait": 0.9})
    assert waits["say"] == say(HI, "wait") and waits["draft_id"] == asked["draft_id"]
    again = tell("क्या बोला", answer={"again": 0.9})
    assert "पूरा दिन" in again["say"] and again["status"] == "confirm"
    assert yes(again)["status"] == "saved" and len(rows(db, Attendance)) == 1


def test_thanks_and_enough_read_the_notes_back(tell, db):
    tell("आज पूरा दिन काम किया", FULL, topic="attendance")
    assert tell("ठीक है भाई, इतना काफ़ी है", **DONE)["status"] == "confirm"


def test_the_pay_is_not_read_twice_unless_they_ask_for_it(tell, db):
    words = say(HI, "wages", days="", overtime="", earned="", balance="", pay_day="").split()[-3]
    assert words in tell("मेरी मज़दूरी कितनी है", wages=0.95)["say"]
    assert words not in tell("मज़दूरी वाली बात", wages=0.7)["say"]
    assert words in tell("मज़दूरी फिर से बताओ", wages=0.96)["say"]


@pytest.mark.parametrize(("paid", "key"), [(50_000, "wages"), (130_000, "wages_noted")])
def test_who_was_paid_too_much_hears_no_minus(tell, db, paid, key):
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, earned_paise=80_000))
    db.add(Payment(worker_id=1, day=FRIDAY.date(), amount_paise=paid))
    db.commit()
    told = tell("मेरी मज़दूरी कितनी है", topic="wages")["say"]
    assert ("भुगतान काटकर 300 रुपये बाकी हैं" in told, say(HI, "wages_noted") in told) == (key == "wages", key == "wages_noted")
    assert "500" not in told and bool(last_call(db).noted) == (key == "wages_noted")


def test_a_wish_sent_with_the_pay_tool_is_a_wish(tool, sarvam, db):
    sarvam.script, sarvam.records = {"wish": 0.95, "wages": 0.4}, [WISH]
    assert WISH["read_back"] in tool("wages", summary="मेरी पगार बढ़ाने को बोलो")["say"]
    assert [note["topic"] for note in last_call(db).noted] == ["wish"]


def test_two_wishes_in_one_call_are_two_requests(tell, yes, db):
    food = {"title_en": "Bad food", "summary_en": "The food is bad", "read_back": "खाना ठीक नहीं मिल रहा"}
    tell("पगार बढ़वा दो", WISH, topic="wish")
    yes(tell("खाना ठीक नहीं है", food, topic="wish"))
    assert [report.item for report in rows(db, Report)] == ["Pay raise", "Bad food"]


def test_the_worker_hears_the_answer_to_a_wish(tell, yes, client, tool, db):
    yes(tell(RAISE, WISH, topic="wish"))
    [report] = rows(db, Report)
    client.post(f"/requests/{report.id}", data={"decision": "approved"})
    assert say(HI, "tools_approved", item=WISH["read_back"]) in tool("caller", interaction="next")["greeting"]


def test_a_guest_never_reads_a_wish(tell, yes, client, db):
    yes(tell(RAISE, WISH, topic="wish"))
    assert "Pay raise" in client.get("/requests").text
    sign_in_as(client, PIN)
    assert "Pay raise" not in client.get("/requests").text


def test_a_wish_from_another_phone_is_checked_first(tool, tell, yes, db):
    tell("नमस्ते", phone=OTHER_PHONE)
    known(tool)
    yes(tell(RAISE, WISH, topic="wish", phone=OTHER_PHONE), phone=OTHER_PHONE)
    assert rows(db, Report) == [] and [review.topic for review in rows(db, Review)] == ["wish"]


def test_a_danger_is_heard_before_everything_else(tell, db):
    asked = tell("नहीं, रुको, रेलिंग टूटी है", danger=0.95, turn={"wait": 0.9})
    assert asked["status"] == "confirm" and last_call(db).danger


def test_a_wish_that_names_nothing_is_not_made_up(tool, tell, db):
    """The model once turned "that same one" into a wish for other working hours."""
    tool("caller")
    asked = tell("अरे वही वाला", {"title_en": "", "summary_en": "", "read_back": ""}, parts=[("wish", "अरे वही वाला")])
    assert asked["status"] == "ask" and "अरे वही वाला" in asked["say"]
    # After "shall I tell the manager?" anything sounds like a wish.
    tell("मतलब उधर का", {"title_en": "", "summary_en": "", "read_back": ""}, topic="wish")
    assert last_call(db).noted == [] and rows(db, Report) == []


def test_a_sure_wish_goes_on_in_its_own_words(tell, db):
    said = "उन्हानं मरतोय मी इथं, जेवायला कधी सोडणार"
    noted = tell(said, {"title_en": "", "summary_en": "", "read_back": "read_back"}, topic="wish")
    assert said in noted["say"] and [note["fields"]["summary"] for note in last_call(db).noted] == [said]


def test_unclear_words_before_a_silence_are_not_kept(tool, tell, db):
    tool("caller")
    assert tell("वो उधर का", turn={"no_meaning": 0.9})["status"] == "ask"
    tool("request", summary="", finished=True)
    assert last_call(db).noted == [] and rows(db, Report) == [] and rows(db, Review) == []


def test_a_wish_next_to_a_sum_still_waits_for_the_one_yes(tell, yes, db):
    tell("दो हज़ार एडवांस चाहिए", {"amount_rupees": 2000, "summary": "दो हज़ार एडवांस चाहिए", "summary_en": "Needs 2000"}, topic="advance")
    tell(RAISE, WISH, topic="wish")
    end = tell("बस इतना ही", **DONE)
    assert end["status"] == "confirm" and "2000" in end["say"] and rows(db, Report) == []
    assert yes(end)["status"] == "saved" and len(rows(db, Report)) == 2


BACK = [(language, words) for language in LANGUAGES for words in SITE_WORDS["take_back"][language]]


def kept(db):
    return [report for report in rows(db, Report) if report.status != "cancelled"] + rows(db, Review) + last_call(db).noted


@pytest.mark.parametrize("language", LANGUAGES)
def test_words_that_are_taken_back_reach_nobody_in_any_language(tool, tell, db, language):
    speaks(db, language)
    no = SITE_WORDS["no"][language][0]
    for at, words in enumerate(SITE_WORDS["take_back"][language]):
        for said in (words, f"{no}, {words}", f"{words}, {no}"):
            call = f"{at} {said}"
            tool("caller", interaction=call)
            tell("raise", WISH, topic="wish", interaction=call)
            reply = tell(said, interaction=call)
            assert (reply["say"], reply["status"]) == (say(language, "not_told"), "done"), said
            end = tell(no, interaction=call)
            assert say(language, "all_saved") not in end["say"] and end["status"] == "done"
            assert kept(db) == [], said


@pytest.mark.parametrize("language", LANGUAGES)
def test_words_can_be_taken_back_right_after_the_goodbye(tool, tell, db, language):
    """The no comes first, and the rest of the same sentence a moment later."""
    speaks(db, language)
    no, back = SITE_WORDS["no"][language][0], SITE_WORDS["take_back"][language][0]
    tool("caller")
    tell("raise", WISH, topic="wish")
    assert say(language, "all_saved") in tell(no)["say"] and len(kept(db)) == 1
    assert tell(f"{no}, {back}")["say"] == say(language, "not_told")
    assert kept(db) == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_line_says_in_one_sentence_that_nobody_is_told(language):
    line = say(language, "not_told")
    assert sum(line.count(mark) for mark in ".।") == 1 and len(line) < 60


def test_a_longer_sentence_that_takes_it_back_is_understood(tell, db):
    tell(RAISE, WISH, topic="wish")
    assert tell("अरे वो पगार वाली बात साहब तक मत पहुँचाना", does={"removes": 0.95})["say"] == say(MR, "not_told")
    assert kept(db) == []


@pytest.mark.parametrize("script", [{"does": {"removes": 0.3}, "turn": {"nothing_more": 0.7}}, {"does": {"removes": 0.5}, "finished": 0.95}])
def test_in_doubt_the_line_asks_before_anybody_is_told(tell, db, script):
    tell(RAISE, WISH, topic="wish")
    asked = tell("नहीं वो वाली बात अब नहीं", **script)
    assert asked["status"] == "confirm" and rows(db, Report) == []
    assert tell("मत बताओ")["say"] == say(MR, "not_told") and kept(db) == []


def test_only_the_words_for_the_manager_are_taken_back(tell, db):
    tell("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance")
    tell(RAISE, WISH, topic="wish")
    assert tell("मैनेजर को मत बताओ", which={"2": 0.95}, does={"removes": 0.95})["say"] == say(HI, "not_told")
    assert [note["topic"] for note in last_call(db).noted] == ["advance"]


def test_unclear_words_can_be_left(tell, db):
    tell("वो उधर", **NO_MEANING)
    assert tell("रहने दो")["say"] == say(HI, "not_told") and kept(db) == []


@pytest.mark.parametrize("words", ["कल की छुट्टी रहने दो", "cancel my leave", "do not tell him about the food but tell him about the water", "नहीं", "बस", "manager ko bolo", "vendam"])
def test_other_words_do_not_take_anything_back(words):
    assert not takes_back(words)


def test_no_way_to_take_words_back_is_a_yes():
    assert not [words for _, words in BACK if plain_yes(words) or not takes_back(words)]


def test_the_screen_asks_for_a_yes_only_where_one_is_needed(call):
    phone, needs, goes = call(), "are saved after a yes.", "It goes to the manager when the worker says that this was all."
    assert goes in (page := phone.speak("पगार बढ़वा दो", WISH, topic="wish")) and needs not in page
    assert needs in (page := phone.speak("दो हज़ार एडवांस चाहिए", ADVANCE, topic="advance")) and goes not in page
