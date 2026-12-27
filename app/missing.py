"""Something for the work has not come, is not here, or is still on the way. The most usual ways to say so in every
language are known without a model. What this does not find is left to the model.
"""

import re
import tomllib
from pathlib import Path

from app.report_lines import GOODS as KNOWN_GOODS
from app.report_lines import STATES, TRADES, WORKS, letters, named
from app.round_words import CEMENT, JOINS, asks_for_no_calls, is_no_calls, without_dots
from app.site_words import ME, SOMEBODY_ELSE, has_any, plain_words, plain_yes
from app.topics import SITE_WORDS

WORDS = tomllib.loads((Path(__file__).parent / "words" / "missing.toml").read_text("utf-8"))
ENGLISH_NAMES = {"cement": "Cement", "sand": "Sand", "bricks": "Bricks", "steel": "Steel bars", "gravel": "Gravel"}
# Any material, if nobody said which.
ANY = "Material"
NAMES = WORDS["name"]
# A thing further away has little to do with "did not come".
NEAR = 6
END = "$"
# A longer name is a part of the sentence.
LONGEST_NAME = 3
PARTS = re.compile(r"[,;।.!?\n/]+")


def phrases(kind: str) -> list[list[str]]:
    return [letters(one).split() for ones in WORDS[kind].values() for one in ones]


def one_by_one(lists) -> list[str]:
    return [word for words in lists for word in letters(words).split()]


THINGS = {ENGLISH_NAMES[name]: starts for name, starts in KNOWN_GOODS.items()} | {name: one_by_one([words]) for name, words in WORDS["goods"].items()}
ROMAN = {name: one_by_one([words]) for name, words in WORDS["roman"].items()}
GO_AHEAD = set(one_by_one(WORDS["go_ahead"].values()))
NOT_COME, ON_THE_WAY, NOT_HERE, RAN_OUT, BEFORE, CAME, OF_OTHERS, IS_THERE, GOT = map(
    phrases, ("not_come", "on_the_way", "not_here", "ran_out", "before", "came", "of_others", "is_there", "got")
)
SOLD_OUT, STOCK_WORDS, NOT = phrases("sold_out"), one_by_one(WORDS["stock"].values()), one_by_one(WORDS["not"].values())
SMALL = set(one_by_one(WORDS["small"].values()))
CONDITIONS = set(one_by_one(WORDS["if"].values()))
FINISHED = {letters(one) for ones in WORDS["finished"].values() for one in ones}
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
    return next((name for name, starts in (*THINGS.items(), *ROMAN.items()) if any(fits(word, start) for start in starts)), "")


def is_other(word: str) -> bool:
    """A person, a machine or water. Some languages write "the pipe man" as one word."""
    return any(fits(word, start) or (start.endswith("=") and not start.isascii() and word.endswith(start[:-1])) for start in NOT_GOODS)


def as_said(material: str, name: str, said: str) -> str:
    """The thing as the worker named it, or nothing if they did not. A model can write "sariya" in another script."""
    spoken, names, english = plain_words(said), plain_words(name), plain_words(material)
    words = [*map(letters, spoken)]
    if english and all(word in words for word in english):
        return " ".join(english)
    if any(fits(letters(names[-1]), start) for start in PEOPLE) if names else True:
        return ""
    if len(names) <= LONGEST_NAME and all(any(word.startswith(letters(one)) or letters(one).startswith(word) for word in words) for one in names):
        return name
    same = {thing(letters(word)) for word in (*names, material)} - {""}
    return next((word for word in spoken if thing(letters(word)) in same), "")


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


def missing_in(said: str, whose_ever: bool = False) -> tuple[str, str]:
    """The English name of what is missing, and the word they used for it. Nothing if plain code cannot tell."""
    is_going_on = has_any(f" {' '.join(plain_words(said))} ", SITE_WORDS["is_done"])
    parts = []
    for part in filter(None, map(plain_words, PARTS.split(said))):
        # "The pipe, it has not come yet."
        if parts and letters(part[0]) in SMALL and thing(letters(parts[-1][-1])):
            parts[-1] += part
        else:
            parts.append(part)
    for at, part in enumerate(parts):
        if found := in_part(part, [word for later in parts[at + 1 :] for word in later], is_going_on, whose_ever):
            return found
    return "", ""


def in_part(spoken: list[str], later: list[str], is_going_on: bool, whose_ever: bool) -> tuple[str, str] | None:
    words = [*map(letters, spoken), END]
    for at in range(len(words)):
        for kind in (NOT_COME, NOT_HERE, RAN_OUT, BEFORE, *([] if is_going_on else [ON_THE_WAY])):
            if end := max((end_of(phrase, words, at) for phrase in kind), default=0):
                if kind is BEFORE and words[at - 1 : at] == ["not"]:
                    continue
                place = behind(words, end) if kind is BEFORE else before(words, at, kind is not NOT_COME)
                if place is None and kind is NOT_COME:
                    place = behind(words, end)
                if place is not None and (whose_ever or is_mine(words[:place])) and not came_after([*words[end:-1], *map(letters, later)]):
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
    """Not the pipe of the other team, of a friend or of the plumber."""
    return not has(OF_OTHERS, words) and not set(words[-3:]) & SOMEBODY_ELSE - ME and not any(fits(word, start) for word in words[-3:] for start in PEOPLE)


def is_for_others(said: str) -> bool:
    """What is missing here belongs to another team, and nothing of their own is missing."""
    return has(OF_OTHERS, [*map(letters, plain_words(said))]) and not missing_in(said)[0] and bool(missing_in(said, whose_ever=True)[0])


def has_come(name: str, said: str) -> bool:
    """Such as the pipe in "the pipe has come, but the cement ran out"."""
    words, first = [*map(letters, plain_words(said))], letters(plain_words(name)[-1])
    at = next((at for at, word in enumerate(words) if word.startswith(first)), len(words))
    return (came_after(words[at + 1 :]) or is_there(first, said)) and not missing_in(said)[1].startswith(name)


def is_there(first: str, said: str) -> bool:
    """Such as the pipe in "there is pipe, there is no cement" or in "we got the pipe"."""
    for part in PARTS.split(said):
        words = [*map(letters, plain_words(part)), END]
        for at, word in enumerate(words):
            if not word.startswith(first):
                continue
            if any((end := end_of(phrase, words, at + 1)) and (words[end] == END or words[end] in JOINS) for phrase in IS_THERE):
                return True
            earlier = [one for one in words[:at] if one not in SMALL]
            if earlier and [earlier[-1]] in GOT and earlier[-2:-1] not in (["not"], ["t"], ["never"]):
                return True
    return False


def needs_more(said: str) -> bool:
    """It ran out, is short or more of it is needed, so it is not only on its way."""
    return bool(named(said, STATES)) or has(RAN_OUT, [*map(letters, plain_words(said))]) or has_any(said, SITE_WORDS["wanted"])


def has_run_out(said: str, asked: str) -> bool:
    """A supplier says that they have none left of what they were asked for. A question, an "if", a "not", another material,
    the goods of others and what is still to come are something else."""
    everything = [*map(letters, plain_words(said))]
    if "?" in said or {"क्या", *CONDITIONS - SMALL} & set(everything) or has(ON_THE_WAY, everything) or has(OF_OTHERS, everything):
        return False
    parts = [[*map(letters, plain_words(part)), END] for part in PARTS.split(said)]
    for number, words in enumerate(parts):
        later = [word for part in parts[number:] for word in part if word != END]
        for at in range(len(words)):
            end = max((end_of(phrase, words, at) for phrase in SOLD_OUT), default=0)
            if not end or words[at - 1 : at] in (["not"], ["t"], ["never"]) or any(fits(word, one) for word in words[end:] for one in NOT) or came_after(later[end:]):
                continue
            before = next((word for word in reversed(words[:at]) if word not in SMALL), "")
            # "We have run out of cement."
            behind = next((word for word in words[end + 1 : -1] if word not in SMALL), "") if words[end : end + 1] == ["of"] else ""
            if is_theirs(before, asked) or is_theirs(behind, asked):
                return True
    return False


def may_have_run_out(said: str, asked: str) -> bool:
    """They name these goods or say that something is finished. Whether that means "none left" has to be asked."""
    words = [*map(letters, plain_words(said))]
    return any(is_theirs(word, asked) for word in words) or has(SOLD_OUT, words)


def names_an_end(said: str) -> bool:
    """Something is finished or not there, whatever it is."""
    words = [*map(letters, plain_words(said)), END]
    return has(SOLD_OUT, words) or has(NOT_HERE, words)


def is_theirs(word: str, asked: str) -> bool:
    """A name of the goods they were asked for, or a word for all goods."""
    if any(fits(word, start) for start in STOCK_WORDS):
        return True
    wanted = {thing(letters(one)) for one in plain_words(asked)} - {""}
    return bool(word) and thing(word) in ({ANY} | wanted)


def only_missing(part: str) -> bool:
    """Nothing but a thing and that it has not come. Not "if the pipe has not come", and not "the boss says"."""
    starts = [start for kind in (NOT_COME, NOT_HERE, RAN_OUT) for phrase in kind for start in phrase]
    return bool(missing_in(part)[0]) and all(thing(word) or word in SMALL or any(fits(word, start) for start in starts) for word in map(letters, plain_words(part)))


def says_no_calls(said: str) -> bool:
    """Do not call me, as the whole answer or beside what has not come or that the work is done. Anything else, such as a time or an "if", leaves the calls on."""
    if is_no_calls(said):
        return True
    if CONDITIONS & set(map(letters, plain_words(said))):
        return False
    parts = [[]]
    for clause in PARTS.split(said):
        for word in plain_words(clause):
            if without_dots(word) in JOINS:
                parts.append([])
            else:
                parts[-1].append(word)
        parts.append([])
    parts = [" ".join(part) for part in parts if part]
    asks = [part for part in parts if asks_for_no_calls(part) and set(plain_words(part)) & ME]
    return bool(asks) and all(part in asks or letters(part) in FINISHED or only_missing(part) for part in parts)


def says_go_ahead(said: str) -> bool:
    """Such as "yes, ask him", "all right, ask him" or "yes, send the pipe"."""
    words = plain_words(said)
    if words[:2] == ["all", "right"]:
        words = ["yes", *words[2:]]
    return any(plain_yes(" ".join(words[:size])) and all(word in GO_AHEAD or thing(word) for word in map(letters, words[size:])) for size in (1, 2) if words)


def came_after(words: list[str]) -> bool:
    """It did not come yesterday, and came today. A person who came is something else."""
    until = next((at for at, word in enumerate(words) if is_other(word) or thing(word)), len(words))
    return has(CAME, words[: until + 1])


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
