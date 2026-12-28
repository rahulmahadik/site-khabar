"""What plain code can tell from the words themselves: the language, an item, a sum, or a sentence that has grown."""

import re
from difflib import SequenceMatcher
from unicodedata import category

from app.languages import ENGLISH, HINDI, language_of
from app.rules import digits_in
from app.spoken_numbers import DIGITS
from app.topics import SITE_WORDS

MARATHI = "mr-IN"
TELLING = {code: set(words.split()) for code, words in SITE_WORDS["telling"].items()}
ONLY_A_DETAIL = {word for words in SITE_WORDS["beside_a_number"].values() for word in words.split()} | DIGITS.keys()
ONE = tuple(word for words in SITE_WORDS["one"].values() for word in words.split())
PAY = [word for words in SITE_WORDS["pay"].values() for word in words.split()]
MONEY = [word for words in SITE_WORDS["money"].values() for word in words.split()]
PAY_IN_ENGLISH = ("wage", "salary", "money", "earned", "my pay", "be paid", "will i get", "do i get")
ME, SOMEBODY_ELSE, NOT_TOLD_WHOSE = (
    {word for words in SITE_WORDS[kind].values() for word in words.split()} for kind in ("about_me", "about_another", "not_told_whose")
)
TO_YOU = [
    (re.compile(rf"\b{mine}\b", re.IGNORECASE), yours)
    for mine, yours in {
        "am I": "are you", "was I": "were you", "I wasn(?=['’]t)": "you weren", "I am": "you are", "I['’]m": "you are", "I was": "you were",
        "I": "you", "me": "you", "my": "your", "mine": "yours", "myself": "yourself", "we": "you", "us": "you", "our": "your", "ours": "yours", "ourselves": "yourselves",
    }.items()
]
SMALL_WORDS = set("a an the there this that these those it its no some many one two three you your he she they his her their in on at now".split())
ITEMS = [(item["name"], item["said"].split(), item["heard"].split()) for item in SITE_WORDS["item"]]
LONGER_LEAVE = [word for words in SITE_WORDS["longer_leave"].values() for word in words.split()]
# A shorter one is an answer such as ok, and says nothing about the language.
A_SENTENCE = 3
# Two spellings of one word, as the same sound is written differently a moment later.
ALIKE = 0.75


def plain_words(text: str) -> list[str]:
    """Numbers are the same in every script, and with or without the sign for rupees."""
    text = re.sub(r"(?<=\d),(?=\d)", "", text.lower().replace("₹", " "))
    words = re.sub(r"[।.,;:!?\"'()\-–…]+", " ", text).split()
    return [digits_in(word) if word.isdecimal() else word for word in words]


def language_in(text: str, before: str) -> str:
    """The language of a whole sentence. If the words do not make it clear, nothing changes."""
    words = plain_words(text)
    if len(words) < A_SENTENCE:
        return before
    written = language_of(text, before)
    told = {code: sum(word in telling for word in words) for code, telling in TELLING.items()}
    if written in (HINDI, MARATHI):
        first, second = (MARATHI, HINDI) if before == MARATHI else (HINDI, MARATHI)
        enough = 1 if told[first] == 0 and len(words) > A_SENTENCE else 2
        if told[second] > told[first] and told[second] >= enough:
            return second
        return first if before in (HINDI, MARATHI) or told[first] else before
    if written == ENGLISH:
        return ENGLISH if told[ENGLISH] >= 2 else before
    return written


def whole_answers(by_language: dict[str, list[str]]) -> set[str]:
    return {" ".join(plain_words(line)) for lines in by_language.values() for line in lines}


YES, NO, ALL, FILLER, TAKE_BACK = (whole_answers(SITE_WORDS[kind]) for kind in ("yes", "no", "all", "filler", "take_back"))
IT_IS_ME, SURELY, GO_ON = (whole_answers(SITE_WORDS[kind]) for kind in ("it_is_me", "surely", "go_on"))
JUST_TRY, WHAT_IS_THIS = ({code: whole_answers({code: lines}) for code, lines in SITE_WORDS[kind].items()} for kind in ("just_try", "what_is_this"))
BESIDE_TRYING = {code: set(plain_words(words)) for code, words in SITE_WORDS["beside_trying"].items()}
HELLO = {word for words in SITE_WORDS["hello"].values() for word in plain_words(words)}
LONGEST_TRY = max(len(line.split()) for kind in (JUST_TRY, WHAT_IS_THIS) for lines in kind.values() for line in lines)
NOT_WANTED, NO_NEED, EVERYTHING = (whole_answers(SITE_WORDS[kind]) for kind in ("not_wanted", "no_need", "everything"))
BESIDE_BACK = {word for line in SITE_WORDS["beside_taking_back"].values() for word in line.split()}
# In "okay, leave it" the okay can also mean that all is right. A "जी" is only polite.
OKAY = YES - {"जी", "ji", "ਜੀ"}
LONGEST_END = max(len(line.split()) for line in ALL | NO)
LONGEST = max(len(line.split()) for line in TAKE_BACK | NOT_WANTED | EVERYTHING | OKAY)
# What people say with a yes or a no to an alert, such as "yes, quick, send somebody".
IN_AN_ANSWER = {word for line in (*YES, *NO, *TAKE_BACK) for word in line.split()}.union(
    BESIDE_BACK, *TELLING.values(), *(line.split() for line in SITE_WORDS["beside_a_yes"].values())
)


def is_one_of(words: str, answers: set[str]) -> bool:
    return " ".join(plain_words(words)) in answers


def plain_yes(words: str) -> bool:
    """Nothing but a yes, in any of the languages."""
    return is_one_of(words, YES)


def plain_no(words: str) -> bool:
    return is_one_of(words, NO)


def starts_with_no(words: str) -> bool:
    """Such as "no, it is still...", as an answer to a question."""
    first = " ".join(plain_words(words)).partition(" ")[0]
    return first in NO


def starts_with_yes(words: str) -> bool:
    """Such as "yes, but after five" or "all right, but after five", as an answer to a question. "जी नहीं" is a polite no."""
    first, second, *rest = [*plain_words(words), "", ""]
    if f"{first} {second}" in {*YES, "all right"}:
        return not takes_back(" ".join(rest))
    return first in YES and second not in NO and not takes_back(" ".join([second, *rest]))


def is_me(words: str) -> bool:
    """Nothing but a clear yes to "Am I speaking with ...?". Asked back, such as "yes?", it is none."""
    said = [] if "?" in words else plain_words(words)
    # Said twice it is the same yes.
    while said and (size := next((size for size in (2, 1) if " ".join(said[:size]) in SURELY), 0)):
        said = said[size:]
        if " ".join(said) in {"", *GO_ON, *IT_IS_ME}:
            return True
    return " ".join(said) in IT_IS_ME


def made_of(words: str, *kinds: set[str]) -> list[bool]:
    """Which kinds of phrases the words hold. None, if there is anything else in them than a no or a small word."""
    said, found = plain_words(words), [False] * len(kinds)
    while said:
        starts = [" ".join(said[:size]) for size in range(min(len(said), LONGEST), 0, -1)]
        start, at = next(((start, at) for start in starts for at, kind in enumerate(kinds) if start in kind), ("", 0))
        if start:
            found[at] = True
        elif said[0] not in BESIDE_BACK and said[0] not in NO:
            return [False] * len(kinds)
        said = said[len(start.split()) or 1 :]
    return found


def wants_to_try(words: str) -> tuple[str, str]:
    """Such as "demo", "I just want to try it" or "what is this?", and nothing else beside it: try or what, and the
    language to go on in. "Try" is English in every script."""
    said, wish, languages = plain_words(words), "", set()
    while said:
        starts = [" ".join(said[:size]) for size in range(min(len(said), LONGEST_TRY), 0, -1)]
        kinds = (("try", JUST_TRY), ("what", WHAT_IS_THIS))
        found = next(((start, kind, code) for start in starts for kind, lines in kinds for code in lines if start in lines[code]), None)
        if found:
            wish, size = wish if wish == "what" else found[1], len(found[0].split())
            languages.add(found[2])
        elif beside := {code for code, small in BESIDE_TRYING.items() if said[0] in small}:
            size = 1
            languages |= beside if len(beside) == 1 else set()
        elif only_a_filler(said[0]):
            size = 1
        else:
            return "", ""
        said = said[size:]
    others = languages - {ENGLISH}
    return (wish, others.pop() if len(others) == 1 else "" if others else ENGLISH) if wish else ("", "")


def takes_back(words: str) -> bool:
    """Such as "no, do not tell him" or "leave it", and nothing else beside it."""
    return made_of(words, TAKE_BACK)[0]


def refuses(words: str) -> bool:
    """Such as "no, leave it", "drop it" or "I do not want it", said about what was read back."""
    is_refused, _, is_okay = made_of(words, TAKE_BACK | NOT_WANTED, EVERYTHING, OKAY)
    return is_refused and not is_okay


def no_need(words: str) -> bool:
    return is_one_of(words, NO_NEED)


def means_everything(words: str) -> bool:
    """Such as "all of them" or "leave it all"."""
    _, is_everything, is_okay = made_of(words, TAKE_BACK | NOT_WANTED, EVERYTHING, OKAY)
    return is_everything and not is_okay


def only_a_filler(words: str) -> bool:
    """The sound of someone who is still thinking. There is nothing in it to note."""
    return is_one_of(words, FILLER)


def only_says_hello(words: str) -> bool:
    """Or such as "hmm" or "is anybody there?", from someone who has not begun yet."""
    said = plain_words(words)
    return bool(said) and all(word in HELLO or only_a_filler(word) for word in said)


def nothing_more(words: str) -> bool:
    """Also after a no, and several of them in a row: "no thanks, that is all"."""
    said = plain_words(words)
    after_a_no = next((said[size:] for size in range(min(len(said), LONGEST_END), 0, -1) if " ".join(said[:size]) in NO - TAKE_BACK), said)
    return is_one_of(words, ALL) or only_says(after_a_no, ALL)


def only_says(said: list[str], lines: set[str]) -> bool:
    """Whether these words are nothing but some of these lines, one after the other."""
    rest = said
    while rest and (size := next((size for size in range(min(len(rest), LONGEST_END), 0, -1) if " ".join(rest[:size]) in lines), 0)):
        rest = rest[size:]
    return bool(said) and not rest


def to_you(words: str) -> str:
    """English words of a worker as the agent says them: "I need a new one" becomes "you need a new one"."""
    if set(plain_words(words)) & {"you", "your"}:
        return words
    for mine, yours in TO_YOU:
        words = mine.sub(yours, words)
    return words


def inside_a_sentence(words: str) -> str:
    """Without a capital letter in the middle. A name keeps its own."""
    first = words.partition(" ")[0].lower()
    return words[:1].lower() + words[1:] if first in SMALL_WORDS else words


def is_about_both(words: str) -> bool:
    """Such as "he hit me" or "my friend is ill"."""
    return bool(set(plain_words(words)) & ME) and is_about_another(words)


def is_about_me(words: str) -> bool:
    """Such as "मुझे एडवांस चाहिए" or "my wages", and nobody else beside it."""
    return bool(set(plain_words(words)) & ME) and not is_about_another(words)


def is_about_another(words: str) -> bool:
    return bool(set(plain_words(words)) & SOMEBODY_ELSE)


def leaves_open_whose(words: str) -> bool:
    """"I don't know", "for both" or "not for me" is no answer to "for you or for him?". A no in front of one is."""
    first, *rest = [*plain_words(words), ""]
    return bool({*rest, *([] if first in NO else [first])} & NOT_TOLD_WHOSE)


def item_named(words: str) -> str:
    """The English name of the first item on the list that these words hold, or nothing."""
    spoken = plain_words(words)
    for place in (1, 2):
        for word in spoken:
            found = next((item[0] for item in ITEMS if word in item[place]), "")
            if found:
                return found
    return ""


def without_ending(name: str) -> str:
    """A name on the list without what the sentence added to it."""
    return min((word for item in ITEMS for word in item[1] if name.startswith(word)), key=len, default=name)


def names_more_than_a_day(words: str) -> bool:
    """From a day on, or for several days. In many of the languages these words hang on to the one before."""
    said = plain_words(words)
    return any(word == part if part.isascii() else word.endswith(part) for word in said for part in LONGER_LEAVE)


def asks_for_an_item(words: str) -> bool:
    return bool(item_named(words)) and has_any(words, SITE_WORDS["wanted"])


def has_any(words: str, wanted: dict) -> bool:
    text = " ".join(plain_words(words))
    return any(word in text for found in wanted.values() for word in found)


def tells_of_a_past_advance(words: str) -> bool:
    return has_any(words, SITE_WORDS["taken"]) and not has_any(words, SITE_WORDS["wanted"])


def asks_about_pay(words: str) -> bool:
    text = " ".join(plain_words(words))
    return any(word in text for word in (*PAY, *PAY_IN_ENGLISH)) or (not numbers_in(words) and any(word in text for word in MONEY))


def amounts_in(words: str) -> set[int]:
    return {int(word) for word in plain_words(words) if word.isdecimal() and len(word) < 9}


def says_one(words: str) -> bool:
    """Asked how much, a model says 1 when nothing was said."""
    said = plain_words(words)
    return any(word.startswith(ONE) or word in ("a", "an") for word in said) or any(
        int(number) == 1 for number in re.findall(r"\d+", " ".join(said))
    )


def numbers_in(words: str) -> set[int]:
    """Small numbers as words and all numbers as digits, such as 2 and 3 in "not two, 3 helmets"."""
    said = plain_words(words)
    return {int(word if word.isdecimal() else DIGITS[word]) for word in said if word in DIGITS or (word.isdecimal() and len(word) < 9)}


def count_said(words: str, understood: float, noted: float = 0) -> float:
    """The count in the new words. In "not two, three helmets" a model can take the two, or a 1 that nobody said, so
    the one number that is not noted yet counts. A larger one, such as three hundred, is left to the model."""
    if understood > 9 or (understood != noted and understood in numbers_in(words)):
        return understood
    others = numbers_in(words) - {int(noted), 0}
    if len(others) == 1:
        return others.pop()
    return 0 if understood == 1 and not says_one(words) else understood


def is_only_a_number(words: str) -> bool:
    """Such as "no, 3000": a number, and nothing else that could be a report of its own."""
    spoken = plain_words(words)
    others = [word for word in spoken if not word.isdecimal() and word not in ONLY_A_DETAIL]
    return not others and any(word.isdecimal() or word in DIGITS for word in spoken)


def has_grown(before: str, now: str) -> bool:
    """The phone line passes on a sentence while it is still being said, and then again with more of it. Every word of
    the first one has to be in the second, in the same order, from the start. Only a small word may be gone."""
    old, new = plain_words(before), plain_words(now)
    if len(old) < A_SENTENCE or len(new) < len(old) or old == new:
        return False
    if set() < numbers_in(before) < numbers_in(now) and not all(any(is_alike(word, other) for other in new) for word in old):
        # "I need two helmets", then "not two, three helmets": another number and other words, so it is put right.
        return False
    small = ONLY_A_DETAIL.union(*TELLING.values())
    while len(old) > 1 and old[0] in small and old[0] != new[0]:
        old = old[1:]
    if not is_alike(old[0], new[0]):
        return False
    # Whether the rest of the old words fits into the rest of the new ones, from every place.
    fits = [True] * (len(new) + 1)
    for word in reversed(old):
        row = [word in small and not word.isdecimal() and fits[-1]]
        for place in range(len(new) - 1, -1, -1):
            matches = fits[place + 1] and is_alike(word, new[place])
            row.append(row[-1] or matches or (word in small and not word.isdecimal() and fits[place]))
        fits = row[::-1]
    return fits[0]


def bare(word: str) -> str:
    """Without the signs for vowels."""
    return "".join(letter for letter in word if category(letter)[0] != "M")


def is_alike(one: str, other: str) -> bool:
    if one == other:
        return True
    if one.isdecimal() or other.isdecimal() or one[0] != other[0]:
        return False
    return SequenceMatcher(None, bare(one), bare(other)).ratio() >= ALIKE
