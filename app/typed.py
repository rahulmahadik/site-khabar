"""Words typed in English letters, such as "aaj kaam nahi kiya". They are put into the letters of their own language first,
so that everything behind this reads them like the same words spoken."""

import re

from app.languages import ENGLISH, language_of
from app.sarvam import Heard, Sarvam, SarvamUnavailable, in_time, within
from app.site_words import A_SENTENCE, digits_in, plain_words

# Words that hardly any other language typed in English letters has. "The", "me" and "is" are Hindi words too.
ONLY_ENGLISH = set("i am was were we my our you your they need want have has had and of for from with this that there what when not today yesterday tomorrow please".split())
ENOUGH, A_SHARE = 2, 0.2
# As many words as before, a little more or less where one of them is written as two.
MORE_OR_LESS = 0.3
# A danger in the words is only looked for after this, so it may not take long.
SECONDS = 5


def is_english(words: list[str]) -> bool:
    known = sum(word in ONLY_ENGLISH for word in words)
    return known >= ENOUGH and known >= A_SHARE * len(words)


def digits(text: str) -> list[str]:
    return [digits_in(number) for number in re.findall(r"\d+", text)]


def is_the_same(typed: str, written: str, code: str) -> bool:
    """With another number or a word less, the words stay as they were typed."""
    before, after = len(plain_words(typed)), len(plain_words(written))
    return language_of(written, code) == code and digits(typed) == digits(written) and abs(after - before) <= max(1, MORE_OR_LESS * before)


def in_own_letters(sarvam: Sarvam, typed: str, spoken: str) -> Heard:
    """`spoken` is the language of the talk so far. Without an answer nothing changes."""
    as_typed, words = Heard(typed, language_of(typed, spoken)), plain_words(typed)
    if as_typed.language != ENGLISH or len(words) < A_SENTENCE or not any(map(str.isalpha, typed)) or is_english(words):
        return as_typed
    try:
        with within(in_time(SECONDS)):
            written = sarvam.in_letters(typed)
    except SarvamUnavailable:
        return as_typed
    return written if written.language != ENGLISH and is_the_same(typed, written.text, written.language) else as_typed
