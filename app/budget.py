"""Counts what a public demo spends on Sarvam and stops before it is too much. The amounts are estimates in rupees."""

import json
import tomllib
from base64 import b64encode
from collections import OrderedDict
from pathlib import Path
from threading import Lock

from app.deps import site_now
from app.sarvam import Sarvam, SarvamUnavailable, note_answer

# Everything once, with own spoken words in every talk, fits into the first one.
FOR_A_VISITOR, FOR_AN_ADDRESS, FOR_A_DAY = 20.0, 50.0, 100.0
# Hearing half a minute, understanding it and speaking the answer.
ONE_TURN = 0.7
HEARING, DECIDING, FILLING, READING_A_PHOTO = 0.25, 0.01, 0.05, 2.5
# One question to the managed agent, with what it looks up.
ASKING = 0.5
FOR_A_LETTER = 0.002
# Finding the language of typed words, and writing them in its own letters.
FOR_A_LETTER_WRITTEN = 0.00235
KEPT_REPLIES = 300


class LimitReached(SarvamUnavailable):
    pass


class Budget:
    def __init__(self, file: Path, today=lambda: site_now().date(), most: float | None = None):
        self._file = file
        self._today = today
        self._most = most
        self._lock = Lock()
        self._day, self._spent = "", {}
        self._can_count = True

    @property
    def total(self) -> float:
        return self._spent.get("everyone", 0)

    def _start_day(self) -> None:
        """What everyone has spent today is kept in a file, so a restart does not start it again."""
        today = self._today().isoformat()
        if self._day == today:
            return
        is_first, self._day, self._spent = not self._day, today, {"everyone": 0.0}
        if is_first and (spent := self._spent_before(today)) is None:
            # Nobody knows what was spent before, so today counts as used up. The new file lets tomorrow start well.
            self._spent["everyone"] = FOR_A_DAY
            self._write_down(FOR_A_DAY)
        elif is_first:
            self._spent["everyone"] = spent

    def _spent_before(self, today: str) -> float | None:
        """Nothing if the file is damaged."""
        try:
            spent = float(json.loads(self._file.read_text()).get(today, 0))
        except FileNotFoundError:
            return 0.0
        except (OSError, ValueError, TypeError, AttributeError):
            return None
        return spent if spent >= 0 else None

    def _write_down(self, spent: float) -> bool:
        """What cannot be counted, as on a full disk, is not spent."""
        new = self._file.with_suffix(".new")
        try:
            new.write_text(json.dumps({self._day: spent}))
            new.replace(self._file)
            self._can_count = True
        except OSError:
            self._can_count = False
        return self._can_count

    def used_up(self, visitor: str, address: str, cost: float = ONE_TURN) -> str:
        """Whose limit would be passed: everyone's, this visitor's, that of their address, or nobody's. Or "count" while nothing can be counted."""
        with self._lock:
            self._start_day()
            return self._over(visitor, address, cost)

    def _over(self, visitor: str, address: str, cost: float) -> str:
        if self.total + cost > (self._most or FOR_A_DAY):
            return "everyone"
        # There may be room on the disk again by now.
        if not self._can_count and not self._write_down(self._spent["everyone"]):
            return "count"
        if self._spent.get(visitor, 0) + cost > FOR_A_VISITOR:
            return "visitor"
        return "address" if self._spent.get(address, 0) + cost > FOR_AN_ADDRESS else ""

    def pay(self, visitor: str, address: str, cost: float) -> None:
        with self._lock:
            self._start_day()
            if self._over(visitor, address, cost) or not self._write_down(self._spent["everyone"] + cost):
                raise LimitReached
            for key in ("everyone", visitor, address):
                self._spent[key] = self._spent.get(key, 0) + cost


def made_before() -> dict[tuple[str, str], list[str]]:
    """What the agent says in the call of the guided day, spoken once by Bulbul. evals/voices.py makes these files."""
    here = Path(__file__).parent
    lines = tomllib.loads((here / "words" / "voices.toml").read_text("utf-8"))["line"]
    return {(one["text"], one["language"]): [b64encode((here / "static/start/voice" / one["file"]).read_bytes()).decode()] for one in lines}


class Replies:
    """Spoken replies kept in memory for a while, so that the same words are paid only once. They are also heard when Bulbul fails or a limit is reached."""

    def __init__(self, ready: dict | None = None):
        self._ready = ready or {}
        self._kept: OrderedDict = OrderedDict()
        self._lock = Lock()

    def get(self, key):
        if ready := self._ready.get(key[:2]):
            return ready
        with self._lock:
            if key in self._kept:
                self._kept.move_to_end(key)
            return self._kept.get(key)

    def keep(self, key, clips: list[str]) -> None:
        with self._lock:
            self._kept[key] = clips
            if len(self._kept) > KEPT_REPLIES:
                self._kept.popitem(last=False)


class Metered:
    """Sarvam for one visitor. Each request is paid for before it is sent."""

    def __init__(self, sarvam: Sarvam, budget: Budget, replies: Replies, visitor: str, address: str):
        self._sarvam, self._budget, self._replies = sarvam, budget, replies
        self._who = visitor, address
        self.ready = sarvam.ready

    @property
    def used_up(self) -> str:
        return self._budget.used_up(*self._who)

    def _pay(self, cost: float) -> None:
        self._budget.pay(*self._who, cost)

    def _start_turn(self) -> None:
        """A turn is only begun when there is enough left to finish it."""
        if self.used_up:
            raise LimitReached
        self._pay(HEARING)

    def transcribe(self, *given):
        self._start_turn()
        return self._sarvam.transcribe(*given)

    def dictate(self, *given):
        self._start_turn()
        return self._sarvam.dictate(*given)

    def decide(self, *given):
        self._pay(DECIDING)
        return self._sarvam.decide(*given)

    def extract(self, *given, **more):
        self._pay(FILLING)
        return self._sarvam.extract(*given, **more)

    def agent(self, *given):
        self._pay(ASKING)
        return self._sarvam.agent(*given)

    def translate(self, text: str, source: str, target: str) -> str:
        self._pay(len(text) * FOR_A_LETTER)
        return self._sarvam.translate(text, source, target)

    def in_letters(self, typed: str):
        self._pay(len(typed) * FOR_A_LETTER_WRITTEN)
        return self._sarvam.in_letters(typed)

    def retell(self, *given) -> str:
        self._pay(FILLING)
        return self._sarvam.retell(*given)

    def read_challan(self, *given) -> str:
        self._pay(READING_A_PHOTO)
        return self._sarvam.read_challan(*given)

    def read_paper(self, *given) -> str:
        self._pay(READING_A_PHOTO)
        return self._sarvam.read_paper(*given)

    def challan_result(self, job_id: str):
        return self._sarvam.challan_result(job_id)

    def speak(self, text: str, language: str, codec: str = "wav") -> list[str]:
        key = text, language, codec
        if kept := self._replies.get(key):
            # It is still the voice of Bulbul, only not asked for again.
            note_answer("text to speech")
            return kept
        self._pay(len(text) * FOR_A_LETTER)
        clips = self._sarvam.speak(text, language, codec)
        if not any(clips):
            raise SarvamUnavailable("text to speech")
        self._replies.keep(key, clips)
        return clips
