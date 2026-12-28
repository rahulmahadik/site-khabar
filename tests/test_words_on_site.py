"""The words people read say construction site, and the demo says only once that its site is made up."""

import re
import subprocess
from html import unescape
from pathlib import Path

import pytest

from tests.test_demo import demo  # noqa: F401

HERE = Path(__file__).parent.parent
OLD = re.compile(r"building[ -]sites?\b", re.IGNORECASE)


def read_by_people():
    names = subprocess.run(["git", "ls-files", "README.md", "docs", "app/words", "app/templates", "app/static", "mobile"], cwd=HERE, capture_output=True, text=True, check=True).stdout
    # The captions repeat what the video says.
    return [HERE / name for name in names.splitlines() if name.endswith((".md", ".toml", ".html", ".js", ".json", ".dart", ".xml", ".plist", ".svg", ".yaml"))]


def test_no_page_guide_or_app_text_says_building_site():
    texts = read_by_people()
    assert len(texts) > 100
    assert [str(text.relative_to(HERE)) for text in texts if OLD.search(text.read_text())] == []


def test_the_pages_count_the_languages_with_a_number():
    pages = [text for text in read_by_people() if text.suffix == ".html" or text.name == "console_hindi.toml"]
    assert len(pages) > 50
    # What the agent says aloud keeps the word.
    assert [text.name for text in pages if re.search(r"\bten( Indian)? languages|दस (भारतीय )?भाषा", text.read_text(), re.IGNORECASE)] == []


def test_the_pages_do_not_repeat_that_the_demo_has_sample_data():
    for page in [*(HERE / "app/templates").glob("*.html"), HERE / "app/words/console_hindi.toml"]:
        assert not re.search(r"sample data|sample answers|answers are samples", page.read_text(), re.IGNORECASE), page.name


# It is a product at work, not a game or a film. Only a sound is played.
GAME = re.compile(r"\b(play(s|ed|ing)?|stor(y|ies))\b|कहानी|खेल|स्टोरी", re.IGNORECASE)
SOUNDS = re.compile(r"Play Protect|Play a sound|Play this call with sound|Playing until|Stop playing|Google Play")
OF_A_SOUND = ("announcement plays", "last day it should play", "heard when it plays", "greeting of the agent should play")


def game_words(text: str) -> list[str]:
    return [text[max(0, found.start() - 40): found.end() + 20] for found in GAME.finditer(SOUNDS.sub("", text))]


@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("path", ["/", "/watch", "/work-round/day", "/work-round", "/khabar", "/today", "/try", "/help", "/ask-suppliers", "/requests", "/announcements"])
def test_nobody_reads_of_a_game_or_a_story(demo, path, language):  # noqa: F811
    demo.cookies.set("site_khabar_language", language)
    answer = demo.get(path)
    page = re.sub(r"<(script|style)\b.*?</\1>", "", answer.text, flags=re.DOTALL)
    named = re.findall(r'(?:alt|title|aria-label|placeholder|content)="([^"]*)"', page)
    assert answer.status_code == 200 and "story" not in str(answer.url)
    assert game_words(unescape(" ".join([re.sub("<[^>]+>", " ", page), *named]))) == []


def test_no_guide_and_no_word_of_the_app_speaks_of_a_game_or_a_story():
    for text in read_by_people():
        if text.suffix == ".md":
            # What is read, without code and without the names of files.
            words = re.sub(r"`[^`]*`|\]\([^)]*\)|(?:src|srcset|href)=\"[^\"]*\"", " ", text.read_text("utf-8"))
            lines = [line for line in words.splitlines() if not any(sound in line for sound in OF_A_SOUND) and "a story from another day" not in line]
        elif text.name == "console_hindi.toml":
            lines = text.read_text("utf-8").splitlines()
        else:
            continue
        assert [line for line in lines if game_words(line)] == [], text.name


def test_the_old_address_still_opens_the_day(demo):  # noqa: F811
    assert demo.get("/work-round/story").url.path == demo.get("/work-round/story/7/list").url.path == "/work-round/day"
