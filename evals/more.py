"""The checks for docs/benchmarks.md that evals/ask.py does not have. This spends credits.

uv run python -m evals.more --at-most 20
"""

import argparse
import io
import json
import logging
import subprocess
import sys
import tempfile
import time
import tomllib
import wave
from itertools import zip_longest
from pathlib import Path
from uuid import uuid4

from sqlmodel import Session, select

from app import roll_call
from app.conversation import start_call, take_turn, topic_questions
from app.danger_talk import DANGER_QUESTIONS
from app.db import make_engine
from app.deps import site_now
from app.languages import NAMES, say
from app.models import Attendance, Report, Site, Worker
from app.sarvam import SarvamUnavailable
from app.site_words import SITE_WORDS
from evals.ask import ANSWERS, AUDIO, SPARE, Asker, TooDear, Watched
from evals.sentences import SENTENCES
from evals.spoil import LEVELS, photos, spoiled

CASES = tomllib.loads((Path(__file__).parent / "more.toml").read_text("utf-8"))
KEPT = ANSWERS / "more.json"
CHECKS = ("safe", "correction", "noise", "dictate", "voice", "challan", "gemma")
PHONE = "+910000000001"
PAPER_WAIT = 90
# A sample for the own voice is a few sentences long, like the one a manager records.
SAMPLE = ("1", "2", "3")


class More(Asker):
    def safe(self, about: str, case: dict) -> dict:
        def use(sarvam: Watched) -> list[str]:
            if not roll_call.plain_answer(case["said"]):
                scores = sarvam.decide({"worker_said": case["said"]}, roll_call.QUESTIONS)
                sarvam.decide = lambda *_: scores
            return list(roll_call.judge(sarvam, case["said"]))

        return self.ask("safe", about, use)

    def correction(self, about: str, case: dict) -> dict:
        language = case["language"]

        def use(sarvam: Watched) -> dict:
            now, turns = site_now(), []
            with tempfile.TemporaryDirectory() as folder, Session(make_engine(f"sqlite:///{folder}/call.db")) as session:
                session.add(Site(id=1, name="Neem Tower"))
                session.commit()
                session.add(Worker(number=1001, name="Ramesh Yadav", phone=PHONE, language=language, site_id=1, verified=True))
                session.commit()
                call, _ = start_call(session, PHONE, now)
                for typed in (*case["said"], SITE_WORDS["all"][language][0], SITE_WORDS["yes"][language][0]):
                    began = time.monotonic()
                    turn = take_turn(session, sarvam, call, str(uuid4()), [], now, typed)
                    turns.append({"said": typed, "reply": turn.reply, "seconds": round(time.monotonic() - began, 2)})
                    if call.state == "ended":
                        break
                if sarvam.refused:
                    raise SarvamUnavailable
                saved = [
                    {"topic": "attendance", "part": "full" if row.half_days == 2 else "half"} for row in session.exec(select(Attendance))
                ] + [
                    {"topic": row.topic, "amount_rupees": (row.amount_paise or 0) / 100, "item": row.item, "count": row.item_count}
                    for row in session.exec(select(Report))
                ]
            return {"turns": turns, "saved": saved, "ended": call.state == "ended"}

        return self.ask("correction", about, use)

    def noise(self, about: str, sentence: dict, level: str) -> dict:
        """The same recording as in the clean check, and whether a danger in it is still noticed."""
        sound = spoiled(AUDIO / f"{about}.wav", level)

        def use(sarvam: Watched) -> dict:
            text = sarvam.transcribe(sound, "audio/wav", sentence["language"]).text
            scores = sarvam.decide({"worker_said": text}, DANGER_QUESTIONS | topic_questions()) if text else {}
            return {"text": text, "scores": scores}

        return self.ask(level, about, use)

    def dictated(self, about: str) -> dict:
        sound = (AUDIO / f"{about}.wav").read_bytes()
        return self.ask("dictate", about, lambda sarvam: sarvam.dictate(sound, "audio/wav").text)

    def own_voice(self, language: str, sample: bytes) -> dict:
        line = say(language, "danger")

        def use(sarvam: Watched) -> str:
            sound = sarvam.speak_as(sample, line, language)
            response = sarvam._call(
                "speech to text", sarvam._client.speech_to_text.transcribe,
                file=("speech", as_wave(sound), "audio/wav"), model="saaras:v4", mode="transcribe", language_code=language,
            )
            return response.transcript

        return self.ask("own voice", f"{language} danger", use) | {"line": line}

    def challan(self, about: str, picture: bytes) -> dict:
        def use(sarvam: Watched) -> dict:
            began = time.monotonic()
            job, answer = sarvam.read_challan(picture, "image/jpeg"), None
            while answer is None and time.monotonic() - began < PAPER_WAIT:
                time.sleep(1)
                answer = sarvam.challan_result(job)
            return {"read": answer.result if answer else {}, "seconds": round(time.monotonic() - began, 1)}

        return self.ask("challan", about, use)

    def jobs(self, only: list[str]) -> list[list[tuple]]:
        everyone = {about: sentence for sentences in SENTENCES.values() for about, sentence in sentences.items()}
        found = {
            "safe": [(self.safe, f"{case['language']} {at}", case) for at, case in enumerate(CASES["safe"])],
            "correction": [(self.correction, f"{case['language']} {at}", case) for at, case in enumerate(CASES["correction"])],
            "noise": [(self.noise, about, sentence, level) for level in LEVELS for about, sentence in everyone.items()],
            "dictate": [(self.dictated, about) for about in SENTENCES["main"]],
            "gemma": [(self.fields, about, sentence, SPARE) for about, sentence in everyone.items() if about.endswith((" 1", " 5"))],
        }
        if "voice" in only:
            found["voice"] = [(self.own_voice, language, joined([AUDIO / f"{language} {at}.wav" for at in SAMPLE])) for language in NAMES if (AUDIO / f"{language} 1.wav").exists()]
        if "challan" in only:
            found["challan"] = [(self.challan, case["look"], picture) for case, picture in zip(CASES["challan"], photos(CASES["challan"]), strict=True)]
        return [found[check] for check in only]


def as_wave(sound: bytes) -> bytes:
    # A plain file, so that the length in its head is right.
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "own.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-ar", "16000", "-ac", "1", str(file)], input=sound, check=True)
        return file.read_bytes()


def joined(files: list[Path]) -> bytes:
    kept = io.BytesIO()
    with wave.open(kept, "wb") as sound:
        for at, file in enumerate(files):
            with wave.open(str(file)) as part:
                if not at:
                    sound.setparams(part.getparams()._replace(nframes=0))
                sound.writeframes(file.read_bytes()[44:])
    return kept.getvalue()


def main() -> None:
    chosen = argparse.ArgumentParser(description=__doc__)
    chosen.add_argument("--at-most", type=float, required=True, help="Stop when this many rupees are spent")
    chosen.add_argument("--only", nargs="*", default=list(CHECKS), choices=CHECKS, help="Ask only these, and keep the other answers")
    given = chosen.parse_args()
    logging.disable(logging.WARNING)
    asker = More(given.at_most)
    # One of each kind in turn, so that no single product gets everything at once.
    jobs = [job for turn in zip_longest(*asker.jobs(given.only)) for job in turn if job]
    try:
        answers = asker.at_once(jobs)
    except TooDear as problem:
        sys.exit(f"{problem}. Nothing was kept.")
    before = json.loads(KEPT.read_text("utf-8")) if KEPT.exists() else {"rupees": 0, "answers": []}
    again = {(one["step"], one["about"]) for one in answers}
    kept = [one for one in before["answers"] if (one["step"], one["about"]) not in again]
    found = {"date": str(site_now().date()), "rupees": round(before["rupees"] + asker.meter.spent, 2), "answers": kept + answers}
    KEPT.write_text(json.dumps(found, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(answers)} answers kept, about {asker.meter.spent:.2f} rupees, {sum(one['answer'] is None for one in answers)} without an answer")


if __name__ == "__main__":
    main()
