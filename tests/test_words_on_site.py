"""The words people read say construction site, and the demo says only once that its site is made up."""

import re
import subprocess
from pathlib import Path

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
