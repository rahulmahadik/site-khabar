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
    assert int(re.search(r"(\d+) tests collected", found.stdout)[1]) >= at_least


def test_the_badges_name_what_is_used():
    assert f"![Python {PROJECT['requires-python'].removeprefix('>=')}]" in README
    assert any(package.startswith("fastapi") for package in PROJECT["dependencies"])
    assert "sqlite://" in Path("app/config.py").read_text("utf-8")
    assert "sdk: flutter" in Path("mobile/pubspec.yaml").read_text("utf-8") and Path("mobile/android").is_dir()
    assert Path("LICENSE").read_text("utf-8").startswith("MIT License")
    assert f"![{len(LANGUAGES)} languages]" in README


def test_each_of_the_sarvam_products_has_its_row():
    products = [line for line in part("Built with Sarvam").splitlines() if line.startswith("| ")][2:]
    assert f"Built with Sarvam AI, {len(products)} products" in README


def test_the_coverage_is_checked_by_the_workflow():
    assert re.search(r"!\[Coverage \d+%\]", README)
    assert "Coverage-" in Path(".github/workflows/tests.yml").read_text("utf-8")
