"""Ready sentences for the demo. The models are asked as for any other words. What is stored here only helps out when they cannot answer."""

import tomllib
from contextlib import nullcontext
from itertools import groupby
from pathlib import Path

from app.languages import DEFAULT, ENGLISH, names_a_danger, say, ways
from app.models import Call, SalesTalk
from app.parts import SMALL_TALK, PartsShape
from app.sample_numbers import RealNumber, real_number_in
from app.sarvam import STORED, Heard, SarvamUnavailable, note_answer, within
from app.spoken_numbers import TWICE, digit_runs
from app.topics import LATER, LISTS, SHAPES, TOPICS, short_names

WORDS = tomllib.loads((Path(__file__).resolve().parent / "words/samples.toml").read_text("utf-8"))
SAYINGS = {saying["key"]: saying | {"words": saying["words"] | {"en-IN": saying["english"]}} for saying in WORDS["say"]}
REPORT, ANNOUNCEMENT, CHALLAN = WORDS["report"], WORDS["announcement"], WORDS["challan"]
# Work that a supervisor gives out in one sentence.
WORK = WORDS["work"]
REPLIES = ("yes", "no", "done", "identity", "safe", "need_help", "friend_hurt", "it_is_me", "other_person", "thanks", "all_of_it")
SUMS = ("sum_500", "sum_1000", "sum_2000")
NEWS = [key for key, saying in SAYINGS.items() if key not in (*REPLIES, *SUMS) and "label" in saying]


# What a buyer can say with one tap, with the fields that the words fill.
BUYER = WORDS["buyer"]

# Seconds that the models have for a ready sentence.
FOR_A_TAP = 4
# "My phone number is" tells nothing else. A phone number has at least so many digits.
FEW_WORDS, A_PHONE = 5, 7


def plain(text: str) -> str:
    return " ".join(text.split()).strip(" .।!?").lower()


BY_WORDS = {plain(words): saying for saying in SAYINGS.values() for words in [*saying["words"].values(), *saying.get("also", [])]}
# The same words in every language they are ready in, found by any one of them.
READY = {
    plain(text): texts
    for texts in [
        *(saying["words"] for saying in SAYINGS.values()),
        ANNOUNCEMENT,
        {DEFAULT: REPORT["said"], "en-IN": REPORT["summary_en"]},
        *(task["words"] for task in WORK["task"]),
    ]
    for text in texts.values()
}


def is_ready(words: str) -> bool:
    return plain(words) in BY_WORDS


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
    asked = call.draft if call.state == "clarifying" and call.draft and not call.danger else {}
    if asked.get("topic") == "leave_out":
        named = [(thing["label"], thing["words"]) for thing in asked["things"]]
        return [*dict.fromkeys(named), (SAYINGS["all_of_it"]["label"], SAYINGS["all_of_it"]["words"][call.language])]
    if not call.danger and (choices := choices_in(call)):
        return choices
    state, language = "confirming" if call.danger else "roll_call" if call.roll_call else "from_the_manager" if call.asked_by_manager else call.state, call.language
    keys = {
        "identity": ["identity"],
        "roll_call": ["safe", "friend_hurt", "need_help"],
        "from_the_manager": ["yes", "no"],
        "listening": ["done", *NEWS] if call.noted else [*NEWS, "done"],
        "confirming": ["yes", "no"],
        "clarifying": ["yes", "no"] if asked.get("offers") else [*SUMS, "no"] if asked.get("topic") == "advance" else ["no"],
    }.get(state, [])
    return [(SAYINGS[key]["label"], SAYINGS[key]["words"].get(language, SAYINGS[key]["words"][DEFAULT])) for key in keys]


def asks_full_or_half(language: str, question: str) -> bool:
    """Also for a day that is not today, where the date stands in the question."""
    before, after = ways(language, "ask_part_on")[0].split("{day}")
    return question in ways(language, "ask_part") or (question.startswith(before) and question.endswith(after))


def choices_in(call: Call) -> list[tuple[str, str]]:
    """The answers to a question that is not one for a yes or a no."""
    draft, keys = call.draft or {}, []
    if call.state == "confirming" and draft.get("asks_what"):
        keys = short_names(call.noted)
    elif call.state == "clarifying" and asks_full_or_half(call.language, draft.get("read_back") or ""):
        keys = ["full", "half"]
    return [(say(ENGLISH, key).capitalize(), say(call.language, key)) for key in keys]


def for_a_buyer(talk: SalesTalk) -> list[tuple[str, str]]:
    """Two sentences to begin with, and a yes or a no to what was read back."""
    if talk.kind != "enquiry" or talk.step == "over":
        return []
    ready = [SAYINGS["yes"], SAYINGS["no"]] if talk.step == "right" else BUYER
    return [(one["label"], one["words"][talk.language]) for one in ready]


def buyer_saying(words: str) -> dict | None:
    return next((one for one in BUYER if plain(words) in map(plain, one["words"].values())), None)


def in_time_for(words: str):
    """Someone who taps a ready sentence does not wait long for the models, because its answer is known."""
    return within(FOR_A_TAP) if is_ready(words) or buyer_saying(words) else nullcontext()


def without_a_real_number(heard: Heard, in_danger: bool = False) -> Heard:
    """A spoken number is refused like a typed one. Words that tell something else too, such as a danger, are kept without it."""
    if not real_number_in(heard.text):
        return heard
    left = leave_out_numbers(heard.text)
    if not (in_danger or names_a_danger(heard.text) or len(left.split()) > FEW_WORDS):
        raise RealNumber
    return Heard(left, heard.language)


def digits_of(word: str) -> int:
    return sum(sign.isdecimal() for sign in word) or len("".join(digit_runs(word))) or int(word.lower() in TWICE)


def leave_out_numbers(words: str) -> str:
    """Without the runs of digits that are as long as a phone number, also when they are said digit by digit."""
    kept = []
    for is_number, group in groupby(words.split(), lambda word: digits_of(word) > 0 or not any(map(str.isalnum, word))):
        run = list(group)
        kept += ["…"] if is_number and sum(map(digits_of, run)) >= A_PHONE else run
    return " ".join(kept)



class WithSamples:
    """Sarvam, with stored answers for the ready sentences when it is slow, failing or used up for today."""

    def __init__(self, sarvam):
        self._sarvam = sarvam

    def __getattr__(self, name):
        return getattr(self._sarvam, name)

    def dictate(self, *given) -> Heard:
        return without_a_real_number(self._sarvam.dictate(*given))

    def _or_stored(self, ask, stored):
        """The real answer where there is one."""
        if getattr(self._sarvam, "ready", False):
            try:
                return ask()
            except SarvamUnavailable:
                pass
        note_answer(STORED)
        return stored()

    def decide(self, state, questions: dict) -> dict:
        saying = BY_WORDS.get(plain(state.get("worker_said", "")))
        if saying:
            return self._or_stored(lambda: self._sarvam.decide(state, questions), lambda: self._decided(saying["finds"], questions))
        new = plain(state.get("new_report", ""))
        if new in READY and "same" in questions:
            earlier = questions["same"]["criteria"]
            return {"same": {next((key for key, text in earlier.items() if plain(text) == new), "none"): 1.0}}
        return self._sarvam.decide(state, questions)

    def _decided(self, finds: dict, questions: dict) -> dict:
        return {key: self._choice(question, finds) if question["type"] == "choice" else finds.get(key, 0.0) for key, question in questions.items()}

    @staticmethod
    def _choice(question: dict, finds: dict) -> dict:
        """What the sentence was written for, or else the choice for something new or unclear."""
        chosen = {key: finds.get(key, 0.0) for key in question["criteria"]}
        otherwise = next(key for key in ("adds", "unclear", "none", *chosen) if key in chosen)
        return chosen if any(chosen.values()) else chosen | {otherwise: 1.0}

    def extract(self, instructions: str, said: str, shape, **more):
        stored = self._filled(said, shape)
        if stored is not None and "tasks" in shape.model_fields:
            # The words of each worker belong to this very reading, so it is taken as it is.
            note_answer(STORED)
            return stored
        if stored is None:
            return self._sarvam.extract(instructions, said, shape, **more)
        return self._or_stored(lambda: self._sarvam.extract(instructions, said, shape, **more), lambda: stored)

    @staticmethod
    def _filled(said: str, shape):
        if shape is PartsShape and plain(said) in BY_WORDS:
            return shape(**split(said))
        if plain(said) == plain(REPORT["said"]):
            return shape(**REPORT["record"])
        language = next((code for code, words in WORK["words"].items() if plain(words) == plain(said)), "")
        if language and "tasks" in shape.model_fields:
            return shape(tasks=[given["names"][language] | {"employee_id": "", "task": given["words"][language], "task_en": given["words"]["en-IN"]} for given in WORK["task"]])
        if (buyer := buyer_saying(said)) and buyer["record"].keys() <= shape.model_fields.keys():
            return shape(**buyer["record"])
        words = said.splitlines()[-1].removeprefix(LATER) if said else ""
        saying = BY_WORDS.get(plain(words))
        if saying and saying["key"] in ("yes", "no") and "right" in shape.model_fields:
            return shape(right=saying["key"])
        given = saying and saying["record"] | {"summary": words, "summary_en": saying["english"]}
        one = next((item for topic, item in LISTS.items() if SHAPES[topic] is shape), None)
        if given and one and one.model_fields.keys() <= given.keys():
            return shape(items=[{name: given[name] for name in one.model_fields}])
        if given and shape.model_fields.keys() <= given.keys():
            return shape(**{name: given[name] for name in shape.model_fields})
        return None

    def translate(self, text: str, source: str, target: str) -> str:
        ready = READY.get(plain(text), {})
        return ready[target] if target in ready else self._sarvam.translate(text, source, target)

    def retell(self, said: str, source: str, target: str) -> str:
        ready = READY.get(plain(said), {})
        return ready[target] if target in ready else self._sarvam.retell(said, source, target)
