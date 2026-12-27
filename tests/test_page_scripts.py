"""What the scripts of the pages do with typed words, dates and slow answers, in a real browser on the demo."""

import re
from datetime import date, timedelta

import pytest
from playwright.sync_api import expect
from sqlmodel import Session

from app.deps import site_now
from app.models import Challan
from app.samples import SAYINGS
from tests.test_first_page import address  # noqa: F401
from tests.test_phone_screens import chrome, open_at, site  # noqa: F401

FULL_DAY, DANGER = (next(one for one in SAYINGS.values() if one.get("label") == label) for label in ("A full day and overtime", "A danger"))
OPENING, NOT_OPENED = "Opening", "This day could not be opened. Close and try again."


@pytest.fixture
def page(chrome, address):  # noqa: F811
    context = chrome.new_context(viewport={"width": 1280, "height": 850}, base_url=address, service_workers="block")
    context.set_default_timeout(8000)
    yield context.new_page()
    context.close()


@pytest.fixture
def talk(page):
    page.goto("/try?language=en-IN")
    return page.get_by_label("Type instead of speaking")


def test_a_daily_report_is_read_aloud(page):
    problems = []
    page.on("pageerror", problems.append)
    page.add_init_script("window.played = 0; window.Audio = class extends Audio { constructor(clip) { super(clip); window.played++; } }")
    page.goto("/reports/new")
    page.get_by_role("button", name="Use a ready example").click()
    expect(page.get_by_role("button", name="Save this report")).to_be_visible()
    page.wait_for_timeout(300)
    assert problems == [] and page.evaluate("window.played") > 0


def test_words_typed_while_the_agent_thinks_stay(page, talk):
    held = []
    page.route("**/turns", held.append)
    page.get_by_role("button", name=FULL_DAY["label"], exact=True).click()
    expect(page.locator("#log [data-pending]").first).to_be_visible()
    talk.fill(DANGER["english"])
    talk.press("Enter")
    held[0].continue_()
    expect(page.locator("#log [data-did]")).to_have_count(1)
    expect(talk).to_have_value(DANGER["english"])
    page.unroute("**/turns")
    talk.press("Enter")
    expect(page.locator("#log")).to_contain_text("being checked with the worker")
    expect(talk).to_have_value("")


def test_a_short_break_sends_the_same_words_again(page, talk):
    page.route("**/turns", lambda route: route.abort(), times=1)
    with page.expect_event("requestfailed"):
        page.get_by_role("button", name=FULL_DAY["label"], exact=True).click()
    talk.fill(DANGER["english"])
    expect(page.locator("#log [data-did]")).to_have_count(1)
    expect(page.locator("#log")).to_contain_text(FULL_DAY["english"])
    expect(talk).to_have_value(DANGER["english"])


def test_changed_words_are_not_lost_when_sent_again(page, talk):
    def lose_the_answer(route):
        route.fetch()
        route.abort()

    page.route("**/turns", lose_the_answer)
    page.get_by_role("button", name=FULL_DAY["label"], exact=True).click()
    again = page.get_by_role("button", name="Send again")
    expect(again).to_be_visible()
    talk.fill(DANGER["english"])
    page.unroute("**/turns")
    again.click()
    expect(page.locator("#log")).to_contain_text("being checked with the worker")


def test_a_recording_goes_again_and_typed_words_wait_for_the_next_turn(page, talk):
    page.route("**/turns", lambda route: route.abort())
    page.get_by_role("button", name=FULL_DAY["label"], exact=True).click()
    again = page.get_by_role("button", name="Send again")
    expect(again).to_be_visible()
    page.evaluate("""() => {
        const files = new DataTransfer();
        files.items.add(new File(["sound"], "speech"));
        document.getElementById("talk").elements.audio.files = files.files;
    }""")
    talk.fill(DANGER["english"])
    with page.expect_request("**/turns") as sent:
        again.click()
    assert b'filename="speech"' in sent.value.post_data_buffer
    expect(talk).to_have_value(DANGER["english"])


@pytest.mark.parametrize("leave_with", ["Enter", "Tab"])
def test_a_typed_date_is_sent_when_it_is_whole(page, leave_with):
    # The same in every order of day and month.
    day = date(site_now().year - 1, 6, 6)
    page.goto("/attendance?show=all")
    before, box = page.url, page.locator("main [name=day]")
    box.focus()
    page.keyboard.type(f"{day:%m%d%Y}", delay=30)
    page.wait_for_timeout(300)
    assert page.url == before
    # The date has three parts and a button for the calendar.
    for _ in range(1 if leave_with == "Enter" else 2):
        page.keyboard.press(leave_with)
    expect(page).to_have_url(re.compile(f"day={day}$"))
    expect(page.locator("main [name=day]")).to_have_value(str(day))


@pytest.mark.parametrize(("path", "heading"), [("/reports", "Daily reports"), ("/attendance", "Attendance")])
def test_a_date_from_the_calendar_opens_at_once_and_can_be_cleared(page, path, heading):
    day = site_now().date() - timedelta(2)
    page.goto(path)
    box = page.locator("main [name=day]")
    box.fill(str(day))
    expect(page).to_have_url(re.compile(f"day={day}$"))
    box.fill("")
    expect(page).not_to_have_url(re.compile("day="))
    expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()


def test_a_date_can_be_cleared_with_the_keys(page):
    page.goto(f"/reports?day={site_now().date() - timedelta(2)}")
    page.locator("main [name=day]").focus()
    for key in ("Backspace", "Tab", "Backspace", "Tab", "Backspace", "Enter"):
        page.keyboard.press(key)
    expect(page).not_to_have_url(re.compile("day="))
    expect(page.get_by_role("heading", name="Daily reports", exact=True)).to_be_visible()


@pytest.mark.parametrize("answer", ["lost", "broken"])
def test_a_day_that_cannot_be_opened_says_so(page, answer):
    page.route("**/edit?*", lambda route: route.abort() if answer == "lost" else route.fulfill(status=500))
    page.goto("/attendance")
    page.locator("table [data-open=edit]").first.click()
    expect(page.locator("#edit")).to_contain_text(NOT_OPENED)
    expect(page.get_by_text(NOT_OPENED)).to_be_visible()


def test_the_window_of_a_day_never_shows_the_day_before_it(page):
    page.goto("/attendance")
    days, body = page.locator("table [data-open=edit]"), page.locator("#edit-body")
    held = []
    days.first.click()
    expect(body.locator("form").first).to_be_visible()
    page.keyboard.press("Escape")
    page.route("**/edit?*", held.append)
    days.last.click()
    expect(body).to_have_text(OPENING)
    page.keyboard.press("Escape")
    # The answer for the last one comes late, when the first is open again.
    days.first.click()
    page.wait_for_timeout(200)
    for route in reversed(held):
        route.continue_()
        page.wait_for_timeout(300)
    first = days.first.get_attribute("hx-get").split("/")[2]
    expect(body.locator(f'form[action^="/attendance/{first}?"]')).to_have_count(1)
    expect(page.get_by_text(NOT_OPENED)).to_be_hidden()


def test_a_delivery_note_says_when_it_is_not_connected(open_at, site):  # noqa: F811
    with Session(site[1].state.engine) as session:
        session.add(Challan(id="slow", site_id=1, job_id="slow"))
        session.commit()
    page = open_at(390)
    page.route("**/stock/challans/slow", lambda route: route.abort() if route.request.resource_type == "xhr" else route.continue_())
    page.goto("/stock/challans/slow")
    expect(page.get_by_text("Not connected. Trying again.")).to_be_visible()
