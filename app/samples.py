"""Ready sentences for the demo. They take the same way through the app as spoken ones, but no model is asked."""

import tomllib
from pathlib import Path

from app.languages import DEFAULT

WORDS = tomllib.loads((Path(__file__).resolve().parent / "words/samples.toml").read_text("utf-8"))
SAYINGS = {saying["key"]: saying for saying in WORDS["say"]}
REPORT, ANNOUNCEMENT, CHALLAN = WORDS["report"], WORDS["announcement"], WORDS["challan"]
REPLIES = ("yes", "no", "done", "identity")
NEWS = [key for key in SAYINGS if key not in REPLIES]


def plain(text: str) -> str:
    return " ".join(text.split()).strip(" .।")


BY_WORDS = {plain(words): saying for saying in SAYINGS.values() for words in saying["words"].values()}
# The same words in every language they are ready in, found by any one of them.
READY = {
    plain(text): texts
    for texts in [
        *(saying["words"] | {"en-IN": saying["english"]} for saying in SAYINGS.values()),
        ANNOUNCEMENT,
        {DEFAULT: REPORT["record"]["summary"], "en-IN": REPORT["record"]["summary_en"]},
    ]
    for text in texts.values()
}


def to_say(state: str, language: str) -> list[tuple[str, str]]:
    """What fits at this point of a call: a label, and the words in the language of the call."""
    keys = {
        "identity": ["identity"],
        "listening": [*NEWS, "done"],
        "confirming": ["yes", "no"],
        "clarifying": ["no"],
    }.get(state, [])
    return [(SAYINGS[key]["label"], SAYINGS[key]["words"].get(language, SAYINGS[key]["words"][DEFAULT])) for key in keys]


class WithSamples:
    """Answers for the ready sentences. Everything else goes on to Sarvam."""

    def __init__(self, sarvam):
        self._sarvam = sarvam

    def __getattr__(self, name):
        return getattr(self._sarvam, name)

    def decide(self, state, questions: dict) -> dict:
        saying = BY_WORDS.get(plain(state.get("worker_said", "")))
        if saying:
            finds = saying["finds"]
            sorts = {key: finds.get(key, 0.0) for key in ("yes", "no", "change")}
            sorts["unclear"] = 0.0 if any(sorts.values()) else 1.0
            return {key: sorts if key == "answer" else finds.get(key, 0.0) for key in questions}
        new = plain(state.get("new_report", ""))
        if new in READY and "same" in questions:
            earlier = questions["same"]["criteria"]
            return {"same": {next((key for key, text in earlier.items() if plain(text) == new), "none"): 1.0}}
        return self._sarvam.decide(state, questions)

    def extract(self, instructions: str, said: str, shape, **more):
        if plain(said) == plain(REPORT["said"]):
            return shape(**REPORT["record"])
        words = said.splitlines()[-1] if said else ""
        saying = BY_WORDS.get(plain(words))
        given = saying and saying["record"] | {"summary": words, "summary_en": saying["english"]}
        if given and shape.model_fields.keys() <= given.keys():
            return shape(**{name: given[name] for name in shape.model_fields})
        return self._sarvam.extract(instructions, said, shape, **more)

    def translate(self, text: str, source: str, target: str) -> str:
        ready = READY.get(plain(text), {})
        return ready[target] if target in ready else self._sarvam.translate(text, source, target)
