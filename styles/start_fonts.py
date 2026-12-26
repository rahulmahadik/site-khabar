"""Cuts the fonts of the start page down to the letter shapes its own words need, in English and in Hindi.

Run it after changing the words of the page:
uv run --with 'fonttools[woff]' --with uharfbuzz python -m styles.start_fonts
"""

import re
from pathlib import Path

import uharfbuzz
from fontTools import subset
from fontTools.ttLib import TTFont

from app.hindi import PHRASES
from app.languages import LANGUAGES, say
from app.samples import SAYINGS

FROM, TO = Path("app/static/fonts"), Path("app/static/start")
PAGE = ("welcome.html", "_start_more.html", "_language.html", "_footer.html")
WEIGHTS = (500, 600, 700, 800)
SCRIPTS = {
    "devanagari": ("devanagari", "\u0900-\u097f"),
    "bangla": ("bengali", "\u0980-\u09ff"),
    "gurmukhi": ("gurmukhi", "\u0a00-\u0a7f"),
    "gujarati": ("gujarati", "\u0a80-\u0aff"),
    "odia": ("oriya", "\u0b00-\u0b7f"),
    "tamil": ("tamil", "\u0b80-\u0bff"),
    "telugu": ("telugu", "\u0c00-\u0c7f"),
    "kannada": ("kannada", "\u0c80-\u0cff"),
    "malayalam": ("malayalam", "\u0d00-\u0d7f"),
}


def words_of_the_page() -> str:
    page = " ".join(" ".join(Path("app/templates", name).read_text("utf-8") for name in PAGE).split())
    hindi = [ours for english, ours in PHRASES.items() if english in page]
    said = [text for key in ("attendance", "leave", "advance", "danger") for text in SAYINGS[key]["words"].values()]
    return " ".join([page, *hindi, *said, *(say(code, "help_own") for code in LANGUAGES), "।"])


def shapes(font: uharfbuzz.Font, word: str) -> set[int]:
    """Every shape of the word, also those that are only there while its letters are being joined."""
    seen: set[int] = set()
    letters = uharfbuzz.Buffer()
    letters.add_str(word)
    letters.guess_segment_properties()

    def look(step: str) -> bool:
        # Before the joining starts there are letters in the buffer, not shapes.
        if "lookup" in step:
            seen.update(info.codepoint for info in letters.glyph_infos)
        return True

    letters.set_message_func(look)
    uharfbuzz.shape(font, letters)
    return seen | {info.codepoint for info in letters.glyph_infos}


def cut(name: str, source: str, keep: set[int] | None, letters: str) -> None:
    font = TTFont(FROM / source)
    options = subset.Options(flavor="woff2", layout_features=["*"], layout_closure=keep is None)
    cutter = subset.Subsetter(options)
    cutter.populate(gids=sorted(keep or ()), text=letters)
    cutter.subset(font)
    font.flavor = "woff2"
    font.save(TO / f"{name}.woff2")
    print(f"{name:12} {(TO / f'{name}.woff2').stat().st_size:6}")


def main() -> None:
    words = words_of_the_page()
    latin = "".join(map(chr, range(0x20, 0x7F))) + "\u00a0·–‘’“”₹"
    cut("latin", "anek-latin-latin-wght-normal.woff2", None, latin)
    for name, (script, letters) in SCRIPTS.items():
        source = f"anek-{name}-{script}-wght-normal.woff2"
        plain = TTFont(FROM / source)
        plain.flavor = None
        plain.save(TO / "plain.ttf")
        font = uharfbuzz.Font(uharfbuzz.Face((TO / "plain.ttf").read_bytes()))
        (TO / "plain.ttf").unlink()
        own = set(re.findall(rf"[{letters}\u200c\u200d।]+", words))
        keep: set[int] = set()
        for weight in WEIGHTS:
            font.set_variations({"wght": weight})
            keep |= set().union(*(shapes(font, word) for word in own))
        cut(name, source, keep, "".join(sorted(set("".join(own)))))


if __name__ == "__main__":
    main()
