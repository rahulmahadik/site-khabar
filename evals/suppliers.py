"""What suppliers could answer, read by the real model through the code of the supplier call. This spends credits.

uv run python -m evals.suppliers --at-most 3
"""

import argparse
import json
import time
import tomllib
from datetime import date, timedelta
from pathlib import Path

from app.config import Settings
from app.models import SupplierCall
from app.supplier_talk import CHARGE, DAY, PRICE, STEPS, STOCK, read, understood
from evals.ask import Meter, Watched
from evals.talk import HERE

TODAY = date(2026, 12, 28)
WAIT, TRIES = 8, 4


def reading(shape, said: str, step: str) -> dict:
    """Only what the call would take from it, with every question before this one answered."""
    found, got = understood(shape, said, TODAY, step, dict.fromkeys(STEPS[: STEPS.index(step)] if step in STEPS else STEPS)), {}
    if STOCK in found:
        got["stock"] = found[STOCK]["is"]
    if PRICE in found:
        got |= {"price": found[PRICE]["paise"] / 100, "for": found[PRICE]["for"]}
    if DAY in found:
        got["day"] = (date.fromisoformat(found[DAY]["day"]) - TODAY) // timedelta(days=1)
    if CHARGE in found:
        got["charge"] = found[CHARGE]["paise"] / 100
    marks = {"refuses": shape.wants_a_promise or shape.condition != "none", "stop": shape.no_more_calls, "right": shape.right if shape.right != "not_said" else ""}
    marks["condition"] = shape.condition if shape.condition != "none" else ""
    return got | {name: value for name, value in marks.items() if value}


def is_right(case: dict, got: dict) -> bool:
    if case["want"].get("unclear"):
        return case["step"] not in got
    # A condition nobody set would worry the manager for nothing.
    return got.get("condition") == case["want"].get("condition") and all(got.get(name) == value for name, value in case["want"].items())


def main(at_most: float, keep: str) -> None:
    key, meter, kept = Settings().sarvam_api_key.get_secret_value(), Meter(at_most), []
    for case in tomllib.loads((HERE / "suppliers.toml").read_text("utf-8"))["case"]:
        call = SupplierCall(ask_id=0, supplier_id=0, language=case["language"], what="", step=case["step"])
        for tries in range(1, TRIES + 1):
            if (shape := read(Watched(key, meter), call, case["said"])) is not None:
                break
            time.sleep(WAIT * tries)
        got = reading(shape, case["said"], case["step"]) if shape else {"failed": True}
        kept.append(case | {"got": got, "right": bool(shape) and is_right(case, got)})
    print(f"{sum(one['right'] for one in kept)} of {len(kept)}")
    for one in kept:
        if not one["right"]:
            print(f"  {one['language']} {one['step']}: {one['said']}\n    wanted {one['want']}, got {one['got']}")
    print("rupees", round(meter.spent, 2))
    if keep:
        Path(keep).write_text("[\n" + ",\n".join(json.dumps(one, ensure_ascii=False) for one in kept) + "\n]\n", "utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--at-most", type=float, default=3)
    parser.add_argument("--keep", default="")
    options = parser.parse_args()
    main(options.at_most, options.keep)
