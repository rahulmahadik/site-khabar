"""What plain code can tell about words that take out one part of what is noted, or only say that something is wrong.
Workers mix languages, so every list counts in every language."""

import re
import tomllib
from pathlib import Path
from unicodedata import normalize

from app.site_words import EVERYTHING, IN_AN_ANSWER, NO, plain_words, whole_answers
from app.topics import SITE_WORDS

WORDS = tomllib.loads((Path(__file__).parent / "words" / "putting_right.toml").read_text("utf-8"))
# A word that is only written with these signs in some phones is still the same word.
JOINERS = dict.fromkeys(map(ord, "\u200b\u200c\u200d"))
# Malayalam has two ways to write a letter at the end of a word.
CHILLU = {"ൺ": "ണ്", "ൻ": "ന്", "ർ": "ര്", "ൽ": "ല്", "ൾ": "ള്", "ൿ": "ക്"}
SPELLING = str.maketrans({**{chr(sign): None for sign in JOINERS}, **CHILLU})
BREAK = r"[।;:!?\n]+|[.,](?!\d)"


def spelled(words: str) -> str:
    return normalize("NFC", words).translate(SPELLING)


def plain(words: str) -> str:
    """Small letters and the digits 0 to 9, with a space around every word and sum such as 2.5."""
    text = "".join(str(int(letter)) if letter.isdecimal() else letter for letter in spelled(words).lower())
    return f" {' '.join(re.sub(rf'{BREAK}|[\"\'’()–…-]', ' ', text).split())} "


def listed(by_language: dict[str, list[str]]) -> list[str]:
    """A space in the list is the start or the end of a word, as endings hang on to it in many of the languages."""
    return [spelled(word) for words in by_language.values() for word in words]


def has(text: str, wanted: list[str]) -> bool:
    return any(word in text for word in wanted)


TAKE_OUT, DO_NOT_WRITE, WAS_DONE, LET_IT_STAY, KEEP, DID_NOT_GET, ANOTHER_DAY, FULL = (
    listed(WORDS[kind]) for kind in ("take_out", "do_not_write", "was_done", "let_it_stay", "keep", "did_not_get", "another_day", "full")
)
THINGS = {"overtime": listed(SITE_WORDS["overtime"])} | {topic: listed(words) for topic, words in WORDS["thing"].items()}
SPELLED_NO = {spelled(word) for word in NO}
WRONG = {spelled(line) for line in whole_answers(WORDS["wrong"])}
BESIDE_WRONG = {spelled(word) for words in WORDS["beside_wrong"].values() for word in words.split()} | {word for line in SPELLED_NO for word in line.split()}
# "No overtime" is about the overtime, in English and where the English word is borrowed.
NO_AND_NAME = {spelled(word) for word in ("no", "नो", "নো", "ନୋ", "நோ", "నో", "ನೋ", "ਨੋ", "നോ")}
LONGEST_WRONG = max(len(line.split()) for line in WRONG)
EVERY_ONE = {word for line in EVERYTHING for word in spelled(line).split()}
# What stands beside "cancel" when nothing else is told: please, do, it.
BESIDE_TAKING_OUT = {spelled(word) for word in (*IN_AN_ANSWER, *(word for words in WORDS["beside_taking_out"].values() for word in words.split()))}
# Each word of "take it out" by itself, and the words that keep something.
# The words that take out or keep, up to the end of the word.
TAKING = re.compile("|".join(f"{'[^ ]*' if word[0] != ' ' else ''}{re.escape(word)}[^ ]*" for word in sorted([*TAKE_OUT, *DO_NOT_WRITE, *LET_IT_STAY, *KEEP], key=len, reverse=True)))
# "Cancel" and the word that turns it around stand next to each other, or with one word between them.
CLOSE = 2
TAKE, STAY, DONE = "take", "stay", "done"
EXTRA_HOURS = [*listed(WORDS["extra"]), *listed(SITE_WORDS["hours"])]
GEAR = {name: [spelled(f" {word}") for word in words] for name, words in WORDS["gear"].items()}


def is_named_next(said: list[str]) -> bool:
    return has(f" {' '.join(said[1:3])} ", THINGS["overtime"]) and not (len(said) > 2 and said[2] in SPELLED_NO)


def parts_of(words: str) -> list[str]:
    """Each breath of a sentence, without the no in front, which only answers a question."""
    parts = []
    for part in re.split(BREAK, words):
        said = plain(part).split()
        while said and said[0] in SPELLED_NO and not (said[0] in NO_AND_NAME and is_named_next(said) and not any(word.isdigit() for word in said)):
            said = said[1:]
        if said:
            parts.append(f" {' '.join(said)} ")
    return parts


def found_in(text: str, wanted: list[str]) -> list[int]:
    return [spot.start() for word in wanted for spot in re.finditer(re.escape(word), text)]


def words_before(text: str, at: int) -> int:
    return text[: at + 1].count(" ")


def cancels_in(text: str) -> dict[int, str]:
    """What each "cancel" does. "Do not cancel it" lets it stay, and "it was cancelled" only tells what happened."""
    kept_off = {at: words_before(text, at) for at in found_in(text, DO_NOT_WRITE)}
    cancels = {at: words_before(text, at) for at in found_in(text, TAKE_OUT)}
    does = dict.fromkeys(cancels, TAKE) | dict.fromkeys(kept_off, TAKE)
    for at in found_in(text, WAS_DONE):
        does |= {other: DONE for other, place in cancels.items() if abs(place - words_before(text, at)) == 1}
    # The no in "do not write it" belongs to the writing.
    noes = {words_before(text, at) for at in found_in(text, LET_IT_STAY)} - {at + more for at in kept_off.values() for more in (0, 1)}
    for no in noes if cancels else ():
        nearest = min(cancels, key=lambda at: abs(cancels[at] - no))
        if abs(cancels[nearest] - no) <= CLOSE:
            does[nearest] = STAY
    return does


def lets_it_stay(text: str) -> bool:
    does = cancels_in(text).values()
    return STAY in does and TAKE not in does


def takes_out(text: str) -> bool:
    """Such as "cancel it". With "do not cancel it" nothing is taken out."""
    return TAKE in cancels_in(text).values()


def things_in(text: str, names: dict[str, list[str]] = THINGS) -> set[str]:
    return {thing for thing, words in names.items() if has(text, words)}


def only_takes_out(text: str) -> bool:
    """No other thing is named, so "cancel it" belongs to what was said just before. "The lift is cancelled" does not."""
    return all(word in BESIDE_TAKING_OUT for word in TAKING.sub(" ", text).split())


def what_is_done(text: str, names: dict[str, list[str]]) -> list[tuple[int, str, str]]:
    """The things and the words that take out or keep, in the order in which they were said."""
    keeps = dict.fromkeys(found_in(text, KEEP), STAY)
    things = [(at, "thing", thing) for thing, words in names.items() for at in found_in(text, words)]
    return sorted([*things, *((at, does, "") for at, does in (keeps | cancels_in(text)).items())])


def what_goes(words: str, names: dict[str, list[str]] = THINGS) -> tuple[set[str], set[str]]:
    """The things that are taken out by their name, and those that shall stay. The last words about one of them count.
    A word such as cancel belongs to what was named just before it, and in "cancel the leave" to what comes after."""
    gone, stays, before = set(), set(), set()
    for text in parts_of(words):
        done = what_is_done(text, names)
        if has(text, ANOTHER_DAY):
            done = [one for one in done if one[2] not in ("overtime", "attendance")]
        open_things, does = set(), ""
        for _, kind, thing in done:
            if kind == "thing":
                if does and does != DONE:
                    gone, stays = settled({thing}, does, gone, stays)
                else:
                    open_things.add(thing)
            elif open_things:
                gone, stays, open_things, does = *settled(open_things, kind, gone, stays), set(), ""
            else:
                does = kind
        named = {thing for _, _, thing in done if thing}
        if does in (TAKE, STAY) and not named and only_takes_out(text):
            gone, stays = settled(before, does, gone, stays)
        before = named or before
    return gone, stays


def settled(things: set[str], does: str, gone: set[str], stays: set[str]) -> tuple[set[str], set[str]]:
    if does == DONE:
        # "The overtime was cancelled" means there was none. An advance or a leave is left to the whole sentence.
        things, does = things & {"overtime"}, TAKE
    return (gone | things, stays - things) if does == TAKE else (gone - things, stays | things)


def takes_out_something_else(words: str, names: dict[str, list[str]]) -> bool:
    """"The ration card was cancelled, so I need the advance": what goes is nothing that has its name here."""
    taking = [text for text in parts_of(words) if {TAKE, DONE} & set(cancels_in(text).values())]
    return bool(taking) and not any(things_in(text, names) or only_takes_out(text) for text in taking)


def only_tells_of_it(words: str) -> bool:
    """That something was cancelled, and no word that asks for it."""
    does = {did for text in parts_of(words) for did in cancels_in(text).values()}
    return DONE in does and TAKE not in does


def takes_out_everything(words: str) -> bool:
    """"Cancel it all", and nothing else beside it."""
    text = " ".join(parts_of(words))
    every = [word for word in text.split() if word in EVERY_ONE]
    rest = " ".join(word for word in text.split() if word not in EVERY_ONE)
    return bool(every) and takes_out(f" {rest} ") and only_takes_out(rest)


def only_wrong(words: str) -> bool:
    """That it is not right, and nothing else: no word tells what is wrong."""
    said, found = [spelled(word) for word in plain_words(words)], False
    while said:
        size = next((size for size in range(min(len(said), LONGEST_WRONG), 0, -1) if " ".join(said[:size]) in WRONG), 0)
        if not size and said[0] not in BESIDE_WRONG:
            return False
        found, said = found or bool(size), said[size or 1 :]
    return found


def only_names(words: str) -> str:
    """The one thing that is named and nothing told about it, such as "overtime" after "what shall I change?"."""
    text = " ".join(parts_of(words))
    others = [word for word in text.split() if not things_in(f" {word} ") and word not in BESIDE_WRONG and word not in BESIDE_TAKING_OUT]
    named = things_in(f" {text} ")
    return named.pop() if len(named) == 1 and (not others or len(text.split()) <= 2) and not has(f" {text} ", TAKE_OUT) else ""
