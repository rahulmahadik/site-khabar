import json
import re
import tomllib
from pathlib import Path
from statistics import mean

from evals.dangers import cases
from evals.sentences import ANSWERS

DOCS = Path("docs")
CLAIM = re.compile(r"\[\*\*(.+?)\*\*.*?\]\(([\w-]+\.md)(?:#([\w-]+))?\)")


def test_each_claim_has_its_number_in_the_linked_guide():
    rows = [line for line in (DOCS / "proof.md").read_text("utf-8").splitlines() if "[**" in line]
    assert len(rows) >= 10
    for row in rows:
        number, guide, part = CLAIM.search(row).groups()
        text = (DOCS / guide).read_text("utf-8")
        assert re.search(rf"\b{number}\b", text) or added_up(number, text), row
        for other in re.findall(r"\d+ of \d+", row):
            assert re.search(rf"\b{other}\b", text) or added_up(other, text), row
        assert not part or part in {name_of(line) for line in text.splitlines() if line.startswith("#")}, row
        assert len(row.strip("| ").split(" | ")) == 3, row


def name_of(heading: str) -> str:
    return re.sub(r"[^\w -]", "", heading.lstrip("# ").lower()).replace(" ", "-")


def added_up(number: str, text: str) -> bool:
    """The main set and the separate set stand next to each other in the tables."""
    pairs = re.findall(r"\| (\d+) of (\d+) \| (\d+) of (\d+) \|", text)
    return number in {f"{int(a) + int(c)} of {int(b) + int(d)}" for a, b, c, d in pairs}


def test_the_guides_say_which_answers_are_kept():
    kept = {file.stem for file in ANSWERS.glob("*.json")}
    assert not kept & {"talk", "nothing_lost"}
    proof, results = ((DOCS / guide).read_text("utf-8") for guide in ("proof.md", "how-well-it-works.md"))
    assert "Of the plain talk and the 6 test calls only the counts were kept." in proof
    assert "Of the plain talk and the messy sentences only the counts were kept." in results


def test_both_results_on_new_sentences_stand_everywhere_and_the_guide_says_what_was_kept():
    plain_talk = (DOCS / "how-well-it-works.md").read_text("utf-8").partition("## Plain talk\n")[2].partition("\n## ")[0]
    first_asked = next(line for line in plain_talk.splitlines() if line.startswith("| When first asked"))
    results = re.findall(r"\d+ of \d+", first_asked)
    assert len(results) == 2 and "Only the counts of these turns were kept" in plain_talk
    start_page = re.sub(r"<[^>]+>", "", Path("app/templates/_start_more.html").read_text("utf-8"))
    for text in (start_page, Path("README.md").read_text("utf-8").replace("&nbsp;", " ")):
        assert all(result in text for result in results) and "how-well-it-works.md#how-it-was-checked" in Path("README.md").read_text("utf-8")


def test_the_danger_check_names_the_sentences_that_were_asked():
    text = (DOCS / "how-well-it-works.md").read_text("utf-8")
    of = [int(total) for total in re.findall(r"\| (?:Danger noticed|No false alarm) \| \d+ of (\d+) \|", text)]
    sets = [name for name, _, _ in cases()]
    talk, medicine = sum(name.startswith("talk") for name in sets), sets.count("medicine")
    assert sum(of) == len(sets) == len(json.loads((ANSWERS / "dangers.json").read_text("utf-8")))
    said = f"The {len(sets) - talk - medicine} sentences, the {talk} turns of plain talk, and {medicine} more about medicine"
    assert said in text


def test_are_you_safe_has_its_own_cases():
    text = (DOCS / "benchmarks.md").read_text("utf-8")
    own = len(tomllib.loads(Path("evals/more.toml").read_text("utf-8"))["safe"])
    assert re.search(rf'answer to "are you safe\?" \| \d+ of {own} \|', text)
    assert '"Are you safe?" and the delivery papers have [their own cases]' in text


def test_the_memory_in_the_load_test_fits_the_samples():
    memory = json.loads((ANSWERS / "load.json").read_text("utf-8"))["long"]["scenes"][0]["memory"]
    half = len(memory) // 2
    said = next(line for line in (DOCS / "load-test.md").read_text("utf-8").splitlines() if line.startswith("Memory "))
    numbers = [int(number) for number in re.findall(r"(\d+)(?= MB| and \d+ MB)", said)]
    lowest, highest = (round(size, -1) for size in (min(memory[1:]), max(memory)))
    assert numbers == [memory[0], lowest, highest, round(mean(memory[:half])), round(mean(memory[half:])), memory[-1]]


def test_the_start_commands_keep_searched_names_out_of_the_log():
    for file in [*DOCS.glob("*.md"), Path("README.md"), Path("Dockerfile")]:
        for start in re.findall(r"app\.main:app.*?(?=\n```|</array>|\n\w|\Z)", file.read_text("utf-8"), re.DOTALL):
            assert "--no-access-log" in start, file
