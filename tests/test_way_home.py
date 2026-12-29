"""On a phone every page has a button with the word for home, and nobody who leaves a talk loses what they said without a word."""

import re

import pytest
from playwright.sync_api import expect

from tests.test_auth import every_route
from tests.test_demo import demo  # noqa: F401
from tests.test_first_page import address, chrome  # noqa: F401
from tests.test_phone_screens import PAGES, open_at, site  # noqa: F401
from tests.test_phone_talk import talk, tell  # noqa: F401

HOME = re.compile(r'<a href="/"[^>]*>(?:(?!</a>).)*<span>(Home|होम)</span></a>', re.DOTALL)
A_BROWSER = {"Accept": "text/html"}
# The start page is home itself, and whoever has not signed in has no other page.
IS_HOME, AT_THE_DOOR = "/", "/login"


def without_home(client, skipped):
    """Walks over the routes of the app. A number in an address is that of the first record."""
    seen, missing = 0, []
    paths = {path for method, path in every_route(client.app.routes) if method == "GET"}
    for path in sorted(paths):
        path = re.sub(r"{\w*?(?:_id|id|number)(?::\w+)?}", "1", path)
        if "{" in path or path in skipped or path.startswith(("/logout", "/static")):
            continue
        answer = client.get(path, headers=A_BROWSER)
        if "text/html" not in answer.headers.get("content-type", "") or "<html" not in answer.text or answer.url.path in skipped:
            continue
        seen += 1
        if not HOME.search(answer.text):
            missing.append(path)
    return seen, missing


def test_every_page_of_an_installation_has_a_way_home(client):
    seen, missing = without_home(client, {AT_THE_DOOR, "/feedback/{code}"})
    assert seen >= 30 and missing == []


@pytest.mark.parametrize("language", ["en", "hi"])
def test_every_page_of_the_demo_has_a_way_home(demo, language):  # noqa: F811
    demo.post("/language", data={"language": language})
    seen, missing = without_home(demo, {IS_HOME, AT_THE_DOOR})
    # The page with the video and the guided day lead to the start page instead.
    assert seen >= 30 and set(missing) == {"/watch", "/work-round/day", "/work-round/story"}
    assert '<a class="big" href="/">' in demo.get("/watch").text and '<a class="leave" href="/"' in demo.get("/work-round/day").text
    for path in ("/feedback/demo", "/reviews/demo", "/nothing-here"):
        assert HOME.search(demo.get(path, headers=A_BROWSER).text), path


@pytest.mark.parametrize("width", [320, 390])
def test_the_button_is_in_sight_when_a_page_opens(open_at, width):  # noqa: F811
    page = open_at(width, language="hi" if width == 390 else "en")
    for path in PAGES:
        page.goto(path)
        home = page.get_by_role("link", name="होम" if width == 390 else "Home", exact=True)
        expect(home).to_have_count(1)
        expect(home).to_be_in_viewport(ratio=1)
    home.click()
    expect(page).to_have_title(re.compile("Today|आज"))


def test_whoever_leaves_in_the_middle_is_asked_and_finds_it_again(talk):  # noqa: F811
    page = talk()
    asked = []
    page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept() if len(asked) == 2 else dialog.dismiss()))
    tell(page, "advance")
    home = page.locator("#line > header").get_by_role("link", name="Home", exact=True)
    home.tap()
    expect(page.locator("#log")).to_be_visible()
    assert len(asked) == 1 and "not saved yet" in asked[0]
    home.tap()
    expect(page).to_have_title("Site Khabar, the multilingual voice AI agent for construction companies")
    # The next call of the same person hands over what the last one left open.
    page.goto("/try")
    page.goto("/review")
    expect(page.locator("main")).to_contain_text("₹2,000")


def test_nobody_is_asked_when_nothing_was_said(talk):  # noqa: F811
    page = talk(language="hi")
    asked = []
    page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
    page.locator("#line > header").get_by_role("link", name="होम", exact=True).tap()
    page.wait_for_url("**/")
    assert asked == []


def test_after_the_call_home_is_one_tap_away(talk):  # noqa: F811
    page = talk()
    for key in ("advance", "done", "yes"):
        tell(page, key) if key == "advance" else page.locator("#samples button").first.click()
        expect(page.locator("#log [data-pending]")).to_have_count(0)
    expect(page.locator("#talk")).to_have_attribute("data-state", "ended")
    page.get_by_role("link", name="Home", exact=True).tap()
    expect(page).to_have_title("Site Khabar, the multilingual voice AI agent for construction companies")
