"""This repository is public. These checks stop a private thing from being committed by mistake."""

import re
import subprocess
import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PHONE = re.compile(
    r"(?<![\w.+])(?:"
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
    "a home folder": re.compile(r"/(?:Users|home)/[A-Za-z]\w+|/var/folders/\w|[A-Z]:\\\\?Users\\"),
    "a private address": re.compile(
        # 10.0.2.2 is the computer seen from an emulator, and the same everywhere.
        r"(?<![\d.])(?:10(?!\.0\.2\.2\b)(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}"
        r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.\d{1,3}){2})(?![\d./])"
    ),
    "an Apple team or a signing name": re.compile(
        r"DEVELOPMENT_TEAM = \w|DevelopmentTeam = \w|PROVISIONING_PROFILE\w* = \w|ORGANIZATIONNAME = \"[^\"\[]|(?:iPhone|Apple) Develop(?:er|ment): \w|//  Created by \w"
    ),
    "a password of a key": re.compile(r"(?:store|key)Password=[^\s\"'`$]"),
}
IN_ANY_FILE = ("a tunnel address", "a private key", "a home folder")
# The only demo address that may be public, and only in the README.
DEMO = "https://sitekhabar.vitbhatti.com\n"
NEVER_TRACKED = re.compile(
    r"^(internal|uploads|\.(?!github/)[^/]+)/|(^|/)\.env(\.(?!example$)|$)"
    r"|(^|/)(key|local)\.properties$|\.(jks|keystore|p12|pem|apk|aab|iml)$|\.apk\."
    r"|(^|/)(Pods|xcuserdata|DerivedData)/|\.(xcuserstate|mobileprovision|provisionprofile|certSigningRequest|cer|ipa|xcarchive)$|(^|/)Generated\.xcconfig$"
    r"|(^|/)(build|\.dart_tool|\.gradle|\.kotlin|\.idea|\.cxx)/|(^|/)\.flutter-plugins"
    r"|\.(db|sqlite\d?|log|pid|csv|wav|webm|m4a|ogg|opus)$|\.db[-.]|^(?!app/static/(spoken|start/voice)/).*\.mp3$"
)


def tracked() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True)
    if listed.returncode:
        pytest.skip("not a git checkout")
    return [name for name in listed.stdout.split("\0") if name and (ROOT / name).exists()]


def problems(text: str) -> set[str]:
    """What kind of private thing is in the text. Never the thing itself."""
    text = "".join(str(unicodedata.decimal(letter, letter)) for letter in text)
    found = {kind for kind, pattern in PRIVATE.items() if pattern.search(text)}
    return found | ({"a phone number"} if PHONE.search(text) else set())


def test_no_tracked_file_holds_something_private():
    found = {}
    for name in tracked():
        raw = (ROOT / name).read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            # A picture or a font. Only what cannot be there by chance is looked for.
            if kinds := {kind for kind in IN_ANY_FILE if PRIVATE[kind].search(raw.decode("latin-1"))}:
                found[name] = kinds
            continue
        if name == "README.md":
            text = text.replace(f"[demo]: {DEMO}", "", 1)
        if kinds := problems(text):
            found[name] = kinds
    assert found == {}


def test_the_guide_names_the_one_address_that_may_be_public():
    exception = "The one exception is the link to the live demo in the README."
    assert (exception in (ROOT / "docs/setup.md").read_text("utf-8")) == (f"[demo]: {DEMO}" in (ROOT / "README.md").read_text("utf-8"))


def test_private_files_are_not_tracked():
    assert [name for name in tracked() if NEVER_TRACKED.search(name)] == []


@pytest.mark.parametrize(
    "name",
    [
        "mobile/ios/Pods/a.h", "mobile/ios/Runner.xcodeproj/xcuserdata/me.xcuserdatad/a.plist", "a.mobileprovision", "mobile/ios/Flutter/Generated.xcconfig",
        "internal/notes.md", ".env", ".env.local", "site.db", "site.db-wal", "site.db.bak", "app.log", "app.pid", "call.wav",
        "call.webm", "wages.csv", ".tool/settings.json", "call.mp3", "mobile/android/key.properties", "mobile/android/local.properties",
        "mobile/android/app/my.jks", "upload.keystore", "site.apk", "site.apk.sha256", "site.aab", "mobile/build/app/a.txt",
        "mobile/.dart_tool/package_config.json", "mobile/android/.gradle/a", "mobile/.idea/workspace.xml", "mobile/.flutter-plugins-dependencies",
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
        ("+91 81" + "234 56789", "a phone number"),
        ("+65 81" + "23 4567", "a phone number"),
        ("098765" + "43210", "a phone number"),
        ("९८७६५" + "४३२१०", "a phone number"),
        ("+65 98" + "76 5432", "a phone number"),
        ("659876" + "5432", "a phone number"),
        ("call 9876" + " 5432", "a phone number"),
        ("https://some-words" + ".trycloudflare.com", "a tunnel address"),
        ("whsec_" + "a1B2" * 8, "a secret"),
        ("Bearer " + "a1B2" * 8, "a secret"),
        ("/Us" + "ers/someone/site", "a home folder"),
        ("http://192.168" + ".1.20:8000", "a private address"),
        ("http://10.0" + ".0.5", "a private address"),
        ("100.101" + ".102.103", "a private address"),
        ("DEVELOPMENT_TEAM" + " = A1B2C3;", "an Apple team or a signing name"),
        ("//  Created" + " by Someone on 1/2/26.", "an Apple team or a signing name"),
        ("keyPassword=" + "abc", "a password of a key"),
    ],
)
def test_private_things_are_found(text, kind):
    assert problems(text) == {kind}


@pytest.mark.parametrize("text", ["+910000000001", "+15550109999", "+91 00000 00099", "+65 0000 0099", "2026-12-25", "₹12,500", "http://10.0.2.2:8000"])
def test_made_up_numbers_are_fine(text):
    assert problems(text) == set()
