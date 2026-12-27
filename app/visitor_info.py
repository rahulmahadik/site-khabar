"""What the manager lets people from outside hear about the site. The agent reads out only these words and never makes up
an answer, so nothing about workers, pay, plans or dangers can get into it."""

from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, select

from app.identity import plain
from app.languages import ENGLISH, LANGUAGES, language_of
from app.models import Site, Translation
from app.sarvam import Sarvam, SarvamUnavailable

LONGEST = 300
AT_ONCE = 4
FIELDS = {
    "what": ("What the site is", "Flats with eight floors, built by our company"),
    "place": ("Address or landmark", "Behind the water tank on the main road"),
    "hours": ("Gate and timings", "Gate 2 is open from 8 in the morning to 6 in the evening"),
    "ask_for": ("Whom to ask for", "Ask for the supervisor at the gate"),
    "deliver": ("How to deliver", "Stop at gate 2 and show the delivery note to the store keeper"),
    "work": ("How to ask for work", "Come to the gate at 9 in the morning with an ID card"),
}
# Asked on its own, because a choice always picks something, also when nobody asked.
ASKS = {
    "type": "noul",
    "instructions": "Does the caller ask the phone line to tell them something, as a question or a request for information? "
    "It is false if they only tell something: who they are, their name, a number, what they brought or did, a complaint, that "
    "they are new or need a job, or a yes, a no or thanks.",
}
WANTS = {
    "type": "choice",
    "instructions": "Someone from outside rings the phone line of a construction site. What do they ask to be told?",
    "criteria": {
        "nothing": "They ask to be told nothing, or ask where they themselves have to work today",
        "general": "Something about the site in general",
        "what": "What is being built there or whose site it is",
        "place": "Where the site is, its address, or how to get there",
        "hours": "When it is open, or which gate to use",
        "ask_for": "Whom to ask for or speak to",
        "deliver": "How or where to deliver or unload something",
        "work": "How to get a job there, or if there is work",
        "other": "Anything else, such as about workers, pay, plans, prices, a danger or when something is ready",
    },
}
GENERAL = ("what", "place", "hours")
ASKS_LIKELY = 0.6
# More than one thing can be asked in a sentence.
ALSO_ASKED = 0.3
ASKS_NOTHING = 0.5


def wanted(asks: float, answers: dict) -> list[str]:
    """The parts that are asked for. "other" is a question that no part answers."""
    if asks < ASKS_LIKELY or answers.get("nothing", 0) >= ASKS_NOTHING:
        return []
    asked = [key for key, sure in answers.items() if key != "nothing" and sure >= ALSO_ASKED]
    parts = [part for key in asked for part in (GENERAL if key in ("general", "what") else (key,))]
    return list(dict.fromkeys(parts))


def sites_with_words(session: Session, said: str = "") -> list[Site]:
    """The site that is named, or all that have something to tell."""
    sites = [site for site in session.exec(select(Site).order_by(Site.id)) if site.for_visitors]
    named = [site for site in sites if plain(site.name) in plain(said)]
    return named or sites


def in_language(session: Session, sarvam: Sarvam | None, text: str, language: str) -> str:
    """Translated once and then kept. The manager's own words are better than no answer."""
    written_in = language_of(text, ENGLISH)
    if written_in == language:
        return text
    if kept := session.get(Translation, (text, language)):
        return kept.text
    try:
        told = sarvam.retell(text, written_in, language).strip() if sarvam else ""
    except SarvamUnavailable:
        told = ""
    if told:
        session.exec(insert(Translation).values(said=text, language=language, text=told).on_conflict_do_nothing())
    return told or text


def translate_all(engine, sarvam: Sarvam, texts: list[str]) -> None:
    """Right after the manager has saved them, so that nobody waits for it in a call."""

    def one(language: str) -> None:
        with Session(engine) as session:
            for text in texts:
                in_language(session, sarvam, text, language)
                session.commit()

    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(one, LANGUAGES))


def answer(session: Session, sarvam: Sarvam | None, parts: list[str], said: str, language: str) -> str:
    """The manager's words for these parts, or nothing if one of them is not covered at all."""
    sites = sites_with_words(session, said)
    lines = []
    for site in sites:
        texts = [site.for_visitors[part] for part in parts if site.for_visitors.get(part)]
        told = " ".join(f"{in_language(session, sarvam, text, language).rstrip(' .।')}{stop(language)}" for text in texts)
        if told:
            lines.append(f"{site.name}: {told}" if len(sites) > 1 else told)
    return " ".join(lines)


def covers(session: Session, parts: list[str], said: str) -> bool:
    """If every part has words. A general question is answered by what there is."""
    asked = [part for part in parts if "what" not in parts or part not in GENERAL]
    sites = sites_with_words(session, said)
    return all(any(site.for_visitors.get(part) for site in sites) for part in asked)


def stop(language: str) -> str:
    return "।" if language in ("hi-IN", "bn-IN", "od-IN", "pa-IN") else "."
