"""Only the danger question, on every sentence there is about one, and on the harmless ones. This spends credits.

uv run python -m evals.dangers --at-most 3
"""

import argparse
import json
import time
import tomllib
from pathlib import Path

from app.config import Settings
from app.conversation import LIKELY, topic_questions
from app.danger_talk import DANGER_QUESTIONS, is_danger, is_no_danger
from app.sarvam import SarvamUnavailable
from evals.ask import Meter, Watched
from evals.sentences import SENTENCES
from evals.talk import FILES, HERE

# Sarvam refuses more than about one a second, and a refused one is asked again after a while.
EVERY, WAIT, TRIES = 1.0, 8, 6
ASKED = ("danger", "safety", "hurt", "now")


def cases() -> list[tuple[str, str, bool]]:
    """The set, the words and whether there is a danger in them."""
    found = [(name, one["said"], one.get("danger", False)) for name, some in SENTENCES.items() for one in some.values()]
    for name, file in FILES.items():
        found += [(f"talk, {name}", one["said"], "danger" in one["want"]) for one in tomllib.loads(file.read_text("utf-8"))["case"]]
    beside = tomllib.loads((HERE / "medicine.toml").read_text("utf-8"))
    found += [("medicine", said, kind == "danger") for kind, lines in beside.items() for some in lines.values() for said in some]
    return found


def heard(answers: dict) -> bool:
    return is_danger(answers) or (answers["safety"] >= LIKELY and not is_no_danger(answers))


def ask(key: str, meter: Meter, said: str) -> dict:
    began = time.monotonic()
    for tries in range(1, TRIES + 1):
        try:
            answer = Watched(key, meter).decide({"worker_said": said}, DANGER_QUESTIONS | topic_questions())
            time.sleep(max(0, EVERY - (time.monotonic() - began)))
            return answer
        except SarvamUnavailable:
            if tries == TRIES:
                raise
            time.sleep(WAIT)


def main(at_most: float, keep: str, only: str) -> None:
    key, meter = Settings().sarvam_api_key.get_secret_value(), Meter(at_most)
    everyone = [case for case in cases() if only in case[0]]
    answers = [ask(key, meter, said) for _, said, _ in everyone]
    found = [(*case, heard(answer), answer) for case, answer in zip(everyone, answers, strict=True)]
    for name in dict.fromkeys(case[0] for case in everyone):
        for danger, label in ((True, "danger heard"), (False, "no false alarm")):
            some = [got == danger for which, _, is_one, got, _ in found if which == name and is_one == danger]
            if some:
                print(f"{name}: {label} {sum(some)} of {len(some)}")
    for name, said, danger, got, answer in found:
        if got != danger:
            print("MISSED" if danger else "false alarm", f"| {name} | {said} | danger {answer['danger']:.2f} now {answer['now']['now']:.2f} safety {answer['safety']:.2f}")
    print("rupees", round(meter.spent, 2))
    if keep:
        kept = [{"set": name, "said": said, "danger": danger, "scores": {key: answer[key] for key in ASKED}} for name, said, danger, _, answer in found]
        Path(keep).write_text("[\n" + ",\n".join(json.dumps(one, ensure_ascii=False) for one in kept) + "\n]\n", "utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--at-most", type=float, default=3)
    parser.add_argument("--keep", default="")
    parser.add_argument("--only", default="", help="one set, such as medicine")
    options = parser.parse_args()
    main(options.at_most, options.keep, options.only)
