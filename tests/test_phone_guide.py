"""The public guide for a phone agent has to match the endpoints."""

import re
import unicodedata
from pathlib import Path
from typing import Literal, get_args, get_origin, get_type_hints

import pytest

from app.languages import NAMES, say
from app.tools import CallBody, TopicBody, router
from tests.conftest import BEARER

DOCS = Path(__file__).resolve().parents[1] / "docs"
GUIDE = (DOCS / "phone-agent.md").read_text("utf-8")
INSTRUCTIONS, FOR_MORE_TOOLS = re.findall(r"```text\n(.*?)```", GUIDE, re.S)
SECTIONS = {
    path: (name, text)
    for name, path, text in re.findall(r"### \d+\. `(\w+)`\n\n`POST (/tools/[\w-]+)`(.*?)(?=\n### )", GUIDE, re.S)
}
BODIES = {route.path: get_type_hints(route.endpoint)["body"] for route in router.routes}
# Used by the agent that calls out, not by the one that answers.
CALLING_OUT = {"/tools/sales", "/tools/alert-answer", "/tools/call-back-answer"}


def test_every_tool_is_in_the_guide():
    assert set(SECTIONS) == set(BODIES) - CALLING_OUT
    assert f"There are {len(SECTIONS)}." in GUIDE


@pytest.mark.parametrize("path", SECTIONS)
def test_the_fields_are_the_ones_the_app_reads(path):
    model, text = BODIES[path], SECTIONS[path][1]
    listed = {field: kind for field, kind in re.findall(r"^\| `(\w+)` \| (.*?) \|", text, re.M)}
    if path == "/tools/caller":
        return
    if "#for-another-worker" in text:
        listed |= dict.fromkeys(TopicBody.model_fields.keys() - CallBody.model_fields.keys(), "")
    expected = set(model.model_fields) - set(CallBody.model_fields)
    if path == "/tools/message":
        expected -= set(TopicBody.model_fields)
    assert set(listed) == expected
    for field, kind in listed.items():
        choices = model.model_fields[field].annotation
        if get_origin(choices) is Literal and kind:
            assert re.findall(r"`(\w+)`", kind) == [choice for choice in get_args(choices) if choice]


def test_what_the_first_tool_saves_is_in_its_reply(client):
    saved = re.findall(r"^\| `(\w+)` \|", SECTIONS["/tools/caller"][1], re.M)
    reply = client.post("/tools/caller", json={}, headers=BEARER)
    assert saved and set(saved) <= set(reply.json())


def test_the_instructions_name_every_tool_without_a_prefix():
    names = {name for name, _ in SECTIONS.values()} - {"find_caller"}
    needed = {name for name in names if re.search(rf"\b{name}\b", INSTRUCTIONS)}
    assert needed == {
        "settle_identity", "check_pin", "leave_message", "record_attendance", "record_safety", "other_request", "confirm",
    }
    assert [name for name in names - needed if not re.search(rf"\b{name}\b", FOR_MORE_TOOLS)] == []
    assert "tool:" not in INSTRUCTIONS + FOR_MORE_TOOLS
    allowed = re.search(r"^\| Languages allowed \| (.*) \|$", GUIDE, re.M)[1]
    assert sorted(allowed.split(", ")) == sorted(NAMES.values())


def test_the_agent_has_the_lines_for_an_app_that_does_not_answer():
    for line in (say("hi-IN", "app_down"), say("hi-IN", "danger_unsure")):
        assert line in INSTRUCTIONS and line in GUIDE.partition("## 6. Tools")[2]
    plain = f"{say('hi-IN', 'hello', who='')} {say('hi-IN', 'welcome')} {say('hi-IN', 'greet_unknown')}"
    assert f"| `greeting` | {plain} |" in GUIDE


def slug(title: str) -> str:
    kept = (letter for letter in title.lower() if letter in "_- " or unicodedata.category(letter)[0] in "LMN")
    return "".join(kept).replace(" ", "-")


def test_every_link_between_the_guides_works():
    pages = [DOCS.parent / "README.md", *DOCS.glob("*.md")]
    broken = []
    for page in pages:
        text = page.read_text("utf-8")
        for link in re.findall(r"\]\(([^)\s]+)\)|src=\"([^\"]+)\"", text):
            target, _, part = "".join(link).partition("#")
            if target.startswith("http"):
                continue
            file = (page.parent / target).resolve() if target else page
            titles = [slug(title) for title in re.findall(r"^#+ (.+)$", file.read_text("utf-8"), re.M)] if part else []
            if not file.exists() or (part and part not in titles):
                broken.append((page.name, target, part))
    assert broken == []
