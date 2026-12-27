""""No, leave it" at the end of a call drops what was read back, and no later yes saves it."""

import re
from uuid import uuid4

import pytest
from sqlmodel import select

from app.languages import LANGUAGES, say, ways
from app.models import Alert, Call, Report, Review
from app.samples import SAYINGS, SUMS, WithSamples, to_say
from app.site_words import SITE_WORDS, means_everything, plain_no, plain_yes, refuses
from tests.test_own_words import ADVANCE
from tests.test_plain_talk import last_call, speaks
from tests.test_tools import rows

HI = "hi-IN"
LEAVE = {"first_day": "tomorrow", "number_of_days": 2, "last_day": "not_said", "first_date": 0, "first_month": 0, "last_date": 0, "last_month": 0, "summary": "छुट्टी", "summary_en": "Leave"}


def topics(db, interaction=""):
    return [note["topic"] for note in the_call(db, interaction).noted]


def the_call(db, interaction=""):
    db.expire_all()
    return db.get(Call, interaction) if interaction else last_call(db)


def nothing_is_kept(db, interaction=""):
    call = the_call(db, interaction)
    return call.noted == [] and not [row for row in rows(db, Report) + rows(db, Review) if row.call_id == call.id]


@pytest.fixture
def demo_call(client, sarvam, call):
    """A call in the browser with the ready sentences, understood without a key."""
    sarvam.ready = False
    client.app.state.demo, client.app.state.sarvam = True, WithSamples(sarvam)

    def begin():
        path = call().path

        def tap(words):
            page = client.post(path, data={"turn_id": str(uuid4()), "words": words})
            assert page.status_code == 200, page.text
            return page.text

        return tap

    return begin


@pytest.fixture
def tap(demo_call):
    return demo_call()


def ready(key, language=HI):
    return SAYINGS[key]["words"][language]


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_ready_no_drops_the_advance_in_every_language(demo_call, db, language):
    speaks(db, language)
    tap = demo_call()
    for key in ("advance", "done", "no"):
        tap(ready(key, language))
    assert last_call(db).last_line.startswith(say(language, "dropped")) and last_call(db).state == "listening"
    tap(ready("no", language))
    assert nothing_is_kept(db) and last_call(db).state == "ended"


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_way_to_refuse_drops_it_on_the_phone(tool, tell, db, language):
    speaks(db, language)
    no = SITE_WORDS["no"][language][0]
    for at, words in enumerate(SITE_WORDS["take_back"][language] + SITE_WORDS["not_wanted"][language]):
        for said in (words, f"{no}, {words}"):
            interaction = f"{at} {said}"
            tool("caller", interaction=interaction)
            tell("2000", ADVANCE, topic="advance", interaction=interaction)
            asked = tool("request", finished=True, interaction=interaction)
            reply = tell(said, interaction=interaction)
            assert reply["say"].startswith(say(language, "dropped")) and reply["status"] == "not_saved", said
            late = tool("confirm", draft_id=asked["draft_id"], answer="yes", interaction=interaction)
            assert late["status"] == "not_saved" and nothing_is_kept(db, interaction), said


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_plain_no_still_asks_what_to_change(tool, tell, db, language):
    speaks(db, language)
    first, second = ways(language, "what_to_change")
    bare = [words for words in SITE_WORDS["no"][language] if not refuses(words)]
    assert bare
    for words in bare:
        tool("caller", interaction=words)
        tell("2000", ADVANCE, topic="advance", interaction=words)
        tool("request", finished=True, interaction=words)
        assert tell(words, interaction=words)["say"] == first and topics(db, words) == ["advance"]
        again = tell(words, interaction=words)["say"]
        if words in SITE_WORDS["no_need"].get(language, []):
            # "What shall I change?" "I do not want it."
            assert again.startswith(say(language, "dropped")) and nothing_is_kept(db, words), words
        else:
            assert again == second and topics(db, words) == ["advance"], words


@pytest.mark.parametrize("words", ["हाँ जी, ऐसा ही रहने दो", "ठीक है, रहने दो", "सब ठीक है, रहने दो", "okay, leave it", "हाँ", "सब सही है", "नहीं, 3000", "எல்லாம் சரி"])
def test_words_that_can_be_a_yes_drop_nothing(words):
    assert not refuses(words) and not means_everything(words)


@pytest.mark.parametrize("words", ["नहीं यार, रहने दो", "अरे नहीं, रहने दो", "भाई, सेव मत करना", "अरे नाही, राहू द्या"])
def test_small_words_beside_it_change_nothing(words):
    assert refuses(words)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_yes_after_two_noes_reads_it_again_on_the_phone(tool, db, language):
    """The agent sends "no, leave it" only as a no, so the app cannot hear the refusal in it."""
    speaks(db, language)
    tool("advance", amount_rupees=2000)
    asked = tool("request", finished=True)
    for _ in range(2):
        assert tool("confirm", draft_id=asked["draft_id"], answer="no")["say"] in ways(language, "what_to_change")
    again = tool("confirm", draft_id=asked["draft_id"], answer="yes")
    assert again["status"] == "confirm" and "2000" in again["say"] and rows(db, Report) == []
    assert tool("confirm", draft_id=again["draft_id"], answer="yes")["status"] == "saved"
    assert [report.topic for report in rows(db, Report)] == ["advance"]


@pytest.mark.parametrize("words, script", [("हाँ", {}), ("वही तो", {"answer": {"yes": 0.95}})])
def test_a_yes_after_a_no_reads_it_again_in_their_own_words(tell, db, words, script):
    tell("2000 एडवांस", ADVANCE, topic="advance")
    tell("बस, इतना ही")
    assert tell("नहीं")["say"] == ways(HI, "what_to_change")[0]
    again = tell(words, **script)
    assert again["status"] == "confirm" and "2000" in again["say"] and rows(db, Report) == []
    tell("हाँ")
    assert [report.topic for report in rows(db, Report)] == ["advance"]


def test_no_way_to_refuse_is_a_yes():
    refused = [words for kind in ("not_wanted", "no_need") for said in SITE_WORDS[kind].values() for words in said]
    assert not [words for words in refused if plain_yes(words)]
    assert all(plain_no(words) for said in SITE_WORDS["no_need"].values() for words in said)


def test_leave_it_can_mean_keep_it_like_this(tell, db):
    tell("2000 एडवांस", ADVANCE, topic="advance")
    tell("बस, इतना ही")
    for at, amount in enumerate((3000, 4000, 5000)):
        asked = tell(f"नहीं, {amount}", ADVANCE | {"amount_rupees": amount}, does={"changes": 0.95})
        assert asked["say"].endswith(ways(HI, "still_right")[at])
    tell("रहने दो", answer={"yes": 0.95})
    assert [report.amount_paise for report in rows(db, Report)] == [500000]


@pytest.fixture
def two(tell, db):
    tell("2000 एडवांस", ADVANCE, topic="advance")
    tell("कल से दो दिन छुट्टी", LEAVE, topic="leave")
    tell("बस, इतना ही")
    asked = tell("नहीं, रहने दो")
    assert (asked["say"], asked["status"], asked["draft_id"]) == (say(HI, "ask_leave_out"), "ask", "")
    assert topics(db) == ["advance", "leave"]


@pytest.mark.parametrize("words, script", [
    ("सब", {}), ("सब हटा दो", {}), ("हाँ", {}), ("रहने दो", {}), ("अरे सारी बातें", {"which": {"all": 0.95}}),
])
def test_with_two_things_the_line_asks_and_then_drops_both(two, tell, tool, db, words, script):
    assert tell(words, **script)["say"].startswith(say(HI, "dropped")) and nothing_is_kept(db)
    assert tool("request", finished=True)["status"] == "done" and nothing_is_kept(db)


@pytest.mark.parametrize("words, script", [("वो पैसे वाली", {"which": {"1": 0.95}}), ("2000 रुपये का एडवांस", {})])
def test_with_two_things_one_is_dropped_and_the_other_read_again(two, tell, yes, db, words, script):
    after = tell(words, **script)
    assert after["status"] == "confirm" and topics(db) == ["leave"]
    assert "छुट्टी" in after["say"].partition("हटा दिया")[2]
    yes(after)
    assert [report.topic for report in rows(db, Report)] == ["leave"]


def test_an_answer_that_names_nothing_reads_everything_again(two, tell, db):
    after = tell("पता नहीं क्या", which={"none": 0.9})
    assert after["status"] == "confirm" and "एडवांस" in after["say"] and "छुट्टी" in after["say"]
    assert topics(db) == ["advance", "leave"]


def test_a_new_thing_next_to_all_of_them_is_noted(two, tell, db):
    helmet = {"item": "Helmet", "name_said": "हेलमेट", "count": 1, "summary": "एक हेलमेट चाहिए", "summary_en": "One helmet needed"}
    parts = [("not_clear", "सब हटाओ यार"), ("tools", "एक हेलमेट चाहिए")]
    after = tell("सब हटाओ यार, एक हेलमेट चाहिए", helmet, which={"all": 0.95}, tools=0.95, parts=parts)
    assert say(HI, "dropped") in after["say"] and topics(db) == ["tools"]


@pytest.mark.parametrize("given", ["yes", "no"])
def test_a_bare_yes_or_no_from_the_agent_is_asked_again(two, tool, db, given):
    after = tool("confirm", draft_id="", answer=given)
    assert (after["status"], after["say"]) == ("ask", say(HI, "ask_leave_out")) and topics(db) == ["advance", "leave"]


def test_silence_after_the_question_notes_nothing_new(two, tool, db):
    assert tool("request", finished=True)["status"] == "confirm" and topics(db) == ["advance", "leave"]


def test_the_ready_answers_name_the_things(tap, db):
    for key in ("attendance", "advance", "done", "no"):
        page = tap(ready(key))
    offered = to_say(last_call(db))
    assert [label for label, _ in offered] == ["Attendance", "Advance", "All of them"]
    assert [words for _, words in offered] == re.findall(r'data-say="([^"]+)"', page)
    tap(offered[1][1])
    assert topics(db) == ["attendance"] and last_call(db).state == "confirming"
    tap(ready("no"))
    assert nothing_is_kept(db)


def test_the_danger_stays(tap, client, db):
    for key in ("both", "yes", "done", "no"):
        tap(ready(key))
    assert last_call(db).noted == [] and [(report.topic, report.status) for report in rows(db, Report)] == [("safety", "open")]
    assert [alert.state for alert in db.exec(select(Alert))] == ["live"]


def test_what_is_told_after_it_is_read_back_and_saved(tap, db):
    for key in ("advance", "done", "no", "attendance"):
        tap(ready(key))
    assert last_call(db).state == "listening"
    tap(ready("done"))
    assert last_call(db).state == "confirming" and "एडवांस" not in last_call(db).last_line
    tap(ready("yes"))
    assert rows(db, Report) == [] and last_call(db).state == "ended"


# "How many rupees?"

@pytest.fixture
def how_many(call, client, sarvam, db):
    phone = call()
    phone.speak("एडवांस चाहिए", ADVANCE | {"amount_rupees": 0}, topic="advance")
    assert last_call(db).last_line.endswith(say(HI, "ask_amount"))
    sarvam.ready = False
    client.app.state.demo, client.app.state.sarvam = True, WithSamples(sarvam)
    return lambda words: client.post(phone.path, data={"turn_id": str(uuid4()), "words": words}).text


@pytest.mark.parametrize("key, amount", [("sum_500", 500), ("sum_1000", 1000), ("sum_2000", 2000)])
def test_sums_are_ready_as_an_answer(how_many, db, key, amount):
    assert [label for label, _ in to_say(last_call(db))] == ["₹500", "₹1,000", "₹2,000", "No"]
    how_many(ready(key))
    assert last_call(db).noted[0]["fields"]["amount_rupees"] == amount


def test_the_no_beside_the_sums_drops_the_advance(how_many, db):
    page = how_many(ready("no"))
    assert say(HI, "dropped") in page and last_call(db).state == "listening" and nothing_is_kept(db)


def test_sums_are_ready_in_every_language():
    for key in SUMS:
        assert set(SAYINGS[key]["words"]) == set(LANGUAGES)
