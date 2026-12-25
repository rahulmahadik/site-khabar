"""Two lines the browser keeps ready, so a worker still hears something when speech or the network fails.

After changing one of them, or adding a language, run: uv run python -m app.spoken_clips
"""

import sys
from base64 import b64decode
from hashlib import sha256

from app.config import STATIC, Settings
from app.languages import LANGUAGES, say
from app.sarvam import Sarvam

KEYS = ("try_again", "no_voice")


def clip_name(language: str, key: str) -> str:
    """Holds a mark of the words, so an old recording is never played for a changed line."""
    return f"spoken/{language}-{key}-{sha256(say(language, key).encode()).hexdigest()[:8]}.mp3"


def clip_address(language: str, key: str) -> str:
    name = clip_name(language, key)
    return f"/static/{name}" if (STATIC / name).exists() else ""


def main() -> None:
    sarvam = Sarvam(Settings().sarvam_api_key.get_secret_value())
    if not sarvam.ready:
        sys.exit("Set SARVAM_API_KEY in .env first.")
    wanted = {clip_name(language, key): (language, key) for language in LANGUAGES for key in KEYS}
    (STATIC / "spoken").mkdir(exist_ok=True)
    for old in (STATIC / "spoken").glob("*.mp3"):
        if f"spoken/{old.name}" not in wanted:
            old.unlink()
    for name, (language, key) in wanted.items():
        if not (STATIC / name).exists():
            clips = sarvam.speak(say(language, key), language, codec="mp3")
            (STATIC / name).write_bytes(b"".join(b64decode(clip) for clip in clips))
            print(name)


if __name__ == "__main__":
    main()
