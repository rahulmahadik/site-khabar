"""Something for the work has not come, is not here, or is still on the way. The most usual ways to say so in every
language are known without a model. What this does not find is left to the model.
"""

import re
import tomllib
from pathlib import Path

from app.report_lines import GOODS as KNOWN_GOODS
from app.report_lines import TRADES, WORKS, letters, named
from app.round_words import CEMENT
from app.site_words import ME, SOMEBODY_ELSE, plain_words

WORDS = tomllib.loads((Path(__file__).parent / "words" / "missing.toml").read_text("utf-8"))
ENGLISH_NAMES = {"cement": "Cement", "sand": "Sand", "bricks": "Bricks", "steel": "Steel bars", "gravel": "Gravel"}
# Any material, if nobody said which.
ANY = "Material"
NAMES = WORDS["name"]
# A thing further away has little to do with "did not come".
NEAR = 6
END = "$"
PARTS = re.compile(r"[,;।.!?\n/]+")


def phrases(kind: str) -> list[list[str]]:
    return [letters(one).split() for ones in WORDS[kind].values() for one in ones]


def one_by_one(lists) -> list[str]:
    return [word for words in lists for word in letters(words).split()]


THINGS = {ENGLISH_NAMES[name]: starts for name, starts in KNOWN_GOODS.items()} | {name: one_by_one([words]) for name, words in WORDS["goods"].items()}
NOT_COME, ON_THE_WAY, NOT_HERE, BEFORE, CAME, OF_OTHERS = map(phrases, ("not_come", "on_the_way", "not_here", "before", "came", "of_others"))
SMALL = set(one_by_one(WORDS["small"].values()))
# "Paint" is the beginning of the painter in some languages.
OF_GOODS = [start for starts in THINGS.values() for start in starts]
PEOPLE = [start for starts in TRADES.values() for start in starts if not any(one.startswith(start) for one in OF_GOODS)]
NOT_GOODS = one_by_one(WORDS["not_goods"].values()) + PEOPLE


def fits(word: str, start: str) -> bool:
    if start.endswith("="):
        return word == start[:-1]
    return word == start or (not start.isascii() and word.startswith(start))


def thing(word: str) -> str:
    """The English name of the material that this word means."""
    if is_other(word):
        return ""
    return next((name for name, starts in THINGS.items() if any(fits(word, start) for start in starts)), "")


def is_other(word: str) -> bool:
    """A person, a machine or water. Some languages write "the pipe man" as one word."""
    return any(fits(word, start) or (start.endswith("=") and not start.isascii() and word.endswith(start[:-1])) for start in NOT_GOODS)


def is_named(name: str, said: str) -> bool:
    """Whether these words name a thing that was really said, and no person."""
    names, spoken = ([letters(word) for word in plain_words(text)] for text in (name, said))
    return bool(names) and not any(fits(names[-1], start) for start in PEOPLE) and all(any(word.startswith(one) or one.startswith(word) for word in spoken) for one in names)


def end_of(phrase: list[str], words: list[str], at: int) -> int:
    """Where the phrase ends if it begins here, or 0. A small word such as "even" may stand inside it."""
    for number, start in enumerate(phrase):
        while number and at < len(words) and words[at] in SMALL and not fits(words[at], start):
            at += 1
        if at >= len(words) or not (words[at] == END if start == END else fits(words[at], start)):
            return 0
        at += 1
    return at


def has(kind: list[list[str]], words: list[str]) -> bool:
    return any(end_of(phrase, words, at) for at in range(len(words)) for phrase in kind)


def missing_in(said: str) -> tuple[str, str]:
    """The English name of what is missing, and the word they used for it. Nothing if plain code cannot tell."""
    parts = []
    for part in filter(None, map(plain_words, PARTS.split(said))):
        # "The pipe, it has not come yet."
        if parts and letters(part[0]) in SMALL and thing(letters(parts[-1][-1])):
            parts[-1] += part
        else:
            parts.append(part)
    for at, part in enumerate(parts):
        if found := in_part(part, [word for later in parts[at + 1 :] for word in later]):
            return found
    return "", ""


def in_part(spoken: list[str], later: list[str]) -> tuple[str, str] | None:
    words = [*map(letters, spoken), END]
    for at in range(len(words)):
        for kind in (NOT_COME, ON_THE_WAY, NOT_HERE, BEFORE):
            if end := max((end_of(phrase, words, at) for phrase in kind), default=0):
                place = behind(words, end) if kind is BEFORE else before(words, at, kind is NOT_HERE)
                if place is None and kind is NOT_COME:
                    place = behind(words, end)
                if place is not None and is_mine(words[:place]) and not came_after([*words[end:-1], *map(letters, later)]):
                    return thing(words[place]), spoken[place]
    return None


def before(words: list[str], at: int, only_small: bool) -> int | None:
    for place in range(at - 1, max(at - 1 - NEAR, -1), -1):
        if thing(words[place]):
            return None if has(CAME, words[place:at]) else place
        if is_other(words[place]) or (only_small and words[place] not in SMALL):
            return None
    return None


def behind(words: list[str], at: int) -> int | None:
    """In "waiting for the pipe" it comes last. In "waiting for the pipe fitter" it is somebody else."""
    for place in range(at, min(at + 3, len(words) - 1)):
        if thing(words[place]):
            return None if is_other(words[place + 1]) else place
        if words[place] not in SMALL:
            return None
    return None


def is_mine(words: list[str]) -> bool:
    return not is_of_others(words) and not (set(words[-3:]) & SOMEBODY_ELSE - ME)


def is_of_others(words: list[str]) -> bool:
    return has(OF_OTHERS, words)


def came_after(words: list[str]) -> bool:
    """It did not come yesterday, and came today. A person who came is something else."""
    until = next((at for at, word in enumerate(words) if is_other(word) or thing(word)), len(words))
    return has(CAME, words[: until + 1])


def is_for_others(said: str) -> bool:
    """Something of another team is missing, and nothing of their own."""
    return not missing_in(said)[0] and is_of_others([*map(letters, plain_words(said))])


# What is missing for the work. For plaster, bricks and concrete the cement or the sand has run out.
NEEDED = {
    "Tiles": "Tiles", "Paint": "Paint", "Pipes": "Pipe", "Wiring": "Pipe",
    "Plaster": CEMENT, "Brick": CEMENT, "Concrete": CEMENT, "Steel": "Steel bars",
}
STEEL = ("steel", "bar", "bars", "rebar", "reinforcement")
MORTAR = ("mortar", "cement")
# Whoever carries bricks does not wait for cement.
CARRYING = ("carry", "carries", "unload", "bring", "clean", "check")
ELECTRICAL = ("electrical", "electric", "conduit", "plumbing", "plumber", "tap", "taps", "drain")


def needed_for(task: str) -> str:
    """The material for the work of a task, from its English."""
    words, works = plain_words(task), named(task, WORKS)
    if any(word in CARRYING for word in words):
        return ANY
    if any(word in MORTAR for word in words):
        works |= {"Plaster"}
    if any(word in STEEL for word in words):
        works |= {"Steel"}
    if any(word in ELECTRICAL for word in words):
        works |= {"Pipes"}
    return next((goods for work, goods in NEEDED.items() if work in works), ANY)
