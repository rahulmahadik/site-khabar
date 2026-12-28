"""A sentence that tells of yesterday and of today. A record holds one day, so each of them is read by itself."""

import re

from app.putting_right import WORDS, has, listed, plain
from app.round_words import JOINS

DAYS = {"yesterday": listed(WORDS["yesterday"]), "today": listed(WORDS["today"])}
BORDERS = re.compile(r"[।;:!?\n]+|[.,](?!\d)")
# A day alone, such as "yesterday and", tells nothing of its own.
ENOUGH = 2
TWO_DAYS_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker report two days that are over or running, yesterday and today, each with what they did on it: worked, came, or stayed "
    "away? It is false if one of the days is tomorrow, also where one word means both yesterday and tomorrow, as in 'I will not come', and if yesterday "
    "only tells since when something is so, such as ill since yesterday.",
}
ONLY = " The words tell of more than one day. Read only what they say about {day}, and leave out the other day."


def days_in(words: str) -> list[str]:
    """The days that are named, in the order they were said."""
    text = plain(words)
    first = {day: min((text.find(name) for name in names if name in text), default=-1) for day, names in DAYS.items()}
    return sorted((day for day, at in first.items() if at >= 0), key=first.get)


def is_about(words: str, day: str) -> bool:
    return has(plain(words), DAYS[day])


def pieces(words: str) -> list[str]:
    """The sentence cut at its commas and at every "and". If it begins with a day, the next day begins a new piece too."""
    found = []
    for breath in BORDERS.split(words):
        run = []
        for word in breath.split():
            is_join = plain(word).strip() in JOINS
            if run and (is_join or (days_in(" ".join(run[:2])) and days_in(word) not in ([], days_in(" ".join(run[:2]))))):
                found.append(run)
                run = []
            run.append(word)
        found.append(run)
    return [" ".join(run) for run in found if run]


def without_join(piece: str) -> str:
    first, _, rest = piece.partition(" ")
    return rest if rest and plain(first).strip() in JOINS else piece


def by_day(words: str) -> dict[str, str]:
    """What was said about each day. What names no day belongs to the one before it. If the days cannot be told apart, as in
    "yesterday and today I worked", each of them gets all the words."""
    days = days_in(words)
    if len(days) < 2:
        return {}
    told, now = {day: [] for day in days}, days[0]
    for piece in pieces(words):
        named = days_in(piece)
        if len(named) > 1:
            return dict.fromkeys(days, words)
        if named and named[0] != now:
            now, piece = named[0], without_join(piece)
        # What an "and" ties to the words before stays tied to them.
        tied = told[now] and piece != without_join(piece)
        told[now][-1:] = [f"{told[now][-1]} {piece}"] if tied else [*told[now][-1:], piece]
    apart = {day: ", ".join(said) for day, said in told.items()}
    return apart if all(len(said.split()) >= ENOUGH for said in apart.values()) else dict.fromkeys(days, words)


def only(day: str, words: str) -> str:
    """For the model, if these words still tell of the other day too."""
    return ONLY.format(day=day) if day and len(days_in(words)) > 1 else ""


def of_day(shape, day: str):
    """Plain code knows which day these words are about."""
    return shape.model_copy(update={"day": day}) if day else shape
