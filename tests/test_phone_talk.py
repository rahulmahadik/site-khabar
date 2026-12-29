"""The talk on a phone: it gets most of the screen, and nothing lies over anything, in every size and with a keyboard open."""

import pytest
from playwright.sync_api import expect

from app.samples import SAYINGS
from tests.test_first_page import address, chrome  # noqa: F401
from tests.test_phone_screens import SMALL

UPRIGHT = [(320, 640), (360, 800), (390, 844), (412, 915)]
LOW = [(740, 360), (844, 390), (390, 420)]
WIDE = [(768, 1024), (1024, 768), (1440, 900)]
# The parts from top to bottom, and what lies over another one, is cut off or cannot be tapped.
WRONG = """() => {
  const wrong = [], seen = [...document.querySelectorAll("#alarm, .talk-start, #line > header, #log, #line > div > #noted, #samples, #talk")].filter((one) => one.checkVisibility());
  const boxes = seen.map((one) => one.getBoundingClientRect()).filter((box) => box.height);
  boxes.slice(1).forEach((box, at) => box.top < boxes[at].bottom - 1 && wrong.push(`part ${at + 1} lies over the one before`));
  for (const one of document.querySelectorAll("#line :is(a, button, input), .talk-start :is(a, select)")) {
    const box = one.getBoundingClientRect(), x = box.left + box.width / 2, y = box.top + box.height / 2;
    if (!one.checkVisibility({ visibilityProperty: true }) || box.width < 2 || one.closest("#log") || x > innerWidth) continue;
    if (box.bottom > innerHeight + 1) wrong.push(`below the screen: ${one.outerHTML.slice(0, 60)}`);
    else if (!one.contains(document.elementFromPoint(x, y))) wrong.push(`covered: ${one.outerHTML.slice(0, 60)}`);
  }
  if (document.documentElement.scrollWidth > innerWidth) wrong.push("wider than the screen");
  return wrong;
}"""


@pytest.fixture
def talk(chrome, address):  # noqa: F811
    opened = []

    def use(size=(390, 844), language="en", path="/try"):
        context = chrome.new_context(
            viewport={"width": size[0], "height": size[1]}, base_url=address, service_workers="block", reduced_motion="reduce", is_mobile=True, has_touch=True,
        )
        context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
        context.set_default_timeout(8000)
        opened.append(context)
        page = context.new_page()
        page.problems = []
        page.on("pageerror", lambda error: page.problems.append(str(error)))
        page.goto(path)
        return page

    yield use
    for context in opened:
        context.close()


def tell(page, key):
    before = page.locator("#log .bubble:not([data-pending])").count()
    page.locator(f'#samples [data-say="{SAYINGS[key]["words"]["hi-IN"]}"]').click()
    expect(page.locator("#log .bubble:not([data-pending])")).to_have_count(before + 2)
    expect(page.locator("#talk [data-mic]")).to_be_enabled()


def share(page):
    return page.locator("#log").bounding_box()["height"] / page.evaluate("innerHeight")


def see(page, **seen):
    """Only this part of the page can be seen, as with an open keyboard or after zooming in."""
    page.evaluate("""(seen) => {
      for (const name in seen) Object.defineProperty(visualViewport, name, { value: seen[name], configurable: true });
      visualViewport.dispatchEvent(new Event("resize"));
    }""", seen)
    page.wait_for_timeout(100)


@pytest.mark.parametrize("language", ["en", "hi"])
def test_the_talk_has_the_room_in_every_size(talk, language):
    page = talk(language=language)
    page.locator("#live [data-dangers]").wait_for(state="attached")
    wrong = []

    def look(when):
        for theme in ("light", "dark"):
            page.evaluate("(theme) => (document.documentElement.dataset.theme = theme)", theme)
            for size in UPRIGHT + LOW:
                page.set_viewport_size({"width": size[0], "height": size[1]})
                page.wait_for_timeout(80)
                wrong.extend(f"{when} {theme} {size}: {one}" for one in page.evaluate(WRONG) + page.evaluate(SMALL))
                if when == "noted" and size[1] >= 640 and share(page) < 0.6:
                    wrong.append(f"{size}: the talk has only {share(page):.2f}")
        page.set_viewport_size({"width": 390, "height": 844})

    look("start")
    tell(page, "attendance")
    tell(page, "advance")
    look("noted")
    for size in WIDE:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        expect(page.locator("#line")).to_have_css("position", "static")
        expect(page.locator("#record")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), size
    assert wrong == [] and page.problems == [], "\n".join(wrong)


@pytest.mark.parametrize("size", [(320, 640), (360, 800), (390, 844), (390, 664)])
def test_their_last_words_and_the_answer_are_both_in_sight(talk, size):
    page = talk(size)
    for key in ("attendance", "advance", "danger"):
        tell(page, key)
        page.wait_for_timeout(200)
        log = page.locator("#log").bounding_box()
        for one in page.locator("#log .bubble").all()[-2:]:
            box = one.bounding_box()
            assert box["y"] >= log["y"] and box["y"] + box["height"] <= log["y"] + log["height"] + 1, key


def test_a_keyboard_that_only_covers_the_page_leaves_the_talk_in_sight(talk):
    """An iPhone keyboard does not make the page smaller, only what can be seen of it."""
    page = talk()
    tell(page, "advance")
    page.locator("#talk [name=words]").tap()
    see(page, height=420, offsetTop=60, scale=1)
    log, row = page.locator("#log").bounding_box(), page.locator("#talk [data-mic]").bounding_box()
    assert page.locator("#line > header").bounding_box()["y"] >= 60 and row["y"] + row["height"] <= 480
    assert log["height"] >= 0.6 * 420
    last = page.locator("#log .bubble").last.bounding_box()
    assert last["y"] >= log["y"] and last["y"] + last["height"] <= log["y"] + log["height"] + 1
    # Nobody reads the list while they type.
    expect(page.locator("#noted")).to_be_hidden()
    # Zooming in also makes less of the page seen, and must not squeeze the talk.
    see(page, height=140, offsetTop=0, scale=3)
    assert page.locator("#log").bounding_box()["height"] == log["height"]
    # Turned while it is zoomed in, the talk takes the new height.
    see(page, height=120, offsetTop=0, scale=3)
    assert page.locator("body > div:has(#line)").bounding_box()["height"] == 360


def test_a_keyboard_on_a_phone_held_sideways_leaves_the_field_and_the_last_words(talk):
    page = talk((740, 360))
    tell(page, "advance")
    page.locator("#talk [name=words]").tap()
    see(page, height=170, offsetTop=0, scale=1)
    field, log = page.locator("#talk [name=words]").bounding_box(), page.locator("#log").bounding_box()
    assert log["height"] >= 56 and log["y"] + log["height"] <= field["y"] and field["y"] + field["height"] <= 170


def test_a_tap_on_a_ready_sentence_counts_on_a_low_screen(talk):
    page = talk((390, 420))
    page.locator("#talk [name=words]").tap()
    expect(page.locator("#samples")).to_be_hidden()
    page.locator("#line > header").tap()
    page.locator("#talk [name=words]").evaluate("(box) => box.blur()")
    tell(page, "advance")


@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("percent", [130, 200])
def test_large_letters_leave_every_button_reachable(talk, percent, language):
    page = talk((320, 640), language)
    page.evaluate("(size) => (document.documentElement.style.fontSize = size)", f"{percent}%")
    for size in UPRIGHT:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        page.wait_for_timeout(80)
        for one in page.locator(".talk-start a, .talk-start select, #line > header a").all():
            box = one.bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= size[0], (size, one.inner_text()[:20])
    tell(page, "advance")
    for size in [(320, 640), (390, 844), (740, 360)]:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), size
        assert page.locator("#log").bounding_box()["height"] >= 119
        for part in ("[data-mic]", "[data-send]", "[name=words]"):
            page.locator(f"#talk {part}").scroll_into_view_if_needed()
            expect(page.locator(f"#talk {part}")).to_be_in_viewport(ratio=0.98)


def test_what_was_noted_opens_over_the_talk_and_closes_again(talk):
    page = talk()
    tell(page, "advance")
    expect(page.locator("#record")).to_be_hidden()
    page.locator("#noted a").tap()
    expect(page.locator("#record")).to_contain_text("₹2,000")
    page.get_by_role("link", name="Back to the call").tap()
    expect(page.locator("#record")).to_be_hidden()


def test_after_the_end_the_saved_things_and_the_next_steps_are_in_sight(talk):
    page = talk((360, 640))
    for key in ("advance", "done", "yes"):
        page.locator(f'#samples [data-say="{SAYINGS[key]["words"]["hi-IN"]}"]').click()
        expect(page.locator("#log [data-pending]")).to_have_count(0)
    expect(page.locator("#talk")).to_have_attribute("data-state", "ended")
    expect(page.locator("#record")).to_contain_text("₹2,000")
    for name in ("See the manager's screen", "Start a new call", "Home"):
        expect(page.get_by_role("link", name=name, exact=True)).to_be_in_viewport(ratio=1)
    expect(page.locator("#talk [data-mic]")).to_be_hidden()
    assert page.evaluate(WRONG) == []
    page.get_by_role("link", name="Start a new call").tap()
    expect(page.locator("#log .bubble")).to_have_count(1)


def test_the_talk_of_a_buyer_has_the_same_room(talk):
    page = talk(path="/sales/talk")
    page.locator("form[action^='/sales/talk'] button").click()
    for size in UPRIGHT + LOW:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        page.wait_for_timeout(80)
        assert page.evaluate(WRONG) == [], size
        assert size[1] < 640 or share(page) >= 0.55
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#samples [data-say]").first.click()
    expect(page.locator("#log .bubble:not([data-pending])")).to_have_count(3)
    page.locator("#talk [name=words]").fill("2 BHK")
    asked = []
    page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
    page.get_by_role("link", name="End").tap()
    expect(page.locator("#log")).to_be_visible()
    assert len(asked) == 1 and "not finished" in asked[0]


def test_a_danger_above_the_talk_covers_nothing(talk):
    page = talk(path="/sales/talk")
    page.locator("form[action^='/sales/talk'] button").click()
    page.evaluate("""() => { document.getElementById("alarm").innerHTML = '<div class="bg-alarm p-3 text-white"><p>' + "A danger was reported. ".repeat(9) + "</p></div>" }""")
    for size in UPRIGHT:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        page.wait_for_timeout(80)
        assert page.evaluate(WRONG) == [], size
        assert share(page) > 0.3


@pytest.mark.parametrize("size", [(1280, 720), (390, 844)])
def test_the_page_stays_still_when_the_last_caller_is_picked(talk, size):
    page = talk(size, path="/voice")
    begin = page.get_by_role("button", name="Start call")
    before = begin.bounding_box()["y"]
    page.locator("#caller label:has([value=unknown])").click()
    expect(page.locator("#caller [value=unknown]")).to_be_checked()
    page.wait_for_timeout(200)
    assert begin.bounding_box()["y"] == before and page.evaluate("scrollY") == 0 and page.problems == []
