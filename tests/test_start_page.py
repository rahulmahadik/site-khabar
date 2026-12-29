"""The start page of the demo: light, readable without scripts, still when asked, and every card starts a real talk."""

import re
from html import unescape
from itertools import pairwise
from pathlib import Path

import pytest
from playwright.sync_api import expect
from sqlmodel import Session

from app.console import BEGINS
from app.front import ON_THE_CARDS
from app.models import Call
from app.samples import SAYINGS, to_say
from app.sarvam import STORED
from app.stock import levels
from app.templating import STATIC
from app.voice import who_did_what
from tests.test_demo import demo  # noqa: F401
from tests.test_first_page import address, chrome  # noqa: F401
from tests.test_story import play

PRODUCTS = ["Voice Agents", "Saaras", "Prism", "Sarvam 105B", "Token Factory", "Bulbul", "Mayura", "Dictate", "Document AI",
            "Content Studio", "Cowork"]


def test_a_reader_without_scripts_gets_every_part(demo):  # noqa: F811
    page = " ".join(unescape(demo.get("/").text).split())
    end = page.partition('<section class="last"')[2]
    for words in ("Not later. Today.", "बाद में नहीं। आज।", "Try it now.", "Advance approved", "Railing repaired", "Cement is here", "Progress reported", "Visit booked",
                  "Nobody is called from this demo.", "Made by", 'href="https://www.linkedin.com/in/rahulmahadik" target="_blank" rel="noopener"', 'href="https://github.com/rahulmahadik/site-khabar"'):
        assert end.count(words) == 1, words
    for words in ("Say it once. The site reports back.", "Put off all day.", "On a site, people say “later”.", "The agent gets it done today.",
                  "It asks every worker by itself.", "“Done” counts only when the worker says so.", "Any phone will do.", "10 Indian languages and English.", "Speak the way you speak at home.",
                  "The whole site in your pocket.", "How well it works", "Who are you on the site?", "All it can do", "A phone app for the worker and the manager", *PRODUCTS):
        assert words in page, words
    assert len(re.findall("<h1", page)) == 1
    for key in ON_THE_CARDS:
        assert f'href="/try?say={key}"' in page and SAYINGS[key]["words"]["hi-IN"] in page


@pytest.mark.parametrize("language", ["en", "hi"])
def test_each_name_on_the_first_screen_says_what_it_does(demo, language):  # noqa: F811
    demo.post("/language", data={"language": language})
    names = re.findall(r"<b>([^<]+)<small>([^<]+)</small></b>", demo.get("/").text.partition('<p class="built">')[2].partition("</p>")[0])
    assert [name.strip() for name, _ in names] == ["Voice Agents", "Saaras", "Prism", "Sarvam 105B", "Bulbul"]
    assert all(bool(re.search("[a-z]", does)) == (language == "en") for _, does in names)
    assert names[3][1] == {"en": "writes", "hi": "लिखता है"}[language]


def test_the_phone_line_and_the_talk_in_the_browser_are_told_apart(demo):  # noqa: F811
    how = unescape(demo.get("/").text).partition('id="how"')[2].partition("</section>")[0]
    assert "The number is in the hackathon entry, for the judges, and the talk here in the browser uses the same app" in how
    assert "An agent that looks into the records and answers the manager’s questions" in how
    demo.post("/language", data={"language": "hi"})
    how = demo.get("/").text.partition('id="how"')[2].partition("</section>")[0]
    assert "नंबर जजों के लिए हैकाथॉन की एंट्री में है" in how and re.findall(r"<dd>[^<]*[a-z]{3}[^<]*</dd>", how) == []
    assert "The phone line runs the same app, and its number is in the hackathon entry, for the judges." in Path("README.md").read_text("utf-8")


# Every place inside the app that the start page has ever led to, and the two of the story.
LINKS = {"/try", "/today", "/reports/new", "/help#ask", "/ask-suppliers", "/sales", "/attendance", "/wages", "/issues", "/visitors", "/help", "/work-round", "/work-round/day", "/khabar", "/watch",
         *(f"/try?say={key}" for key in ON_THE_CARDS)}


def test_no_place_is_lost_and_each_opens(demo):  # noqa: F811
    page = demo.get("/").text.partition('<div id="corner"')[0]
    assert {link for link in re.findall(r'href="(/[^"]*)"', page) if not link.startswith("/static")} == LINKS
    assert 'action="/sales/talk#line"' in page
    for link in LINKS:
        assert demo.get(link).status_code == 200, link


def test_the_first_screen_says_what_it_does_and_why_it_helps(chrome, address):  # noqa: F811
    context = chrome.new_context(viewport={"width": 390, "height": 844}, base_url=address, service_workers="block", reduced_motion="reduce")
    page = context.new_page()
    page.goto("/")
    for words in ("Say it once.", "एक बार बोल दो।", "The multilingual voice AI agent for construction companies.", "See it work", "Watch the demo", "No sign-up, no microphone, under a minute.", "Morning, supervisor speaks"):
        box = page.get_by_text(words).first.bounding_box()
        assert box["y"] >= 0 and box["y"] + box["height"] <= 844, words
    # One main button, and the demo video as a quiet second one.
    assert [link.get_attribute("href") for link in page.locator(".first .go a").all()] == ["/work-round/day", "/watch"]
    context.close()


@pytest.mark.parametrize("calm", ["reduce", "no-preference"])
@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("size", [(1366, 768), (1440, 800), (1512, 725)])
def test_the_first_screen_is_whole_at_once(chrome, address, size, language, calm):  # noqa: F811
    """Nothing to scroll for, both screens are full from the first moment, and the next part shows its top."""
    width, height = size
    context = chrome.new_context(viewport={"width": width, "height": height}, base_url=address, service_workers="block", reduced_motion=calm)
    context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
    page = context.new_page()
    page.goto("/")
    page.evaluate("document.fonts.ready.then(() => true)")
    parts = page.locator(".first :is(h1, .short, .go a, .note, .phone, .desk, .mine, .told:last-child, .row, .built a)").all()
    boxes = [part.bounding_box() for part in parts]
    assert len(boxes) == 14 and max(box["y"] + box["height"] for box in boxes) < height
    assert page.evaluate("[...document.querySelectorAll('.first :is(.mine, .told, .row, .word)')].every((one) => getComputedStyle(one).opacity === '1')")
    for screen, words in ((".phone", ".told:last-child"), (".desk", ".row:last-child")):
        outer, last = page.locator(f".first {screen}").bounding_box(), page.locator(f".first {screen} {words}").bounding_box()
        assert last["y"] + last["height"] <= outer["y"] + outer["height"], screen
    # Both sides begin at about the same height, and the row of the three people is in sight.
    assert abs(page.locator(".later").bounding_box()["y"] - page.locator(".first .phone").bounding_box()["y"]) < 40
    title = page.locator("#roles-title").bounding_box()
    assert title["y"] + title["height"] <= height
    # The Sarvam products stand on one line.
    assert page.locator(".built a").bounding_box()["height"] < 50
    context.close()


@pytest.mark.parametrize("language", ["en", "hi"])
def test_a_low_window_and_a_narrow_phone_hide_no_words(chrome, address, language):  # noqa: F811
    context = chrome.new_context(base_url=address, service_workers="block", reduced_motion="reduce")
    context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
    page = context.new_page()
    for width, height in ((1366, 657), (1366, 600), (1280, 593), (1440, 660)):
        page.set_viewport_size({"width": width, "height": height})
        page.goto("/")
        page.evaluate("document.fonts.ready.then(() => true)")
        lowest = max(box["y"] + box["height"] for box in (page.locator(f".first {part}").bounding_box() for part in (".phone", ".desk")))
        assert lowest <= page.locator(".built span").bounding_box()["y"], (width, height)
    for width in (320, 360, 390):
        page.set_viewport_size({"width": width, "height": 640})
        page.goto("/")
        page.evaluate("document.fonts.ready.then(() => true)")
        assert page.evaluate("[...document.querySelectorAll('.short, .short small, .note.one')].every((one) => one.scrollWidth <= one.clientWidth)"), width
    context.close()


@pytest.mark.parametrize("width, height", [(1440, 800), (1100, 800), (390, 844), (320, 640)])
def test_the_call_below_is_whole_from_the_first_moment(chrome, address, width, height):  # noqa: F811
    """No empty phone that fills later, no words cut, and little empty space above it."""
    context = chrome.new_context(viewport={"width": width, "height": height}, base_url=address, service_workers="block")
    page = context.new_page()
    page.goto("/")
    page.locator(".call").scroll_into_view_if_needed()
    page.wait_for_selector(".call.playing")
    assert page.evaluate("[...document.querySelectorAll('.call :is([data-at], .word)')].every((one) => getComputedStyle(one).opacity === '1')")
    assert page.evaluate("[...document.querySelectorAll('.call .screen, .call .desk')].every((one) => one.scrollHeight <= one.clientHeight + 1 && one.scrollWidth <= one.clientWidth + 1)")
    if width > 820:
        assert page.locator(".call").bounding_box()["y"] - page.locator(".jobs").bounding_box()["y"] < 90
        assert page.locator(".call").bounding_box()["height"] < height
    context.close()


@pytest.mark.parametrize("language, press", [("en", "See it work"), ("hi", "चलाकर देखें")])
def test_from_the_first_screen_into_the_story(chrome, address, language, press):  # noqa: F811
    context = chrome.new_context(viewport={"width": 390, "height": 844}, base_url=address, service_workers="block")
    context.add_cookies([{"name": "site_khabar_language", "value": language, "url": address}])
    page = context.new_page()
    page.goto("/")
    page.get_by_role("link", name=press).first.click()
    page.wait_for_url("**/work-round/day")
    assert play(page, 1) <= 7
    expect(page.locator("[data-your-answer]")).to_contain_text("Ramesh Yadav")
    context.close()


@pytest.mark.parametrize("width", [320, 360, 390, 412, 740, 768, 844, 1024, 1440])
def test_the_three_roles_stand_side_by_side(chrome, address, width):  # noqa: F811
    context = chrome.new_context(viewport={"width": width, "height": 800}, base_url=address, service_workers="block", reduced_motion="reduce")
    page = context.new_page()
    page.goto("/")
    page.locator("#roles").scroll_into_view_if_needed()
    # The letters of the part above arrive after the first scroll.
    page.wait_for_timeout(200)
    page.evaluate("document.fonts.ready.then(() => true)")
    boxes = [card.bounding_box() for card in page.locator("a.role").all()]
    assert len(boxes) == 3 and max(box["y"] for box in boxes) - min(box["y"] for box in boxes) < 1
    assert boxes[0]["x"] < boxes[1]["x"] < boxes[2]["x"] and boxes[2]["x"] + boxes[2]["width"] <= width
    assert [card.get_attribute("href") for card in page.locator("a.role").all()] == ["/try", "/work-round", "/khabar"]
    context.close()


@pytest.mark.parametrize("language, words", [
    ("en", ("Download for Android", "Open the file and allow your browser to install it.", "Release and checksum")),
    ("hi", ("Android के लिए डाउनलोड करें", "फ़ाइल खोलें और ब्राउज़र को इंस्टॉल करने की अनुमति दें।", "रिलीज़ और चेकसम")),
])
def test_the_app_can_be_downloaded(demo, language, words):  # noqa: F811
    demo.cookies.set("site_khabar_language", language)
    part = unescape(demo.get("/").text).partition('aria-labelledby="app"')[2].partition("</section>")[0]
    assert all(one in part for one in words)
    releases = "https://github.com/rahulmahadik/site-khabar/releases/latest"
    assert f'href="{releases}/download/site-khabar.apk"' in part and f'href="{releases}"' in part


YOUTUBE = "https://youtu.be/BN44aJD37GM"


@pytest.mark.parametrize("language, name, live, also", [("en", "Watch the demo", "Try it live", "Also on YouTube"), ("hi", "डेमो देखें", "ख़ुद आज़माएँ", "यूट्यूब पर भी")])
def test_the_start_page_and_the_readme_lead_to_the_video(demo, language, name, live, also):  # noqa: F811
    demo.cookies.set("site_khabar_language", language)
    [link] = re.findall(r"^\[video\]: (\S+)", Path("README.md").read_text("utf-8"), re.M)
    assert link == YOUTUBE and f'<a class="ghost" href="/watch">{name}</a>' in demo.get("/").text
    page = unescape(demo.get("/watch").text)
    assert live in page and "एक बार बोल दो।" in page and "autoplay" not in page
    # Only a link: the player of YouTube would bring its cookies to every visitor.
    assert f'<a href="{YOUTUBE}" target="_blank" rel="noopener">{also}</a>' in page and "<iframe" not in page


def seconds_of(film: bytes) -> float:
    """The head of the file holds its length and the units of a second."""
    at = film.index(b"mvhd") + 4
    units, length = (int.from_bytes(film[at + there : at + there + 4]) for there in (12, 16))
    return length / units


def test_each_part_of_the_day_lies_inside_the_video(demo):  # noqa: F811
    length = seconds_of((STATIC / "watch/film.mp4").read_bytes())
    assert list(BEGINS) == ["morning", "day", "evening"] and 60 < length < 300
    assert 0 < BEGINS["morning"] < BEGINS["day"] < BEGINS["evening"] < length - 10
    for part, second in BEGINS.items():
        page = demo.get(f"/watch?at={part}").text
        assert re.search(rf'<video src="[^"#]+film\.mp4[^"#]*#t={second}" autoplay controls', page)
        readme = Path("README.md").read_text("utf-8")
        assert f"][{part}]" in readme and f"\n[{part}]: {YOUTUBE}?t={int(second)}\n" in readme


@pytest.mark.parametrize("at", ["", "?at=", "?at=night", "?at=%22%3E"])
def test_without_a_known_part_the_video_waits_at_its_beginning(demo, at):  # noqa: F811
    page = demo.get(f"/watch{at}").text
    assert "autoplay" not in page and "#t=" not in page


def test_the_video_can_be_loaded_in_parts(demo):  # noqa: F811
    page = demo.get("/watch").text
    film, picture = re.search(r'<video src="([^"]+)"', page)[1], re.search('og:image" content="([^"]+)"', page)[1]
    part = demo.get(film, headers={"Range": "bytes=0-99"})
    assert (part.status_code, len(part.content), part.headers["content-type"]) == (206, 100, "video/mp4")
    # What the player has to know first stands at the start of the file.
    assert b"moov" in part.content and int(part.headers["content-range"].split("/")[1]) < 20_000_000
    assert "max-age" in part.headers["cache-control"] and demo.get(picture).headers["content-type"] == "image/jpeg"


@pytest.mark.parametrize("place, shown", [
    ("/try", "data-mic"), ("/reports/new", "Use a ready example"), ("/work-round", "Work round"), ("/help#ask", 'id="ask"'), ("/ask-suppliers", "Whom should the agent ask?"),
])
def test_each_person_has_a_button_to_their_own_part(demo, place, shown):  # noqa: F811
    assert f'href="{place}"' in demo.get("/").text.partition('id="roles"')[2].partition('class="app"')[0]
    page = demo.get(place)
    assert page.status_code == 200 and shown in page.text
    if place == "/ask-suppliers":
        assert "Cement" in page.text


def test_a_buyer_talks_with_one_press(demo):  # noqa: F811
    assert '<form method="post" action="/sales/talk#line" data-busy="Opening"><button><span>Talk as a buyer</span></button></form>' in demo.get("/").text
    assert demo.post("/sales/talk").status_code == 200


def test_the_answer_on_the_start_page_is_what_the_records_say(demo):  # noqa: F811
    assert "Cement is low with only 15 bags left." in demo.get("/").text
    with Session(demo.app.state.engine) as session:
        cement = next(one for one in levels(session) if one["item"].name == "Cement")
    assert (cement["left"], cement["item"].unit, cement["low"]) == (15_000, "bags", True)


def test_a_shared_link_has_words_and_a_picture(demo):  # noqa: F811
    page = demo.get("/").text
    assert re.search(r'<meta name="description" content="[^"]{50,}"', page)
    picture = re.search(r'<meta property="og:image" content="(http[^"]+)"', page)[1]
    answer = demo.get(picture)
    assert answer.status_code == 200 and answer.headers["content-type"] == "image/jpeg"
    assert 20_000 < len(answer.content) < 200_000


@pytest.mark.parametrize("key", ON_THE_CARDS)
def test_a_card_opens_the_talk_at_once_and_its_words_follow(demo, key):  # noqa: F811
    words = SAYINGS[key]["words"]["hi-IN"]
    page = unescape(demo.get(f"/try?say={key}").text)
    assert f'data-say-first="{words}"' in page and words not in page.partition('id="log"')[2].partition('id="samples"')[0]
    # Without scripts the page goes on by itself.
    page = unescape(demo.get(re.search(r'<noscript><meta http-equiv="refresh" content="0;url=([^"]+)"', page)[1]).text)
    log = page.partition('id="log"')[2].partition('id="samples"')[0]
    # No model has a key here, so the stored answer helps out and no product is named.
    assert words in log and "Understood by" not in log and "data-say-first" not in page
    if key != "danger":
        assert "Nothing is waiting." not in page and "What the worker says is noted here." not in page
        assert page.index('data-say="' + SAYINGS["done"]["words"]["hi-IN"]) < page.index('data-say="' + SAYINGS["danger"]["words"]["hi-IN"])


def test_opening_the_danger_card_alone_raises_no_alarm(demo):  # noqa: F811
    before = demo.get("/today").text.count("An electric wire is lying open")
    assert demo.get("/").status_code == 200
    assert demo.get("/today").text.count("An electric wire is lying open") == before


def test_unknown_words_in_the_address_say_nothing(demo):  # noqa: F811
    assert SAYINGS["advance"]["words"]["hi-IN"] not in demo.get("/try?say=anything").text.partition('id="log"')[2].partition('id="samples"')[0]


def test_the_line_under_an_answer_names_only_what_answered():
    everything = {"speech to text", "decisions", "chat", "text to speech"}
    assert who_did_what(everything) == ["Heard by Saaras", "Understood by Prism, Sarvam 105B", "Spoken by Bulbul"]
    assert who_did_what({"decisions"}) == ["Understood by Prism"] and who_did_what(set()) == []
    assert who_did_what(everything | {STORED}) == []


def test_nothing_more_comes_last_until_something_is_noted():
    empty, noted = Call(phone="", state="listening"), Call(phone="", state="listening", noted=[{"topic": "advance"}])
    assert to_say(empty)[-1][0] == to_say(noted)[0][0] == "Nothing more"
    assert sorted(to_say(empty)) == sorted(to_say(noted))


def test_the_first_screen_is_light(chrome, address):  # noqa: F811
    context = chrome.new_context(viewport={"width": 390, "height": 844}, base_url=address, service_workers="block")
    page = context.new_page()
    sizes = []
    page.on("requestfinished", lambda one: sizes.append(one.sizes()["responseBodySize"]))
    page.goto("/", wait_until="networkidle")
    # The test server does not compress the page, so this is more than a visitor loads.
    assert sum(sizes) < 300_000, sum(sizes)
    assert page.locator("video[src], video source[src]").count() == 0
    context.close()


@pytest.mark.parametrize("width", [320, 360, 390, 844, 1024, 1200, 1440, 1920])
@pytest.mark.parametrize("language", ["en", "hi"])
def test_nothing_sticks_out_and_nothing_moves_when_asked(chrome, address, width, language):  # noqa: F811
    context = chrome.new_context(viewport={"width": width, "height": 800}, base_url=address, service_workers="block", reduced_motion="reduce")
    page = context.new_page()
    trouble = []
    page.on("pageerror", lambda error: trouble.append(str(error)))
    page.goto("/")
    if language == "hi":
        page.locator("header form button").click()
        expect(page.locator("html")).to_have_attribute("lang", "hi")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    beside = "[...document.querySelectorAll('.numbers b small')]"
    too_long = "e => e.getClientRects().length > 1 || e.getBoundingClientRect().right > e.closest('li').getBoundingClientRect().right"
    assert page.evaluate(f"{beside}.length") == 4 and page.evaluate(f"{beside}.filter({too_long}).map(e => e.textContent)") == []
    row = page.locator(".links a").evaluate_all("all => all.map(a => a.getBoundingClientRect()).map(b => [b.left, b.right, b.top, b.height])")
    assert len(row) >= 8 and all(height >= 44 for *_, height in row) and all(b[0] - a[1] >= 16 for a, b in pairwise(row) if a[2] == b[2])
    assert page.evaluate("document.getAnimations().filter(one => one.playState === 'running').length") == 0
    expect(page.locator(".stamp")).to_have_css("opacity", "1")
    if width >= 1024:
        small = """[...document.querySelectorAll('main *')].filter(e => [...e.childNodes].some(n => n.nodeType == 3 && n.data.trim())
            && !e.closest('svg, .only-read, style, script') && parseFloat(getComputedStyle(e).fontSize) < 16).map(e => e.textContent)"""
        assert page.evaluate(small) == []
    assert trouble == []
    context.close()


@pytest.mark.parametrize("width", [1181, 1280, 1366, 1440])
@pytest.mark.parametrize("language", ["en", "hi"])
def test_the_drawings_cover_no_word(chrome, address, width, language):  # noqa: F811
    context = chrome.new_context(viewport={"width": width, "height": 860}, base_url=address, service_workers="block", reduced_motion="reduce")
    page = context.new_page()
    page.goto("/")
    if language == "hi":
        page.locator("header form button").click()
        expect(page.locator("html")).to_have_attribute("lang", "hi")
    covered = """async () => {
        await document.fonts.ready;
        const found = [], words = document.createTreeWalker(document.querySelector('.say'), NodeFilter.SHOW_TEXT);
        while (words.nextNode()) {
            const line = document.createRange();
            line.selectNodeContents(words.currentNode);
            for (const { left, right, top, height } of line.getClientRects())
                for (let x = right - 1; x > left; x -= 8)
                    if (document.elementFromPoint(x, top + height / 2)?.closest('.man *, .phone, .desk')) { found.push(words.currentNode.data.trim()); break; }
        }
        return found;
    }"""
    assert page.evaluate(covered) == []
    context.close()


def test_a_language_is_heard_and_shown(chrome, address):  # noqa: F811
    context = chrome.new_context(base_url=address, service_workers="block")
    page = context.new_page()
    page.goto("/")
    with page.expect_request(re.compile(r"start/voice/.*\.mp3")):
        page.get_by_role("link", name="தமிழ்").click()
    expect(page.locator("#spoken")).to_be_visible()
    context.close()


def test_every_file_of_the_page_is_there():
    folder = STATIC / "start"
    assert {one.suffix for one in folder.rglob("*") if one.is_file()} <= {".css", ".js", ".woff2", ".webp", ".jpg", ".mp4", ".mp3", ".svg"}
    assert all(one.stat().st_size for one in folder.rglob("*") if one.is_file())
