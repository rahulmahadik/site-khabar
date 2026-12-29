"""The small button at the lower right that leads back to the top of a long page."""

import pytest
from playwright.sync_api import expect

from tests.test_first_page import address, chrome  # noqa: F401
from tests.test_phone_talk import LOW, UPRIGHT, WIDE, talk  # noqa: F401

DOWN = "(part) => scrollTo({ top: innerHeight * part, behavior: 'instant' })"
# What is fixed on the screen and shares a place with the button.
UNDER = """() => {
  const up = document.querySelector("[data-to-top]").getBoundingClientRect();
  return [...document.querySelectorAll("body > nav, #alarm, [data-offer], .save-bar, [data-mic], [data-send], [data-record]")].filter((one) => one.checkVisibility())
    .filter((one) => { const box = one.getBoundingClientRect(); return box.height && box.left < up.right && box.right > up.left && box.top < up.bottom && box.bottom > up.top; })
    .map((one) => one.outerHTML.slice(0, 60)); }"""


@pytest.mark.parametrize(("path", "language"), [("/", "en"), ("/", "hi"), ("/settings", "en"), ("/help", "hi"), ("/workers", "en")])
def test_it_shows_after_one_screen_and_leads_to_the_top(talk, path, language):  # noqa: F811
    page = talk(language=language, path="/today")
    page.goto(path)
    up = page.get_by_role("button", name="Back to top" if language == "en" else "ऊपर जाएँ")
    for size in UPRIGHT + LOW + WIDE:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        page.evaluate(DOWN, 0.9)
        expect(up).to_be_hidden()
        page.evaluate(DOWN, 1.2)
        if page.evaluate("scrollY <= innerHeight"):
            continue
        expect(up).to_be_in_viewport(ratio=1)
        box = up.bounding_box()
        assert box["width"] >= 44 and box["height"] >= 44 and box["x"] + box["width"] <= size[0] - 12
        assert page.evaluate(UNDER) == [], size
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), size
        up.click()
        expect(up).to_be_hidden()
        assert page.evaluate("scrollY") == 0 and page.evaluate("document.activeElement.tagName") == "MAIN"
    assert page.problems == []


def test_it_works_with_the_keyboard_and_in_both_themes(talk):  # noqa: F811
    page = talk(path="/today")
    page.goto("/settings")
    up = page.get_by_role("button", name="Back to top")
    for theme in ("light", "dark"):
        page.evaluate("(theme) => (document.documentElement.dataset.theme = theme)", theme)
        page.evaluate(DOWN, 2)
        expect(up).to_be_visible()
        up.focus()
        page.keyboard.press("Enter")
        expect(up).to_be_hidden()
        assert page.evaluate("scrollY") == 0


def test_the_end_of_a_page_stays_clear_of_it(talk):  # noqa: F811
    page = talk(path="/today")
    for path in ("/", "/settings", "/help"):
        page.goto(path)
        for size in UPRIGHT + LOW + WIDE:
            page.set_viewport_size({"width": size[0], "height": size[1]})
            page.evaluate("scrollTo({ top: document.body.scrollHeight, behavior: 'instant' })")
            page.wait_for_timeout(100)
            page.evaluate("scrollTo({ top: document.body.scrollHeight, behavior: 'instant' })")
            up = page.get_by_role("button", name="Back to top")
            if page.evaluate("scrollY <= innerHeight"):
                continue
            expect(up).to_be_visible()
            button = up.bounding_box()
            for link in page.locator("footer a").all():
                last = link.bounding_box()
                assert last["y"] + last["height"] <= button["y"] or last["x"] + last["width"] <= button["x"], (path, size)
    page.emulate_media(media="print")
    expect(page.locator("footer")).to_be_hidden()


def test_it_makes_room_for_a_talk_a_microphone_a_field_and_the_undo_message(talk):  # noqa: F811
    page = talk()
    expect(page.locator("#corner")).to_be_hidden()
    page.goto("/settings")
    up = page.get_by_role("button", name="Back to top")
    page.evaluate(DOWN, 2)
    expect(up).to_be_visible()
    page.locator("#this-site [name=name]").evaluate("(field) => field.focus({ preventScroll: true })")
    expect(up).to_be_hidden()
    page.evaluate("document.activeElement.blur()")
    expect(up).to_be_visible()
    page.evaluate("document.body.insertAdjacentHTML('beforeend', '<div data-offer=\"9\">Undo</div>')")
    expect(up).to_be_hidden()
    # Here the microphone stands among other parts of a page.
    page.goto("/reports/new")
    page.evaluate("document.querySelector('main').insertAdjacentHTML('afterbegin', '<div style=\"height: 3000px\"></div>')")
    page.locator("[data-mic]").evaluate("(mic) => mic.scrollIntoView({ block: 'end', behavior: 'instant' })")
    assert page.evaluate("scrollY > innerHeight")
    expect(up).to_be_hidden()


def test_it_never_stands_on_the_page_of_an_emergency(talk):  # noqa: F811
    page = talk(path="/today")
    page.goto("/emergency")
    expect(page.locator("#corner")).to_have_count(0)
