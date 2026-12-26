"""Console pages use the width of the screen, and the logo leads home from everywhere."""

import re

import pytest
from playwright.sync_api import expect

from tests.conftest import PASSWORD
from tests.test_demo import demo  # noqa: F401
from tests.test_phone_screens import chrome, open_at, site  # noqa: F401

# Pages that once stood in one narrow column.
WIDE = ("/settings", "/reports", "/workers/1", "/workers/1/edit", "/workers/new", "/announcements", "/search?q=a", "/help", "/emergency")
BRAND = re.compile(r'<a (?:class="name" )?href="([^"]+)"[^>]*aria-label="([^"]+)"')
A_BROWSER = {"Accept": "text/html"}
# How much of the page is used from side to side, by its cards.
USED = """() => {
  const main = document.querySelector("main"), style = getComputedStyle(main), room = main.getBoundingClientRect();
  const cards = [...main.querySelectorAll(".panel")].map((card) => card.getBoundingClientRect()).filter((box) => box.width);
  const left = room.left + parseFloat(style.paddingLeft), right = room.right - parseFloat(style.paddingRight);
  return (Math.max(...cards.map((box) => box.right)) - Math.min(left, ...cards.map((box) => box.left))) / (right - left);
}"""


@pytest.fixture
def desk(chrome, site):  # noqa: F811
    context = chrome.new_context(base_url=site[0], viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page = context.new_page()
    page.goto("/login")
    page.fill("[name=password]", PASSWORD)
    page.click("main form button")
    page.wait_for_url(f"{site[0]}/")
    yield page
    context.close()


@pytest.mark.parametrize("width", [1280, 1440, 1920])
def test_the_right_half_of_a_wide_screen_is_used(desk, width):
    desk.set_viewport_size({"width": width, "height": 900})
    for path in WIDE:
        desk.goto(path)
        assert desk.evaluate(USED) > 0.97, path
        assert desk.evaluate("document.documentElement.scrollWidth <= innerWidth"), path


def test_settings_has_two_even_columns_and_a_list_that_stays(desk):
    desk.goto("/settings")
    left, right = (column.bounding_box() for column in desk.locator(".settings-cards > div").all())
    assert right["x"] > left["x"] + left["width"]
    heights = [desk.evaluate("(at) => { const all = [...document.querySelectorAll('.settings-cards > div')[at].children].filter((one) => one.offsetHeight); return all.at(-1).getBoundingClientRect().bottom }", at) for at in (0, 1)]
    assert abs(heights[0] - heights[1]) < 0.35 * max(heights)
    assert max(card.bounding_box()["width"] for card in desk.locator(".settings-cards .panel").all()) < 600
    parts = desk.get_by_role("navigation", name="Parts of this page")
    parts.get_by_role("link", name="Poster").click()
    expect(desk.get_by_role("heading", name="Poster for visitors")).to_be_in_viewport()
    expect(parts.get_by_role("link", name="Danger sound")).to_be_in_viewport()
    for link in parts.get_by_role("link").all():
        assert desk.locator(link.get_attribute("href")).count() == 1


def test_save_is_in_sight_while_the_form_is_long(desk, open_at):  # noqa: F811
    phone = open_at(390, 700)
    for page in (desk, phone):
        page.goto("/settings")
        page.locator("#this-site [name=name]").scroll_into_view_if_needed()
        expect(page.locator("#this-site").get_by_role("button", name="Save")).to_be_in_viewport(ratio=1)
        page.locator("#this-site [name=unknown_calls]").focus()
        field, bar = page.locator("#this-site [name=unknown_calls]").bounding_box(), page.locator("#this-site .save-bar").bounding_box()
        assert field["y"] + field["height"] <= bar["y"]


def test_on_a_phone_the_parts_are_a_row_above_one_column(open_at):  # noqa: F811
    page = open_at(390)
    page.goto("/settings")
    links = [link.bounding_box() for link in page.locator("[data-parts] a").all()]
    assert len({round(box["y"]) for box in links}) == 1 and links[0]["y"] < page.locator("#this-site").bounding_box()["y"]
    assert len({round(card.bounding_box()["x"]) for card in page.locator(".settings-cards .panel").all()}) == 1


@pytest.mark.parametrize("path", ["/", "/settings", "/voice", "/workers/1", "/nothing-here"])
def test_the_logo_leads_to_today(client, path):
    page = client.get(path, headers=A_BROWSER).text
    found = BRAND.findall(page)
    # One in the menu, and one above the page on a phone.
    assert found and set(found) == {("/", "Site Khabar, home page")}
    assert "<title>Today" in client.get("/").text


def test_the_logo_leads_home_on_the_pages_outside(visitor):
    for path in ("/login", "/nothing-here"):
        assert ("/", "Site Khabar, home page") in BRAND.findall(visitor.get(path, headers=A_BROWSER).text), path


def test_the_logo_in_the_demo(demo):  # noqa: F811
    assert BRAND.findall(demo.get("/").text) == [("#top", "Site Khabar, to the top")]
    for path in ("/today", "/try", "/settings", "/feedback/demo", "/nothing-here"):
        page = demo.get(path, headers=A_BROWSER)
        assert "/" in [address for address, name in BRAND.findall(page.text) if name.endswith("home page")], path


def test_the_logo_works_with_keys_in_the_open_and_the_closed_menu_and_on_a_phone(desk, open_at):  # noqa: F811
    home = desk.url
    for is_closed in (False, True):
        desk.goto("/settings")
        if is_closed:
            desk.locator("[data-side-toggle]").click()
        logo = desk.get_by_role("link", name="Site Khabar, home page")
        assert logo.count() == 1 and logo.evaluate("(e) => getComputedStyle(e).cursor") == "pointer"
        assert logo.bounding_box()["height"] >= 44 and logo.bounding_box()["width"] >= 44
        logo.focus()
        desk.keyboard.press("Enter")
        desk.wait_for_url(home)
    phone = open_at(360)
    phone.goto("/settings")
    phone.get_by_role("link", name="Site Khabar, home page").click()
    phone.wait_for_url(home)
