"""The parts below the first screen of the start page: easy to tell apart at every size, with large letters, in both themes and languages."""

from itertools import pairwise

import pytest

from tests.test_first_page import address, chrome  # noqa: F401

# Phones, a tablet, desks, two phones held sideways and a low window as with an open keyboard.
SIZES = [(320, 640), (360, 800), (390, 844), (412, 915), (768, 1024), (1024, 768), (1440, 900), (844, 390), (740, 360), (390, 420)]
# The width with letters of the usual size, a little larger and twice as large.
LETTERS = ["100%", "130%", "200%"]

PARTS = """() => {
  const rgb = (text) => (text.match(/rgba?\\([^)]+\\)/g) ?? []).map((one) => one.match(/[\\d.]+/g).map(Number)).filter((one) => one[3] !== 0);
  const light = (color) => { const [r, g, b] = color.map((one) => (one /= 255) <= .03928 ? one / 12.92 : ((one + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
  const contrast = (a, b) => { const [low, high] = [light(a), light(b)].sort((x, y) => x - y); return (high + .05) / (low + .05); };
  return [...document.querySelectorAll("main > section:not(.first)")].map((part) => {
    const look = getComputedStyle(part), box = part.getBoundingClientRect(), title = part.querySelector("h2");
    // A ground that changes counts with its colour at the top, where the part before ends, and at the bottom.
    const grounds = look.backgroundImage === "none" ? rgb(look.backgroundColor) : rgb(look.backgroundImage);
    return { name: part.className, top: box.top + scrollY, bottom: box.bottom + scrollY, title: title.getBoundingClientRect().top + scrollY,
      grounds, round: parseFloat(look.borderTopLeftRadius), titles: part.querySelectorAll("h2").length, letters: parseFloat(getComputedStyle(document.documentElement).fontSize),
      readable: Math.min(...[title, part.querySelector(".lead") ?? title].map((one) => contrast(rgb(getComputedStyle(one).color)[0], grounds[0]))) };
  });
}"""

# A part cuts off what is wider than itself, so the page does not get wider. The drawings may stand out, and the pictures of the app are moved sideways.
CUT_OFF = """() => [...document.querySelectorAll("main > section *")]
  .filter((one) => one.checkVisibility() && !one.closest(".slide, .scene, .play") && one.getBoundingClientRect().width > 1)
  .filter((one) => { const box = one.getBoundingClientRect(); return box.right > innerWidth + 1 || box.left < -1; })
  .map((one) => one.closest("section").className + ": " + one.textContent.trim().slice(0, 40))"""


@pytest.fixture
def start(chrome, address):  # noqa: F811
    opened = []

    def use(language="en", theme="light"):
        context = chrome.new_context(base_url=address, service_workers="block", reduced_motion="reduce", has_touch=True)
        context.add_init_script(f"localStorage.setItem('theme', '{theme}')")
        context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
        opened.append(context)
        page = context.new_page()
        page.trouble = []
        page.on("pageerror", lambda error: page.trouble.append(str(error)))
        page.goto("/")
        # Parts far below are measured too, not only what is near the screen.
        page.evaluate("document.querySelectorAll('main > section').forEach((part) => part.style.contentVisibility = 'visible')")
        return page

    yield use
    for context in opened:
        context.close()


def every_size(page):
    for letters in LETTERS:
        page.evaluate("(size) => document.documentElement.style.fontSize = size", letters)
        for width, height in SIZES:
            page.set_viewport_size({"width": width, "height": height})
            yield f"{width} x {height}, letters {letters}"


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("language", ["en", "hi"])
def test_each_part_has_its_own_ground_space_and_heading(start, theme, language):
    page = start(language, theme)
    for size in every_size(page):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), size
        assert page.evaluate(CUT_OFF) == [], size
        parts = page.evaluate(PARTS)
        assert len(parts) == 10
        for one in parts:
            where = f"{one['name']} at {size}"
            assert one["titles"] == 1 and one["readable"] >= 4.5, f"{where}: {one['readable']}"
            assert one["round"] >= 1.9 * one["letters"] and one["title"] - one["top"] >= 3.9 * one["letters"], where
        for before, after in pairwise(parts):
            where = f"{before['name']} and {after['name']} at {size}"
            assert after["top"] < before["bottom"], where
            assert sum(abs(a - b) for a, b in zip(before["grounds"][-1][:3], after["grounds"][0][:3], strict=True)) >= 40, where
    assert page.trouble == []


def test_the_dark_theme_of_the_other_pages_is_kept_on_the_start_page(start):
    ground = "getComputedStyle(document.querySelector('.people')).backgroundColor"
    bright, dark = start(), start(theme="dark")
    assert bright.evaluate(ground) == "rgb(247, 234, 208)" and dark.evaluate(ground) == "rgb(44, 64, 95)"
