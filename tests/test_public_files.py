"""This repository is public. These checks stop a private thing from being committed by mistake."""

import re
import subprocess
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# Clearly made up, or the public example numbers of the phone number library.
EXAMPLES = {
    "8123456789", "9591234567", "6581234567", "6581234568", "8123456780", "98123456789",
    "81234567", "91234567", "61234567", "656581234567",
}
PHONE = re.compile(
    r"(?<![\w.])(?:"
    r"(?:(?:\+|00)?91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}"  # India
    r"|(?:\+|00)?65[ -]?[3689]\d{3}[ -]?\d{4}|[689]\d{3} ?\d{4}"  # Singapore
    r")(?![\w-])"
)
PRIVATE = {
    "a tunnel address": re.compile(r"[\w-]+\.trycloudflare\.com"),
    "a private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY"),
    "a secret": re.compile(
        r"\b(?:sk[-_](?:[a-z]+[-_])?[A-Za-z0-9]{20,}|gh[pousr]_\w{30,}|github_pat_\w{30,}|AKIA[A-Z0-9]{16}"
        r"|whsec_[A-Za-z0-9+/=]{20,})|Bearer [A-Za-z0-9_\-]{24,}"
    ),
    "a home folder": re.compile(r"/(?:Users|home)/[a-z]\w+"),
}
NEVER_TRACKED = re.compile(
    r"^(internal|uploads|\.(?!github/)[^/]+)/|(^|/)\.env(\.(?!example$)|$)"
    r"|\.(db|sqlite\d?|log|pid|csv|wav|webm|m4a|ogg|opus)$|\.db[-.]|^(?!app/static/spoken/).*\.mp3$"
)


def tracked() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True)
    if listed.returncode:
        pytest.skip("not a git checkout")
    return [name for name in listed.stdout.split("\0") if name and (ROOT / name).exists()]


def problems(text: str) -> set[str]:
    """What kind of private thing is in the text. Never the thing itself."""
    text = "".join(str(unicodedata.decimal(letter, letter)) for letter in text)
    numbers = {re.sub(r"\D", "", number) for number in PHONE.findall(text)}
    found = {kind for kind, pattern in PRIVATE.items() if pattern.search(text)}
    return found | ({"a phone number"} if any(is_real(number) for number in numbers) else set())


def is_real(number: str) -> bool:
    number = number.lstrip("0")
    return not {number, number.removeprefix("91")} & EXAMPLES


def test_no_tracked_file_holds_something_private():
    found = {}
    for name in tracked():
        try:
            text = (ROOT / name).read_text("utf-8")
        except UnicodeDecodeError:
            continue
        if kinds := problems(text):
            found[name] = kinds
    assert found == {}


def test_private_files_are_not_tracked():
    assert [name for name in tracked() if NEVER_TRACKED.search(name)] == []


@pytest.mark.parametrize(
    "name",
    [
        "internal/notes.md", ".env", ".env.local", "site.db", "site.db-wal", "site.db.bak", "app.log", "app.pid", "call.wav",
        "call.webm", "wages.csv", ".tool/settings.json", "call.mp3",
    ],
)
def test_private_names_are_noticed(name):
    assert NEVER_TRACKED.search(name)


def test_the_settings_example_has_no_values():
    lines = [line for line in (ROOT / ".env.example").read_text().splitlines() if line and not line.startswith("#")]
    assert lines and all(re.fullmatch(r"[A-Z_]+=", line) for line in lines)


# Put together here, so that this file does not hold what it looks for.
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("+91 98" + "765 43210", "a phone number"),
        ("098765" + "43210", "a phone number"),
        ("९८७६५" + "४३२१०", "a phone number"),
        ("+65 98" + "76 5432", "a phone number"),
        ("659876" + "5432", "a phone number"),
        ("call 9876" + " 5432", "a phone number"),
        ("https://some-words" + ".trycloudflare.com", "a tunnel address"),
        ("whsec_" + "a1B2" * 8, "a secret"),
        ("Bearer " + "a1B2" * 8, "a secret"),
        ("/Us" + "ers/someone/site", "a home folder"),
    ],
)
def test_private_things_are_found(text, kind):
    assert problems(text) == {kind}


@pytest.mark.parametrize("text", ["+910000000001", "+15550109999", "+91 81234 56789", "+65 8123 4567", "2026-12-25", "₹12,500"])
def test_made_up_numbers_are_fine(text):
    assert problems(text) == set()
