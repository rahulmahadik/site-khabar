"""Judges the kept answers and writes the tables of docs/benchmarks.md and docs/load-test.md again. This is free.

uv run python -m evals.benchmarks
"""

import json
from pathlib import Path
from statistics import mean, median, quantiles

from app.languages import NAMES
from app.site_words import nothing_more
from evals.ask import SPOKEN, TRANSLATED
from evals.more import CASES
from evals.sentences import ANSWERS, SENTENCES, missing, wrong_fields
from evals.spoil import LEVELS
from evals.table import alarm, judge, spoken_line

DOCS = Path(__file__).parent.parent / "docs"
EVERYONE = {about: sentence for sentences in SENTENCES.values() for about, sentence in sentences.items()}
# With fewer than this, a slow end is only the slowest one.
ENOUGH = 20


def kept(name: str):
    return json.loads((ANSWERS / f"{name}.json").read_text("utf-8"))


def of(cases: list) -> str:
    """Right ones of all, from a list of what is wrong in each."""
    return f"{sum(not wrong for wrong in cases)} of {len(cases)}"


def slow(times: list[float]) -> float:
    return quantiles(times, n=20)[18] if len(times) >= ENOUGH else max(times)


def row(*cells) -> str:
    return f"| {' | '.join(str(cell) for cell in cells)} |"


def table(heads: tuple, rows: list[tuple]) -> list[str]:
    return ["", row(*heads), row(*["---"] * len(heads)), *(row(*cells) for cells in rows), ""]


def paise(rupees: float) -> str:
    return f"₹{rupees:.2f}" if rupees >= 0.1 else f"{rupees * 100:.2g} paise"


def challan_wrong(case: dict, read: dict) -> list[str]:
    forms = case.get("supplier_forms", [case["supplier"]])
    wrong = [] if any(form.lower() in (read.get("supplier") or "").lower() for form in forms) else ["supplier"]
    wrong += [key for key in ("number", "day") if read.get(key) != case[key]]
    items = read.get("items") or []
    if len(items) != len(case["right"]):
        return [*wrong, "rows"]
    for item, (names, quantity, units) in zip(items, case["right"], strict=True):
        name, unit = (str(item.get(key) or "").lower() for key in ("name", "unit"))
        right = any(form in name for form in names) and any(form in unit for form in units) and item.get("quantity") == quantity
        wrong += [] if right else [names[0]]
    return wrong


def corrected_wrong(case: dict, answer: dict) -> list[str]:
    saved = [record for record in answer["saved"] if record["topic"] == case["saved"]["topic"]]
    if len(answer["saved"]) != 1 or not saved:
        return [f"{len(answer['saved'])} records"]
    wrong = [f"{key} is {saved[0].get(key)}" for key, value in case["saved"].items() if key != "item" and saved[0].get(key) != value]
    item = case["saved"].get("item", "")
    return wrong + ([] if item in saved[0].get("item", "").lower() else ["item"])


class Kept:
    def __init__(self):
        self.answers = {name: kept(name) for name in ("main", "separate", "more")}
        self.more = self.answers["more"]["answers"]
        self.old = [one for name in ("main", "separate") for one in self.answers[name]["answers"]]
        self.judged = [judge(name, self.answers[name]["answers"]) for name in ("main", "separate")]

    def step(self, name: str) -> list[dict]:
        return [one for one in self.more if one["step"] == name]

    def right(self, step: str) -> str:
        return of([wrong for judged in self.judged for _, wrong in judged.get(step, [])])

    def times(self, call: str, clean_only: bool = True) -> list[float]:
        given = self.old if clean_only else [*self.old, *self.more]
        return [one["seconds"] for answer in given for one in answer["calls"] if one["step"] == call]

    def price(self, call: str) -> float:
        return mean(one["rupees"] for answer in [*self.old, *self.more] for one in answer["calls"] if one["step"] == call and one.get("rupees"))


def products(found: Kept) -> list[str]:
    said = mean(len(sentence["said"]) for sentence in EVERYONE.values())
    lines = [one for one in found.old if one["step"] == "line"]
    safe = [[] if one["answer"][0] == case["answer"] else [one["answer"][0]] for one, case in in_order(found, "safe")]
    challans = [challan_wrong(case, one["answer"]["read"]) for one, case in by_look(found)]
    voices = [spoken_line(one["about"], one["line"], one["answer"]) for one in found.step("own voice")]
    dictated = [missing(one["answer"], EVERYONE[one["about"]]["heard"]) for one in found.step("dictate")]

    def timed(times: list[float]) -> tuple[str, str]:
        return f"{median(times):.1f} s", f"{slow(times):.1f} s"

    rows = [
        ("Saaras v4", "Hears every fact in a sentence", found.right("speech"), *timed(found.times("speech to text")), paise(found.price("speech to text"))),
        ("Sarvam Prism", "Finds the topic", found.right("sorting"), *timed(found.times("decisions")), paise(found.price("decisions"))),
        ("Sarvam Prism", "Notices a danger", found.right("dangers"), "same", "same", "same request"),
        ("Sarvam Prism", "Gives no false alarm", found.right("calm"), "same", "same", "same request"),
        ("Sarvam Prism", "Understands the answer to \"are you safe?\"", of(safe), *timed([one["calls"][0]["seconds"] for one in found.step("safe") if one["calls"]]), "as above"),
        ("Sarvam 105B", "Splits a sentence and fills in every field", found.right("fields sarvam-105b"), *timed(found.times("chat")), paise(found.price("chat"))),
        ("Gemma 4 on Token Factory", "The same, as the backup", found.right("fields gemma4"), *timed(found.times("backup chat")), paise(found.price("backup chat"))),
        ("Mayura v1", "Keeps the meaning in English", found.right("translation mayura"), *timed(found.times("translate")), paise(said * TRANSLATED / 1e6)),
        ("Bulbul v4 Flash", "Says a line that is heard back right", found.right("line"), "not kept", "not kept", paise(mean(len(one["line"]) for one in lines) * SPOKEN / 1e6)),
        ("Dictate", "Writes down every fact in a sentence", of(dictated), *timed(found.times("dictate", False)), paise(found.price("dictate"))),
        ("Document AI", "Reads a whole delivery paper right", of(challans), *timed([one["answer"]["seconds"] for one in found.step("challan")]), paise(found.price("document reading"))),
        ("Voice cloning", "Says a line that is heard back right", of(voices), *timed(found.times("own voice", False)), paise(found.price("own voice"))),
    ]
    return table(("Product", "Its job here", "Right", "Middle", "Slow", "Price of one use"), rows)


def in_order(found: Kept, step: str) -> list[tuple[dict, dict]]:
    return [(one, CASES[step][int(one["about"].split()[1])]) for one in found.step(step)]


def by_look(found: Kept) -> list[tuple[dict, dict]]:
    looks = {case["look"]: case for case in CASES["challan"]}
    return [(one, looks[one["about"]]) for one in found.step("challan")]


def loud(found: Kept) -> list[str]:
    def heard(texts: dict[str, str], scores: dict[str, dict]) -> tuple[str, str, str]:
        facts = [missing(texts[about], sentence["heard"]) for about, sentence in EVERYONE.items()]
        raised = {about: bool(scores[about]) and alarm(scores[about]) for about in EVERYONE}
        dangers = [[] if raised[about] else ["missed"] for about, sentence in EVERYONE.items() if sentence.get("danger")]
        calm = [["raised"] if raised[about] else [] for about, sentence in EVERYONE.items() if not sentence.get("danger")]
        return of(facts), of(dangers), of(calm)

    clean = {one["about"]: one["answer"] for one in found.old if one["step"] == "speech"}
    sorted_clean = {one["about"]: one["answer"] for one in found.old if one["step"] == "sorting"}
    rows = [("Clean recording", *heard(clean, sorted_clean))]
    names = {"phone": "Phone line, quiet", "phone, loud site": "Phone line, voice 10 dB above the noise", "phone, very loud site": "Phone line, noise as loud as the voice"}
    for level in LEVELS:
        given = {one["about"]: one["answer"] for one in found.step(level)}
        rows.append((names[level], *heard({about: one["text"] for about, one in given.items()}, {about: one["scores"] for about, one in given.items()})))
    return table(("Sound", "Every fact heard", "Danger noticed", "No false alarm"), rows)


def whole_calls(answers: list[dict]) -> list[dict]:
    return [one for one in answers if one["step"] == "whole path"]


def shape_of(calls: list[dict]) -> dict:
    """What a worker has to answer after the first sentence, and how many of those answers are a yes."""
    turns = [one["answer"]["turns"] for one in calls]
    replies = [reply for one in turns for reply in one[1:]]
    return {
        "answers": len(replies) / len(turns), "yes": sum(not nothing_more(reply["said"]) for reply in replies) / len(turns),
        "most": max(len(one) - 1 for one in turns), "seconds": [sum(turn["seconds"] for turn in one) for one in turns],
    }


def before_and_after(found: Kept) -> list[str]:
    before, after = whole_calls(kept("before")["answers"]), whole_calls(found.old)
    rows = []
    for name, wanted in (("One thing told", lambda topics: len(topics) == 1), ("Two things told", lambda topics: len(topics) > 1)):
        for way, calls in (("a question for each thing", before), ("one yes at the end", after)):
            chosen = [one for one in calls if wanted(EVERYONE[one["about"]]["topics"])]
            shape = shape_of(chosen)
            right = of([wrong_fields(EVERYONE[one["about"]], one["answer"]["saved"]) for one in chosen])
            rows.append((name, way, len(chosen), right, f"{shape['answers']:.1f}", f"{shape['yes']:.1f}", shape["most"]))
    return table(("Call", "Way of talking", "Calls", "Saved right", "Answers to give", "Of these, yes", "Most answers in one call"), rows)


def itself(found: Kept) -> list[str]:
    calls = whole_calls(found.old)
    price = [sum(one["rupees"] for one in call["calls"]) for call in calls]
    spoken = [sum(len(turn["reply"]) for turn in call["answer"]["turns"]) * SPOKEN / 1e6 for call in calls]
    seconds, turns = shape_of(calls)["seconds"], [turn["seconds"] for call in calls for turn in call["answer"]["turns"]]
    corrected = [corrected_wrong(case, one["answer"]) for one, case in in_order(found, "correction")]
    pages = kept("pages")
    again, first = ([one for one in pages if one["first"] == new] for new in (False, True))

    def opened(some: list[dict], key: str, share: float = 1) -> tuple[str, str]:
        return f"{median(one[key] for one in some) / share:.0f}", f"{slow([one[key] for one in some]) / share:.0f}"

    rows = [
        ("From speech to the right saved record", len(calls), found.right("whole path"), ""),
        ("Danger noticed on the way", len(found.judged[0]["alarms"] + found.judged[1]["alarms"]), found.right("alarms"), ""),
        ("A correction such as \"no, 3000\" is saved, and only once", len(corrected), of(corrected), ""),
        ("Thinking time in a whole call", len(calls), f"{median(seconds):.1f} s", f"{slow(seconds):.1f} s"),
        ("Thinking time for one answer", len(turns), f"{median(turns):.1f} s", f"{slow(turns):.1f} s"),
        ("Price of the models in a call", len(calls), paise(median(price)), paise(slow(price))),
        ("Price of speaking all replies fresh", len(calls), paise(median(spoken)), paise(slow(spoken))),
        ("A page comes from the server", len(again), *(f"{one} ms" for one in opened(again, "server"))),
        ("A page is ready, first visit", len(first), *(f"{one} ms" for one in opened(first, "ready"))),
        ("A page is ready, later visits", len(again), *(f"{one} ms" for one in opened(again, "ready"))),
        ("Sent for a page, first visit", len(first), *(f"{one} kB" for one in opened(first, "sent", 1000))),
    ]
    return table(("What", "Samples", "Right, or middle", "Slow end"), rows)


def misses(found: Kept) -> list[str]:
    told = []
    for one, case in in_order(found, "safe"):
        if one["answer"][0] != case["answer"]:
            told.append((f"Are you safe? {NAMES[case['language']]}", case["said"], f"taken as {one['answer'][0] or 'unclear'}, not {case['answer'] or 'unclear'}"))
    for one, case in in_order(found, "correction"):
        if wrong := corrected_wrong(case, one["answer"]):
            told.append((f"Correction, {NAMES[case['language']]}", " / ".join(case["said"]), "; ".join(wrong)))
    for one in found.step("dictate"):
        if lost := missing(one["answer"], EVERYONE[one["about"]]["heard"]):
            told.append((f"Dictate, {NAMES[EVERYONE[one['about']]['language']]}", EVERYONE[one["about"]]["said"], f"wrote \"{one['answer']}\", without {', '.join(lost)}"))
    for level in LEVELS:
        for one in found.step(level):
            sentence = EVERYONE[one["about"]]
            if sentence.get("danger") and not (one["answer"]["scores"] and alarm(one["answer"]["scores"])):
                told.append((f"Danger missed: {level}, {NAMES[sentence['language']]}", sentence["said"], f"heard \"{one['answer']['text']}\""))
    return table(("Where", "Said", "What went wrong"), told) if told else ["", "Nothing went wrong in these.", ""]


def under_load(which: str) -> list[str]:
    found, rows = kept("load")[which], []
    for scene in found["scenes"]:
        pages, tools = scene["pages"], scene["tools"]
        rows.append((
            scene["name"], scene["calls"], scene["a_second"], f"{tools['middle']:.2f} s", f"{tools['slow']:.1f} s", tools["late"],
            f"{pages['slow'] * 1000:.0f} ms", sum(scene["errors"].values()), f"{max(scene['memory'])} MB",
        ))
    heads = ("Scene", "Whole calls", "Requests a second", "Phone tool, middle", "Slow", "Later than 10 s", "Console, slow", "Errors", "Most memory")
    records = found["records"]
    return [*table(heads, rows), f"Records that got a yes: {records['told']}. Lost: {records['lost']}. Double: {records['double']}. Without a yes: {records['extra']}.", ""]


def fill(guide: Path, parts: dict[str, list[str]]) -> None:
    text = guide.read_text("utf-8")
    for name, lines in parts.items():
        start, end = f"<!-- {name}: written by evals/benchmarks.py -->", f"<!-- {name}: end -->"
        before, _, rest = text.partition(start)
        text = f"{before}{start}\n" + "\n".join(lines) + f"\n{end}{rest.partition(end)[2]}"
        print(name, *lines, sep="\n")
    guide.write_text(text, "utf-8")


def main() -> None:
    found = Kept()
    fill(DOCS / "benchmarks.md", {
        "products": products(found), "noise": loud(found), "questions": before_and_after(found), "itself": itself(found), "misses": misses(found),
    })
    fill(DOCS / "load-test.md", {which: under_load(which) for which in kept("load")})


if __name__ == "__main__":
    main()
