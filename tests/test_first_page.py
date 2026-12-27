"""The first page of the demo in a real browser without cookies, on a desktop and on a phone."""

import re
import socket
import threading
import time

import pytest
import uvicorn
from playwright.sync_api import expect

from app.limits import Counts
from app.public_demo import PublicDemo
from app.samples import SAYINGS
from tests.conftest import TapSarvam
from tests.test_phone_screens import SMALL, chrome  # noqa: F401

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


def test_two_taps_from_the_first_page_to_a_saved_record(page):
    page.goto("/")
    expect(page).to_have_title("Site Khabar, live demo")
    for choice in ("Talk as a worker", "See the manager’s screen"):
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


@pytest.mark.parametrize("part", ["One agent for the whole site", "Interested in buying a flat?"])
def test_one_tap_from_the_first_page_to_the_talk_of_a_buyer(page, part):
    page.goto("/")
    button = page.get_by_role("region", name=part).get_by_role("button", name="Talk as a buyer")
    button.click()
    expect(page.locator("#log")).to_contain_text("Neem Tower")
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
@pytest.mark.parametrize("choice", ["Talk as a worker", "See the manager’s screen"])
def test_the_first_press_opens_what_was_chosen(chrome, address, size, choice, font):  # noqa: F811
    """Both choices are in sight at once and stay in place while the fonts are still on their way."""
    context = chrome.new_context(viewport={"width": size[0], "height": size[1]}, base_url=address, service_workers="block")
    page = context.new_page()
    held = []

    def with_font(route):
        answer = route.fetch()
        route.fulfill(response=answer, body=re.sub(r"ui-sans-serif, ?system-ui", font, answer.text()))

    page.route(re.compile(r"\.css"), with_font)
    page.route(re.compile(r"\.woff2"), lambda route: held.append(route))
    page.goto("/", wait_until="commit")
    link = page.get_by_role("link", name=choice).first
    while not page.evaluate("performance.getEntriesByName('first-contentful-paint').length"):
        page.wait_for_timeout(50)
    before = link.bounding_box()
    assert before["y"] + before["height"] <= size[1]
    for route in held:
        route.continue_()
    page.unroute(re.compile(r"\.woff2"))
    page.wait_for_timeout(300)
    assert link.bounding_box() == before
    # Letters of any width in the language button leave the rest in its place.
    page.evaluate("document.querySelector('header form span').textContent += ' wide wide wide wide'")
    assert link.bounding_box() == before
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.mouse.click(before["x"] + before["width"] / 2, before["y"] + before["height"] / 2)
    page.wait_for_url(re.compile("/(try|today)$"))
    context.close()


@pytest.mark.parametrize("size", [(1280, 850), (390, 844)])
def test_a_slow_opening_says_so_and_needs_no_second_press(chrome, address, size):  # noqa: F811
    width, height = size
    context = chrome.new_context(viewport={"width": width, "height": height}, base_url=address, service_workers="block")
    page = context.new_page()
    page.goto("/")
    held = []
    page.route("**/today", held.append)
    page.evaluate("""() => {
        const label = document.querySelector('a[href="/today"] [data-label]');
        new MutationObserver(() => localStorage.setItem("said", (localStorage.getItem("said") ?? "") + label.textContent)).observe(label, { childList: true });
    }""")
    page.locator('a[href="/today"]').click(no_wait_after=True)
    page.wait_for_timeout(900)
    held[0].continue_()
    page.unroute("**/today")
    expect(page).to_have_title(re.compile("Today, Site Khabar$"))
    assert page.evaluate("localStorage.getItem('said')").startswith("Opening")
    page.go_back()
    expect(page.get_by_role("link", name="See the manager’s screen")).to_be_visible()
    page.get_by_role("link", name="Continue where you were").click()
    expect(page).to_have_title(re.compile("Today, Site Khabar$"))
    context.close()


def test_the_walkthrough_can_be_closed_and_shown_again(page):
    page.goto("/today")
    tour, shown = page.locator("#tour"), page.get_by_role("link", name="Show the tour")
    expect(shown).to_be_hidden()
    tour.get_by_label("Close the walkthrough").click()
    expect(tour).to_be_hidden()
    page.goto("/issues")
    expect(tour).to_be_hidden()
    shown.click()
    expect(tour).to_contain_text("Step 5")
    page.goto("/stock")
    shown.click()
    expect(tour).to_contain_text("Step 1")
    page.locator("main").get_by_role("link", name="Start page").click()
    expect(page).to_have_title("Site Khabar, live demo")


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
