"""The pages in a real browser at phone and tablet sizes, with a faked microphone and faked Sarvam calls."""

import base64
import io
import os
import re
import socket
import threading
import time
import wave
from datetime import timedelta
from uuid import uuid4

import pytest
import uvicorn
from playwright.sync_api import Error, expect, sync_playwright
from sqlmodel import Session, select

from app.budget import Replies
from app.config import Settings
from app.db import make_engine
from app.deps import site_now
from app.languages import LANGUAGES
from app.main import create_app
from app.models import Answer, PlanLine, Report, Site, Supplier, utc_now
from app.sample_week import fill
from app.seed import seed
from tests.conftest import PASSWORD, FakeOutbound, FakeSarvam

PAGES = (
    "/", "/summary", "/attendance", "/review", "/plan", "/work-round", "/khabar", "/requests", "/visitors", "/workers", "/workers/1", "/workers/new",
    "/wages", "/wages/1", "/issues", "/reports", "/reports/new", "/stock", "/gear", "/announcements", "/announcements/new",
    "/voice", "/calls", "/changes", "/print/week", "/print/incident/1", "/settings", "/settings/supervisors", "/help",
    "/emergency", "/search?q=railing", "/suppliers", "/sales", "/sales/project", "/sales/talk",
)

# What a finger could miss. A link inside a sentence is left out, and a tick box counts with its words.
# A tall one, like a day in a row of seven, may be narrower.
SMALL = """() => [...document.querySelectorAll("a, button, summary, select, textarea, input:not([type=hidden])")]
  .filter((e) => e.checkVisibility({ visibilityProperty: true }) && !e.closest("footer") && !e.matches(".sr-only"))
  .filter((e) => !(e.tagName === "A" && getComputedStyle(e).display === "inline"))
  .map((e) => [(/radio|checkbox/.test(e.type) && e.closest("label")) || e, e])
  .map(([box, e]) => [box.getBoundingClientRect(), e])
  .filter(([box]) => box.width > 1 && (box.height < 43.5 || box.width < (box.height < 56 ? 40 : 32)))
  .map(([box, e]) => `${Math.round(box.width)}x${Math.round(box.height)} ${e.name || e.textContent.trim().slice(0, 30)}`)"""

# Words past the edge of the screen, also where a box hides them and nothing scrolls. The head of a table is only for screen readers here.
CUT = """() => [...document.querySelectorAll("main *")]
  .filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) || e.matches("input:not([type=hidden]), button"))
  .filter((e) => e.checkVisibility({ visibilityProperty: true }) && !e.closest("thead, .sr-only"))
  .filter((e) => { for (let p = e; p; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowX)) return false; return true; })
  .filter((e) => e.getBoundingClientRect().width > 1 && e.getBoundingClientRect().right > document.documentElement.clientWidth + 1)
  .map((e) => `cut off: ${e.name || e.textContent.trim().slice(0, 30)}`)"""


def a_second_of_silence():
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setparams((1, 2, 8000, 8000, "NONE", ""))
        sound.writeframes(bytes(16000))
    return base64.b64encode(file.getvalue()).decode()


class SpeakingSarvam(FakeSarvam):
    broken_sound = False

    def speak(self, text, language, codec="wav"):
        return ["UklGRg=="] if self.broken_sound else [a_second_of_silence()]


@pytest.fixture(scope="module")
def chrome():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(
                channel="chrome",
                args=["--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required", "--disable-audio-output"],
            )
        except Error:
            if os.environ.get("CI"):
                raise
            pytest.skip("Chrome is not installed")
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    engine = make_engine(f"sqlite:///{tmp_path_factory.mktemp('site') / 'week.db'}")
    settings = Settings(_env_file=None, agent_secret="agent-test", console_password=PASSWORD, morning_summary="off")
    app = create_app(settings, engine=engine, sarvam=SpeakingSarvam(), outbound=FakeOutbound())
    with Session(engine) as session:
        seed(session, site_now().date())
        fill(session, site_now())
        session.get(Site, 1).line_number = "+15550100000"
        line = session.exec(select(PlanLine)).first()
        line.done_at, line.done_in_call = utc_now(), "a-call"
        session.commit()
    listener = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://localhost:{listener.getsockname()[1]}", app
    server.should_exit = True
    thread.join(10)


# A microphone that gives one even tone, or nothing at all.
MICROPHONE = """(loud) => { navigator.mediaDevices.getUserMedia = async () => {
  const context = new AudioContext(), tone = context.createOscillator(), level = context.createGain(), out = context.createMediaStreamDestination();
  level.gain.value = loud;
  tone.connect(level).connect(out);
  tone.start();
  return out.stream;
} }"""


@pytest.fixture
def open_at(chrome, site):
    address, _ = site
    opened = []

    def use(width, height=800, language="en", theme="light", microphone=True):
        context = chrome.new_context(
            base_url=address, viewport={"width": width, "height": height}, has_touch=True, is_mobile=True, reduced_motion="reduce",
            permissions=["microphone"] if microphone else [],
        )
        context.set_default_timeout(8000)
        context.add_init_script(f"localStorage.setItem('theme', '{theme}')")
        context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
        opened.append(context)
        page = context.new_page()
        page.goto("/login")
        page.fill("[name=password]", PASSWORD)
        page.click("main form button")
        page.wait_for_url(f"{address}/")
        return page

    yield use
    for context in opened:
        context.close()


@pytest.mark.parametrize(("width", "language", "theme"), [
    (320, "en", "dark"), (360, "hi", "dark"), (390, "en", "light"), (430, "hi", "light"), (768, "en", "dark"),
])
def test_every_page_fits_and_can_be_tapped(open_at, width, language, theme):
    page = open_at(width, language=language, theme=theme)
    problems = []
    page.on("pageerror", lambda error: problems.append(f"{page.url} {error}"))
    for path in PAGES:
        answer = page.goto(path)
        assert answer.status == 200, path
        sideways = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        if sideways > 0:
            problems.append(f"{path} scrolls {sideways} sideways")
        problems += [f"{path} {small}" for small in page.evaluate(SMALL) + page.evaluate(CUT)]
    # In full, because a list is cut short in the report.
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("width", [320, 768])
@pytest.mark.parametrize(("language", "theme"), [("en", "dark"), ("hi", "light")])
def test_the_answer_to_a_request_fits_and_can_be_tapped(open_at, site, width, language, theme):
    """With a long question, a long answer and every part of the page on it."""
    with Session(site[1].state.engine) as session:
        report = Report(draft_id=str(uuid4()), worker_id=1, topic="advance", amount_paise=200_000, routed_to="manager", said="x")
        session.add(report)
        session.flush()
        tried = [{"at": "2026-12-25T10:00:00+00:00", "result": "no_answer"}]
        session.add(Answer(
            worker_id=1, report_id=report.id, kind="question", words="How much do you need this week? " * 6, spoken="कितना चाहिए? " * 12,
            language="hi-IN", status="answered", tries=tried * 2, said="मुझे दो हज़ार रुपये चाहिए " * 8,
        ))
        session.commit()
        address = f"/answers/report/{report.id}"
    page = open_at(width, language=language, theme=theme)
    page.goto(address)
    expect(page.locator("textarea[name=words]")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    assert page.evaluate(SMALL) == []


def test_the_menu_and_the_danger_alert_fit_a_small_phone(open_at):
    page = open_at(360, 640)
    page.evaluate("localStorage.setItem('dangers-seen-1', '[]')")
    page.reload()
    alarm = page.locator("#alarm > div")
    expect(alarm).to_be_visible()
    box = alarm.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 360 and box["y"] + box["height"] <= 640
    alarm.get_by_role("button", name="Close").click()
    page.get_by_role("button", name="More").click()
    menu = page.locator("#more")
    expect(menu).to_be_visible()
    page.wait_for_timeout(400)
    box = menu.bounding_box()
    assert box["y"] >= 0 and box["y"] + box["height"] <= 640.5
    menu.get_by_role("link", name="Settings").click()
    expect(page.get_by_role("heading", name="Settings", exact=True)).to_be_visible()


@pytest.mark.parametrize("height", [640, 844])
def test_a_call_fills_the_phone_and_shows_each_state(open_at, site, height):
    site[1].state.sarvam.script = {"said": "हाँ जी"}
    page = open_at(360, height)
    page.goto("/voice")
    start = page.get_by_role("button", name="Start call")
    bar = page.get_by_role("navigation", name="Quick").bounding_box()
    assert start.bounding_box()["y"] + start.bounding_box()["height"] <= bar["y"]
    start.click()
    talk, button = page.locator("#talk"), page.get_by_role("button", name="Speak", exact=True)
    expect(talk).to_have_attribute("data-state", "speaking")
    expect(talk).to_have_attribute("data-state", "ready")
    page.evaluate(MICROPHONE, 0.05)
    line, big = page.locator("#line").bounding_box(), button.bounding_box()
    assert (line["x"], line["y"], line["width"], line["height"]) == (0, 0, 360, height)
    assert big["width"] >= 64 and big["y"] + big["height"] < height
    assert page.locator("#log").bounding_box()["height"] > 150
    button.click()
    expect(talk).to_have_attribute("data-state", "listening")
    page.wait_for_timeout(300)
    button.click()
    expect(page.locator("#log .bubble")).to_have_count(3)
    expect(talk).to_have_attribute("data-state", "ready")
    page.get_by_role("button", name="Hear it again").click()
    expect(talk).to_have_attribute("data-state", "speaking")
    page.get_by_role("link", name="End").click()
    expect(page.get_by_text("Who is calling?")).to_be_visible()


@pytest.mark.parametrize(("loud", "is_sent"), [(0, False), (0.002, False), (0.05, True)])
def test_silence_is_never_sent_as_a_yes(open_at, site, loud, is_sent):
    site[1].state.sarvam.script = {"said": "हाँ जी"}
    page = open_at(390)
    page.goto("/voice")
    page.get_by_role("button", name="Start call").click()
    talk, button = page.locator("#talk"), page.get_by_role("button", name="Speak", exact=True)
    expect(talk).to_have_attribute("data-state", "ready")
    turns = []
    page.on("request", lambda request: turns.append(request.url) if request.url.endswith("/turns") else None)
    page.evaluate(MICROPHONE, loud)
    button.click()
    expect(talk).to_have_attribute("data-state", "listening")
    page.wait_for_timeout(700)
    button.click()
    if is_sent:
        expect(page.locator("#log .bubble")).to_have_count(3)
    else:
        expect(talk).to_have_attribute("data-state", "unheard")
        expect(page.locator("#talk [data-status]")).to_have_text(LANGUAGES["hi-IN"]["say"]["say_again"][0])
        expect(button).to_be_enabled()
    assert len(turns) == int(is_sent)


def test_a_reply_that_cannot_be_played_does_not_hold_up_the_call(open_at, site, monkeypatch):
    monkeypatch.setattr(site[1].state.sarvam, "broken_sound", True)
    page = open_at(390)
    page.goto("/voice")
    page.get_by_role("button", name="Start call").click()
    expect(page.locator("#talk")).to_have_attribute("data-state", "ready")


def test_a_blocked_microphone_says_what_to_do(open_at):
    page = open_at(390, microphone=False)
    page.goto("/voice")
    page.get_by_role("button", name="Start call").click()
    page.evaluate("() => { navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('', 'NotAllowedError')) }")
    page.get_by_role("button", name="Speak", exact=True).click()
    expect(page.get_by_text("The microphone is blocked")).to_be_visible()
    expect(page.locator("#talk [data-status]")).to_have_text("Allow the microphone to speak")


def test_without_internet_nothing_is_shown_as_saved(open_at):
    page = open_at(390)
    page.goto("/voice")
    page.evaluate("navigator.serviceWorker.ready.then(() => true)")
    page.get_by_role("button", name="Start call").click()
    expect(page.locator("#talk")).to_have_attribute("data-state", "ready")
    page.evaluate(MICROPHONE, 0.05)
    page.context.set_offline(True)
    expect(page.locator("#offline")).to_be_visible()
    button = page.get_by_role("button", name="Speak", exact=True)
    button.click()
    page.wait_for_timeout(300)
    button.click()
    expect(page.locator("#talk")).to_have_attribute("data-state", "offline")
    expect(page.locator("#log .bubble")).to_have_count(1)
    page.goto("/attendance")
    expect(page.get_by_role("heading", name="No internet")).to_be_visible()
    page.context.set_offline(False)
    page.get_by_role("link", name="Try again").click()
    expect(page.get_by_role("heading", name="Today on site")).to_be_visible()


def test_the_language_of_an_unknown_caller_is_kept(open_at):
    page = open_at(390)
    page.goto("/voice")
    choice = page.locator("select[name=language]")
    expect(choice).to_be_hidden()
    page.get_by_text("Unknown number").click()
    choice.select_option("ta-IN")
    page.reload()
    page.get_by_text("Unknown number").click()
    expect(choice).to_have_value("ta-IN")
    page.get_by_role("button", name="Start call").click()
    expect(page.locator("#log .bubble")).to_have_attribute("lang", "ta")


def test_the_call_button_shows_only_when_a_number_is_set_and_never_in_the_demo(client, db):
    assert "tel:" not in client.get("/voice").text
    db.get(Site, 1).line_number = "+15550100000"
    db.commit()
    assert 'href="tel:+15550100000"' in client.get("/voice").text
    client.app.state.demo = True
    assert "tel:" not in client.get("/voice").text


def test_the_console_can_be_put_on_the_home_screen(client):
    page = client.get("/").text
    assert 'rel="manifest"' in page and 'rel="apple-touch-icon"' in page
    app = client.get("/static/app.webmanifest").json()
    assert (app["name"], app["display"]) == ("Site Khabar", "standalone")
    assert all(client.get(icon["src"]).headers["content-type"] == "image/png" for icon in app["icons"])
    assert client.get("/static/sw.js").headers["service-worker-allowed"] == "/"


def test_the_buttons_of_a_pretended_call_stay_while_the_voice_plays(open_at, site, monkeypatch):
    with Session(site[1].state.engine) as session:
        report = Report(draft_id=str(uuid4()), worker_id=1, topic="advance", amount_paise=200_000, routed_to="manager", said="x")
        session.add(report)
        session.flush()
        given = Answer(worker_id=1, report_id=report.id, kind="approved", words="Yes", spoken="हाँ", language="hi-IN", status="waiting", mode="demo")
        session.add(given)
        session.commit()
        address = f"/answers/{given.id}/play"
    page = open_at(390)
    monkeypatch.setitem(site[1].state._state, "demo", True)
    page.goto(address)
    page.click("[value=pick_up]")
    page.locator("audio").wait_for()
    page.locator("audio").evaluate("async (sound) => { while (!sound.currentTime) await new Promise((next) => setTimeout(next, 50)); }")
    expect(page.locator("[name=words][required]")).to_be_visible()
    expect(page.locator("[value=hang_up]")).to_be_visible()


def test_the_made_up_challan_opens_with_a_real_tap(open_at, site, monkeypatch):
    page = open_at(390)
    monkeypatch.setitem(site[1].state._state, "demo", True)
    page.goto("/stock")
    page.click("[data-open=photo]")
    page.click("[name=made_up]")
    expect(page.locator("#challan [name=supplier]")).to_have_value("Sample Traders")


@pytest.mark.parametrize(("width", "language", "theme"), [(320, "en", "dark"), (390, "hi", "light")])
def test_every_step_with_the_suppliers_fits_and_can_be_tapped(open_at, site, monkeypatch, width, language, theme):
    """From the request to the delivery, with real taps."""
    with Session(site[1].state.engine) as session:
        report = Report(draft_id=str(uuid4()), worker_id=1, topic="material", item="Cement", quantity="50 bags", routed_to="manager", said="x")
        names = [("Sample Traders", "hi-IN"), ("Sample Cement Depot", "mr-IN"), ("Example Building Supplies", "hi-IN")]
        if not session.exec(select(Supplier)).first():
            session.add_all(Supplier(site_id=1, name=name, phone="+910000100071", language=spoken, agreed_to_calls=True) for name, spoken in names)
        session.add(report)
        session.commit()
        address = f"/suppliers/ask/{report.id}"
    page = open_at(width, language=language, theme=theme)
    # The demo has no page to sign in, so it begins after that.
    monkeypatch.setitem(site[1].state._state, "demo", True)
    problems = []

    def look(step):
        if page.evaluate("document.documentElement.scrollWidth") > width:
            problems.append(f"{step} scrolls sideways")
        problems.extend(f"{step} {small}" for small in page.evaluate(SMALL))

    page.goto("/suppliers")
    look("list")
    page.goto(address)
    look("choose")
    for box in page.locator("[name=supplier]").all():
        box.check()
    page.click(f"form[action='{address}'] button")
    page.locator("a[href*='pick=']").first.wait_for()
    look("answers")
    page.click("form[action*='/play'] button >> nth=0")
    page.locator("[value=pick_up]").wait_for()
    look("ringing")
    page.click("[value=pick_up]")
    page.locator("[name=words]:not([type=hidden])").wait_for()
    look("talking")
    page.goto(address)
    page.locator("article, li, section, div").filter(has=page.get_by_role("heading", name="Sample Traders")).locator("a[href*='pick=']").last.click()
    page.locator("#confirm").wait_for()
    look("pick")
    page.click("form[action$='/order'] button")
    page.locator("#order").wait_for()
    look("ordered")
    page.goto("/stock")
    page.click("[data-open=photo]")
    page.click("[name=made_up]")
    page.locator("#challan #order").wait_for()
    look("challan")
    # The same challan is not taken twice, and this site has more than one test.
    page.fill("#challan [name=number]", f"DC-{width}")
    page.click("#challan form button >> nth=0")
    page.wait_for_url("**/stock")
    page.goto(address)
    look("delivered")
    assert page.locator(".notice-warn li").count() == 1
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("width", [320, 360, 390, 768, 1440])
def test_the_news_fits_with_every_line_open(open_at, width, language, theme):
    page = open_at(width, language=language, theme=theme)
    for address in ("/khabar", f"/khabar?day={site_now().date() - timedelta(days=1)}"):
        page.goto(address)
        page.evaluate("document.querySelectorAll('main details').forEach((one) => (one.open = true))")
        assert page.locator("main details[open]").count() > 5
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.evaluate(CUT) == [] and page.evaluate(SMALL) == []


@pytest.mark.parametrize("language", ["en", "hi"])
def test_the_news_fits_with_large_letters(open_at, language):
    page = open_at(360, language=language)
    page.goto("/khabar")
    page.add_style_tag(content="html { font-size: 200% }")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") and page.evaluate(CUT) == []


def hear_the_news(page):
    asked = []
    page.on("request", lambda one: asked.append(one.url.partition("/khabar/")[2]) if one.url.endswith(".mp3") else None)
    page.goto("/khabar")
    assert asked == [], "nothing is spoken before a tap"
    page.get_by_role("button", name="Listen to the news").click()
    return asked


def test_the_news_is_read_line_by_line_and_stops_with_a_tap(open_at, site):
    site[1].state.news_sound = Replies()
    page = open_at(390)
    asked = hear_the_news(page)
    lines = page.locator("[data-sound]")
    for number in range(3):
        expect(lines.nth(number)).to_have_class(re.compile("news-heard"))
        expect(page.locator(".news-heard")).to_have_count(1)
    page.get_by_role("button", name="Stop").click()
    expect(page.locator(".news-heard")).to_have_count(0)
    expect(page.get_by_role("button", name="Listen to the news")).to_be_visible()
    page.wait_for_timeout(1500)
    expect(page.locator(".news-heard")).to_have_count(0)
    in_order = [address.partition("/khabar/")[2] for address in lines.evaluate_all("all => all.map((one) => one.dataset.sound)")]
    assert list(dict.fromkeys(asked)) == in_order[: len(set(asked))] and len(set(asked)) <= 4 < len(in_order)


def test_the_news_is_read_to_its_end(open_at, site):
    site[1].state.news_sound = Replies()
    page = open_at(390)
    asked = hear_the_news(page)
    lines = page.locator("[data-sound]")
    expect(lines.last).to_have_class(re.compile("news-heard"), timeout=30_000)
    expect(page.locator(".news-heard")).to_have_count(0)
    assert len(set(asked)) == lines.count() and page.locator("#no-sound").is_hidden()


def test_one_line_of_the_news_that_is_gone_is_left_out(open_at, site):
    site[1].state.news_sound = Replies()
    page = open_at(390)
    page.goto("/khabar")
    lines = page.locator("[data-sound]")
    gone = lines.nth(2).get_attribute("data-sound")
    page.route(f"**{gone}", lambda route: route.fulfill(status=404))
    page.get_by_role("button", name="Listen to the news").click()
    expect(lines.nth(3)).to_have_class(re.compile("news-heard"))
    expect(lines.last).to_have_class(re.compile("news-heard"), timeout=30_000)
    expect(page.locator(".news-heard")).to_have_count(0)
    assert page.locator("#no-sound").is_hidden()


@pytest.mark.parametrize("has_voice", [True, False])
def test_a_danger_whose_sound_fails_is_never_left_out_without_a_word(open_at, site, has_voice):
    site[1].state.news_sound = Replies()
    page = open_at(390)
    page.goto("/khabar")
    notice = page.locator("[data-unheard]").first
    line = page.locator("[data-words^='danger '][data-sound]").first
    said, asked = notice.get_attribute("data-unheard"), []
    page.on("request", lambda one: asked.append(one.url))
    page.route(f"**{line.get_attribute('data-sound')}", lambda route: route.fulfill(status=503))
    if not has_voice:
        page.route(f"**{said}", lambda route: route.fulfill(status=503))
    expect(notice).to_be_hidden()
    page.get_by_role("button", name="Listen to the news").click()
    expect(notice).to_have_text("A danger could not be read aloud. Please read it on the page.")
    expect(notice).to_be_visible()
    # The news goes on, and what is written stays.
    expect(page.locator("[data-sound]").last).to_have_class(re.compile("news-heard"), timeout=30_000)
    expect(page.locator(".news-heard")).to_have_count(0)
    expect(notice).to_be_visible()
    assert any(url.endswith(said) for url in asked) and page.locator("#no-sound").is_hidden()


def test_news_that_cannot_be_heard_says_so(open_at, site, monkeypatch):
    site[1].state.news_sound = Replies()
    monkeypatch.setattr(site[1].state.sarvam, "broken_sound", True)
    page = open_at(390)
    hear_the_news(page)
    expect(page.locator("#no-sound")).to_be_visible()
    expect(page.get_by_role("button", name="Listen to the news")).to_be_visible()
    expect(page.locator(".news-heard")).to_have_count(0)
