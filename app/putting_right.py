"""What plain code can tell about words that take out one part of what is noted, or only say that something is wrong.
Workers mix languages, so every list counts in every language."""

import re
import tomllib
from itertools import pairwise, zip_longest
from pathlib import Path
from unicodedata import normalize

from app.round_words import JOINS
from app.site_words import EVERYTHING, IN_AN_ANSWER, NO, ONE, asks_about_pay, plain_words, whole_answers
from app.spoken_numbers import DIGITS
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


ONLY_NOTES, ALSO_WORK, TOOK_OFF, DO_NOT_WRITE, WAS_DONE, LET_IT_STAY, KEEP, DID_NOT_GET, ANOTHER_DAY, FULL, ASKS = (
    listed(WORDS[kind]) for kind in ("take_out", "take_off", "took_off", "do_not_write", "was_done", "let_it_stay", "keep", "did_not_get", "another_day", "full", "asks")
)
TAKE_OUT = [*ONLY_NOTES, *ALSO_WORK]
THINGS = {"overtime": listed(SITE_WORDS["overtime"])} | {topic: listed(words) for topic, words in WORDS["thing"].items()}
SPELLED_NO = {spelled(word) for word in NO}
# Beside "cancel" a no says that nobody wants that. "Cancel it, na" is only friendly.
NOT_IT = [word for word in listed(SITE_WORDS["no_overtime"]) if word[0] == " " and not any(word.strip() in taking or taking.strip() in word for taking in TAKE_OUT)]
NEVER = {spelled(word) for word in "नहीं नाही না ନାହିଁ இல்ல இல்லை లేదు ಇಲ್ಲ ਨਹੀਂ નથી ഇല്ല not".split()}
FRIENDLY = {spelled(word) for word in "ना न ਨਾ না ନା ને ना".split()}
NO_NEED_TO = {spelled(word) for word in WORDS["no_need_to"]["words"].split()}
WRONG = {spelled(line) for line in whole_answers(WORDS["wrong"])}
BESIDE_WRONG = {spelled(word) for words in WORDS["beside_wrong"].values() for word in words.split()} | {word for line in SPELLED_NO for word in line.split()}
# "No overtime" is about the overtime, in English and where the English word is borrowed.
NO_AND_NAME = {spelled(word) for word in ("no", "नो", "নো", "ନୋ", "நோ", "నో", "ನೋ", "ਨੋ", "നോ")}
OF_WRONG = BESIDE_WRONG | {word for line in WRONG for word in line.split()}
LONGEST_WRONG = max(len(line.split()) for line in WRONG)
EVERY_ONE = {word for line in EVERYTHING for word in spelled(line).split()}
ALL_OF_IT = EVERY_ONE - set("it of them kuch कुछ কিছু ਕੁਝ જ ଯାକ".split())
# What stands beside "cancel" when nothing else is told: please, do, it.
BESIDE_TAKING_OUT = {spelled(word) for word in (*IN_AN_ANSWER, *(word for words in WORDS["beside_taking_out"].values() for word in words.split()))}
# Each word of "take it out" by itself, and the words that keep something.
# The words that take out or keep, up to the end of the word.
TAKING = re.compile("|".join(f"{'[^ ]*' if word[0] != ' ' else ''}{re.escape(word)}[^ ]*" for word in sorted([*TAKE_OUT, *DO_NOT_WRITE, *LET_IT_STAY, *KEEP], key=len, reverse=True)))
# "Cancel" and the word that turns it around stand next to each other, or with one word between them.
CLOSE = 2
# "I said it all wrong" and "I tell it again" may stand beside "take it all out".
MOST_BESIDE = 3
TAKE, STAY, KEPT, DONE, WORK, OFF = "take", "stay", "kept", "done", "work", "off"
EXTRA_HOURS = [*listed(WORDS["extra"]), *listed(SITE_WORDS["hours"])]
SMALL = {spelled(word) for words in WORDS["between"].values() for word in words.split()}
TOGETHER = SMALL | EVERY_ONE | JOINS | {spelled(word) for word in DIGITS}
BETWEEN = SMALL | BESIDE_TAKING_OUT | BESIDE_WRONG | EVERY_ONE | {spelled(word) for word in (*DIGITS, *ONE)}
GEAR = {name: [spelled(f" {word}") for word in words] for name, words in WORDS["gear"].items()}


def is_named_next(said: list[str]) -> bool:
    return has(f" {' '.join(said[1:3])} ", THINGS["overtime"]) and not (len(said) > 2 and said[2] in SPELLED_NO)


A_BARE_NO = " no "
CRIES = {spelled(word) for word in "अरे अहो आरे আরে ଆରେ ஐயோ అయ్యో ಅಯ್ಯೋ ਓਏ અરે അയ്യോ oh arre are".split()}


def parts_of(words: str, with_noes: bool = False) -> list[str]:
    """Each breath of a sentence, without the no in front, which only answers a question. A question keeps its sign."""
    parts = []
    pieces = re.split(f"({BREAK})", words)
    for part, sign in zip_longest(pieces[::2], pieces[1::2], fillvalue=""):
        said = whole = plain(part).split()
        if with_noes and parts and SPELLED_NO.intersection(whole) and all(word in SPELLED_NO | CRIES for word in whole):
            parts.append(A_BARE_NO)
            continue
        while said and said[0] in SPELLED_NO and not (said[0] in NO_AND_NAME and is_named_next(said) and not any(word.isdigit() for word in said)):
            said = said[1:]
        if said:
            parts.append(f" {' '.join(said)} {'? ' if '?' in sign else ''}")
    return parts


def found_in(text: str, wanted: list[str]) -> list[int]:
    return [spot.start() for word in wanted for spot in re.finditer(re.escape(word), text)]


def words_before(text: str, at: int) -> int:
    return text[: at + 1].count(" ")


def is_about_work(text: str, at: int, names: dict[str, list[str]]) -> bool:
    """"We took out the shuttering in the overtime" takes nothing out of the notes. What is taken out stands next to the
    verb: behind it in English, and before it in the other languages."""
    if any(place in (at, at + 1) for place in found_in(text, TOOK_OFF)):
        return True
    known = [*(word for words in names.values() for word in words), *EXTRA_HOURS]

    def is_known(word: str) -> bool:
        return word in BETWEEN or word[0].isdigit() or has(f" {word} ", known)

    before, behind = text[: at + 1].split(), text[at:].split()[1:]
    if text.isascii():
        until = next((place for place, word in enumerate(behind) if has(f" {word} ", known)), len(behind))
        return not all(map(is_known, behind[:until] if behind else before[-1:]))
    # A name can have two words, such as over time.
    return bool(before) and not is_known(before[-1]) and not has(f" {' '.join(before[-2:])} ", [word for word in known if " " in word.strip()])


def asks(text: str) -> bool:
    return "?" in text or has(text, ASKS)


def is_not_wanted(text: str, at: int) -> bool:
    """"There is no need to cancel it", with the no behind it, or in front of it in English."""
    behind = text[at:].split()[1:]
    for place, word in enumerate(behind[:4]):
        if word in FRIENDLY:
            if place == 0:
                return True
        elif has(f" {word} ", NOT_IT) or word in SPELLED_NO:
            return True
        if word not in NO_NEED_TO and word not in BESIDE_TAKING_OUT:
            break
    before = text[: at + 1].split()[-3:]
    return text.isascii() and any(has(f" {word} ", NOT_IT) or word in ("need", "t") for word in before)


def cancels_in(text: str, names: dict[str, list[str]] | None = None) -> dict[int, str]:
    """What each "cancel" does. "Do not cancel it" lets it stay, and "it was cancelled" only tells what happened."""
    kept_off = {at: words_before(text, at) for at in found_in(text, DO_NOT_WRITE)}
    cancels = {at: words_before(text, at) for at in found_in(text, TAKE_OUT)}
    does = dict.fromkeys(cancels, TAKE) | dict.fromkeys(kept_off, TAKE)
    for at in found_in(text, WAS_DONE):
        does |= {other: DONE for other, place in cancels.items() if abs(place - words_before(text, at)) <= 1}
    # The no in "do not write it" belongs to the writing.
    noes = {words_before(text, at) for at in found_in(text, LET_IT_STAY)} - {at + more for at in kept_off.values() for more in (0, 1)}
    for no in noes if cancels else ():
        nearest = min(cancels, key=lambda at: abs(cancels[at] - no))
        if abs(cancels[nearest] - no) <= CLOSE:
            does[nearest] = STAY
    for at in found_in(text, ALSO_WORK):
        if is_about_work(text, at, names or THINGS):
            does[at] = WORK
    for at in cancels:
        if does[at] == TAKE and (asks(text) or is_not_wanted(text, at)):
            does[at] = WORK
    return does


def lets_it_stay(text: str) -> bool:
    does = cancels_in(text).values()
    return STAY in does and TAKE not in does


def takes_out(text: str, names: dict[str, list[str]] | None = None) -> bool:
    """Such as "cancel it". With "do not cancel it" nothing is taken out."""
    return TAKE in cancels_in(text, names).values()


def things_in(text: str, names: dict[str, list[str]] = THINGS) -> set[str]:
    return {thing for thing, words in names.items() if has(text, words)}


def only_takes_out(text: str) -> bool:
    """No other thing is named, so "cancel it" belongs to what was said just before. "The lift is cancelled" does not."""
    return all(word in BESIDE_TAKING_OUT for word in TAKING.sub(" ", text).split())


def what_is_done(text: str, names: dict[str, list[str]]) -> list[tuple[int, str, str]]:
    """The things and the words that take out or keep, in the order in which they were said."""
    keeps = dict.fromkeys(found_in(text, KEEP), KEPT)
    also_work = set(found_in(text, ALSO_WORK))
    things = [(at, "thing", thing) for thing, words in names.items() for at in found_in(text, words)]
    cancels = {at: OFF if does == TAKE and at in also_work else does for at, does in cancels_in(text, names).items() if does != WORK}
    return sorted([*things, *((at, does, "") for at, does in (keeps | cancels).items())])


def go_together(text: str, names: dict[str, list[str]]) -> bool:
    """"The leave and the advance". Any other word between two names begins something new."""
    known = [word for words in names.values() for word in words]
    for name in known:
        if " " in name.strip():
            text = f"{text} ".replace(name, " ")
    return all(word in TOGETHER or word[0].isdigit() or has(f" {word} ", known) for word in text.split())


def is_about_the_next(text: str, last_at: int, done: list[tuple[int, str, str]], names: dict[str, list[str]]) -> bool:
    """"My attendance is correct but remove the overtime": the name before it is further away than the one behind it."""
    if len(done) < 2 or done[1][1] != "thing":
        return False
    (at, _, _), (next_at, _, _) = done
    behind = TAKING.sub(" ", text[at:next_at]).split()
    return all(word in BETWEEN for word in behind) and not go_together(TAKING.sub(" ", text[last_at:at]), names)


def what_goes(words: str, names: dict[str, list[str]] = THINGS) -> tuple[set[str], set[str]]:
    """The things that are taken out by their name, and those that shall stay. The last words about one of them count.
    A word such as cancel belongs to what was named just before it, and in "cancel the leave" to what comes after."""
    gone, stays, before = set(), set(), set()
    for text in parts_of(words, with_noes=True):
        if text == A_BARE_NO:
            # "Cancel the overtime, oh no, no."
            gone = set()
            continue
        done = what_is_done(text, names)
        if has(text, ANOTHER_DAY) or asks_about_pay(text):
            done = [one for one in done if one[2] not in ("overtime", "attendance")]
        # What the next cancel is about, the cancel that waits for a name, and where and about what the last ones were.
        open_things, does, does_at, last_at, last_things = set(), "", 0, None, set()
        for place, (at, kind, thing) in enumerate(done):
            if kind == "thing":
                if last_at is not None and not go_together(text[last_at:at], names):
                    open_things = set()
                    does = "" if last_things else does
                if does and last_at is None and not all(word in BETWEEN for word in TAKING.sub(" ", text[does_at:at]).split()):
                    # "The train is cancelled, so I need leave."
                    does = ""
                if does and does != DONE:
                    gone, stays = settled({thing}, does, gone, stays)
                    last_things = {thing}
                else:
                    open_things.add(thing)
                last_at = at
            elif open_things and not is_about_the_next(text, last_at, done[place : place + 2], names):
                gone, stays, last_things, open_things, does = *settled(open_things, kind, gone, stays), open_things, set(), ""
            else:
                # In "cancel, no, do not cancel" the second one is about the same thing, if no other name follows.
                does, does_at, last_at, before = kind, at, None, last_things or before
                last_things, open_things = set(), set()
        named = {thing for _, _, thing in done if thing}
        if does not in ("", DONE) and not last_things and ((named and does != KEPT) or only_takes_out(text)):
            gone, stays = settled(before, does, gone, stays)
        before = named or before
    return gone, stays


def settled(things: set[str], does: str, gone: set[str], stays: set[str]) -> tuple[set[str], set[str]]:
    if does == DONE:
        # What happened is left to the whole sentence.
        return gone, stays
    if does == OFF:
        # "Take out the advance" can also mean to pay it.
        things, does = things - {"advance"}, TAKE
    return (gone | things, stays - things) if does == TAKE else (gone - things, stays | things)


def takes_out_something_else(words: str, names: dict[str, list[str]]) -> bool:
    """"The ration card was cancelled, so I need the advance": what goes is nothing that has its name here."""
    taking = [text for text in parts_of(words) if {TAKE, DONE, WORK} & set(cancels_in(text, names).values())]
    if only_tells_of_it(words) and not any(is_told_of(text, names) for text in taking):
        return True
    return bool(taking) and not any(things_in(text, names) or only_takes_out(text) for text in taking)


def is_told_of(text: str, names: dict[str, list[str]]) -> bool:
    """Whether what was cancelled has its name just before the verb, as in "my leave got cancelled"."""
    done = what_is_done(text, names)
    return any(one[1] == "thing" and other[1] == DONE and go_together(text[one[0] : other[0]], names) for one, other in pairwise(done))


def only_tells_of_it(words: str) -> bool:
    """That something was cancelled, and no word that asks for it."""
    does = {did for text in parts_of(words) for did in cancels_in(text).values()}
    return DONE in does and TAKE not in does


def takes_out_everything(words: str) -> bool:
    """"All wrong, cancel it all", with nothing else named beside it."""
    said = " ".join(" ".join(parts_of(words)).split())
    text = f" {said} "
    if "all right" in said or things_in(text) or STAY in cancels_in(text).values() or has(text, KEEP):
        return False
    taking = [words_before(text, at) - 1 for at, does in cancels_in(text).items() if does == TAKE]
    around = {word for place in taking for word in said.split()[max(place - 2, 0) : place + 3]}
    rest = " ".join(word for word in said.split() if word not in EVERY_ONE and word not in OF_WRONG and not has(f" {word} ", FULL))
    others = [word for word in TAKING.sub(" ", f" {rest} ").split() if word not in BESIDE_TAKING_OUT]
    return bool(taking and ALL_OF_IT & around) and len(others) <= MOST_BESIDE


def only_wrong(words: str) -> bool:
    """That it is not right, and nothing else: no word tells what is wrong. "Not wrong" is something else."""
    if re.search(r"\bno mistake", words.lower()):
        return False
    said, found = [spelled(word) for word in plain_words(words)], False
    while said:
        size = next((size for size in range(min(len(said), LONGEST_WRONG), 0, -1) if " ".join(said[:size]) in WRONG), 0)
        if not size and (said[0] not in BESIDE_WRONG or (found and (said[0] in NEVER or has(f" {said[0]} ", NOT_IT)))):
            return False
        found, said = found or bool(size), said[size or 1 :]
    return found


def only_names(words: str) -> str:
    """The one thing that is named and nothing told about it, such as "overtime" after "what shall I change?"."""
    text = " ".join(parts_of(words))
    others = [word for word in text.split() if not things_in(f" {word} ") and (word not in BETWEEN or word[0].isdigit() or word in DIGITS)]
    named = things_in(f" {text} ")
    return named.pop() if len(named) == 1 and not others and not has(f" {text} ", TAKE_OUT) else ""
