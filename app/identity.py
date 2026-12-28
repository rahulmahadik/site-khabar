"""Who is calling. Only a registered phone is proof. A name or an employee ID is a claim."""

import re
from dataclasses import dataclass
from unicodedata import category, normalize

from sqlmodel import Session, func, select

from app.models import Site, Worker
from app.rules import digits_in
from app.spoken_numbers import digit_runs

# Four digits are quick to say and to hear. Shorter IDs given out earlier stay valid.
FIRST_NUMBER = 1001


@dataclass
class Match:
    kind: str
    worker: Worker | None = None


def plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def name_of(text: str) -> str:
    """Most vowels of Indian letters are marks. Without them रामू and रीमा would be one name."""
    letters = normalize("NFC", re.sub("[\u200c\u200d]", "", text.lower()))
    return " ".join("".join(one if one.isalnum() or category(one).startswith("M") else " " for one in letters).split())


def with_phone(session: Session, phone: str) -> list[Worker]:
    return list(session.exec(select(Worker).where(Worker.phone == phone).order_by(Worker.id)))


def with_number(session: Session, spoken: str, site: str = "") -> list[Worker]:
    """Everyone with this employee ID. The same ID can exist on two sites."""
    digits = digits_in(spoken) or max(digit_runs(spoken), key=len, default="")
    if not digits or len(digits) > 9:
        return []
    found = list(session.exec(select(Worker).where(Worker.number == int(digits))))
    if kept_to := session.info.get("kept_to"):
        found = [worker for worker in found if worker.site_id in (None, kept_to)]
    if len(found) > 1 and site:
        named = {row.id for row in session.exec(select(Site)) if plain(row.name) == plain(site)}
        found = [worker for worker in found if worker.site_id in named] or found
    return found


def recognise(session: Session, phone: str, names: list[str], site: str, spoken_number: str) -> Match:
    """Finds the caller, or says what to ask next. It never picks between two people."""
    sharing = with_phone(session, phone)
    if spoken_number:
        found = with_number(session, spoken_number, site)
        on_this_phone = [worker for worker in found if worker in sharing]
        found = on_this_phone or found
        if len(found) == 1:
            return Match("found", found[0])
        return Match("which_site" if found else "no_such_id")
    if sharing:
        return Match("shared_phone")
    said = {name_of(name) for name in names} - {""}
    if said and any(name_of(worker.name) in said for worker in session.exec(select(Worker))):
        return Match("name_taken")
    return Match("new" if said and site.strip() else "incomplete")


def coworker(session: Session, caller: Worker, spoken_number: str) -> Worker | None:
    """The one other person a worker is reporting for, found by employee ID on the same site."""
    found = [worker for worker in with_number(session, spoken_number) if worker.site_id == caller.site_id]
    return found[0] if len(found) == 1 else None


def next_number(session: Session, site_id: int) -> int:
    highest = session.exec(select(func.max(Worker.number)).where(Worker.site_id == site_id)).one()
    return max(highest or 0, FIRST_NUMBER - 1) + 1


def give_numbers(session: Session) -> None:
    """Workers added before employee IDs existed get the next free ones."""
    waiting = select(Worker).where(Worker.number.is_(None), Worker.site_id.is_not(None)).order_by(Worker.id)
    for worker in session.exec(waiting).all():
        worker.number = next_number(session, worker.site_id)
        session.add(worker)
        session.flush()
    session.commit()
