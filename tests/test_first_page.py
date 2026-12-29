"""The first page of the demo in a real browser without cookies, on a desktop and on a phone."""

import re
import socket
import threading
import time

import pytest
import uvicorn
from playwright.sync_api import expect

from app import budget
from app.limits import Counts
from app.public_demo import PublicDemo
from app.samples import SAYINGS
from tests.conftest import TapSarvam
from tests.test_phone_screens import MICROPHONE, SMALL, a_second_of_silence, chrome  # noqa: F401

LINE = TapSarvam()


@pytest.fixture(scope="module")
def address(tmp_path_factory):
    folder = tmp_path_factory.mktemp("demo")
    (folder / "copies").mkdir()
    app = PublicDemo(folder / "copies", folder / "spent.json", LINE)
    # Every test is a visitor from the same address.
    app.new_copies = Counts(3600, 1000)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    running = threading.Thread(target=server.run)
    running.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    running.join()


@pytest.fixture(params=[(1280, 850), (390, 844)], ids=["desktop", "phone"])
def page(chrome, address, request):  # noqa: F811
    width, height = request.param
    context = chrome.new_context(viewport={"width": width, "height": height}, base_url=address)
    yield context.new_page()
    context.close()


@pytest.mark.parametrize("scripts", ["late", "off"])
def test_a_tap_works_before_the_scripts_are_there_or_without_them(chrome, address, scripts):  # noqa: F811
    context = chrome.new_context(base_url=address, java_script_enabled=scripts == "late")
    page = context.new_page()
    # A slow connection: the page is there, its script is not.
    page.route("**/voice.js*", lambda route: route.abort())
    page.goto("/try")
    page.get_by_role("button", name="A danger", exact=True).click()
    expect(page.locator("#log")).to_contain_text("being checked with the worker")
    page.get_by_role("button", name="Yes", exact=True).click()
    expect(page.locator("#record")).to_contain_text("An electric wire is lying open")
    context.close()


@pytest.mark.parametrize("size", [(390, 844), (390, 664), (360, 800), (360, 640), (320, 568)])
@pytest.mark.parametrize("language", ["en", "hi"])
def test_the_talk_opens_with_the_microphone_in_sight(chrome, address, size, language):  # noqa: F811
    context = chrome.new_context(viewport={"width": size[0], "height": size[1]}, base_url=address, service_workers="block")
    context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
    page = context.new_page()
    page.goto("/try")
    page.wait_for_timeout(300)
    big = page.locator("[data-mic]").bounding_box()
    assert big["y"] >= 0 and big["y"] + big["height"] <= size[1]
    expect(page.locator("body > nav")).to_be_hidden()
    context.close()


def test_a_ready_sentence_goes_out_while_the_microphone_listens(chrome, address):  # noqa: F811
    context = chrome.new_context(base_url=address, permissions=["microphone"], service_workers="block")
    page = context.new_page()
    page.goto("/try")
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_buffer) if request.url.endswith("/turns") else None)
    page.evaluate(MICROPHONE, 0.05)
    talk = page.locator("#talk")
    page.get_by_role("button", name="Speak", exact=True).click()
    expect(talk).to_have_attribute("data-state", "listening")
    page.wait_for_timeout(300)
    page.get_by_role("button", name="An advance", exact=True).click()
    expect(page.locator("#record")).to_contain_text("2,000")
    expect(talk).to_have_attribute("data-state", "ready")
    [only] = sent
    assert SAYINGS["advance"]["words"]["hi-IN"].encode() in only and b'filename="speech"' not in only
    page.get_by_role("button", name="Speak", exact=True).click()
    expect(talk).to_have_attribute("data-state", "listening")
    context.close()


def test_the_goodbye_does_not_ask_for_an_answer(chrome, address, monkeypatch):  # noqa: F811
    # Without stored replies from earlier tests, because only this sound has a length.
    monkeypatch.setattr(budget.Replies, "get", lambda *given: None)
    monkeypatch.setattr(LINE, "speak", lambda *given: [a_second_of_silence()])
    context = chrome.new_context(base_url=address, service_workers="block")
    page = context.new_page()
    page.goto("/try")
    page.evaluate("""() => {
        window.seen = [];
        const talk = document.getElementById("talk");
        new MutationObserver(() => seen.push(talk.dataset.state)).observe(talk, { attributeFilter: ["data-state"] });
    }""")
    for label in ("An advance", "Nothing more"):
        page.get_by_role("button", name=label, exact=True).click()
        expect(page.locator("#talk")).to_have_attribute("data-state", "speaking")
    page.evaluate("seen.length = 0")
    page.get_by_role("button", name="Yes", exact=True).click()
    expect(page.locator("[data-status]")).to_have_text("Call ended")
    page.wait_for_timeout(1500)
    assert "speaking" not in page.evaluate("seen") and page.evaluate("seen.at(-1)") == "ended"
    context.close()


def test_two_taps_from_the_first_page_to_a_saved_record(page):
    page.goto("/")
    expect(page).to_have_title("Site Khabar, the multilingual voice AI agent for construction companies")
    for choice in ("See it work", "Watch the demo", "Talk as a worker", "Give out work", "Hear the news"):
        expect(page.get_by_role("link", name=choice).first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.evaluate(SMALL) == []
    page.get_by_role("link", name="Talk as a worker").first.click()
    page.get_by_role("button", name="A danger", exact=True).click()
    expect(page.locator("#log")).to_contain_text("being checked with the worker")
    page.get_by_label("Type instead of speaking").fill("हाँ")
    page.get_by_label("Send", exact=True).click()
    expect(page.locator("#record")).to_contain_text("An electric wire is lying open")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("link", name="See the manager's screen").click()
    # The danger also puts a mark in front of the title.
    expect(page).to_have_title(re.compile("Today, Site Khabar$"))
    expect(page.locator("#main")).to_contain_text("An electric wire is lying open")


def test_one_tap_from_the_first_page_to_the_talk_of_a_buyer(page):
    page.goto("/")
    button = page.get_by_role("region", name="All it can do").get_by_role("button", name="Talk as a buyer")
    button.click()
    expect(page.locator("#log")).to_contain_text("Neem Tower")
    page.wait_for_load_state()
    page.get_by_label("Language of the talk").select_option("ta-IN")
    expect(page.locator("#log")).to_contain_text("வணக்கம்")
    page.go_back()
    page.goto("/")
    expect(button).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# A font that is wider than most, as some Linux and older Android phones have.
WIDE = "Verdana, 'DejaVu Sans'"


@pytest.mark.parametrize("font", ["system-ui", WIDE], ids=["own", "wide"])
@pytest.mark.parametrize("size", [(1440, 900), (1280, 600), (1024, 600), (700, 600), (390, 664), (360, 640), (320, 568)])
def test_the_first_press_opens_the_story(chrome, address, size, font):  # noqa: F811
    """The one main button is in sight at once and stays in place while the fonts are still on their way."""
    context = chrome.new_context(viewport={"width": size[0], "height": size[1]}, base_url=address, service_workers="block")
    page = context.new_page()
    held = []

    def with_font(route):
        answer = route.fetch()
        route.fulfill(response=answer, body=re.sub(r"ui-sans-serif, ?system-ui", font, answer.text()))

    page.route(re.compile(r"\.css"), with_font)
    page.route(re.compile(r"\.woff2"), lambda route: held.append(route))
    page.goto("/", wait_until="commit")
    link = page.get_by_role("link", name="See it work").first
    while not page.evaluate("performance.getEntriesByName('first-contentful-paint').length"):
        page.wait_for_timeout(50)
    before = link.bounding_box()
    assert before["y"] + before["height"] <= size[1]
    for route in held:
        route.continue_()
    page.unroute(re.compile(r"\.woff2"))
    page.wait_for_timeout(300)
    assert link.bounding_box() == pytest.approx(before, abs=0.1)
    # Letters of any width in the language button leave the rest in its place.
    page.evaluate("document.querySelector('header form span').textContent += ' wide wide wide wide'")
    assert link.bounding_box() == pytest.approx(before, abs=0.1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.mouse.click(before["x"] + before["width"] / 2, before["y"] + before["height"] / 2)
    page.wait_for_url(re.compile("/work-round/day$"))
    context.close()


@pytest.mark.parametrize("size", [(1280, 850), (390, 844)])
def test_a_slow_opening_says_so_and_needs_no_second_press(chrome, address, size):  # noqa: F811
    width, height = size
    context = chrome.new_context(viewport={"width": width, "height": height}, base_url=address, service_workers="block")
    page = context.new_page()
    page.goto("/")
    held = []
    page.route("**/work-round", held.append)
    page.evaluate("""() => {
        const label = document.querySelector('a.role[href="/work-round"] [data-label]');
        new MutationObserver(() => localStorage.setItem("said", (localStorage.getItem("said") ?? "") + label.textContent)).observe(label, { childList: true });
    }""")
    page.locator('a.role[href="/work-round"]').click(no_wait_after=True)
    page.wait_for_timeout(900)
    held[0].continue_()
    page.unroute("**/work-round")
    expect(page).to_have_title(re.compile("Work round, Site Khabar$"))
    assert page.evaluate("localStorage.getItem('said')").startswith("Opening")
    page.go_back()
    expect(page.get_by_role("link", name="Give out work")).to_be_visible()
    page.get_by_role("link", name="Continue where you were").click()
    expect(page).to_have_title(re.compile("Work round, Site Khabar$"))
    context.close()


def test_the_walkthrough_opens_only_when_asked_and_can_be_closed(page):
    page.goto("/today")
    tour, shown = page.locator("#tour"), page.get_by_role("link", name="Show the tour")
    expect(tour).to_be_hidden()
    shown.click()
    expect(tour).to_contain_text("Step 1")
    expect(shown).to_be_hidden()
    # Once asked for, it goes on from step to step.
    tour.get_by_role("link", name="Next").click()
    expect(tour).to_contain_text("Step 2")
    tour.get_by_label("Close the walkthrough").click()
    expect(tour).to_be_hidden()
    page.goto("/issues")
    expect(tour).to_be_hidden()
    shown.click()
    expect(tour).to_contain_text("Step 5")
    page.goto("/stock")
    shown.click()
    expect(tour).to_contain_text("Step 1")
    home = page.get_by_role("link", name="Home", exact=True) if page.viewport_size["width"] < 768 else page.locator("main").get_by_role("link", name="Start page")
    home.click()
    expect(page).to_have_title("Site Khabar, the multilingual voice AI agent for construction companies")
    # After the last step the tour is gone from the manager's page.
    page.goto("/print/week")
    tour.get_by_role("link", name="Start page").click()
    expect(page).to_have_title("Site Khabar, the multilingual voice AI agent for construction companies")
    page.goto("/today")
    expect(tour).to_be_hidden()


def test_typed_words_that_were_not_taken_stay_in_the_field(chrome, address, monkeypatch):  # noqa: F811
    context = chrome.new_context(base_url=address)
    page = context.new_page()
    page.goto("/try")
    monkeypatch.setattr(budget, "FOR_A_VISITOR", 0)
    typed = page.get_by_label("Type instead of speaking")
    typed.fill("मुझे दस्ताने चाहिए")
    page.get_by_label("Send", exact=True).click()
    expect(page.locator("#log [data-limit]")).to_be_visible()
    expect(typed).to_have_value("मुझे दस्ताने चाहिए")
    page.get_by_role("button", name="A danger", exact=True).click()
    expect(page.locator("#log")).to_contain_text("being checked with the worker")
    expect(typed).to_have_value("")
    context.close()


def test_a_press_on_the_start_page_shows_the_words_and_that_it_is_working(chrome, address):  # noqa: F811
    context = chrome.new_context(viewport={"width": 390, "height": 844}, base_url=address, service_workers="block")
    page = context.new_page()
    page.goto("/")
    LINE.wait = 0.5
    page.locator("a.job.advance").click()
    # At once: what was said, and three dots until the agent answers.
    expect(page.locator("#log [data-pending]").first).to_have_text(SAYINGS["advance"]["words"]["hi-IN"])
    expect(page.locator("[data-status]")).to_have_text("Working on it")
    LINE.wait = 0
    line = page.locator("#log [data-did]").last
    expect(line).to_contain_text("Understood by Prism, Sarvam 105B")
    expect(line).to_contain_text("Spoken by Bulbul")
    expect(page.locator("[data-pending]")).to_have_count(0)
    assert page.url.endswith("/try")
    page.get_by_role("button", name="Nothing more", exact=True).click()
    page.get_by_role("button", name="Yes", exact=True).click()
    expect(page.locator("#record")).to_contain_text("I need an advance of 2,000 rupees for medicine")
    context.close()
