"""Finds the part of the public guides that answers a question about using the app."""

import re
from functools import cache
from pathlib import Path

from app.help import HELP

FOLDER = Path(__file__).resolve().parent.parent / "docs"
GUIDES = {
    "user-guide.md": "User guide", "what-it-does.md": "What it does", "troubleshooting.md": "Troubleshooting", "limits.md": "Known limits",
    "emergency-calls.md": "Emergency calls", "privacy-and-security.md": "Privacy and security", "sales.md": "Sales",
}
MOST_PARTS, MOST_LETTERS = 3, 1500
SMALL_WORDS = set("a an and are at be by can do does for from how i in is it my of on or that the this to what when where who will with you your".split())


def words_in(text: str) -> set[str]:
    """Without endings, so workers and worker are the same, and announce and announcement."""
    return {re.sub(r"((?<=\w{5})ments?|ing|es|ed|s)$", "", word) if len(word) > 4 else word for word in re.findall(r"[a-z0-9]+", text.lower())} - SMALL_WORDS


@cache
def parts() -> list[tuple[str, str, str]]:
    """Guide, heading and text of every part, in the order of the guides."""
    found = [("Help", question, answer) for _, _, answers in HELP for question, answer in answers]
    for file, guide in GUIDES.items():
        if not (FOLDER / file).exists():
            continue
        text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", (FOLDER / file).read_text("utf-8"))
        for part in re.split(r"^#+ ", text, flags=re.MULTILINE)[1:]:
            heading, _, body = part.partition("\n")
            if body.strip():
                found.append((guide, heading.strip(), body.strip()))
    return found


def look_in(question: str) -> list[dict]:
    """The parts that share the most words with the question. A word in the heading, and one that few parts have, count more."""
    asked, every = words_in(question), [(words_in(heading), words_in(body)) for _, heading, body in parts()]
    seen = {word: sum(word in heading | body for heading, body in every) for word in asked}
    points = [sum((3 * (word in heading) + (word in body)) / seen[word] ** 0.5 for word in asked if seen[word]) for heading, body in every]
    best = sorted(range(len(points)), key=points.__getitem__, reverse=True)[:MOST_PARTS]
    return [dict(zip(("guide", "about", "text"), (*parts()[at][:2], parts()[at][2][:MOST_LETTERS]), strict=True)) for at in best if points[at]]
