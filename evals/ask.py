"""Asks the real Sarvam models and keeps their raw answers. This spends credits.

uv run python -m evals.ask main --at-most 40
"""

import argparse
import io
import json
import logging
import sys
import tempfile
import threading
import time
import wave
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from sqlmodel import Session, select

from app import parts as parts_of
from app.config import Settings
from app.conversation import start_call, take_turn, topic_questions
from app.danger_talk import DANGER_QUESTIONS
from app.db import make_engine
from app.deps import site_now
from app.health import BACKUP
from app.languages import ENGLISH, NAMES, say, say_overtime
from app.models import Alert, Attendance, Report, Site, Worker
from app.noting import REPLY_QUESTION
from app.sarvam import OWN_VOICE, PATIENT, RETELL, Retold, Sarvam, SarvamUnavailable
from app.site_words import SITE_WORDS
from app.topics import SHAPES, instructions
from evals.sentences import ANSWERS, REPLIES, SENTENCES, hours_and_rupees

AUDIO = Path(__file__).parent / "audio"
MAIN, SPARE = ("chat", "sarvam-105b"), (BACKUP, "gemma4")
STEPS = ("speech", "sorting", "reply", "fields", "translation", "spoken_line", "whole_path")
# More at once and Sarvam refuses some of them.
AT_ONCE = 2
# Rupees, from Sarvam's price list: a minute of speech, and a million characters or tokens.
A_MINUTE, DICTATED, A_PAGE = 0.49, 0.50, 1
SPOKEN, TRANSLATED, SORTED = 2000, 2000, 4
FOUND, LETTERS = 350, 2000
WRITTEN = {"sarvam-105b": (10, 25), "gemma4": (35, 90)}


class TooDear(Exception):
    pass


class Meter:
    def __init__(self, at_most: float):
        self.at_most, self.spent = at_most, 0.0
        self.lock = threading.Lock()

    def add(self, rupees: float) -> None:
        with self.lock:
            self.spent += rupees
            if self.spent > self.at_most:
                raise TooDear(f"Stopped at {self.spent:.2f} rupees")


def seconds_of(sound: bytes) -> float:
    with wave.open(io.BytesIO(sound)) as file:
        # A streamed file does not know its own length.
        return (len(sound) - 44) / (file.getframerate() * file.getsampwidth() * file.getnchannels())


ONE_AT_A_TIME, LAST = threading.Lock(), [0.0]
# Seconds between two requests, because the demo that people try uses the same key.
EVERY = 1.0


def wait_for_a_turn() -> None:
    with ONE_AT_A_TIME:
        time.sleep(max(0, LAST[0] + EVERY - time.monotonic()))
        LAST[0] = time.monotonic()


class Watched(Sarvam):
    """The app's own calls to Sarvam, with the time and the cost of each."""

    def __init__(self, key: str, meter: Meter, model: tuple[str, str] | None = None):
        super().__init__(key)
        self.meter, self.model, self.calls, self.refused = meter, model, [], 0

    def _call(self, name, method, *args, **arguments):
        wait_for_a_turn()
        began = time.monotonic()
        try:
            answer = super()._call(name, method, *args, **arguments)
        except SarvamUnavailable:
            self.refused += 1
            raise
        rupees = self.cost(name, answer, arguments)
        self.calls.append({"step": name, "seconds": round(time.monotonic() - began, 2), "rupees": round(rupees, 5)})
        self.meter.add(rupees)
        return answer

    def cost(self, name: str, answer, arguments: dict) -> float:
        if name == "speech to text":
            return seconds_of(arguments["file"][1]) / 60 * A_MINUTE
        if name == "text to speech":
            return len(arguments["text"]) * SPOKEN / 1e6
        if name == "translate":
            return len(arguments["input"]) * TRANSLATED / 1e6
        if name in ("language", "letters"):
            return len(arguments["input"]) * (FOUND if name == "language" else LETTERS) / 1e6
        if name == "decisions":
            return answer.usage.input_tokens * SORTED / 1e6
        if name == "dictate":
            return seconds_of(arguments["file"][1]) / 60 * DICTATED
        if name == OWN_VOICE:
            return len(arguments["text"]) * SPOKEN / 1e6
        if name.startswith("document"):
            return A_PAGE if name == "document reading" else 0
        read, wrote = WRITTEN[arguments["model"]]
        return (answer.usage.prompt_tokens * read + answer.usage.completion_tokens * wrote) / 1e6

    def extract(self, instructions, said, shape, seconds=PATIENT):
        """One chosen model when two are compared, and otherwise the way the app does it."""
        if self.model:
            return self._fill(*self.model, instructions, said, shape, PATIENT)
        return super().extract(instructions, said, shape, seconds)


def the_key() -> str:
    return Settings().sarvam_api_key.get_secret_value() or sys.exit("Write SARVAM_API_KEY into .env first. This check asks the real models.")


class Asker:
    def __init__(self, at_most: float):
        self.key = the_key()
        self.meter = Meter(at_most)

    def ask(self, step: str, about: str, use, model=None) -> dict:
        """A request that is refused is asked again after a while, so only answers are judged."""
        for tries in range(1, 6):
            sarvam = Watched(self.key, self.meter, model)
            try:
                answer = use(sarvam)
                break
            except SarvamUnavailable:
                answer = None
                time.sleep(5 * tries)
        return {"step": step, "about": about, "answer": answer, "tries": tries, "refused": sarvam.refused, "calls": sarvam.calls}

    def sound(self, text: str, language: str, name: str) -> bytes:
        file = AUDIO / f"{name}.wav"
        if not file.exists():
            file.write_bytes(b64decode(Watched(self.key, self.meter).speak(text, language)[0]))
        return file.read_bytes()

    def speech(self, about: str, sentence: dict) -> dict:
        sound = self.sound(sentence["said"], sentence["language"], about)
        return self.ask("speech", about, lambda sarvam: sarvam.transcribe(sound, "audio/wav", sentence["language"]).text)

    def sorting(self, about: str, sentence: dict) -> dict:
        questions = DANGER_QUESTIONS | topic_questions()
        return self.ask("sorting", about, lambda sarvam: sarvam.decide({"worker_said": sentence["said"]}, questions))

    def reply(self, about: str, reply: dict) -> dict:
        language = reply["language"]
        noted = f"{say(language, 'full')}, {say_overtime(language, 120)}"
        asked = say(language, "all_right", who="", list=noted)
        state = {"worker_said": reply["said"], "phone_line_asked": asked}
        return self.ask("reply", about, lambda sarvam: sarvam.decide(state, {"answer": REPLY_QUESTION})["answer"])

    def fields(self, about: str, sentence: dict, model: tuple[str, str]) -> dict:
        def use(sarvam: Watched) -> list[dict]:
            parts = parts_of.split(sarvam, sentence["said"])
            if parts is None and sarvam.refused:
                raise SarvamUnavailable
            if parts is None:
                return []
            found = []
            for part in parts:
                read = {}
                if part.topic in SHAPES:
                    asked = instructions(part.topic, NAMES[sentence["language"]])
                    read = sarvam.extract(asked, part.words, SHAPES[part.topic]).model_dump()
                found += [{"topic": part.topic, "words": part.words} | item for item in read.get("items", [read])]
            return found

        return self.ask(f"fields {model[1]}", about, use, model)

    def translation(self, about: str, sentence: dict, model: tuple[str, str] | None) -> dict:
        def use(sarvam: Watched) -> str:
            if model is None:
                return sarvam.translate(sentence["said"], sentence["language"], ENGLISH)
            asked = f"Translate into English: {sentence['said']}"
            return sarvam.extract(RETELL.format(language="English"), asked, Retold).translation

        return self.ask(f"translation {model[1] if model else 'mayura'}", about, use, model)

    def spoken_line(self, language: str, key: str, text: str) -> dict:
        about = f"{language} {key}"
        sound = self.sound(text, language, f"line {about}")

        def use(sarvam: Watched) -> str:
            response = sarvam._call(
                "speech to text", sarvam._client.speech_to_text.transcribe,
                file=("speech", sound, "audio/wav"), model="saaras:v4", mode="transcribe", language_code=language,
            )
            return response.transcript

        return self.ask("line", about, use) | {"line": text}

    def whole_path(self, about: str, sentence: dict) -> dict:
        """A call from a worker's own phone: the sentence, a yes to a danger, that this was all, and the last yes."""
        language = sentence["language"]
        sound = self.sound(sentence["said"], language, about)
        yes = self.sound(REPLIES[language]["yes"], language, f"{language} yes")

        def use(sarvam: Watched) -> dict:
            now = site_now()
            with tempfile.TemporaryDirectory() as folder, Session(make_engine(f"sqlite:///{folder}/call.db")) as session:
                session.add(Site(id=1, name="Neem Tower"))
                session.commit()
                session.add(Worker(number=1001, name="Ramesh Yadav", phone="+910000000001", language=language, site_id=1, verified=True))
                session.commit()
                call, _ = start_call(session, "+910000000001", now)
                turns = []
                for _ in range(6):
                    asked = call.danger or call.state == "confirming"
                    typed = SITE_WORDS["all"][language][0] if turns and not asked else ""
                    recording = [] if typed else [(yes if turns else sound, "audio/wav")]
                    began = time.monotonic()
                    turn = take_turn(session, sarvam, call, str(uuid4()), recording, now, typed)
                    turns.append({"said": turn.said, "reply": turn.reply, "seconds": round(time.monotonic() - began, 2)})
                    if call.state == "ended":
                        break
                tomorrow = now.date() + timedelta(days=1)
                return {
                    "turns": turns,
                    "alarms": len(session.exec(select(Alert)).all()),
                    "saved": [
                        {"topic": "attendance", "part": "full" if row.half_days == 2 else "half", "overtime_hours": row.overtime_minutes / 60}
                        for row in session.exec(select(Attendance))
                    ] + [
                        {
                            "topic": row.topic, "summary_en": row.summary_en, "amount_rupees": (row.amount_paise or 0) / 100,
                            "item": row.item, "count": row.item_count, "material": row.item, "quantity": row.quantity,
                            "first_day": "tomorrow" if row.leave_from == tomorrow else str(row.leave_from),
                        }
                        for row in session.exec(select(Report))
                    ],
                }

        return self.ask("whole path", about, use)

    def everything(self, name: str, only: list[str]) -> list[dict]:
        sentences, jobs = SENTENCES[name], []
        for about, sentence in sentences.items():
            jobs.append((self.speech, about, sentence))
        # The recordings are made first, because the whole path uses them too.
        answers = self.at_once(self.wanted(jobs, only))
        jobs = []
        for about, sentence in sentences.items():
            jobs += [(self.sorting, about, sentence), (self.whole_path, about, sentence)]
            jobs += [(self.fields, about, sentence, model) for model in (MAIN, SPARE)]
            jobs += [(self.translation, about, sentence, model) for model in (MAIN, SPARE, None)]
        for language, replies in REPLIES.items():
            for kind in ("yes", "other") if name == "main" else ("separate",):
                jobs.append((self.reply, f"{language} {kind}", {"language": language, "said": replies[kind]}))
            if name == "main":
                hours, rupees = hours_and_rupees(language)
                overtime = say_overtime(language, hours * 60)
                lines = {
                    "confirm_attendance": say(language, "wrote", about=f"{say(language, 'full')}, {overtime}"),
                    "confirm_advance": say(language, "wrote", about=say(language, "about_advance", amount=rupees)),
                    "danger": say(language, "danger"),
                }
                jobs += [(self.spoken_line, language, key, text) for key, text in lines.items()]
        return answers + self.at_once(self.wanted(jobs, only))

    @staticmethod
    def wanted(jobs: list[tuple], only: list[str]) -> list[tuple]:
        return [job for job in jobs if not only or job[0].__name__ in only]

    @staticmethod
    def at_once(jobs: list[tuple]) -> list[dict]:
        with ThreadPoolExecutor(AT_ONCE) as pool:
            return [done.result() for done in [pool.submit(*job) for job in jobs]]


def main() -> None:
    chosen = argparse.ArgumentParser(description=__doc__)
    chosen.add_argument("set", choices=SENTENCES)
    chosen.add_argument("--at-most", type=float, required=True, help="Stop when this many rupees are spent")
    chosen.add_argument("--only", nargs="*", default=[], choices=STEPS, help="Ask again only for these, and keep the other answers")
    given = chosen.parse_args()
    logging.disable(logging.WARNING)
    AUDIO.mkdir(exist_ok=True)
    asker = Asker(given.at_most)
    try:
        answers = asker.everything(given.set, given.only)
    except TooDear as problem:
        sys.exit(f"{problem}. Nothing was kept but the recordings.")
    file, spent = ANSWERS / f"{given.set}.json", asker.meter.spent
    asked = {one["step"]: str(site_now().date()) for one in answers}
    if given.only:
        before = json.loads(file.read_text("utf-8"))
        again = {(one["step"], one["about"]) for one in answers}
        answers = [one for one in before["answers"] if (one["step"], one["about"]) not in again] + answers
        spent += before["rupees"]
        asked = before["asked"] | asked
    kept = {"asked": asked, "rupees": round(spent, 2), "languages": len({one["language"] for one in SENTENCES[given.set].values()}), "answers": answers}
    file.write_text(json.dumps(kept, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(answers)} answers kept, about {asker.meter.spent:.2f} rupees")


if __name__ == "__main__":
    main()
