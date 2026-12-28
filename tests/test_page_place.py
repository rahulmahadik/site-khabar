"""The page moves only when the person moves it: on a phone, in the browser of an iPhone where it is installed, and in Chrome."""

import os
import re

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

# The letters of the languages come with the first scroll. Nobody is further down before they are there.
LETTERS = "new Promise((done) => setTimeout(done, 300)).then(() => document.fonts.ready).then(() => true)"


@pytest.fixture(scope="module", params=["webkit", "chrome"])
def browser(request):
    with sync_playwright() as playwright:
        try:
            opened = playwright.webkit.launch() if request.param == "webkit" else playwright.chromium.launch(channel="chrome", args=["--disable-audio-output"])
        except Error:
            if request.param == "chrome" and os.environ.get("CI"):
                raise
            pytest.skip(f"{request.param} is not installed")
        yield opened
        opened.close()


@pytest.fixture
def phone(browser, address, request):  # noqa: F811
    more = getattr(request, "param", {})
    context = browser.new_context(base_url=address, viewport={"width": 393, "height": 660}, has_touch=True, is_mobile=True, **more)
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


@pytest.mark.parametrize("part", [2, 4, 5, 6, 7])
def test_the_start_page_stays_at_its_part_when_the_language_changes(phone, part):
    # On every other page the browser gets the small program for when there is no internet, and that stands in between from then on.
    phone.goto("/today")
    phone.evaluate("navigator.serviceWorker?.ready.then(() => true)")
    phone.goto("/")
    phone.evaluate("scrollTo(0, 300)")
    phone.evaluate(LETTERS)
    phone.evaluate("(n) => scrollTo(0, document.querySelectorAll('main > section')[n].getBoundingClientRect().top + scrollY - 60)", part)
    before = phone.evaluate(READING)
    phone.evaluate("document.querySelector(\"form[action='/language'] button\").click()")
    expect(phone.locator("header form button")).to_have_text("Read in English")
    # Until the Hindi letters are there a heading can take one line more. Then the page puts itself right.
    phone.evaluate(LETTERS)
    after = phone.evaluate(READING)
    assert before[0] == after[0] == part
    assert abs(before[1] - after[1]) < 10


@pytest.mark.parametrize("link", ["/try?say=danger", "/today", "/help"])
def test_back_opens_the_start_page_where_it_was_left(phone, link):
    # After the first visit the first screen has one more line, so the page is a little longer.
    phone.goto("/today")
    phone.goto("/")
    at = phone.locator(f"main > section:not(.first) a[href='{link}']").first
    phone.evaluate("scrollTo(0, 300)")
    phone.evaluate(LETTERS)
    at.evaluate("(one) => scrollTo(0, one.getBoundingClientRect().top + scrollY - 200)")
    before = phone.evaluate(READING)
    at.click()
    phone.wait_for_url(f"**{link}")
    phone.go_back()
    phone.wait_for_timeout(500)
    phone.evaluate(LETTERS)
    after = phone.evaluate(READING)
    assert after[0] == before[0] and abs(after[1] - before[1]) < 30


def test_back_finds_the_place_on_a_slow_phone_with_a_wide_font(phone, browser):
    """There the names of the languages need more rows until their own letters come, and the page is drawn before that."""
    def wider(route):
        answer = route.fetch()
        route.fulfill(response=answer, body=answer.text() + ".tongues:not(.near) li { letter-spacing: .4em }")

    phone.context.route("**/start.css*", wider)
    if browser.browser_type.name == "chromium":
        phone.context.new_cdp_session(phone).send("Emulation.setCPUThrottlingRate", {"rate": 6})
    test_back_opens_the_start_page_where_it_was_left(phone, "/today")


# Every line of the page that can be seen, with its place.
IN_SIGHT = """() => [...document.querySelectorAll("main :is(h2, p, a, td)")].filter((one) => one.getClientRects().length && one.textContent.trim())
  .map((one) => [one.textContent.trim(), Math.round(one.getBoundingClientRect().top)]).filter(([, top]) => top > 130 && top < innerHeight - 130)"""


def open_in_the_middle(page, path):
    page.goto(path)
    page.evaluate("scrollTo(0, (document.documentElement.scrollHeight - innerHeight) / 2)")


def moved(page, before):
    """How far the lines that are still there have moved. A line that stands twice on the screen is left out."""
    now, was = page.evaluate(IN_SIGHT), {}
    for words, top in before:
        was[words] = None if words in was else top
    once = [(words, top) for words, top in now if was.get(words) is not None and [one for one, _ in now].count(words) == 1]
    assert once, "Nothing of what was in sight is still there"
    return max(abs(top - was[words]) for words, top in once)


def tell_a_danger(page):
    """In a second tab, while the first one waits."""
    other = page.context.new_page()
    other.goto("/try?say=danger")
    other.locator("#samples button").get_by_text(re.compile("^(Yes|हाँ)")).first.click()
    other.wait_for_timeout(1000)
    other.close()


@pytest.mark.parametrize("language, size", [("en", "100%"), ("hi", "100%"), ("en", "200%")])
@pytest.mark.parametrize("path", ["/today", "/wages"])
def test_a_danger_that_comes_in_does_not_move_what_is_read(phone, path, language, size):
    phone.goto("/today")
    if language == "hi":
        in_hindi(phone)
    phone.goto(path)
    phone.add_style_tag(content=f"html {{ font-size: {size} !important }}")
    phone.evaluate("scrollTo(0, (document.documentElement.scrollHeight - innerHeight) / 2)")
    before = phone.evaluate(IN_SIGHT)
    tell_a_danger(phone)
    expect(phone.locator("#alarm > div")).to_be_in_viewport(timeout=12_000)
    phone.wait_for_timeout(5500)
    assert moved(phone, before) <= 2
    close = phone.locator("#alarm button[data-seen]").bounding_box()
    phone.touchscreen.tap(close["x"] + close["width"] / 2, close["y"] + close["height"] / 2)
    expect(phone.locator("#alarm > div")).to_have_count(0)
    assert moved(phone, before) <= 2


def test_nothing_is_swapped_under_a_moving_finger(phone):
    open_in_the_middle(phone, "/today")
    phone.evaluate("""() => { window.finger = setInterval(() => dispatchEvent(new Event("touchmove")), 100); document.querySelector("#board").firstElementChild.dataset.old = ""; }""")
    tell_a_danger(phone)
    phone.wait_for_timeout(6000)
    expect(phone.locator("#board [data-old]")).to_have_count(1)
    phone.evaluate("clearInterval(finger)")
    expect(phone.locator("#board [data-old]")).to_have_count(0, timeout=12_000)


def test_nobody_waits_long_for_the_news_under_a_moving_finger(phone):
    open_in_the_middle(phone, "/today")
    phone.evaluate("""() => { window.finger = setInterval(() => dispatchEvent(new Event("touchmove")), 100); document.querySelector("#board").firstElementChild.dataset.old = ""; }""")
    tell_a_danger(phone)
    expect(phone.locator("#board [data-old]")).to_have_count(0, timeout=20_000)


def start_an_alert(page):
    page.goto("/emergency")
    page.locator("main textarea").first.fill("Fire on floor 4.")
    page.locator("main form button:not([type=button])").last.click()
    page.wait_for_url("**/emergency/*")
    start = page.locator("form[action$='/call'] button")
    start.scroll_into_view_if_needed()
    assert page.evaluate("scrollY") > 0
    with page.expect_navigation():
        start.click()


def test_the_page_opens_at_its_top_when_an_alert_begins(phone):
    start_an_alert(phone)
    phone.wait_for_timeout(300)
    assert phone.evaluate("scrollY") == 0
    expect(phone.locator("main form[action$='/end'] button").first).to_be_in_viewport()


@pytest.mark.parametrize("phone", [{"service_workers": "block"}], indirect=True, ids=["own_answers"])
def test_the_page_does_not_run_after_a_worker_who_is_safe(phone):
    """Whoever needs help comes first in the list, and has to be seen."""
    start_an_alert(phone)
    sorted_again = phone.evaluate("""() => { const all = document.querySelector("#emergency").cloneNode(true), rows = [...all.querySelectorAll("li")];
      const list = rows[0].parentElement, help = rows.at(-1); help.append("My leg is stuck");
      for (let more = 0; more < 40; more++) list.append(...rows.slice(1, 5).map((one) => { const copy = one.cloneNode(true); copy.append(`${more}`); return copy; }));
      const before = all.innerHTML; list.prepend(help); list.append(rows[0]); return [all.innerHTML, before]; }""")
    phone.route(re.compile(r"/emergency/[\w-]+$"), lambda route: route.fulfill(body=sorted_again[-1], content_type="text/html"))
    expect(phone.locator("#emergency li")).not_to_have_count(0)
    phone.wait_for_timeout(3500)
    phone.evaluate("scrollBy(0, document.querySelector('#emergency li').getBoundingClientRect().top + 5)")
    before = phone.evaluate("scrollY")
    # The next answer has the list in its new order. A finger that is on the page does not hold it back.
    phone.evaluate("setInterval(() => dispatchEvent(new Event('touchmove')), 100)")
    sorted_again.pop()
    expect(phone.locator("#emergency li").first).to_contain_text("My leg is stuck", timeout=5000)
    phone.wait_for_timeout(200)
    assert abs(phone.evaluate("scrollY") - before) <= 2
    expect(phone.locator("#emergency li").first).to_be_in_viewport()


@pytest.mark.parametrize("phone", [{"service_workers": "block"}], indirect=True, ids=["own_answers"])
def test_the_row_of_one_worker_never_takes_the_place_of_another(phone):
    """Most words are the same in every row. A new report above must not bring another Approve below the finger."""
    phone.goto("/review")
    answers = phone.evaluate("""() => { const all = document.querySelector("#reviews").cloneNode(true), row = [...all.querySelectorAll("tr")].find((one) => one.querySelector("form"));
      const next = (name) => { const copy = row.cloneNode(true); copy.dataset.row = name; copy.querySelector("td").append(` Person ${name}`); return copy; };
      const list = row.parentElement; list.replaceChildren(...Array.from({ length: 20 }, (_, number) => next(`n${number}`)));
      const before = all.outerHTML; list.prepend(next("new"), next("newer")); return [all.outerHTML, before]; }""")
    phone.route(re.compile(r"/review(\?|$)"), lambda route: route.fulfill(body=answers[-1], content_type="text/html"))
    row = phone.locator("[data-row=n10]")
    expect(row).to_have_count(1, timeout=12_000)
    row.evaluate("(one) => scrollBy(0, one.getBoundingClientRect().top - 100)")
    answers.pop()
    expect(phone.locator("[data-row=newer]")).to_have_count(1, timeout=15_000)
    phone.wait_for_timeout(200)
    assert abs(row.bounding_box()["y"] - 100) <= 2


@pytest.mark.parametrize("path, button", [
    ("/requests", "form[action^='/requests/'] button"),
    ("/requests?show=approved", "form[action$='/paid'] button"),
    ("/issues", "form[action^='/issues/'] button.button"),
    ("/issues?show=in_progress", "form[action^='/issues/'] button"),
    ("/issues?topic=tools", "form[action^='/issues/'] button.button"),
    ("/issues?topic=all&show=open", "form[action^='/issues/'] button.button"),
    ("/review", "form[action^='/review/'] button[value=refused]"),
    ("/plan", "button[form^='done-']"),
    ("/gear", "form[action^='/gear/'] button"),
    ("/workers/1", "form[action$='/left'] button"),
])
def test_a_saving_tap_leaves_the_person_where_they_were(phone, path, button):
    phone.goto(path)
    at = phone.locator(f"main {button}").last
    at.evaluate("(one) => scrollTo(0, one.getBoundingClientRect().top + scrollY - 300)")
    before = phone.evaluate("scrollY")
    assert before > 60
    with phone.expect_navigation():
        at.click()
    phone.wait_for_timeout(300)
    now, furthest = phone.evaluate("[scrollY, document.documentElement.scrollHeight - innerHeight]")
    assert abs(now - min(before, furthest)) <= 2
    if "?" in path:
        assert set(path.partition("?")[2].split("&")) <= set(phone.url.partition("?")[2].split("&"))


def test_a_form_that_is_not_accepted_shows_why(phone):
    phone.goto("/stock")
    form = phone.locator("form[action^='/stock/items/']").last
    form.locator("input").first.evaluate("(one) => { one.removeAttribute('required'); one.type = 'text'; one.value = ''; }")
    form.locator("button").click()
    problem = phone.locator("main [role=alert]:visible")
    expect(problem).to_have_text("Enter a number.")
    expect(problem).to_be_in_viewport()


def test_a_link_opens_a_page_at_its_top(browser, address):  # noqa: F811
    # With a service worker, WebKit without a screen now and then opens a link at the place of the page before. That is not ours.
    context = browser.new_context(base_url=address, viewport={"width": 393, "height": 660}, service_workers="block")
    page = context.new_page()
    page.goto("/today")
    open_in_the_middle(page, "/requests")
    with page.expect_navigation():
        page.locator("nav[aria-label=Quick] a").nth(1).click()
    assert page.evaluate("scrollY") == 0
    context.close()


@pytest.mark.parametrize("way", ["tap", "words"])
def test_after_giving_work_saved_and_who_got_it_are_in_sight(phone, way):
    phone.goto("/work-round")
    phone.locator("#log button[data-say]").first.click()
    names = [name.split(",")[0] for name in phone.locator("#log li strong").all_inner_texts()]
    if way == "tap":
        with phone.expect_navigation():
            phone.get_by_role("button", name="Yes, save it").click()
    else:
        phone.locator("#talk input[name=words]").fill("yes")
        phone.locator("#talk [data-send]").click()
    expect(phone.locator("#saved")).to_have_count(1)
    phone.wait_for_timeout(300)
    expect(phone.locator("#saved")).to_be_in_viewport()
    rows = phone.locator("#round tbody tr")
    expect(rows.first).to_be_in_viewport()
    assert sorted(names) == sorted(name for row in rows.all()[: len(names)] for name in names if name in row.inner_text())
    expect(rows.first.get_by_role("button", name="Answer as the worker")).to_have_count(1)


def test_the_newest_sentence_of_a_played_call_is_in_sight(phone):
    phone.goto("/work-round")
    phone.locator("form[action$='/call'] button").last.click()
    phone.get_by_role("button", name="Pick up").click()
    expect(phone.locator("[data-as-worker] .bubble").last).to_be_in_viewport()
    phone.set_viewport_size({"width": 393, "height": 420})
    phone.locator("[data-as-worker] form:has(input[type=hidden]) button").last.click()
    phone.wait_for_timeout(800)
    expect(phone.locator("[data-as-worker] .bubble").last).to_be_in_viewport()


def test_the_keyboard_does_not_move_the_page(phone):
    phone.goto("/stock")
    field = phone.locator("main input:not([type=hidden], [type=file]):visible").last
    field.scroll_into_view_if_needed()
    field.focus()
    phone.wait_for_timeout(300)
    before = phone.evaluate("scrollY")
    for height in (360, 660):
        phone.set_viewport_size({"width": 393, "height": height})
        phone.wait_for_timeout(300)
    assert abs(phone.evaluate("scrollY") - before) <= 2


def test_a_place_that_was_kept_is_not_used_for_a_later_visit(phone):
    phone.goto("/")
    form = phone.locator("form[action^='/sales/talk']")
    form.evaluate("(one) => scrollTo(0, one.getBoundingClientRect().top + scrollY - 300)")
    # The next page may be one without this script, so nothing there throws the place away.
    phone.route("**/place.js*", lambda one: one.abort())
    with phone.expect_navigation():
        form.locator("button").click()
    phone.unroute("**/place.js*")
    phone.evaluate("location.href = '/'")
    phone.wait_for_url("**/")
    phone.wait_for_timeout(500)
    assert phone.evaluate("scrollY") == 0


@pytest.mark.parametrize("seconds, stays", [(12, True), (40, False)])
def test_a_place_is_kept_for_a_slow_line_but_not_for_long(phone, seconds, stays):
    phone.goto("/")
    phone.evaluate("scrollTo(0, 3000)")
    phone.evaluate("""(seconds) => { addEventListener("submit", () => { const place = JSON.parse(sessionStorage.place); place.at -= seconds * 1000; sessionStorage.place = JSON.stringify(place); });
      document.querySelector("form[action='/language'] button").click(); }""", seconds)
    expect(phone.locator("header form button")).to_have_text("Read in English")
    phone.wait_for_timeout(500)
    assert (phone.evaluate("scrollY") > 1000) is stays


def test_without_storage_nothing_breaks(phone):
    phone.add_init_script("Object.defineProperty(window, 'sessionStorage', { get() { throw new DOMException('No', 'SecurityError'); } })")
    errors = []
    phone.on("pageerror", lambda error: errors.append(str(error)))
    phone.goto("/")
    with phone.expect_navigation():
        phone.locator("form[action='/language'] button").click()
    expect(phone.locator("header form button")).to_have_text("Read in English")
    phone.goto("/requests")
    with phone.expect_navigation():
        phone.locator("form[action^='/requests/'] button").first.click()
    assert errors == []


def test_the_end_of_a_long_part_stays_when_the_language_changes(phone):
    phone.goto("/")
    phone.evaluate("scrollTo(0, 300)")
    phone.evaluate(LETTERS)
    phone.evaluate("scrollTo(0, document.querySelectorAll('main > section')[7].getBoundingClientRect().top + scrollY - innerHeight * 0.4 - 30)")
    phone.evaluate("document.querySelector(\"form[action='/language'] button\").click()")
    expect(phone.locator("header form button")).to_have_text("Read in English")
    phone.wait_for_load_state()
    phone.evaluate(LETTERS)
    gap = phone.evaluate("document.querySelectorAll('main > section')[7].getBoundingClientRect().top - innerHeight * 0.4")
    assert -5 <= gap <= 70
