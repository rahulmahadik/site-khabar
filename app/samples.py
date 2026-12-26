"""Ready sentences for the demo. They take the same way through the app as spoken ones, but no model is asked."""

import tomllib
from pathlib import Path

from app.languages import DEFAULT
from app.models import Call
from app.parts import SMALL_TALK, PartsShape
from app.topics import LATER, LISTS, SHAPES, TOPICS

WORDS = tomllib.loads((Path(__file__).resolve().parent / "words/samples.toml").read_text("utf-8"))
SAYINGS = {saying["key"]: saying | {"words": saying["words"] | {"en-IN": saying["english"]}} for saying in WORDS["say"]}
REPORT, ANNOUNCEMENT, CHALLAN = WORDS["report"], WORDS["announcement"], WORDS["challan"]
REPLIES = ("yes", "no", "done", "identity", "safe", "need_help", "friend_hurt", "other_person", "thanks")
NEWS = [key for key, saying in SAYINGS.items() if key not in REPLIES and "label" in saying]


def plain(text: str) -> str:
    return " ".join(text.split()).strip(" .।!").lower()


BY_WORDS = {plain(words): saying for saying in SAYINGS.values() for words in [*saying["words"].values(), *saying.get("also", [])]}
# The same words in every language they are ready in, found by any one of them.
READY = {
    plain(text): texts
    for texts in [
        *(saying["words"] for saying in SAYINGS.values()),
        ANNOUNCEMENT,
        {DEFAULT: REPORT["record"]["summary"], "en-IN": REPORT["record"]["summary_en"]},
    ]
    for text in texts.values()
}


def split(words: str) -> dict:
    """The parts of a ready sentence, each with its topic."""
    saying = BY_WORDS[plain(words)]
    language = next((code for code, text in saying["words"].items() if plain(text) == plain(words)), DEFAULT)
    parts = [SAYINGS[key] for key in saying.get("parts", [saying["key"]])]
    topics = [next((topic for topic in TOPICS if topic in part["finds"]), SMALL_TALK) for part in parts]
    return {
        "things": len(parts),
        "parts": [
            {"words": part["words"][language], "topic": topic, "for_other": False}
            for part, topic in zip(parts, topics, strict=True)
        ]
    }


def to_say(call: Call) -> list[tuple[str, str]]:
    """What fits at this point of a call: a label, and the words in the language of the call."""
    state, language = "confirming" if call.danger else "roll_call" if call.roll_call else "from_the_manager" if call.asked_by_manager else call.state, call.language
    keys = {
        "identity": ["identity"],
        "roll_call": ["safe", "friend_hurt", "need_help"],
        "from_the_manager": ["yes", "no"],
        "listening": ["done", *NEWS] if call.noted else [*NEWS, "done"],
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
            return {key: self._choice(question, saying["finds"]) if question["type"] == "choice" else saying["finds"].get(key, 0.0)
                    for key, question in questions.items()}
        new = plain(state.get("new_report", ""))
        if new in READY and "same" in questions:
            earlier = questions["same"]["criteria"]
            return {"same": {next((key for key, text in earlier.items() if plain(text) == new), "none"): 1.0}}
        return self._sarvam.decide(state, questions)

    @staticmethod
    def _choice(question: dict, finds: dict) -> dict:
        """What the sentence was written for, or else the choice for something new or unclear."""
        chosen = {key: finds.get(key, 0.0) for key in question["criteria"]}
        otherwise = next(key for key in ("adds", "unclear", "none", *chosen) if key in chosen)
        return chosen if any(chosen.values()) else chosen | {otherwise: 1.0}

    def extract(self, instructions: str, said: str, shape, **more):
        if shape is PartsShape and plain(said) in BY_WORDS:
            return shape(**split(said))
        if plain(said) == plain(REPORT["said"]):
            return shape(**REPORT["record"])
        words = said.splitlines()[-1].removeprefix(LATER) if said else ""
        saying = BY_WORDS.get(plain(words))
        given = saying and saying["record"] | {"summary": words, "summary_en": saying["english"]}
        one = next((item for topic, item in LISTS.items() if SHAPES[topic] is shape), None)
        if given and one and one.model_fields.keys() <= given.keys():
            return shape(items=[{name: given[name] for name in one.model_fields}])
        if given and shape.model_fields.keys() <= given.keys():
            return shape(**{name: given[name] for name in shape.model_fields})
        return self._sarvam.extract(instructions, said, shape, **more)

    def translate(self, text: str, source: str, target: str) -> str:
        ready = READY.get(plain(text), {})
        return ready[target] if target in ready else self._sarvam.translate(text, source, target)

    def retell(self, said: str, source: str, target: str) -> str:
        ready = READY.get(plain(said), {})
        return ready[target] if target in ready else self._sarvam.retell(said, source, target)
