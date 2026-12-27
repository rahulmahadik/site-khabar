"""The talk on a phone in a real installation, where the manager signs in and the ready sentences of the demo are not there."""

import re

from playwright.sync_api import expect

from app.deps import site_now
from tests.test_phone_screens import MICROPHONE, chrome, open_at, site  # noqa: F401
from tests.test_phone_talk import WRONG

FULL_DAY = {"day": "today", "part": "full", "overtime_said": True, "overtime_hours": 2, "overtime_minutes": 0}


def test_what_was_noted_is_in_sight_and_home_asks_before_it_leaves(open_at, site, monkeypatch):  # noqa: F811
    # Just after midnight "today" is the day before, and that one is already in the book of the sample.
    monkeypatch.setitem(site[1].dependency_overrides, site_now, lambda: site_now().replace(hour=15, minute=0))
    site[1].state.sarvam.script = {"said": "पूरा दिन और दो घंटे ओवरटाइम", "attendance": 0.95}
    site[1].state.sarvam.records = [FULL_DAY]
    page = open_at(360, 640)
    asked = []
    page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
    page.goto("/voice")
    page.get_by_role("button", name="Start call").click()
    expect(page.locator("#talk")).to_have_attribute("data-state", "ready")
    expect(page.locator("#noted")).to_be_hidden()
    page.evaluate(MICROPHONE, 0.05)
    speak = page.get_by_role("button", name="Speak", exact=True)
    speak.click()
    page.wait_for_timeout(300)
    speak.click()
    expect(page.locator("#noted")).to_contain_text("Attendance")
    assert page.evaluate(WRONG) == []
    home = page.locator("#line > header").get_by_role("link", name="Home", exact=True)
    home.tap()
    expect(page.locator("#log")).to_be_visible()
    assert len(asked) == 1 and "not saved yet" in asked[0]
    page.locator("#noted a").tap()
    expect(page.locator("#record")).to_contain_text(re.compile("Overtime", re.IGNORECASE))
