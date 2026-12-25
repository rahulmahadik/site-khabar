"""Shows what people said in the language of the reader, with their own words below it.

A translation is made once, after the page that needed it was sent, and kept. Until then the page
shows what there is.
"""

from collections import Counter
from hashlib import sha256
from time import monotonic
from typing import NamedTuple
from unicodedata import name

from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, delete

from app.hindi import phrase
from app.languages import LANGUAGES
from app.models import Report, Translation, Worker
from app.sarvam import Sarvam, SarvamUnavailable

ENGLISH, HINDI = "en-IN", "hi-IN"
SCRIPTS = {
    "LATIN": ENGLISH, "DEVANAGARI": HINDI, "BENGALI": "bn-IN", "GUJARATI": "gu-IN", "ORIYA": "od-IN",
    "TAMIL": "ta-IN", "TELUGU": "te-IN", "KANNADA": "kn-IN",
    "GURMUKHI": "pa-IN", "MALAYALAM": "ml-IN",
}
# The most the translation model takes at once.
MAX_LENGTH = 1000
MAX_AT_ONCE = 20
TRY_AGAIN_AFTER = 300


class Words(NamedTuple):
    first: str
    first_in: str
    original: str = ""
    original_in: str = ""
    # A translation is on its way.
    awaited: bool = False

    @property
    def key(self) -> str:
        return sha256((self.original or self.first).encode()).hexdigest()[:12]


def language_of(text: str, spoken: str = "") -> str:
    """Told from the letters. English words inside a Hindi sentence do not make it English."""
    scripts = Counter(name(letter, "").split(" ")[0] for letter in text if letter.isalpha())
    del scripts["LATIN"]
    script = scripts.most_common(1)[0][0] if scripts else "LATIN"
    # Marathi and Hindi share their letters.
    return spoken if script == "DEVANAGARI" and spoken == "mr-IN" else SCRIPTS.get(script, ENGLISH)


def html(code: str) -> str:
    return "en" if code == ENGLISH else LANGUAGES[code]["html"]


class Reader:
    """The person looking at the page, and the words that page could not yet show in their language."""

    def __init__(self, session: Session, language: str, ready: bool):
        self.session = session
        self.language = language
        self.ready = ready
        self.missing: dict[str, str] = {}

    def read(self, said: str, english: str = "", spoken: str = "") -> Words:
        said = said or english
        said_in = language_of(said, spoken)
        if said_in == self.language or not any(letter.isalpha() for letter in said):
            return Words(said, html(said_in))
        own = english if self.language == ENGLISH else phrase(said)
        if not own and (kept := self.session.get(Translation, (said, self.language))):
            own = kept.text
        if own:
            return Words(own, html(self.language), said, html(said_in))
        awaited = self.ready and len(said) <= MAX_LENGTH
        if awaited:
            self.missing[said] = said_in
        if english and english != said:
            return Words(english, "en", said, html(said_in), awaited)
        return Words(said, html(said_in), awaited=awaited)

    def report(self, report: Report, worker: Worker) -> Words:
        return self.read(report.summary, report.summary_en, worker.language)

    def line(self, text: str) -> Words:
        """For words the app wrote itself, which have no original to show."""
        return self.read(text)._replace(original="")


def translate_missing(engine, sarvam: Sarvam, tried: dict, missing: dict[str, str], language: str) -> None:
    """Two people can open the same page, and a failing service is not asked again at every refresh."""
    now = monotonic()
    for key in [key for key, at in tried.items() if now - at > TRY_AGAIN_AFTER]:
        del tried[key]
    wanted = [said for said in missing if (said, language) not in tried][:MAX_AT_ONCE]
    tried.update({(said, language): now for said in wanted})
    for said in wanted:
        try:
            text = sarvam.translate(said, missing[said], language).strip()
        except SarvamUnavailable:
            return
        if text:
            with Session(engine) as session:
                row = insert(Translation).values(said=said, language=language, text=text)
                session.exec(row.on_conflict_do_nothing())
                session.commit()


def forget(session: Session, said: set[str]) -> None:
    session.exec(delete(Translation).where(Translation.said.in_(said)))
