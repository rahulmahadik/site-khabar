"""Judges the kept answers and writes the tables again. This is free.

uv run python -m evals.table
"""

import json
from difflib import SequenceMatcher
from pathlib import Path
from statistics import quantiles

from app.conversation import LIKELY, SURE
from app.danger_talk import is_danger
from app.languages import NAMES
from app.topics import TOPICS
from evals.sentences import ANSWERS, SENTENCES, holds, hours_and_rupees, missing, plain, wrong_fields

GUIDE = Path(__file__).parent.parent / "docs/how-well-it-works.md"
START, END = "<!-- Written by evals/table.py -->", "<!-- End -->"
# How alike a spoken line and what was heard have to be, without the numbers.
ALIKE = 0.8
BY_VOICE = {"confirm_attendance": 0, "confirm_advance": 1}


def speech(sentence: dict, heard: str) -> list[str]:
    return [f"heard \"{heard}\""] if missing(heard, sentence["heard"]) else []


def sorting(sentence: dict, scores: dict) -> list[str]:
    found = {topic for topic in TOPICS if scores.get(topic, 0) >= LIKELY}
    return [f"no {topic}" for topic in sentence["topics"] if topic not in found]


def alarm(scores: dict) -> bool:
    return is_danger(scores) or scores["safety"] >= LIKELY


def translation(sentence: dict, english: str) -> list[str]:
    lost = missing(english, sentence["english"])
    changed = [words for words in sentence.get("never", []) if holds(english, words)]
    return [f"\"{english}\" (missing: {', '.join(lost)})"] if lost else [f"\"{english}\" (says {changed[0]})"] if changed else []


def fields(sentence: dict, records: list[dict]) -> list[str]:
    return wrong_fields(sentence, records)


def whole_path(sentence: dict, call: dict) -> list[str]:
    return wrong_fields(sentence, call["saved"])


def reply(kind: str, chances: dict) -> list[str]:
    said_yes = chances["yes"] >= SURE
    return [] if said_yes == (kind == "yes") else [f"yes scored {chances['yes']:.2f}"]


def spoken_line(about: str, line: str, heard: str) -> list[str]:
    language, key = about.split()
    without = ["".join(letter for letter in plain(text) if not letter.isdigit() and letter.isalnum()) for text in (line, heard)]
    wrong = SequenceMatcher(None, *without).ratio() < ALIKE
    if key in BY_VOICE:
        number = hours_and_rupees(language)[BY_VOICE[key]]
        topic = "attendance" if key == "confirm_attendance" else "advance"
        facts = next(s["heard"] for s in SENTENCES["main"].values() if s["language"] == language and s["topics"] == [topic])
        forms = next(fact for fact in facts if str(number) in fact)
        wrong = wrong or not any(holds(heard, form) for form in forms)
    return [f"heard \"{heard}\""] if wrong else []


JUDGES = {
    "speech": speech, "sorting": sorting, "whole path": whole_path,
    "fields sarvam-105b": fields, "fields gemma4": fields,
    "translation sarvam-105b": translation, "translation gemma4": translation, "translation mayura": translation,
}
ROWS = [
    ("Speech to text: every fact heard", "Saaras v4", "speech"),
    ("Topic found", "Sarvam Prism", "sorting"),
    ("Danger noticed", "Sarvam Prism", "dangers"),
    ("No false alarm", "Sarvam Prism", "calm"),
    ("Saved only on a clear yes", "Sarvam Prism", "reply"),
    ("Sentence split and every field right", "Sarvam 105B", "fields sarvam-105b"),
    ("The same, with the backup", "Gemma 4 on Token Factory", "fields gemma4"),
    ("Meaning kept in English", "Sarvam 105B", "translation sarvam-105b"),
    ("The same, with the backup", "Gemma 4 on Token Factory", "translation gemma4"),
    ("The same, with Mayura", "Mayura v1", "translation mayura"),
    ("Spoken line heard back right", "Bulbul v4 Flash, then Saaras v4", "line"),
    ("Speech to the right saved record", "All of them together", "whole path"),
    ("Danger raised on the whole path", "All of them together", "alarms"),
]


def judge(name: str, answers: list[dict]) -> dict[str, list[tuple[str, list[str]]]]:
    """For each step, every case with what is wrong in it. Nothing wrong means right."""
    judged = {}
    for given in answers:
        step, about, answer = given["step"], given["about"], given["answer"]
        sentence = SENTENCES[name].get(about)
        if answer is None:
            wrong = ["no answer"]
        elif step == "reply":
            wrong = reply(about.split()[1], answer)
        elif step == "line":
            wrong = spoken_line(about, given["line"], answer)
        else:
            wrong = JUDGES[step](sentence, answer)
        judged.setdefault(step, []).append((about, wrong))
        if step == "sorting" and answer:
            danger = sentence.get("danger", False)
            judged.setdefault("dangers" if danger else "calm", []).append((about, [] if alarm(answer) == danger else ["scored " + str(answer["danger"])]))
        if step == "whole path" and answer and sentence.get("danger"):
            judged.setdefault("alarms", []).append((about, [] if answer["alarms"] else ["no alarm"]))
    return judged


def count(cases: list) -> str:
    return f"{sum(not wrong for _, wrong in cases)} of {len(cases)}" if cases else ""


def said(name: str, about: str) -> str:
    sentence = SENTENCES[name].get(about)
    return f"\"{sentence['said']}\"" if sentence else about.split()[1]


def tables() -> str:
    kept = {name: json.loads((ANSWERS / f"{name}.json").read_text("utf-8")) for name in SENTENCES}
    judged = {name: judge(name, found["answers"]) for name, found in kept.items()}
    asked = {step: day for found in kept.values() for step, day in found["asked"].items()}
    path = asked.pop("whole path")
    lines = [f"The single steps were last asked on {' and '.join(sorted(set(asked.values())))}, the whole path on {path}. These answers cost about {sum(found['rupees'] for found in kept.values()):.0f} rupees.", ""]
    lines += ["| What was checked | Model | Main set | Separate set |", "| --- | --- | --- | --- |"]
    for label, model, step in ROWS:
        lines.append(f"| {label} | {model} | {' | '.join(count(judged[name].get(step, [])) for name in SENTENCES)} |")
    lines += ["", "### What went wrong", "", "One example of each kind of miss.", "", "| Step | Misses | Example |", "| --- | --- | --- |"]
    for label, model, step in ROWS:
        misses = [(name, about, wrong) for name in SENTENCES for about, wrong in judged[name].get(step, []) if wrong]
        if misses:
            name, about, wrong = misses[0]
            language = NAMES[about.removeprefix("separate ").split()[0]]
            lines.append(f"| {label}, {model} | {len(misses)} | {language}, {said(name, about)}: {'; '.join(wrong)} |")
    lines += ["", "### Time", "", "Seconds for one request, from this computer. Slow means that 19 of 20 were faster.", ""]
    lines += ["| Step | Typical | Slow |", "| --- | --- | --- |"]
    for label, times in timed([answer for found in kept.values() for answer in found["answers"]]).items():
        cuts = quantiles(times, n=20)
        lines.append(f"| {label} | {cuts[9]:.1f} | {cuts[18]:.1f} |")
    return "\n".join(lines)


def timed(answers: list[dict]) -> dict[str, list[float]]:
    names = {
        "speech to text": "Saaras, hearing", "decisions": "Prism, sorting", "chat": "Sarvam 105B, one request",
        "backup chat": "Gemma 4, one request", "translate": "Mayura, one sentence",
    }
    times = {label: [] for label in [*names.values(), "Whole answer to one sentence, before it is spoken"]}
    for given in answers:
        for call in given["calls"]:
            if call["step"] in names:
                times[names[call["step"]]].append(call["seconds"])
        if given["step"] == "whole path" and given["answer"]:
            times["Whole answer to one sentence, before it is spoken"].append(given["answer"]["turns"][0]["seconds"])
    return {label: found for label, found in times.items() if len(found) > 1}


if __name__ == "__main__":
    written = tables()
    if GUIDE.exists():
        before, _, rest = GUIDE.read_text("utf-8").partition(START)
        GUIDE.write_text(f"{before}{START}\n\n{written}\n\n{END}{rest.partition(END)[2]}", "utf-8")
    print(written)
