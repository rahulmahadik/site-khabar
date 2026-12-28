"""Runs the sentences of the guided day through the real Sarvam products once, and saves what each of them gave back.

The guided day shows these values under "Inside Site Khabar", as a saved run with its date. This spends about one rupee.

uv run python -m evals.inside
"""

import time
from base64 import b64decode
from pathlib import Path

from app import giving_work, task_call
from app.deps import site_now
from app.languages import ENGLISH, HINDI
from app.round_words import line, ready
from app.samples import WORK
from app.sarvam import Sarvam
from evals.ask import the_key, wait_for_a_turn

APP = Path(__file__).resolve().parents[1] / "app"
FILE = APP / "words" / "inside.toml"
A_WORKER = "aditya_hi_conversational"


class Timed(Sarvam):
    took, name = 0.0, ""

    def _call(self, name, method, *args, **arguments):
        wait_for_a_turn()
        began = time.monotonic()
        answer = super()._call(name, method, *args, **arguments)
        self.took, self.name = time.monotonic() - began, name
        return answer


def percent(chance: float) -> int:
    """Never 100, because no model is ever that sure."""
    return min(99, round(chance * 100))


def quoted(value) -> str:
    return str(value) if isinstance(value, int | float) else '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def table(name: str, values: dict) -> str:
    return "\n".join([name, *(f"{key} = {quoted(value)}" for key, value in values.items())])


def spoken_by_a_worker(sarvam: Timed, text: str) -> bytes:
    """The answers are tapped in the demo, so a made voice says them here."""
    clips = sarvam._call(
        "text to speech", sarvam._client.text_to_speech.convert, text=text, language_code=HINDI, model="bulbul:v4-flash",
        speaker=A_WORKER, enable_preprocessing=True, output_audio_codec="wav",
    ).audios
    return b64decode(clips[0])


def morning(sarvam: Timed) -> list[str]:
    """Each step gets what the one before it gave."""
    heard = sarvam.dictate((APP / "static/start/voice/supervisor.mp3").read_bytes(), "audio/mpeg")
    parts = [table("[heard]", {"text": heard.text, "seconds": round(sarvam.took, 1)})]
    work = giving_work.read(sarvam, heard.text, HINDI)
    # The strip says that Sarvam 105B wrote it, so the model that steps in for it does not count.
    assert sarvam.name == "chat" and len(work.tasks) == 2
    parts += [table("[wrote]", {"seconds": round(sarvam.took, 1)})]
    parts += [table("[[wrote.task]]", {"worker": one.worker_en, "task": one.task_en}) for one in work.tasks]
    bengali = WORK["task"][1]["words"]["bn-IN"]
    sarvam.speak(bengali, "bn-IN")
    return [*parts, table("[told]", {"text": bengali, "seconds": round(sarvam.took, 1)})]


def the_day(sarvam: Timed) -> list[str]:
    said = line(HINDI, "tell_and_ask", task=WORK["task"][0]["words"][HINDI])
    sarvam.speak(said, HINDI)
    parts = [table("[spoke]", {"text": said, "seconds": round(sarvam.took, 1)})]
    for kind in (task_call.DONE, task_call.HALF, task_call.STUCK):
        heard = sarvam.transcribe(spoken_by_a_worker(sarvam, ready(HINDI, kind)["says"]), "audio/wav", HINDI)
        found = {"heard": heard.text, "heard_seconds": round(sarvam.took, 1)}
        answers = sarvam.decide({"worker_said": heard.text}, task_call.QUESTIONS)
        state = max(answers["state"], key=answers["state"].get)
        found |= {"state": state, "sure": percent(answers["state"][state]), "material": percent(answers["material"]), "danger": percent(answers["danger"])}
        found["seconds"] = round(sarvam.took, 1)
        english = sarvam.retell(heard.text, HINDI, ENGLISH)
        assert state == kind and sarvam.name == "chat"
        parts.append(table(f"[answer.{kind}]", found | {"english": english}))
    return parts


if __name__ == "__main__":
    real = Timed(the_key())
    head = "# What Sarvam's products gave back for the sentences of the guided day. Written by evals/inside.py, not by hand."
    FILE.write_text("\n\n".join([head + f"\nday = {site_now():%Y-%m-%d}", *morning(real), *the_day(real)]) + "\n", "utf-8")
    print(FILE.read_text("utf-8"))
