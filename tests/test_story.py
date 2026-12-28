"""The played story of the start page: somebody who was never here gets through it by taps alone, at every size and in both languages."""

import asyncio
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from uuid import uuid4

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from sqlalchemy.exc import InvalidRequestError
from sqlmodel import Session, select

from app import inside, news_sound, public_demo, round_words, rules, story, task_call
from app.budget import FOR_A_DAY
from app.languages import ENGLISH, HINDI, LANGUAGES, ways
from app.models import PlanLine, Report, TaskCall, Worker
from app.public_demo import COOKIE
from app.records import raise_alert
from app.same_line import in_other_words
from app.samples import SAYINGS, WithSamples
from app.sarvam import SarvamUnavailable, noticed
from tests.test_demo import demo  # noqa: F401
from tests.test_first_page import address, chrome  # noqa: F401
from tests.test_phone_screens import CUT, SMALL
from tests.test_phone_talk import LOW, UPRIGHT, WIDE, talk  # noqa: F401
from tests.test_public_demo import clock, service, site, stranger  # noqa: F401

ADDRESS = "/work-round/day"
# With the start button it is one more.
MOST_TAPS = 7


def pending(page: str) -> str:
    return unescape(re.search(r'name="pending" value="([^"]+)"', page)[1])


def in_the_call(visitor) -> str:
    """Gives out the work, and returns the address of the call that rings."""
    ringing = visitor.post(f"{ADDRESS}/yes", data={"pending": pending(visitor.get(ADDRESS, params={"said": "true"}).text)}, follow_redirects=False)
    assert ringing.status_code == 303
    return ringing.headers["location"]


def answers(visitor, call: str, kind: str) -> str:
    """Answers the whole call without a browser and returns the evening."""
    visitor.post(call, data={"act": "pick_up"})
    visitor.post(call, data={"words": "1 0 0 1"})
    ended = visitor.post(call, data={"words": round_words.ready(HINDI, kind)["says"]}).text
    if f'href="{call}/evening"' not in ended:
        ended = visitor.post(call, data={"words": "नहीं"}).text
    assert f'href="{call}/evening"' in ended
    return unescape(visitor.get(f"{call}/list").text)


# By taps, as a visitor


def play(page, answer: int, look=lambda: None) -> int:
    """Taps the one button of each step. Returns how many taps it took."""
    taps = 0

    def tap(button):
        nonlocal taps
        look()
        button.click()
        page.wait_for_load_state()
        taps += 1

    tap(page.locator(f'main form[action="{ADDRESS}"] button'))
    tap(page.locator(f'main form[action="{ADDRESS}/yes"] button'))
    tap(page.locator('main [value="pick_up"]'))
    tap(page.locator("[data-as-worker] form button"))
    choices = page.locator("[data-as-worker] form button")
    expect(choices).to_have_count(3)
    tap(choices.nth(answer))
    if choices.count():
        tap(choices.first)
    tap(page.locator('main a[href$="/evening"]'))
    look()
    return taps


@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("answer, state", [(0, "done"), (1, "half"), (2, "stuck")])
def test_a_new_visitor_gets_through_by_taps(talk, language, answer, state):  # noqa: F811
    page = talk(language=language, path=ADDRESS)
    before = page.context.cookies()
    assert play(page, answer) <= MOST_TAPS
    # From the first page on it is their own copy, and nobody asked for a microphone or an account.
    assert [one["value"] for one in page.context.cookies() if one["name"] == "site_khabar_visitor"] == [one["value"] for one in before if one["name"] == "site_khabar_visitor"] != []
    # The day ends in the news, and the visitor's own answer is there at once.
    assert page.url.endswith("/evening")
    notice = page.locator("main [data-your-answer]")
    expect(notice).to_be_in_viewport()
    assert "Ramesh Yadav" in notice.inner_text()
    mine = page.locator(".people li").first
    expect(mine).to_contain_text("You" if language == "en" else "आप")
    expect(mine).to_contain_text({"done": ("Done", "पूरा"), "half": ("Half done", "आधा हुआ"), "stuck": ("Stuck", "अटका हुआ")}[state][language == "hi"])
    expect(page.locator(".people li")).to_have_count(4)
    # Until here there was no menu, and one button opens everything.
    assert page.locator("nav, aside, [href='/emergency']").count() == 0
    if state != "done":
        # What waits for a yes comes first.
        page.locator("main form[action$='/approve'] button").click()
        expect(page.locator("main .approved")).to_be_in_viewport()
    page.locator('main a[href="/today"]').click()
    expect(page.locator('nav a[href="/attendance"]').first).to_be_attached()
    assert page.locator("[data-mic], [type=password]").count() == 0 and page.problems == []


@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_step_fits_at_every_size(talk, language, theme):  # noqa: F811
    page, wrong, step = talk(language=language, path=ADDRESS), [], 0

    def look():
        nonlocal step
        step += 1
        page.evaluate("(theme) => (document.documentElement.dataset.theme = theme)", theme)
        for letters in ("100%", "130%", "200%"):
            page.evaluate("(size) => (document.documentElement.style.fontSize = size)", letters)
            for width, height in UPRIGHT + LOW + WIDE:
                page.set_viewport_size({"width": width, "height": height})
                for wait in (20, 400):
                    # What still moves after the new size is measured once more.
                    page.wait_for_timeout(wait)
                    found = page.evaluate(CUT) + (page.evaluate(SMALL) if width < 700 else [])
                    if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                        found.append("wider than the screen")
                    if not found:
                        break
                wrong.extend(f"step {step}, {width} x {height}, letters {letters}: {one}" for one in found)
        page.evaluate("document.documentElement.style.fontSize = ''")
        page.set_viewport_size({"width": 390, "height": 844})

    play(page, 1, look)
    assert step >= 7 and wrong == [] and page.problems == [], "\n".join(wrong)


@pytest.mark.parametrize("size", [(360, 740), (360, 800), (390, 844), (1440, 900)])
def test_the_next_button_is_in_sight_without_scrolling(talk, size):  # noqa: F811
    page = talk(size, path=ADDRESS)
    page.set_viewport_size({"width": size[0], "height": size[1]})

    def look():
        page.wait_for_timeout(80)
        box = page.locator(".card :is(.next, .answer)").first.bounding_box()
        assert box["y"] >= 0 and box["y"] + box["height"] <= size[1], page.url

    play(page, 1, look)


def test_the_story_needs_no_script(chrome, address):  # noqa: F811
    context = chrome.new_context(base_url=address, java_script_enabled=False)
    page = context.new_page()
    page.goto(ADDRESS)
    assert play(page, 0) <= MOST_TAPS
    expect(page.locator("[data-your-answer]")).to_be_visible()
    context.close()


# What it does with the records


def test_nothing_is_saved_before_the_yes(demo):  # noqa: F811
    page = unescape(demo.get(ADDRESS, params={"said": "true"}).text)
    assert "तीसरी मंज़िल पर प्लास्टर" in page and "সিঁড়ির রড বাঁধা" in page
    with Session(demo.app.state.engine) as session:
        assert session.exec(select(PlanLine).where(PlanLine.text == "Plaster the third floor")).first() is None
    call = in_the_call(demo)
    with Session(demo.app.state.engine) as session:
        assert session.exec(select(PlanLine).where(PlanLine.text == "Plaster the third floor")).one().spoken == "तीसरी मंज़िल पर प्लास्टर"
        assert session.exec(select(PlanLine).where(PlanLine.text == "Tie the steel for the stairs")).one().spoken == "সিঁড়ির রড বাঁধা"
    assert "No real calls are made." in demo.get(call).text


@pytest.mark.parametrize("language", ["en", "hi"])
def test_the_ready_sentence_is_the_same_with_a_key(demo, sarvam, language):  # noqa: F811
    """A model gives other words, and then nothing in the language of the worker fits them."""
    demo.post("/language", data={"language": language})
    without = unescape(demo.get(ADDRESS, params={"said": "true"}).text)
    names = [("Ramesh", "plasters the third floor"), ("Bikash", "ties the steel for the stairs")]
    sarvam.records = [{"tasks": [{"worker": name, "worker_en": name, "employee_id": "", "task": task, "task_en": task} for name, task in names]}]
    demo.app.state.sarvam = WithSamples(sarvam)
    page = unescape(demo.get(ADDRESS, params={"said": "true"}).text)
    for words in ("Plaster the third floor", "Tie the steel for the stairs", "সিঁড়ির রড বাঁধা", "tells each worker in their own language") if language == "en" else ("तीसरी मंज़िल पर प्लास्टर", "সিঁড়ির রড বাঁধা"):
        assert words in page and words in without
    assert sarvam.calls == []


def test_nothing_is_lost_before_the_yes(demo):  # noqa: F811
    answers(demo, in_the_call(demo), "half")

    def kept():
        with Session(demo.app.state.engine) as session:
            return [(one.id, one.state) for one in session.exec(select(TaskCall))], [one.id for one in session.exec(select(PlanLine))]

    before = kept()
    assert "Plaster the third floor" in demo.get(ADDRESS, params={"said": "true"}).text
    assert kept() == before


def test_the_same_yes_twice_starts_the_same_story(demo):  # noqa: F811
    given = {"pending": pending(demo.get(ADDRESS, params={"said": "true"}).text)}
    for _ in range(2):
        ringing = demo.post(f"{ADDRESS}/yes", data=given)
        assert ringing.status_code == 200 and "Pick up" in ringing.text


def cement(session, **changes) -> list[Report]:
    """The requests of Ramesh for cement, with these changes."""
    ramesh = session.exec(select(Worker).where(Worker.name == "Ramesh Yadav")).one()
    found = session.exec(select(Report).where(Report.worker_id == ramesh.id, Report.topic == "material", Report.item == "Cement").order_by(Report.id)).all()
    for report in found:
        for name, value in changes.items():
            setattr(report, name, value)
    session.commit()
    return found


def test_the_agent_says_that_the_cement_waits_for_the_manager(demo):  # noqa: F811
    with Session(demo.app.state.engine) as session:
        assert [report.status for report in cement(session)] == ["open"]
    call = in_the_call(demo)
    answers(demo, call, "half")
    page = unescape(demo.get(call).text)
    assert "आपकी माँग मैनेजर के पास है: सीमेंट। आज की ख़बर में उन्हें याद दिलाऊँगी।" in page and "Your request is with the manager: Cement. I will remind them in today's news." in page
    # It stands above the call, where it is seen on a phone too.
    assert "with the manager: Cement." in page[page.index("data-last-words") : page.index("Go to the evening")]
    top = unescape(demo.get(f"{call}/evening").text)
    assert "Ramesh Yadav, plaster the third floor: only half is done. The cement ran out." in top and "cement, 50 bags" in top and "for your yes" in top
    news = unescape(demo.get("/khabar").text)
    waiting = news[news.index("Still waiting") :]
    assert waiting.index("cement, 50 bags") < waiting.index("Venkat Reddy")
    with Session(demo.app.state.engine) as session:
        assert len(cement(session)) == 1


def test_the_supervisor_speaks_hindi_and_the_english_stands_below(demo):  # noqa: F811
    first, said = (unescape(demo.get(ADDRESS, params=params).text) for params in ({}, {"said": "true"}))
    assert first.index(story.sentence(HINDI)) < first.index(story.sentence(ENGLISH)) and "<audio" not in first
    assert story.sentence(HINDI) in said and "Plaster the third floor" in said and "supervisor.mp3" in said
    demo.post("/language", data={"language": "hi"})
    assert story.sentence(ENGLISH) not in demo.get(ADDRESS).text


def test_the_news_can_be_heard_with_the_first_button_of_the_evening(demo, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.khabar.why_silent", lambda *_: "")
    news = answers(demo, in_the_call(demo), "half")
    assert news.count("data-read-news") == 1 and news.index("data-your-request") < news.index("data-read-news") < news.index("Yes, approve the cement") and "Look around the whole app" not in news
    sounds = re.findall(r'data-sound="([^"]+)"', news)
    assert sounds == re.findall(r'data-sound="([^"]+)"', demo.get("/khabar").text) and demo.get(sounds[0]).status_code in (200, 503)


def test_the_line_that_is_heard_is_shown(talk, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.khabar.why_silent", lambda *_: "")
    page = talk(path=ADDRESS)
    page.route("**/khabar/**/*.mp3", lambda route: route.fulfill(path="app/static/start/voice/supervisor.mp3", content_type="audio/mpeg"))
    play(page, 1)
    expect(page.locator(".heard")).to_be_hidden()
    page.locator("[data-read-news]").click()
    expect(page.locator(".heard .news-heard")).to_be_visible()
    assert page.locator(".heard li > span:visible").count() == 1
    page.locator("[data-read-news]").click()
    expect(page.locator(".heard")).to_be_hidden()
    assert page.problems == []


def test_without_a_request_the_agent_offers_to_ask(demo):  # noqa: F811
    with Session(demo.app.state.engine) as session:
        cement(session, status="refused")
    call = in_the_call(demo)
    demo.post(call, data={"act": "pick_up"})
    demo.post(call, data={"words": "1001"})
    asked = unescape(demo.post(call, data={"words": round_words.ready(HINDI, "half")["says"]}).text)
    assert asked.count("Tap your answer:") == 1
    demo.post(call, data={"words": "हाँ"})
    with Session(demo.app.state.engine) as session:
        assert [report.status for report in cement(session)] == ["refused", "open"]
    news = unescape(demo.get(f"{call}/evening").text)
    assert "only half is done" in re.search(r"data-your-answer>(.*?)</p>", news)[1] and "cement" in re.search(r"data-your-request>(.*?)</p>", news)[1]


def test_a_request_is_saved_again_when_the_story_is_played_again(demo):  # noqa: F811
    """A deleted call gives its number to the next one."""
    for played in (1, 2):
        with Session(demo.app.state.engine) as session:
            cement(session, status="refused")
        call = in_the_call(demo)
        demo.post(call, data={"act": "pick_up"})
        demo.post(call, data={"words": "1001"})
        demo.post(call, data={"words": round_words.ready(HINDI, "half")["says"]})
        demo.post(call, data={"words": "हाँ"})
        with Session(demo.app.state.engine) as session:
            assert [report.status for report in cement(session)] == ["refused"] * played + ["open"]


def test_the_answer_stands_on_top_also_after_a_danger(demo):  # noqa: F811
    with Session(demo.app.state.engine) as session:
        bikash = session.exec(select(Worker).where(Worker.name == "Bikash Mondal")).one()
        raise_alert(session, str(uuid4()), "", "", bikash.id, "An electric wire is lying open on the fourth floor", hurt=False)
        session.commit()
    news = unescape(answers(demo, in_the_call(demo), "done"))
    assert "lying open on the fourth floor" in demo.get("/khabar").text and "Plaster the third floor" in re.search(r"data-your-answer>(.*?)</p>", news)[1]


def test_the_day_ends_with_the_yes_of_the_manager(demo):  # noqa: F811
    call = in_the_call(demo)
    answers(demo, call, "half")
    page = demo.get(f"{call}/evening").text
    report = news_sound.TO_APPROVE.search(page)[1]
    page = unescape(demo.post(f"{call}/approve", data={"report": report}).text)
    assert "Approved. Ramesh hears it on his next call." in page and "Yes, approve" not in page and "for your yes" not in page and "Look around the whole app" in page
    with Session(demo.app.state.engine) as session:
        asked = session.get(Report, int(report))
        assert asked.status == "approved" and asked.decided_by and "50 bags" in rules.describe_request(asked)
        # It really waits for the next call.
        assert asked in rules.new_decisions(session, asked.worker_id, "the next call")
        other = session.exec(select(Report.id).where(Report.worker_id != asked.worker_id, Report.status == "open")).first()
    assert demo.post(f"{call}/approve", data={"report": other}).status_code == demo.post(f"{call}/approve", data={"report": 99999}).status_code == 404
    assert "Approved. Ramesh hears it" in demo.post(f"{call}/approve", data={"report": report}).text
    demo.post("/language", data={"language": "hi"})
    assert "मंज़ूर। Ramesh अगली कॉल पर सुनेंगे।" in unescape(demo.get(f"{call}/evening").text)


def test_a_finished_task_does_not_speak_of_the_cement(demo):  # noqa: F811
    assert "data-your-request" not in answers(demo, in_the_call(demo), "done")


def test_the_other_worker_has_a_sample_answer(demo):  # noqa: F811
    people = answers(demo, in_the_call(demo), "half")
    assert re.search(r'<li class="good">(?:(?!</li>).)*Bikash Mondal', people, re.S)
    news = unescape(demo.get("/khabar").text)
    line = next(line for line in re.findall(r"<details.*?</details>", news, re.S) if "Bikash Mondal" in line and "Tie the steel for the stairs" in line)
    assert '"tag tag-off">Sample<' in line and "You, as" not in line
    asked = re.search(r"Not asked yet[^<]*", news)
    assert asked is None or "Bikash" not in asked[0]


@pytest.mark.parametrize("language", ["en", "hi"])
def test_back_leads_to_the_step_before(talk, language):  # noqa: F811
    page = talk(language=language, path=ADDRESS)
    page.locator(f'main form[action="{ADDRESS}"] button').click()
    page.locator(f'main form[action="{ADDRESS}/yes"] button').click()
    expect(page.locator('main [value="pick_up"]')).to_be_visible()
    page.go_back()
    expect(page.locator(f'main form[action="{ADDRESS}/yes"] button')).to_be_visible()
    page.go_back()
    expect(page.locator(f'main form[action="{ADDRESS}"] button')).to_be_visible()


def test_it_can_be_played_again_with_another_answer(demo):  # noqa: F811
    for kind, words in (("done", "it is done"), ("stuck", "sand"), ("half", "only half is done")):
        page = unescape(answers(demo, in_the_call(demo), kind))
        assert words in re.search(r"data-your-answer>(.*?)</p>", page)[1], page


def test_the_answer_also_stands_on_the_real_list(demo):  # noqa: F811
    answers(demo, in_the_call(demo), "half")
    page = unescape(demo.get("/work-round").text)
    assert "Only half is done, the cement ran out." in page and "You, as" not in page and "Sample answer" not in page


def test_whoever_wants_no_calls_is_not_called(demo):  # noqa: F811
    in_the_call(demo)
    with Session(demo.app.state.engine) as session:
        worker = session.exec(select(Worker).where(Worker.name == "Ramesh Yadav")).one()
        worker.no_calls = True
        session.add(worker)
        session.commit()
        before = sorted(session.exec(select(PlanLine.id)))
    assert demo.post(f"{ADDRESS}/yes", data={"pending": pending(demo.get(ADDRESS, params={"said": "true"}).text)}).status_code == 409
    with Session(demo.app.state.engine) as session:
        # What was there before is not lost either.
        assert len(session.exec(select(TaskCall).where(TaskCall.text == "Plaster the third floor")).all()) == 1
        assert sorted(session.exec(select(PlanLine.id))) == before


def test_a_second_yes_at_the_same_moment_is_no_error(demo, monkeypatch):  # noqa: F811
    """It takes away the call of the first one just before that is read again."""
    kept, press, taps = pending(demo.get(ADDRESS, params={"said": "true"}).text), story.task_call.press, []

    def pressed(session, *more):
        taps.append(1)
        if len(taps) == 1:
            demo.post(f"{ADDRESS}/yes", data={"pending": kept}, follow_redirects=False)
            raise InvalidRequestError("Could not refresh")
        return press(session, *more)

    monkeypatch.setattr(story.task_call, "press", pressed)
    page = demo.post(f"{ADDRESS}/yes", data={"pending": kept})
    assert page.status_code == 200 and 'value="pick_up"' in page.text and len(taps) == 2


def test_only_the_demo_tells_the_story(client, demo):  # noqa: F811
    assert client.get(ADDRESS).status_code == client.get(ADDRESS, params={"said": "true"}).status_code == client.get(f"{ADDRESS}/1").status_code == 404
    assert demo.post(f"{ADDRESS}/yes", data={"pending": ""}).status_code == 422
    assert demo.get(f"{ADDRESS}/99999/evening").status_code == 404


def test_every_step_is_in_hindi(demo):  # noqa: F811
    demo.post("/language", data={"language": "hi"})
    call = in_the_call(demo)
    pages = [demo.get(ADDRESS).text, demo.get(call).text, demo.post(call, data={"act": "pick_up"}).text, demo.post(call, data={"words": "1001"}).text]
    pages += [demo.post(call, data={"words": round_words.ready(HINDI, "half")["says"]}).text, demo.get(f"{call}/evening").text]
    # Names of people, of the site and of products stay, and so do the words of a person and what a model gave back.
    names = "Ramesh|Bikash|Mondal|Yadav|Neem|Tower|Shivanna|Gowda|Venkat|Reddy|Vikas|Dictate|Sarvam|Saaras|Prism|Bulbul|Read in English|Site Khabar"
    for page in pages:
        shown = re.sub(r"<(script|style|title)\b.*?</\1>|<q\b.*?</q>", " ", page, flags=re.S)
        assert re.findall("[A-Za-z]{3,}", re.sub(names, "", unescape(re.sub("<[^>]+>", " ", shown)))) == []


# What works behind it


def test_the_strip_fills_with_the_saved_run_and_says_so(demo):  # noqa: F811
    saved = inside.SAVED

    def strip(page: str) -> str:
        return " ".join(unescape(re.sub("<[^>]+>", " ", re.search(r'<details class="inside">.*?</details>', page, re.S)[0])).split())

    before = strip(demo.get(ADDRESS).text)
    assert "It fills in when the supervisor speaks." in before and "run" not in before
    morning = strip(demo.get(ADDRESS, params={"said": "true"}).text)
    assert f"Saved run, {inside.DAY}" in morning and saved["heard"]["text"] in morning and "sounds like Vikas: Bikash Mondal" in morning
    call = in_the_call(demo)
    assert "Bengali" in strip(demo.get(call).text)
    # A rule of the app is of this run, only what a model gave back is a saved one.
    greeting = strip(demo.post(call, data={"act": "pick_up"}).text)
    assert "This run" in greeting and "Saved run" not in greeting and "A made voice" not in greeting
    assert saved["spoke"]["text"] in strip(demo.post(call, data={"words": "1001"}).text)
    ended = strip(demo.post(call, data={"words": round_words.ready(HINDI, "half")["says"]}).text)
    half = saved["answer"]["half"]
    assert half["heard"] in ended and f"Prism is {half['sure']} percent sure that the work is half done." in ended and half["english"] in ended
    evening = strip(demo.get(f"{call}/evening").text)
    assert "This run" in evening and "Saved run" not in evening and "from the records" in evening


@pytest.mark.parametrize("state", ["done", "half", "stuck"])
def test_the_app_decides_the_same_from_the_saved_run(sarvam, state):
    """What the strip says about plain code is what plain code does with these numbers."""
    one = inside.SAVED["answer"][state]
    rest = (100 - one["sure"]) / 100
    chances = {name: 0.0 for name in ("done", "half", "not_started", "stuck", "unclear")} | {"unclear": rest, one["state"]: one["sure"] / 100}
    answers = {"state": chances, "material": one["material"] / 100, "danger": one["danger"] / 100}
    sarvam.decide = lambda *_: {name: 0.0 for name in task_call.QUESTIONS} | {"now": {"now": 0.0}} | answers
    heard = task_call.understand(sarvam, one["heard"], HINDI)
    assert (heard.state, heard.danger, heard.material) == (state, False, one["material"] >= 80)


def by_itself(work):
    """In a thread of its own, because the browser of other tests keeps a loop in this one."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, work).result()


def test_the_call_speaks_without_paying_even_when_the_tries_are_used_up(site, service):  # noqa: F811
    """After new words for this call: uv run python -m evals.voices"""
    site.purse.used_up("", "")
    site.purse._spent["everyone"] = FOR_A_DAY

    async def calls() -> list[str]:
        async with news_sound.visitor_of(site) as visitor:
            return [page async for page in news_sound.guided_days(visitor) if "data-as-worker" in page]

    pages = by_itself(calls())
    assert len(pages) > 12 and all("data:audio/mpeg;base64," in page for page in pages) and "speak" not in service.calls


def test_the_app_speaks_the_news_ahead_and_visitors_hear_it_without_paying(site, service):  # noqa: F811
    lines = by_itself(news_sound.speak_the_news(site, every=0))
    spoken, files = service.calls.count("speak"), list(site.sounds.folder.glob("*.mp3"))
    assert 20 < lines and spoken == len(files) == service.calls.count("speak") == len(service.calls) and site.budget._spent.get("everyone", 0) == 0 and 0 < site.purse.total < news_sound.FOR_THE_HOUSE
    assert not site.copies
    # Again, and as after a restart: nothing is paid, and what is in use does not get old.
    for file in files:
        os.utime(file, (0, 0))
    site.sounds._kept.clear()
    assert by_itself(news_sound.speak_the_news(site)) == lines and service.calls.count("speak") == spoken
    news_sound.forget_old(site.sounds.folder)
    assert len(list(site.sounds.folder.glob("*.mp3"))) == len(files)
    # As after a restart, when only the files are left, and with nothing left for this day.
    site.sounds._kept.clear()
    site.budget.used_up("", "")
    site.budget._spent["everyone"] = FOR_A_DAY
    for kind in ("done", "half", "stuck"):
        visitor = stranger(site)
        evening = answers(visitor, in_the_call(visitor), kind)
        news = visitor.get("/khabar").text
        for earlier in news_sound.EARLIER.findall(news):
            news += visitor.get(earlier).text
        assert "data-read-news" in evening and "data-read-news" in news and "tries" not in evening + news
        for sound in news_sound.SOUND.findall(evening + news):
            assert visitor.get(sound).status_code == 200, sound
    assert service.calls.count("speak") == spoken
    news_sound.forget_old(site.sounds.folder)
    assert len(list(site.sounds.folder.glob("*.mp3"))) == len(files)
    for file in files:
        os.utime(file, (0, 0))
    news_sound.forget_old(site.sounds.folder)
    assert not list(site.sounds.folder.iterdir())


def test_a_silent_bulbul_ends_the_speaking_ahead_and_costs_one_line(site, service):  # noqa: F811
    service.fail_on = {"speak"}
    with pytest.raises(httpx.HTTPStatusError):
        by_itself(news_sound.speak_the_news(site, every=0))
    assert 0 < site.purse.total < 1 and not site.copies and not site.sounds.folder.exists()


def test_a_line_that_always_fails_does_not_silence_the_others(site, service, monkeypatch):  # noqa: F811
    speaks, asked, failed = service.speak, [], Counter()

    def refuses_the_fifth(*given):
        asked.append(given)
        if len(asked) > 4 and given == asked[4]:
            raise SarvamUnavailable("text to speech")
        return speaks(*given)

    monkeypatch.setattr(service, "speak", refuses_the_fifth)
    for _ in range(2):
        with pytest.raises(httpx.HTTPStatusError):
            by_itself(news_sound.speak_the_news(site, failed, every=0))
    assert len(asked) == 6 and by_itself(news_sound.speak_the_news(site, failed, every=0)) > 50
    assert asked.count(asked[4]) == 2 and len(set(asked)) == len(asked) - 1 > 50


def test_the_app_speaks_only_for_a_few_rupees_a_day(site, service, monkeypatch):  # noqa: F811
    monkeypatch.setattr(site.purse, "_most", 1.0)
    with pytest.raises(httpx.HTTPStatusError):
        by_itself(news_sound.speak_the_news(site, every=0))
    assert 0.5 < site.purse.total <= 1 and site.budget.total == 0


def test_the_news_is_spoken_again_after_a_failure_and_for_new_weeks(site, monkeypatch):  # noqa: F811
    tries = []

    async def speak(*_):
        tries.append(site.made_at)
        if len(tries) == 1:
            raise OSError
        if len(tries) == 2:
            site.made_at += 1

    async def rounds():
        work = asyncio.create_task(news_sound.keep_the_news_ready(site))
        await asyncio.sleep(0.3)
        work.cancel()

    monkeypatch.setattr(news_sound, "speak_the_news", speak)
    monkeypatch.setattr(news_sound, "LOOKS_EVERY", 0)
    monkeypatch.setattr(news_sound, "AGAIN_AFTER", 0)
    began = site.made_at
    by_itself(rounds())
    assert tries == [began, began, began + 1]


def test_the_app_finishes_the_line_it_speaks_before_it_stops(site, service, monkeypatch):  # noqa: F811
    """Else its records are closed while a thread still reads them, and Python itself falls over."""
    steps, speaks, close = [], service.speak, Session.close

    def slowly(*given):
        steps.append("begins")
        time.sleep(0.4)
        steps.append("ends")
        return speaks(*given)

    def closes(session):
        if steps:
            steps.append("closed")
        close(session)

    monkeypatch.setattr(public_demo, "keep_the_news_ready", news_sound.keep_the_news_ready)
    monkeypatch.setattr(service, "speak", slowly)
    monkeypatch.setattr(Session, "close", closes)
    server = uvicorn.Server(uvicorn.Config(site, port=0, log_level="warning"))
    running = threading.Thread(target=server.run)
    running.start()
    while not steps:
        time.sleep(0.01)
    server.should_exit = True
    running.join()
    assert steps == ["begins", "ends", "closed"] and not site.copies


def test_a_sound_with_nothing_in_it_is_not_kept(site, service, monkeypatch):  # noqa: F811
    visitor = site.copies[stranger(site).cookies[COOKIE]].app.state.visitor
    monkeypatch.setattr(service, "speak", lambda *given: [""])
    with pytest.raises(SarvamUnavailable):
        visitor.speak("नमस्ते", HINDI)
    monkeypatch.undo()
    assert visitor.speak("नमस्ते", HINDI) != [""]


def test_the_same_words_are_paid_only_once(site, service):  # noqa: F811
    one, two = (site.copies[visitor.cookies[COOKIE]].app.state.visitor for visitor in (stranger(site), stranger(site, "203.0.113.2")))
    one.speak("नमस्ते", HINDI)
    paid = site.budget._spent["everyone"]
    with noticed() as answered:
        assert two.speak("नमस्ते", HINDI) and service.calls.count("speak") == 1 and site.budget._spent["everyone"] == paid
    assert answered == {"text to speech"}


def test_the_evening_waits_for_an_answer(demo):  # noqa: F811
    call = in_the_call(demo)
    for place in ("evening", "list"):
        assert demo.get(f"{call}/{place}").url.path == call


def test_a_new_visitor_gets_a_copy_of_their_own(site):  # noqa: F811
    for path in (ADDRESS, "/work-round"):
        visitor = TestClient(site, client=("203.0.113.1", 50000))
        assert visitor.get(path).status_code == 200 and COOKIE in visitor.cookies, path
    assert len(site.copies) == 2


# The meaning beside the words of the worker's language


def test_the_agent_can_be_understood_by_somebody_who_reads_only_english(demo):  # noqa: F811
    call = in_the_call(demo)
    page = unescape(demo.post(call, data={"act": "pick_up"}).text)
    assert "Am I speaking with Ramesh Yadav?" in page
    page = unescape(demo.post(call, data={"words": SAYINGS["it_is_me"]["words"]["hi-IN"]}).text)
    assert "Your work today: Plaster the third floor. How much of it is done?" in page
    demo.post("/language", data={"language": "hi"})
    assert "data-meaning" not in demo.get(call).text


@pytest.mark.parametrize("spoken", sorted(LANGUAGES))
def test_each_line_of_the_calls_is_known_again_in_every_language(spoken):
    given = {"task": "Paint", "what": "Cement", "name": "Asha Rao", "site": "Neem Tower", "worker": "Asha", "who": ""}
    for key, text in round_words.WORDS[spoken]["say"].items():
        filled = {name: given[name] for name in re.findall(r"\{(\w+)\}", text)}
        if set(filled) - {"task", "what"} or key == "give_read_back":
            continue
        said = round_words.line(spoken, key, **filled)
        assert in_other_words(said, spoken, ENGLISH, str) == round_words.line(ENGLISH, key, **filled), key
    for key in ("back_hello", "back_name", "back_name_again", "back_later"):
        hello = ways(spoken, key)[0].format(site="Neem Tower", name="Asha Rao")
        assert in_other_words(hello, spoken, ENGLISH, str) == ways(ENGLISH, key)[0].format(site="Neem Tower", name="Asha Rao")
    assert in_other_words("Something that was never written down", spoken, ENGLISH, str) == ""


