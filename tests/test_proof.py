import re
from pathlib import Path

DOCS = Path("docs")
CLAIM = re.compile(r"\[\*\*(.+?)\*\*.*?\]\(([\w-]+\.md)(?:#([\w-]+))?\)")


def test_each_claim_has_its_number_in_the_linked_guide():
    rows = [line for line in (DOCS / "proof.md").read_text("utf-8").splitlines() if "[**" in line]
    assert len(rows) >= 10
    for row in rows:
        number, guide, part = CLAIM.search(row).groups()
        text = (DOCS / guide).read_text("utf-8")
        assert re.search(rf"\b{number}\b", text) or added_up(number, text), row
        assert not part or part in {name_of(line) for line in text.splitlines() if line.startswith("#")}, row
        assert len(row.strip("| ").split(" | ")) == 4, row


def name_of(heading: str) -> str:
    return re.sub(r"[^\w -]", "", heading.lstrip("# ").lower()).replace(" ", "-")


def added_up(number: str, text: str) -> bool:
    """The main set and the separate set stand next to each other in the tables."""
    pairs = re.findall(r"\| (\d+) of (\d+) \| (\d+) of (\d+) \|", text)
    return number in {f"{int(a) + int(c)} of {int(b) + int(d)}" for a, b, c, d in pairs}
