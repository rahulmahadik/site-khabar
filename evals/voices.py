"""Speaks what the agent says in the call of the guided day once with Bulbul, so that the demo never pays for it again.

It taps through the call with every ready answer, and speaks only the lines that have no sound yet. All of them together cost about one rupee.

uv run python -m evals.voices
"""

import asyncio
import json
import tempfile
from base64 import b64decode
from pathlib import Path

from app import budget
from app.news_sound import guided_days, visitor_of
from app.public_demo import PublicDemo
from app.sarvam import Sarvam, SarvamUnavailable
from evals.ask import the_key, wait_for_a_turn

APP = Path(__file__).resolve().parents[1] / "app"
WORDS, SOUNDS = APP / "words" / "voices.toml", APP / "static/start/voice"


class Listener:
    """Notes what would be spoken, and answers nothing else. The ready sentences need no model."""

    ready = True

    def __init__(self):
        self.lines: dict[tuple[str, str], None] = {}

    def speak(self, text: str, language: str, codec: str = "wav") -> list[str]:
        self.lines[text, language] = None
        raise SarvamUnavailable("text to speech")

    def __getattr__(self, name: str):
        def refuse(*_, **__):
            raise SarvamUnavailable(name)

        return refuse


async def lines_of_the_call(folder: Path) -> list[tuple[str, str]]:
    listener = Listener()
    site = PublicDemo(folder, folder / "spent.json", listener)
    # Also what has a sound already is asked for here, so that the list is whole.
    site.replies = budget.Replies()
    async with visitor_of(site) as visitor:
        async for _ in guided_days(visitor):
            pass
    return list(listener.lines)


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        lines = asyncio.run(lines_of_the_call(Path(folder)))
    have, sarvam, parts = budget.made_before(), Sarvam(the_key()), []
    for number, (text, language) in enumerate(lines, 1):
        name = f"agent-{number}.mp3"
        if not (clips := have.get((text, language))):
            wait_for_a_turn()
            clips = sarvam.speak(text, language, "mp3")
        parts.append((name, b"".join(map(b64decode, clips)), text, language))
    for old in SOUNDS.glob("agent-*.mp3"):
        old.unlink()
    for name, sound, _, _ in parts:
        (SOUNDS / name).write_bytes(sound)
    head = "# What the agent says in the call of the guided day, and the sound of it. Written by evals/voices.py, not by hand."
    WORDS.write_text("\n\n".join([head, *(f'[[line]]\nfile = "{name}"\nlanguage = "{language}"\ntext = {json.dumps(text, ensure_ascii=False)}' for name, _, text, language in parts)]) + "\n", "utf-8")
    print(len(lines), "lines,", sum(len(text) for text, _ in lines), "letters")


if __name__ == "__main__":
    main()
