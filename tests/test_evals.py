from pathlib import Path

from evals.sentences import SENTENCES, holds, missing, plain, wrong_fields
from evals.table import END, START, tables

GUIDE = Path("docs/how-well-it-works.md")


def test_the_tables_in_the_guide_match_the_kept_answers():
    written = GUIDE.read_text("utf-8").partition(START)[2].partition(END)[0]
    assert written.strip() == tables().strip()


def test_every_sentence_holds_its_own_facts():
    for sentences in SENTENCES.values():
        for about, sentence in sentences.items():
            assert missing(sentence["said"], sentence["heard"]) == [], about


def test_facts_are_found_in_any_way_of_writing():
    assert plain("३,००० रुपये") == plain("3000 रुपये")
    assert holds("मुझे तीन हजार चाहिए", "तीन हज़ार")
    assert not holds("someone fell", "one") and not holds("3000", "3")


def test_records_are_right_only_with_every_topic_and_detail():
    sentence = {"topics": ["material", "advance"], "fields": {"quantity": 5, "amount_rupees": 2000}}
    cement, advance = {"topic": "material", "quantity": "5 bags"}, {"topic": "advance", "amount_rupees": 2000}
    assert wrong_fields(sentence, [cement, advance]) == []
    assert wrong_fields(sentence, [cement]) == ["no advance", "amount_rupees is missing, not 2000"]
    assert wrong_fields(sentence, [cement | {"quantity": "50 bags"}, advance]) == ["quantity is 50 bags, not 5"]


def test_the_four_numbers_in_the_readme_match_the_guide():
    readme = Path("README.md").read_text("utf-8").partition("## Results")[2].partition("\n## ")[0]

    def both_sets(label: str) -> str:
        row = next(line for line in tables().splitlines() if line.startswith(f"| {label} |"))
        counts = [cell.split(" of ") for cell in row.strip("| ").split(" | ")[2:]]
        return " of ".join(str(sum(int(count[place]) for count in counts)) for place in (0, 1))

    records, dangers = both_sets("Speech to the right saved record"), both_sets("Danger raised on the whole path")
    assert f"| **{records}** | **{dangers}** | **66 of 73** | **51 of 66** |" in readme
    assert "| When first asked | | **66 of 73** | **51 of 66** |" in GUIDE.read_text("utf-8")
