"""What must not lie over anything, and what must not stand out: the strip of a new danger, the scroll bars and the room of the talk."""

import pytest
from playwright.sync_api import expect

from app.samples import SAYINGS
from tests.test_first_page import address, chrome  # noqa: F401

DESK, PHONE = (1280, 860), (390, 844)
# The boxes that can scroll on a dark ground and do not have the thin bar.
BRIGHT_BARS = """() => {
  const isDark = (box) => {
    for (let at = box; at; at = at.parentElement) {
      const look = getComputedStyle(at);
      const [red, green, blue, solid = 1] = (look.backgroundImage.match(/rgb[^)]+/)?.[0] ?? look.backgroundColor).match(/[\\d.]+/g).map(Number);
      if (solid > 0.5) return red + green + blue < 300;
    }
  };
  const scrolls = (box) => /auto|scroll/.test(getComputedStyle(box).overflowX + getComputedStyle(box).overflowY);
  return [...document.querySelectorAll("body *")].filter((box) => scrolls(box) && isDark(box) && getComputedStyle(box).scrollbarWidth !== "thin").map((box) => box.outerHTML.slice(0, 80));
}"""


@pytest.fixture
def visit(chrome, address):  # noqa: F811
    opened = []

    def use(size, language="en"):
        phone = {"is_mobile": True, "has_touch": True} if size == PHONE else {}
        context = chrome.new_context(
            viewport={"width": size[0], "height": size[1]}, base_url=address, service_workers="block", reduced_motion="reduce", **phone,
        )
        context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
        context.set_default_timeout(8000)
        opened.append(context)
        return context.new_page()

    yield use
    for context in opened:
        context.close()


def tell(page, key):
    page.goto("/try?language=hi-IN")
    # The dangers that were there before are known to this browser then.
    expect(page.locator("#live [data-dangers]")).to_have_count(1)
    page.locator(f'[data-say="{SAYINGS[key]["words"]["hi-IN"]}"]').click()
    expect(page.locator("#log [data-did]")).to_have_count(1)


def test_no_bright_scroll_bar_on_the_first_page(visit):
    page = visit(PHONE)
    page.goto("/")
    assert page.locator(".slide").count() == 1 and page.evaluate(BRIGHT_BARS) == []


@pytest.mark.parametrize("path", ["/today", "/try", "/voice"])
def test_no_bright_scroll_bar_on_a_dark_ground(visit, path):
    page = visit(DESK)
    page.goto(path)
    assert page.locator(".scroll-dark").count() > 1 and page.evaluate(BRIGHT_BARS) == []


def test_no_bright_scroll_bar_in_the_talk_of_a_buyer(visit):
    page = visit(DESK)
    page.goto("/sales/talk")
    page.locator("form[action^='/sales/talk'] button").click()
    expect(page.locator("#log")).to_be_visible()
    assert page.evaluate(BRIGHT_BARS) == []


@pytest.mark.parametrize("size", [DESK, PHONE], ids=["desktop", "phone"])
@pytest.mark.parametrize("language", ["en", "hi"])
def test_a_new_danger_has_its_own_place_and_covers_nothing(visit, size, language):
    page = visit(size, language)
    tell(page, "danger")
    with page.expect_response("**/live"):
        page.locator("#samples [data-say]").first.click()
    expect(page.locator("#log [data-did]")).to_have_count(2)
    with page.expect_response("**/live"):
        pass
    # Here the visitor is the worker.
    expect(page.locator("#alarm")).to_be_empty()
    page.goto("/wages")
    strip = page.locator("#alarm > div")
    expect(strip).to_be_visible()
    expect(strip.locator("a")).to_be_visible()
    box = strip.bounding_box()
    under = page.locator("body > div > header" if size == PHONE else "#main").bounding_box()
    assert box["y"] == 0 and box["y"] + box["height"] <= under["y"] and box["height"] <= (60 if size == PHONE else 100)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # It stays in sight while the page moves under it, and a part that is jumped to begins below it.
    page.evaluate("scrollTo(0, 400)")
    assert strip.bounding_box()["y"] == 0
    page.goto("/settings#visitor-info")
    expect(strip).to_be_visible()
    page.evaluate("document.querySelector('#danger-alarm').scrollIntoView()")
    assert page.locator("#danger-alarm").bounding_box()["y"] >= strip.bounding_box()["height"]
    # On Today the same danger stands on the page, so no button leads there.
    page.goto("/today")
    expect(strip).to_be_visible()
    expect(strip.locator("a")).to_have_count(0)
    strip.locator("button").click()
    expect(page.locator("#alarm")).to_be_empty()


def test_the_call_page_shows_no_strip_while_the_visitor_is_the_worker(visit):
    page = visit(DESK)
    tell(page, "danger")
    page.locator("#samples [data-say]").first.click()
    expect(page.locator("#log [data-did]")).to_have_count(2)
    page.goto("/voice")
    expect(page.locator("#alarm > div")).to_be_visible()
    page.locator("#caller button").last.click()
    expect(page.locator("#talk")).to_be_visible()
    expect(page.locator("#alarm")).to_be_empty(timeout=8000)
    assert not page.title().startswith("(!)")


def test_many_words_of_a_danger_do_not_fill_the_screen(visit):
    page = visit((800, 600))
    tell(page, "danger")
    page.locator("#samples [data-say]").first.click()
    expect(page.locator("#log [data-did]")).to_have_count(2)
    longer = lambda route: route.fulfill(body=route.fetch().text().replace("fourth floor", "fourth floor " * 40))  # noqa: E731
    page.route("**/live", longer)
    page.goto("/wages")
    strip = page.locator("#alarm > div")
    expect(strip).to_contain_text("floor fourth floor")
    assert strip.bounding_box()["height"] <= 116


@pytest.mark.parametrize("language", ["en", "hi"])
def test_on_a_phone_the_whole_question_and_what_was_noted_are_in_sight(visit, language):
    page = visit(PHONE, language)
    tell(page, "danger")
    page.wait_for_timeout(500)
    log, question = page.locator("#log").bounding_box(), page.locator("#log .bubble").last.bounding_box()
    assert log["height"] > 220 and question["y"] >= log["y"] and question["y"] + question["height"] <= log["y"] + log["height"]
    expect(page.locator("#noted")).to_be_hidden()
    tell(page, "advance")
    expect(page.locator("#noted")).to_contain_text("₹2,000")
    noted, ready = page.locator("#noted").bounding_box(), page.locator("#samples").bounding_box()
    assert noted["y"] + noted["height"] <= ready["y"]
