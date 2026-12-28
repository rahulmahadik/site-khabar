"""Shows what people said in the language of the reader, with their own words below it.

A translation is made once, after the page that needed it was sent, and kept. Until then the page
shows what there is.
"""

from hashlib import sha256
from time import monotonic
from typing import NamedTuple

from anyio import CapacityLimiter, to_thread
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, delete

from app.hindi import PHRASES, phrase
from app.languages import ENGLISH, LANGUAGES, language_of
from app.models import Alert, Report, Translation, Turn, Worker
from app.parts import is_within
from app.sarvam import Sarvam, SarvamUnavailable

# The most the translation model takes at once.
MAX_LENGTH = 1000
MAX_AT_ONCE = 20
TRY_AGAIN_AFTER = 300
# While Sarvam is slow, these have threads of their own, so that the pages keep theirs.
TRANSLATIONS_AT_ONCE = 10
own_threads = CapacityLimiter(TRANSLATIONS_AT_ONCE)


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


def html(code: str) -> str:
    return "en" if code == ENGLISH else LANGUAGES[code]["html"]


class Reader:
    """The person looking at the page, and the words that page could not yet show in their language."""

    def __init__(self, session: Session, language: str, ready: bool):
        self.session = session
        self.language = language
        self.ready = ready
        self.missing: dict[str, str] = {}

    def read(self, said: str, english: str = "", spoken: str = "", known=PHRASES.get) -> Words:
        said = said or english
        said_in = language_of(said, spoken)
        if said_in == self.language or not any(letter.isalpha() for letter in said):
            return Words(said, html(said_in))
        own = english if self.language == ENGLISH else known(said)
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

    def danger(self, alert: Alert, spoken: str = "") -> Words:
        """Only the words about the danger, and below them all that was said in that breath."""
        words = self.read(alert.said, spoken=spoken)
        if self.session.info.get("no_money"):
            # A guest reads nothing of what else was told, such as an advance.
            return words
        turn = self.session.get(Turn, alert.turn_id)
        whole = turn.said.strip() if turn else ""
        if len(whole) <= len(alert.said) or not is_within(alert.said, whole):
            return words
        return words._replace(original=whole, original_in=html(language_of(whole, spoken)))

    def report(self, report: Report, worker: Worker) -> Words:
        return self.read(report.summary, report.summary_en, worker.language)

    def line(self, text: str) -> Words:
        """For words the app wrote itself, which have no original to show."""
        return self.read(text, known=phrase)._replace(original="")


async def translate_afterwards(*wanted) -> None:
    """Runs when the page was sent."""
    await to_thread.run_sync(translate_missing, *wanted, limiter=own_threads)


def translate_missing(engine, sarvam: Sarvam, tried: dict, missing: dict[str, str], language: str) -> None:
    """Two people can open the same page, and a failing service is not asked again at every refresh."""
    now = monotonic()
    for key in [key for key, at in tried.items() if now - at > TRY_AGAIN_AFTER]:
        del tried[key]
    wanted = [said for said in missing if (said, language) not in tried][:MAX_AT_ONCE]
    tried.update({(said, language): now for said in wanted})
    for said in wanted:
        try:
            text = sarvam.retell(said, missing[said], language).strip()
        except SarvamUnavailable:
            return
        if text:
            with Session(engine) as session:
                row = insert(Translation).values(said=said, language=language, text=text)
                session.exec(row.on_conflict_do_nothing())
                session.commit()


def forget(session: Session, said: set[str]) -> None:
    session.exec(delete(Translation).where(Translation.said.in_(said)))
