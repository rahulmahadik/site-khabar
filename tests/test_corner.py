"""The round button at the lower right: whoever tries the demo changes between worker, supervisor and manager with it."""

import pytest
from playwright.sync_api import expect

from tests.test_demo import demo  # noqa: F401
from tests.test_first_page import address, chrome  # noqa: F401
from tests.test_phone_talk import LOW, UPRIGHT, WIDE, talk  # noqa: F401

NAMES = {"en": ("Worker", "Supervisor", "Manager"), "hi": ("मज़दूर", "सुपरवाइज़र", "मैनेजर")}
PLACES = ("/try", "/work-round", "/today")
# What it must never lie on.
UNDER = """() => {
  const round = document.querySelector("[data-people] summary").getBoundingClientRect();
  return [...document.querySelectorAll("body > nav, #alarm, [data-to-top], [data-offer], .save-bar")].filter((one) => one.checkVisibility())
    .filter((one) => { const box = one.getBoundingClientRect(); return box.height && box.left < round.right && box.right > round.left && box.top < round.bottom && box.bottom > round.top; })
    .map((one) => one.outerHTML.slice(0, 60)); }"""


@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("path", ["/", "/workers"])
def test_it_is_closed_and_opens_three_choices_at_every_size(talk, path, language, theme):  # noqa: F811
    page = talk(language=language, path="/today")
    page.goto(path)
    page.evaluate("(theme) => (document.documentElement.dataset.theme = theme)", theme)
    people = page.locator("[data-people]")
    # The table of the workers itself is wider than the smallest phone with letters twice as large.
    for letters in ("100%", "130%", "200%") if path == "/" else ("100%", "130%"):
        page.evaluate("(size) => (document.documentElement.style.fontSize = size)", letters)
        for width, height in UPRIGHT + LOW + WIDE:
            size = (width, height, letters)
            page.set_viewport_size({"width": width, "height": height})
            page.evaluate("scrollTo({ top: innerHeight * 1.5, behavior: 'instant' })")
            page.wait_for_timeout(60)
            assert path != "/" or page.evaluate("document.documentElement.scrollWidth <= innerWidth"), size
            if not people.is_visible():
                # Only where the start page shows the same choices anyway.
                assert path == "/" and page.evaluate("[...document.querySelectorAll('.roles ul, .first .go')].some((one) => { const box = one.getBoundingClientRect(); return box.bottom > 0 && box.top < innerHeight; })"), size
                continue
            assert people.get_attribute("open") is None, size
            button = people.locator("summary")
            box = button.bounding_box()
            assert box["width"] >= 44 and box["height"] >= 44 and box["x"] + box["width"] <= width - 12 and box["y"] + box["height"] <= height, size
            assert page.evaluate(UNDER) == [], size
            button.click()
            links = people.get_by_role("link")
            assert [link.get_attribute("href") for link in links.all()] == list(PLACES)
            for name, link in zip(NAMES[language], links.all(), strict=True):
                expect(link).to_contain_text(name)
                inside = link.bounding_box()
                assert inside["height"] >= 44 and inside["x"] >= 0 and inside["x"] + inside["width"] <= width, size
                assert letters != "100%" or inside["y"] >= 0, size
            button.click()
            assert people.get_attribute("open") is None, size
    assert page.problems == []


def test_it_works_by_key_and_closes_by_itself(talk):  # noqa: F811
    page = talk(path="/today")
    people = page.locator("[data-people]")
    page.goto("/workers")
    people.locator("summary").focus()
    page.keyboard.press("Enter")
    expect(people).to_have_attribute("open", "")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.getAttribute('href')") == "/try"
    page.keyboard.press("Escape")
    expect(people).not_to_have_attribute("open", "")
    assert page.evaluate("document.activeElement.tagName") == "SUMMARY"
    people.locator("summary").click()
    page.locator("h1").click()
    expect(people).not_to_have_attribute("open", "")
    people.locator("summary").click()
    people.get_by_role("link", name="Supervisor").click()
    page.wait_for_url("**/work-round")
    expect(people).not_to_have_attribute("open", "")


def test_it_stands_beside_no_microphone_no_played_call_and_no_field_in_use(talk):  # noqa: F811
    page = talk(path="/try")
    people = page.locator("[data-people]")
    for path in ("/try", "/reports/new", "/help", "/work-round/story"):
        page.goto(path)
        if path == "/help" and not page.locator("[data-mic], [data-record], [data-send]").count():
            continue
        expect(people.locator("summary")).to_be_hidden()
    # On a page with a microphone it comes when that one is out of sight.
    page.goto("/work-round")
    page.locator("[data-mic]").scroll_into_view_if_needed()
    expect(people).to_be_hidden()
    page.evaluate("scrollTo({ top: document.body.scrollHeight, behavior: 'instant' })")
    expect(people).to_be_visible()
    page.get_by_role("button", name="Answer as the worker").first.click()
    page.wait_for_load_state()
    expect(page.locator("[data-as-worker]")).to_be_visible()
    expect(people).to_be_hidden()
    page.goto("/workers")
    expect(people).to_be_visible()
    page.goto("/settings")
    page.locator("#this-site [name=name]").evaluate("(field) => field.focus({ preventScroll: true })")
    expect(people).to_be_hidden()


def test_only_the_demo_has_it(client, demo):  # noqa: F811
    assert "data-people" in demo.get("/settings").text and "data-people" not in client.get("/settings").text
    assert "data-people" not in demo.get("/emergency").text


def test_without_scripts_it_still_opens(chrome, address):  # noqa: F811
    context = chrome.new_context(base_url=address, java_script_enabled=False)
    page = context.new_page()
    page.goto("/settings")
    page.locator("[data-people] summary").click()
    page.locator("[data-people]").get_by_role("link", name="Manager").click()
    page.wait_for_url("**/today")
    context.close()
