"""What works behind each step of the guided day, for the strip "Inside Site Khabar".

The visitor taps ready sentences, and those need no model. The same sentences went through Sarvam's products once for real,
and evals/inside.py saved what came back. These values are shown as a saved run with its date.
"""

import tomllib
from pathlib import Path

from app.call_back import SURE
from app.languages import ENGLISH, HINDI
from app.task_call import DONE, HALF, STUCK

SAVED = tomllib.loads((Path(__file__).parent / "words" / "inside.toml").read_text("utf-8"))
DAY = f"{SAVED['day']:%-d %B}"
# What is done by rules and by no model.
OWN = "Site Khabar"
STATE = {DONE: "the work is done", HALF: "the work is half done", STUCK: "the work is stuck"}


def step(who: str, did: str, *words: str, language: str = ENGLISH) -> dict:
    return {"who": who, "did": did, "words": words, "language": language}


def morning(sounds_like: str) -> list[dict]:
    """From the voice of the supervisor to the tasks. `sounds_like` is the worker whose name was written another way."""
    heard, wrote = SAVED["heard"], SAVED["wrote"]
    other = wrote["task"][1]["worker"]
    return [
        step("Dictate", f"heard in {heard['seconds']} seconds:", heard["text"], language=HINDI),
        step("Sarvam 105B", f"wrote the tasks in {wrote['seconds']} seconds:", *(f"{one['worker']}: {one['task']}" for one in wrote["task"])),
        step(OWN, f"finds one worker here who sounds like {other}:", sounds_like),
        step(OWN, "saves nothing before the yes."),
    ]


def ringing(told: str) -> list[dict]:
    return [
        step("Bulbul", f"spoke the task for {told} in Bengali, in {SAVED['told']['seconds']} seconds:", SAVED["told"]["text"], language="bn-IN"),
        step(OWN, "decides who is called and when."),
    ]


def asking() -> list[dict]:
    return [step("Bulbul", f"spoke the question in {SAVED['spoke']['seconds']} seconds:", SAVED["spoke"]["text"], language=HINDI)]


def answered(state: str) -> list[dict]:
    """Nothing for an answer that was not in the saved run."""
    if (one := SAVED["answer"].get(state)) is None:
        return []
    lines = [
        step("Saaras", f"heard in {one['heard_seconds']} seconds:", one["heard"], language=HINDI),
        step("Prism", f"is {one['sure']} percent sure that {STATE[state]}."),
    ]
    if one["material"] >= SURE * 100:
        lines.append(step("Prism", f"is {one['material']} percent sure that material is missing."))
    if state == HALF and one["sure"] < SURE * 100:
        lines.append(step(OWN, f"needs {SURE * 100:.0f} percent to be sure. Cement is missing, so it notes half done."))
    return [*lines, step("Sarvam 105B", "wrote it in English:", one["english"])]


def evening(lines: int, is_read: bool) -> list[dict]:
    """These are values of this run, not of the saved one."""
    news = [step(OWN, f"wrote the {lines} lines of today’s news from the records. No model changes them.")]
    return [*news, step("Bulbul", "speaks each line when you press the button.")] if is_read else news
