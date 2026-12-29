"""The talk of the demo for a visitor who does not read the language of the worker: the meaning stands below every bubble."""

import re
from datetime import date, timedelta
from html import unescape
from uuid import uuid4

import pytest
from playwright.sync_api import expect
from sqlmodel import Session, select

from app.deps import site_now
from app.languages import ENGLISH, HINDI, LANGUAGES, say, say_date, ways
from app.meaning import Meaning
from app.models import Report
from app.samples import ANNOUNCEMENT, NEWS, SAYINGS, plain
from tests.conftest import person
from tests.test_demo import demo  # noqa: F401
from tests.test_phone_talk import address, chrome, talk  # noqa: F401
from tests.test_roll_call import demo as one_site  # noqa: F401
from tests.test_roll_call import start_in

OTHERS = sorted(set(LANGUAGES) - {ENGLISH})
BUBBLE = re.compile(r'<p class="bubble self-(start|end)([^>]*)>(.*?)</p>', re.DOTALL)
SAME = re.compile(r'<span lang="([a-z]+)">([^<]*)</span><span class="[^"]*" data-meaning lang="([a-z]+)">([^<]*)</span>')


def bubbles(page):
    """Each bubble: what was said and what stands below it."""
    found = []
    for _side, _more, inside in BUBBLE.findall(page.split("<template data-waiting>")[0]):
        same = SAME.fullmatch(inside)
        found.append((unescape(same[2]), unescape(same[4])) if same else (unescape(re.sub("<[^>]+>", "", inside)), ""))
    return found


def from_tomorrow():
    first, last = (say_date(ENGLISH, site_now().date() + timedelta(days=ahead)) for ahead in (1, 2))
    return f"leave from {first} to {last}"


class Talk:
    def __init__(self, demo, language, path="/try"):  # noqa: F811
        self.demo, self.language = demo, language
        self.page = demo.get(f"{path}?language={language}").text
        self.address = re.search(r"/voice/calls/[\w-]+/turns", self.page)[0]

    def say(self, words):
        """A ready sentence by its key, or own words. Returns the two new bubbles."""
        words = SAYINGS[words]["words"][self.language] if words in SAYINGS else words
        self.page = self.demo.post(self.address, data={"turn_id": str(uuid4()), "words": words}).text
        return bubbles(self.page)


@pytest.mark.parametrize("reads", [ENGLISH, HINDI])
@pytest.mark.parametrize("language", sorted(LANGUAGES))
def test_every_ready_sentence_has_its_meaning_to_the_end(demo, language, reads):  # noqa: F811
    if language == reads:
        return
    demo.post("/language", data={"language": reads[:2]})
    for way in [*([key, "done", "yes"] for key in NEWS), ["danger", "no", "done"], ["advance", "leave", "tools", "done", "no", "all_of_it"], ["both", "yes", "wages", "help", "done", "no"]]:
        call = Talk(demo, language)
        assert all(same for _said, same in bubbles(call.page)), bubbles(call.page)
        for key in way:
            if "data-ended" in call.page:
                break
            own, answer = call.say(key)
            assert own[1] == SAYINGS[key]["words"][reads]
            assert answer[1], answer[0]
            assert not set(re.findall(r"\d+", answer[0])) ^ set(re.findall(r"\d+", answer[1]))


def test_the_meaning_is_right(demo):  # noqa: F811
    call = Talk(demo, "ta-IN")
    name, days = re.search(r"You are ([^,<]+), a worker", call.page)[1], from_tomorrow()
    assert bubbles(call.page)[0][1].endswith(f" {name}. Welcome to Site Khabar. Tell me, how can I help?")
    assert call.say("advance")[1][1] == "Okay, I have noted an advance of 2000 rupees. Anything else?"
    assert call.say("leave")[1][1] == f"Alright, I have noted {days}. What else shall I note?"
    assert call.say("done")[1][1] == f"{name}, an advance of 2000 rupees; {days}. Is everything right?"
    assert call.say("yes")[1][1] == f"Done, everything is saved. I am sending your request to the manager, who will tell you. Thank you {name}. Take care."


def test_the_page_without_a_script_and_after_a_reload_has_it_too(demo):  # noqa: F811
    page = demo.get("/try?say=advance&language=hi-IN&now_said=1").text
    assert [bool(same) for _said, same in bubbles(page)] == [True, True, True]
    assert '<span lang="hi">' in page and 'data-meaning lang="en">I need an advance of 2,000 rupees for medicine<' in page


def test_own_words_have_no_meaning_and_what_repeats_them_neither(one_site):  # noqa: F811
    own, answer = Talk(one_site, HINDI).say("मेरी साइकिल का रंग नीला है")
    assert own[1] == "" and "साइकिल" in answer[0] and answer[1] == ""


@pytest.mark.parametrize("reads, asks", [
    (ENGLISH, "“{}”. Shall I send the alert to the manager now?"), (HINDI, "“{}”। अभी मैनेजर को अलर्ट भेज दूँ?"),
])
def test_nobody_says_yes_to_a_danger_without_knowing_the_question(one_site, reads, asks):  # noqa: F811
    """The visitor's own words get no meaning below them, but the agent's question about them does."""
    one_site.post("/language", data={"language": reads[:2]})
    one_site.app.state.sarvam.script |= {"danger": 0.97, "safety": 0.95}
    call, words = Talk(one_site, "ta-IN"), "இரண்டாவது மாடியில் நெருப்பு; கதவு பூட்டி இருக்கிறது"
    answer = call.say(words)[1]
    assert words in answer[0] and answer[1].endswith(asks.format(words))
    # The second question about it is known too.
    assert f"“{words}" in call.say("தெரியாது")[1][1]


def test_starting_again_keeps_the_worker_and_the_language(demo):  # noqa: F811
    again = re.search(r'<a href="([^"]+)"[^>]*>Start a new call<', Talk(demo, "ta-IN").page)[1]
    # Somebody else was played in another tab.
    Talk(demo, "bn-IN")
    name = re.compile(r"You are ([^,<]+), a worker")
    assert name.search(demo.get(again).text)[1] == name.search(demo.get("/try?language=ta-IN").text)[1]


def test_what_the_manager_answered_and_an_emergency_are_understood(demo):  # noqa: F811
    call = Talk(demo, "te-IN")
    for key in ("advance", "leave", "done", "yes"):
        call.say(key)
    with Session(demo.app.state.engine) as session:
        asked = [report.id for report in session.exec(select(Report).where(Report.call_id == call.address.split("/")[3]))]
    assert len(asked) == 2
    for number, decision in zip(asked, ("approved", "refused"), strict=True):
        demo.post(f"/requests/{number}", data={"decision": decision})
    [(_said, same)] = bubbles(Talk(demo, "te-IN").page)
    assert f"Your advance of 2000 rupees is approved. Your {from_tomorrow()} was not approved." in same


def test_the_answer_to_an_emergency_is_understood(one_site):  # noqa: F811
    start_in(one_site)
    call = Talk(one_site, HINDI)
    assert call.say("friend_hurt")[1][1] == say(ENGLISH, "alert_needs_help")


def test_the_words_of_the_manager_are_shown_as_they_were_written():
    """There "I" is the manager. In the ready sentences of a worker the agent says "you"."""
    heard, written = "मैं शुक्रवार को मज़दूरी दूँगा. गेट 2 पर मेरा इंतज़ार करें", "I will pay the wages on Friday. Wait for me at gate 2"
    meaning = Meaning(HINDI, ENGLISH, "Ramesh Yadav", {plain(heard): written})
    assert meaning.thing(heard) == written
    assert meaning.thing(SAYINGS["advance"]["words"][HINDI]).startswith("you need")


def test_whoever_reads_the_language_of_the_call_sees_it_once(demo):  # noqa: F811
    assert "data-meaning" not in Talk(demo, ENGLISH).page
    demo.post("/language", data={"language": "hi"})
    call = Talk(demo, HINDI)
    call.say("advance")
    assert "data-meaning" not in call.page
    # The words of an English call stay English on a Hindi page.
    assert Talk(demo, ENGLISH).say("wages")[0] == ("How much have I earned?", SAYINGS["wages"]["words"][HINDI])


def test_a_real_site_shows_no_meaning(call):
    phone = call()
    page = phone.speak(SAYINGS["advance"]["words"][HINDI], {"amount_rupees": 2000, "summary": "एडवांस", "summary_en": "Advance"}, topic="advance")
    assert "2000" in page and "data-meaning" not in phone.greeting + page


@pytest.mark.parametrize("spoken", OTHERS)
def test_every_day_time_and_note_is_known_again(spoken):
    meaning = Meaning(spoken, ENGLISH, "Asha")
    for day in (date(2026, 1, 1), date(2026, 2, 28), date(2026, 5, 11), date(2026, 12, 31)):
        told = say(spoken, "not_recorded", day=say_date(spoken, day))
        assert meaning.of(told) == say(ENGLISH, "not_recorded", day=say_date(ENGLISH, day))
    note = say(spoken, "about_advance", amount="1500")
    assert meaning.of(say(spoken, "taken_out", about=note)) == "I took out an advance of 1500 rupees."
    notice = Meaning(spoken, ENGLISH, "Asha", {ANNOUNCEMENT[spoken].strip(" .।"): ANNOUNCEMENT[ENGLISH]}) if spoken in ANNOUNCEMENT else None
    assert notice is None or notice.of(f"{ANNOUNCEMENT[spoken].strip(' .।')}. {say(spoken, 'ask_topic')}").endswith("Tell me, how can I help?")


@pytest.mark.parametrize("spoken", OTHERS)
def test_a_part_that_is_not_known_leaves_the_whole_reply_without_a_meaning(spoken):
    meaning = Meaning(spoken, ENGLISH, "Asha")
    known, unknown = say(spoken, "about_advance", amount="1500"), "Xyz"
    assert meaning.of(say(spoken, "wrote", about=known)) and not meaning.of(say(spoken, "wrote", about=f"{known}; {unknown}"))
    assert not meaning.of(f"{ways(spoken, 'more')[0]} {unknown}")
    assert not meaning.of(say(spoken, "goodbye", who=say(spoken, "to_name", name="Ravi")))


@pytest.mark.parametrize("size", [(390, 844), (320, 568)])
@pytest.mark.parametrize("reads", ["en", "hi"])
def test_the_newest_answer_with_its_meaning_is_in_sight_on_a_phone(talk, size, reads):  # noqa: F811
    page = talk(size, reads, f"/try?language={'hi-IN' if reads == 'en' else 'bn-IN'}")
    language = "hi-IN" if reads == "en" else "bn-IN"
    expect(page.locator("#log [data-meaning]")).to_have_count(1)
    for at, key in enumerate(("attendance", "leave", "done", "yes"), 1):
        page.locator(f'#samples [data-say="{SAYINGS[key]["words"][language]}"]').click()
        expect(page.locator("#log [data-meaning]")).to_have_count(1 + 2 * at)
        page.wait_for_timeout(300)
        log, newest, own = page.locator("#log").bounding_box(), page.locator("#log [data-clips]").last.bounding_box(), page.locator("#log .bubble.self-end").last.bounding_box()
        assert newest["y"] >= max(log["y"], own["y"] + own["height"]) - 1 and newest["y"] + newest["height"] <= log["y"] + log["height"] + 1, key
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") and page.problems == []


def test_a_card_of_the_start_page_shows_the_meaning_and_only_the_line_is_spoken(talk):  # noqa: F811
    page = talk(path="/try?say=advance&language=hi-IN")
    expect(page.locator("#log [data-meaning]")).to_have_count(3)
    expect(page.locator("#log [data-meaning]").nth(1)).to_have_text("I need an advance of 2,000 rupees for medicine")
    answer = page.locator("#log [data-clips]").last
    assert answer.locator("> span").count() == 2 and answer.get_attribute("lang") == "hi"




@pytest.mark.parametrize("things, said, meant", [
    ([("advance", "पाँच हज़ार एडवांस चाहिए", {"amount_rupees": 5000, "wants_money_now": True, "summary": "एडवांस चाहिए", "summary_en": "Needs an advance"}),
      ("tools", "दस्ताने फट गए हैं", {"items": [{"item": "Gloves", "name_said": "दस्ताने", "count": 0, "summary": "दस्ताने फट गए हैं", "summary_en": "My gloves are torn"}]})],
     "दस्ताने फट गए हैं", "an advance of 5000 rupees; your gloves are torn"),
    ([("material", "दस बोरी सीमेंट चाहिए", {"items": [{"material": "Cement", "name_said": "सीमेंट", "quantity": 10, "unit": "bags", "unit_said": "बोरी", "needed_day": "not_said", "summary": "सीमेंट चाहिए", "summary_en": "Needs cement"}]})],
     "सीमेंट, 10 बोरी", "Cement, 10 bags"),
    ([("wish", "खाना ठीक नहीं है", {"title_en": "Bad food", "summary_en": "The food is bad", "read_back": "आप कहते हैं कि खाना ठीक नहीं है"})],
     "खाना ठीक नहीं है", "the food is bad"),
    # The model found nothing in the words, or copied them.
    ([("tools", "दस्ताने फट गए हैं", {"items": []})], "दस्ताने फट गए हैं", "[en-IN] torn gloves"),
    ([("wish", "खाना ठीक नहीं है", {"title_en": "", "summary_en": "खाना ठीक नहीं है", "read_back": "खाना ठीक नहीं है"})], "खाना ठीक नहीं है", "[en-IN] torn gloves"),
])
def test_what_is_noted_in_own_words_has_its_english_below(one_site, things, said, meant):  # noqa: F811
    sarvam = one_site.app.state.sarvam
    sarvam.retell = lambda said, source, target: f"[{target}] torn gloves"
    sarvam.script |= {topic: 0.95 for topic, _words, _record in things} | {"parts": [(topic, words) for topic, words, _record in things]}
    sarvam.records.extend(record for _topic, _words, record in things)
    call = Talk(one_site, HINDI)
    answer = call.say(" और ".join(words for _topic, words, _record in things))[1]
    assert said in answer[0] and meant in answer[1]
    # It is still there when the talk goes on.
    call.say("done")
    assert all(same for own, same in bubbles(call.page) if own not in (words for _topic, words, _record in things) and "और" not in own)


CEMENT = {"name": "राजू", "name_en": "Raju", "site": "", "about": "delivery", "rating": 0, "summary": "सीमेंट की बोरी लाया", "summary_en": "Brought bags of cement",
          "read_back": "आप सीमेंट की बोरी लेकर आए हैं"}


def as_a_visitor(demo, record, *said):  # noqa: F811
    """Unknown number on the page of the line. Returns every answer of the agent with what stands below it."""
    sarvam = demo.app.state.sarvam

    real = sarvam.extract

    def read(instructions, words, shape, *more):
        sarvam.records[:] = [record] if shape.__name__ in ("VisitShape", "IdentityShape") else []
        return real(instructions, words, shape, *more)

    sarvam.extract = read
    page = demo.post("/voice/calls", data={"caller": "unknown"}).text
    at, answers = re.search(r"/voice/calls/[\w-]+/turns", page)[0], bubbles(page)
    for words, script in said:
        sarvam.script.clear()
        sarvam.script.update(script)
        answers.append(bubbles(demo.post(at, data={"turn_id": str(uuid4()), "words": words}).text)[-1])
    return answers


@pytest.mark.parametrize("change, meant", [
    ({}, "Raju, you said: Brought bags of cement. Is that right?"),
    ({"rating": 4}, "Raju, you said: Brought bags of cement. 4 out of five. Is that right?"),
    ({"read_back": ""}, "Raju, you said: Brought bags of cement. Is that right?"),
    # The model gave no English, so the words are translated once.
    ({"summary_en": ""}, "Raju, you said: Bags of cement. Is that right?"),
    ({"name": "", "name_en": ""}, "You said: Brought bags of cement. Is that right?"),
])
def test_what_a_visitor_said_is_read_back_with_its_english_below(one_site, change, meant):  # noqa: F811
    one_site.app.state.sarvam.retell = lambda said, source, target: "Bags of cement."
    told = [("मैं राजू, सीमेंट की बोरी लाया हूँ", {"visitor": 0.95})]
    if not (CEMENT | change)["name"]:
        told.append(("पता नहीं", {"visitor": 0.1}))
    answers = as_a_visitor(one_site, CEMENT | change, *told, ("हाँ", {}))
    assert any(own.endswith("सही है?") and same == meant for own, same in answers), answers
    assert all(same for own, same in answers), answers


def test_the_name_of_a_caller_on_no_list_is_known(one_site):  # noqa: F811
    answers = as_a_visitor(one_site, person("राजू", name_en="Raju"), ("मेरा नाम राजू है", {}))
    assert all(same for own, same in answers), answers
    assert "Raju" in answers[-1][1], answers


def test_nothing_is_translated_for_a_visitor_of_a_real_site(call, sarvam):
    sarvam.retell = lambda *given: pytest.fail("translated")
    phone = call("unknown")
    phone.speak("सीमेंट की बोरी लाया", CEMENT | {"summary_en": ""}, visitor=0.9)
