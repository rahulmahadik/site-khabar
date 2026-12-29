"""The badges of the README say only what is true. The workflow checks the coverage with the same number."""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

from app.languages import LANGUAGES

README = Path("README.md").read_text("utf-8")
PROJECT = tomllib.loads(Path("pyproject.toml").read_text("utf-8"))["project"]


def part(heading: str) -> str:
    return README.partition(f"## {heading}\n")[2].partition("\n## ")[0]


def test_there_are_as_many_tests_as_the_badge_says():
    found = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"], capture_output=True, text=True)
    at_least = int(re.search(r"!\[([\d,]+)\+ tests\]", README)[1].replace(",", ""))
    # Rounded down to the hundred.
    assert at_least <= int(re.search(r"(\d+) tests collected", found.stdout)[1]) < at_least + 100
    assert f"/badge/Tests-{at_least:,}%2B-".replace(",", "%2C") in README
    told = [number for guide in Path("docs").glob("*.md") for number in re.findall(r"([\d,]+) automated tests", guide.read_text("utf-8"))]
    assert len(told) >= 2 and {int(number.replace(",", "")) for number in told} == {at_least}


def test_every_limit_stands_only_once():
    """The other pages say what works, and link to Good to know."""
    lines = [line for line in Path("docs/limits.md").read_text("utf-8").splitlines() if line.startswith("- ")]
    assert len(lines) <= 8
    again = re.compile(r"native speaker|not (been )?tried|not tried|do worse|only on an emulator|there is no iphone", re.IGNORECASE)
    pages = [Path("README.md"), Path("mobile/README.md"), Path("app/templates/_start_more.html"), *Path("docs").glob("*.md")]
    # The whole method of the checks stands in one guide.
    assert [str(page) for page in pages if again.search(page.read_text("utf-8"))] == ["docs/how-well-it-works.md"]


def test_the_guides_tell_how_it_works_and_keep_no_list_of_what_is_missing():
    heading = re.compile(r"^#+ .*\b(limits?|cannot|does not|do not|not yet|wrong|missing|comes next)\b", re.IGNORECASE | re.MULTILINE)
    # That heading is a step of the setup.
    pages = [Path("README.md"), *Path("docs").glob("*.md")]
    assert [match.string[match.start():].split("\n")[0] for page in pages for match in heading.finditer(page.read_text("utf-8"))] == ["### When the app does not answer"]


def test_the_public_texts_name_no_device_it_was_tried_on():
    pages = [Path("README.md"), *Path("docs").glob("*.md"), *Path("app/templates").glob("*.html"), Path("app/words/console_hindi.toml")]
    assert [str(page) for page in pages if re.search(r"emulator|simulator|without real calls", page.read_text("utf-8"), re.IGNORECASE)] == []


def test_the_readme_says_only_once_that_the_demo_site_is_made_up():
    assert README.count("made up for the demo") == 1 and "made up for the demo" in part("Good to know")
    assert not re.search(r"sample|building site", README, re.IGNORECASE)


def test_the_badges_stand_in_one_line_above_the_name_and_one_at_the_very_end():
    top, _, rest = README.partition("\n# [<img")
    [line] = [line for line in top.splitlines() if "img.shields.io" in line]
    assert line.count("![") == 9 and "<br>" not in line and rest.partition("\n")[0].endswith("Site Khabar")
    assert rest.count("img.shields.io") == 1 and "img.shields.io/badge/LinkedIn" in rest.rstrip().splitlines()[-3]


def test_indian_languages_are_counted_with_a_number():
    pages = [Path("README.md"), Path("mobile/README.md"), *Path("docs").glob("*.md")]
    assert [str(page) for page in pages if re.search(r"\bten( Indian)? languages", page.read_text("utf-8"), re.IGNORECASE)] == []


def test_the_badges_name_what_is_used():
    assert f"![Python {PROJECT['requires-python'].removeprefix('>=')}]" in README
    assert any(package.startswith("fastapi") for package in PROJECT["dependencies"])
    assert "sdk: flutter" in Path("mobile/pubspec.yaml").read_text("utf-8") and Path("mobile/android").is_dir()
    assert Path("LICENSE").read_text("utf-8").startswith("MIT License")
    assert f"![{len(LANGUAGES)} languages]" in README


def test_each_of_the_sarvam_products_has_its_row():
    products = [line for line in part("Built with Sarvam").splitlines() if line.startswith("| ")][2:]
    assert f"Built with Sarvam AI, {len(products)} products" in README


def test_every_picture_leads_somewhere():
    """GitHub opens a picture without a link as the bare file."""
    alone = re.sub(r"\[(?:!\[[^\]]*\]\([^)]*\)|(?:<picture>.*?</picture>|<img [^>]*>)[^\]]*)\](?:\([^)]*\)|\[\w+\])", "", README)
    assert "![" not in alone and "<img" not in alone


def test_the_app_can_be_downloaded_and_the_checksum_is_beside_it():
    releases = "https://github.com/rahulmahadik/site-khabar/releases/latest"
    assert "[Download the app][apk]" in part("Phone app") and f"\n[apk]: {releases}/download/site-khabar.apk\n" in README
    guide = Path("docs/mobile.md").read_text("utf-8")
    assert f"({releases}/download/site-khabar.apk)" in guide and f"The checksum is beside the file in the [release]({releases})" in guide
    # The finished app is never in the repo itself.
    assert not list(Path("app").rglob("*.apk"))


def test_the_coverage_is_checked_by_the_workflow():
    assert re.search(r"!\[Coverage \d+%\]", README)
    assert "Coverage-" in Path(".github/workflows/tests.yml").read_text("utf-8")


def test_the_guides_say_what_the_workflow_measures():
    workflow = Path(".github/workflows/tests.yml").read_text("utf-8")
    told = [guide.name for guide in Path("docs").glob("*.md") if re.search("lines and branches|--cov-branch", guide.read_text("utf-8"))]
    assert "--cov-branch" in workflow or told == []


def test_the_guide_never_writes_over_the_settings():
    copied = re.findall(r"^cp .*\.env$", Path("docs/setup.md").read_text("utf-8"), re.MULTILINE)
    assert copied == ["cp -n .env.example .env"]
