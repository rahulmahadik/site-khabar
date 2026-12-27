"""The page moves only when the person moves it: on a phone, in the browser of an iPhone where it is installed, and in Chrome."""

import os

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from tests.test_first_page import address  # noqa: F401

# Goes over the page in small steps, as a finger does. What moved by another amount than the step was moved by the page.
WALK = """async ([from, step]) => {
  const seen = () => { const all = [...document.querySelectorAll("main *")]; return document.elementsFromPoint(190, 330).find((e) => all.includes(e) && !e.closest(".play")); };
  const drawn = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
  scrollTo(0, from * document.documentElement.scrollHeight);
  await new Promise((done) => setTimeout(done, 700));
  const heights = new Set(), jumps = [];
  for (let count = 0; count < 80; count++) {
    const one = seen(), top = one?.getBoundingClientRect().top, before = scrollY;
    scrollBy(0, step);
    await drawn();
    heights.add(document.documentElement.scrollHeight);
    const isAtAnEnd = scrollY <= 1 || scrollY + innerHeight >= document.documentElement.scrollHeight - 1;
    if (isAtAnEnd) break;
    const moved = top - one?.getBoundingClientRect().top;
    if (Math.abs(moved - step) > 4) jumps.push([before, moved]);
  }
  return { jumps, heights: [...heights] };
}"""

# The part of the start page that is read now, and how far its beginning is above the reader.
READING = """() => { const parts = [...document.querySelectorAll("main > section")];
  const now = parts.findLastIndex((one) => one.getBoundingClientRect().top <= innerHeight * 0.4);
  return [now, Math.round(parts[now].getBoundingClientRect().top)]; }"""


@pytest.fixture(scope="module", params=["webkit", "chrome"])
def browser(request):
    with sync_playwright() as playwright:
        try:
            opened = playwright.webkit.launch() if request.param == "webkit" else playwright.chromium.launch(channel="chrome")
        except Error:
            if request.param == "chrome" and os.environ.get("CI"):
                raise
            pytest.skip(f"{request.param} is not installed")
        yield opened
        opened.close()


@pytest.fixture
def phone(browser, address):  # noqa: F811
    context = browser.new_context(base_url=address, viewport={"width": 393, "height": 660}, has_touch=True, is_mobile=True)
    context.set_default_timeout(8000)
    yield context.new_page()
    context.close()


def in_hindi(page):
    page.context.request.post("/language", form={"language": "hi", "back": "/"})


@pytest.mark.parametrize("language", ["en", "hi"])
def test_the_start_page_does_not_move_under_the_finger(phone, language):
    if language == "hi":
        in_hindi(phone)
    phone.goto("/")
    up = phone.evaluate(WALK, [1, -300])
    down = phone.evaluate(WALK, [0, 300])
    assert up["jumps"] == down["jumps"] == []
    assert len({*up["heights"], *down["heights"]}) == 1


@pytest.mark.parametrize("part", [2, 5, 7])
def test_the_start_page_stays_at_its_part_when_the_language_changes(phone, part):
    # On every other page the browser gets the small program for when there is no internet, and that stands in between from then on.
    phone.goto("/today")
    phone.evaluate("navigator.serviceWorker?.ready.then(() => true)")
    phone.goto("/")
    phone.evaluate("(n) => scrollTo(0, document.querySelectorAll('main > section')[n].getBoundingClientRect().top + scrollY - 60)", part)
    before = phone.evaluate(READING)
    phone.evaluate("document.querySelector(\"form[action='/language'] button\").click()")
    expect(phone.locator("header form button")).to_have_text("Read in English")
    after = phone.evaluate(READING)
    assert before[0] == after[0] == part
    assert abs(before[1] - after[1]) < 40


@pytest.mark.parametrize("link", ["/try?say=danger", "/today", "/help"])
def test_back_opens_the_start_page_where_it_was_left(phone, link):
    # After the first visit the first screen has one more line, so the page is a little longer.
    phone.goto("/today")
    phone.goto("/")
    at = phone.locator(f"main > section:not(.first) a[href='{link}']").first
    at.evaluate("(one) => scrollTo(0, one.getBoundingClientRect().top + scrollY - 200)")
    before = phone.evaluate(READING)
    at.click()
    phone.wait_for_url(f"**{link}")
    phone.go_back()
    phone.wait_for_timeout(500)
    after = phone.evaluate(READING)
    assert after[0] == before[0] and abs(after[1] - before[1]) < 30
