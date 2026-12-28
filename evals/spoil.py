"""Makes test material worse on purpose: speech as over a phone on a loud site, and photos of delivery papers.

The speech needs ffmpeg, and the photos a browser. Nothing here asks a model.
"""

import io
import math
import random
import subprocess
import wave
from array import array
from pathlib import Path

RATE = 8000
FRAME = 160
MU = 255
# How much louder the voice is than the site, in decibels. At 0 both are the same.
LEVELS = {"phone": None, "phone, loud site": 10, "phone, very loud site": 0}
LOOKS = {
    "clear": "",
    "hindi": "",
    "tilted": "transform: rotate(6deg) skewX(2deg); filter: brightness(.82) contrast(.8)",
    "blurred": "filter: blur(1.4px) brightness(.7) contrast(.75)",
    "sideways": "transform: rotate(90deg)",
    "handwritten": "font-family: 'Bradley Hand', 'Segoe Print', cursive; color: #1d3a8f; transform: rotate(-2deg)",
}


def over_the_phone(file: Path) -> array:
    """Only the pitches that a phone line carries, 8000 samples a second."""
    asked = ["ffmpeg", "-v", "error", "-i", str(file), "-af", "highpass=f=300,lowpass=f=3400", "-ar", str(RATE), "-ac", "1", "-f", "s16le", "-"]
    return array("h", subprocess.run(asked, capture_output=True, check=True).stdout)


def loudness(samples: list[float]) -> float:
    return math.sqrt(sum(one * one for one in samples) / len(samples))


def voice_loudness(samples: array) -> float:
    """Without the pauses, which would make the voice look quieter than it is."""
    frames = sorted(loudness(samples[at:at + FRAME]) for at in range(0, len(samples) - FRAME, FRAME))
    return loudness(frames[len(frames) // 2:])


def site_noise(length: int, seed: str) -> list[float]:
    """A running engine, wind, and a hammer twice a second. The same every time for one seed."""
    chance = random.Random(seed)
    wind, sound = 0.0, []
    knock = chance.randrange(RATE // 2)
    for at in range(length):
        wind = 0.9 * wind + chance.gauss(0, 0.45)
        engine = 0.5 * math.sin(2 * math.pi * 330 * at / RATE) + 0.4 * math.sin(2 * math.pi * 495 * at / RATE)
        since = (at - knock) % (RATE // 2)
        sound.append(wind + engine + 5 * chance.gauss(0, 1) * math.exp(-since / 220))
    return sound


def as_on_a_line(sample: float) -> int:
    """There and back through the 8 bits of a phone line."""
    level = max(-1.0, min(1.0, sample / 32768))
    small = round(math.copysign(math.log1p(MU * abs(level)) / math.log1p(MU), level) * 127) / 127
    return int(math.copysign((math.pow(1 + MU, abs(small)) - 1) / MU, small) * 32767)


def spoiled(file: Path, level: str) -> bytes:
    voice, above = over_the_phone(file), LEVELS[level]
    heard = [float(one) for one in voice]
    if above is not None:
        noise = site_noise(len(voice), file.stem)
        share = voice_loudness(voice) / 10 ** (above / 20) / loudness(noise)
        heard = [one + share * other for one, other in zip(voice, noise, strict=True)]
    kept = io.BytesIO()
    with wave.open(kept, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(RATE)
        sound.writeframes(array("h", map(as_on_a_line, heard)).tobytes())
    return kept.getvalue()


def paper(challan: dict) -> str:
    rows = "".join(f"<tr><td>{at}</td><td>{name}</td><td>{much}</td><td>{unit}</td></tr>" for at, (name, much, unit) in enumerate(challan["rows"], 1))
    return f"""<meta charset="utf-8"><style>
      body {{ margin: 0; background: #6d6a63; width: 1100px; height: 1100px; display: grid; place-items: center; overflow: hidden }}
      main {{ width: 720px; padding: 40px; background: #fbfaf3; font: 22px Arial, sans-serif; {LOOKS[challan["look"]]} }}
      h1 {{ font-size: 34px; margin: 0 }} table {{ width: 100%; border-collapse: collapse; margin: 26px 0 }}
      td, th {{ border: 1px solid #555; padding: 10px; text-align: left }} p {{ display: flex; justify-content: space-between }}
    </style><main><h1>{challan["supplier"]}</h1><small>DELIVERY CHALLAN</small>
    <p><span>Challan No: {challan["number"]}</span><span>Date: {challan["printed_day"]}</span></p>
    <table><tr><th>No</th><th>Material</th><th>Quantity</th><th>Unit</th></tr>{rows}</table>
    <p><span>Received by</span><span>For {challan["supplier"]}</span></p></main>"""


def photos(challans: list[dict]) -> list[bytes]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--disable-audio-output"])
        page = browser.new_page(viewport={"width": 1100, "height": 1100})
        taken = []
        for challan in challans:
            page.set_content(paper(challan))
            taken.append(page.screenshot(type="jpeg", quality=45 if challan["look"] == "blurred" else 80))
        browser.close()
    return taken
