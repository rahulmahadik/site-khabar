import json
import tomllib
from collections import Counter
from pathlib import Path
from statistics import mean

import pytest

from evals import ask, dangers, suppliers
from evals.sentences import ANSWERS, SENTENCES, holds, missing, plain, wrong_fields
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
    readme = Path("README.md").read_text("utf-8").partition("## Results")[2].partition("\n## ")[0].replace("&nbsp;", " ")

    def both_sets(label: str) -> str:
        row = next(line for line in tables().splitlines() if line.startswith(f"| {label} |"))
        counts = [cell.split(" of ") for cell in row.strip("| ").split(" | ")[2:]]
        return " of ".join(str(sum(int(count[place]) for count in counts)) for place in (0, 1))

    records, dangers = both_sets("Speech to the right saved record"), both_sets("Danger raised on the whole path")
    for test, result in (("became the right record", records), ("Dangers were noticed", dangers), ("Everyday sentences, new to the app, were understood", "66 of 73"), ("Harder sentences, also new to it, were understood", "51 of 66")):
        assert f"{test} | **{result}** |\n" in readme, test
    assert "| When first asked | | **66 of 73** | **51 of 66** |" in GUIDE.read_text("utf-8")


def test_the_limits_of_the_numbers_stand_beside_them():
    assert "| Spoken sentences, the ones I built it with, became the right record |" in Path("README.md").read_text("utf-8")
    guide = GUIDE.read_text("utf-8")
    assert "In the first run 63 of 70 became the right record." in guide.partition("## How it was checked")[2]
    assert "changed after the first try" in guide.partition("## Plain talk")[2].partition("\n## ")[0]


def test_the_guides_name_what_is_kept_and_how_to_ask_all_of_it_again():
    guide, proof = GUIDE.read_text("utf-8"), Path("docs/proof.md").read_text("utf-8")
    assert not [file for file in ANSWERS.iterdir() if "talk" in file.name or "lost" in file.name]
    assert "Of the plain talk and the 6 test calls only the counts were kept." in proof and "`uv run python -m evals.benchmarks`" in proof
    assert "Of the plain talk and the messy sentences only the counts were kept." in guide
    assert "--cases evals/nothing_lost_new.toml" in guide.partition("## Run it again")[2].partition("\n## ")[0]


def test_the_guide_names_the_sentences_of_the_danger_check():
    sets = Counter(one["set"].partition(",")[0] for one in json.loads((ANSWERS / "dangers.json").read_text("utf-8")))
    named = f"The {sets['main'] + sets['separate']} sentences, the {sets['talk']} turns of plain talk, and {sets['medicine']} more about medicine and money"
    assert named in GUIDE.read_text("utf-8")


def test_the_guide_names_the_languages_with_few_messy_sentences():
    files = [
        tomllib.loads(Path(f"evals/{name}.toml").read_text("utf-8"))["case"] for name in ("nothing_lost", "nothing_lost_new")
    ]
    few = {language for language, times in Counter(case["language"] for cases in files for case in cases).items() if times <= 2}
    assert few == {"gu-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN"}
    assert "Gujarati, Kannada, Malayalam, Punjabi and Odia have only one or two sentences each here." in GUIDE.read_text("utf-8")


def test_the_guide_tells_how_many_supplier_answers_were_read_right():
    kept = json.loads((ANSWERS / "suppliers.json").read_text("utf-8"))
    assert f"{sum(one['right'] for one in kept)} of {len(kept)} typed answers" in GUIDE.read_text("utf-8")


def test_the_sentence_about_memory_fits_both_halves():
    memory = json.loads((ANSWERS / "load.json").read_text("utf-8"))["long"]["scenes"][0]["memory"]
    first, second = (round(mean(half)) for half in (memory[: len(memory) // 2], memory[len(memory) // 2 :]))
    said = next(line for line in Path("docs/load-test.md").read_text("utf-8").splitlines() if line.startswith("Memory "))
    for number in (
        f"{memory[0]} MB",
        f"{round(max(memory), -1)} MB",
        f"{first} MB in the first half",
        f"{second} MB in the second",
        f"{memory[-1]} MB",
    ):
        assert number in said, number


@pytest.mark.parametrize(
    "check",
    [lambda: ask.Asker(1), lambda: dangers.main(1, "", ""), lambda: suppliers.main(1, "")],
    ids=["ask", "dangers", "suppliers"],
)
def test_without_a_key_a_check_stops_at_once_and_says_why(check, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "")
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with pytest.raises(SystemExit, match="SARVAM_API_KEY"):
        check()
