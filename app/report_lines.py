"""A daily report holds only what was said. The model quotes the words behind every line, and plain code looks for them,
for the numbers and for the names in what was really said. What has no ground there is left out."""

import re
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path
from unicodedata import normalize

from app.amounts import AND, FOUND, NUMBERS, numbers
from app.morning import SMALL_WORDS, without_repeats, work_lines
from app.sarvam import SarvamUnavailable
from app.site_words import plain_words, says_one
from app.topics import DailyReportShape, PeopleLine, WorkLine

WORDS = tomllib.loads((Path(__file__).parent / "words" / "report.toml").read_text("utf-8"))
# Dots below a letter that one spells and another leaves out: मंज़िल and मंजिल.
DOTS = str.maketrans("", "", "\u093c\u09bc\u0a3c\u0b3c")
AROUND = " ,;।."
# A quote may leave out a few of the words between its first and its last one.
MAY_SKIP = 3
# Words such as "and" or "came" between two lines are no news of their own.
FEW = 2
ENDINGS = ("", "s", "es", "ing", "ed")
FLOOR = re.compile(r"\b([a-z]+|\d+(?:st|nd|rd|th)?)[ -]+(?:floor|storey|story|level)\b")
# "Brick work", "Brick laying" and "Bricks laid" are one thing.
NOTHING_NEW = frozenset("work done laid laying lay completed complete finished job construction activity".split())
PART = {"half": 0.5, "quarter": 0.25}
# Two urgent lines can share these and still be about two things.
WHAT_AND_WHEN = frozenset(
    "the by to for be must need needed should will please today tomorrow tonight now soon morning noon evening night before after until hour day time urgent "
    "urgently immediately quickly again repair repaired fix fixed send sent bring order call check come get new more not no it floor block site".split()
)


def letters(text: str) -> str:
    return normalize("NFC", normalize("NFD", text.lower()).translate(DOTS))


def as_starts(words: str) -> tuple[str, ...]:
    return tuple(letters(word) for word in words.split())


NUMBERS_AS_SAID = {letters(word): number for word, number in NUMBERS.items()} | {
    letters(word): int(number) for number, words in WORDS["numbers"].items() for word in words.split()
}
PEOPLE = {letters(word): int(number) for number, words in WORDS["people"].items() for word in words.split()}
COUNTING = as_starts(WORDS["counting"]["endings"])
PARTS = {letters(word): (how[0], float(how[1:])) for how, words in WORDS["parts"].items() for word in words.split()}
GOODS = {name: as_starts(f"{FOUND['things'][name]} {more}") for name, more in WORDS["goods"].items()}
TRADES, WORKS, STATES, FLOORS, UNITS = ({name: as_starts(words) for name, words in WORDS[kind].items()} for kind in ("trades", "works", "states", "floors", "units"))


def named(text: str, names: dict[str, tuple[str, ...]]) -> set[str]:
    """Which of these things the words name, in any language. An English word has to be there as a whole."""
    spoken = plain_words(letters(text))
    whole = {word.removesuffix(end) for word in spoken for end in ENDINGS}
    return {name for name, starts in names.items() if any(start in whole if start.isascii() else word.startswith(start) for start in starts for word in spoken)}


def floors_in(english: str) -> set[str]:
    """The floors that an English line names, by their number."""
    found = set()
    for word in FLOOR.findall(english.lower()):
        found |= {re.sub(r"\D", "", word)} if word[0].isdecimal() else {number for number, starts in FLOORS.items() if word in starts}
    return found


def in_digits(word: str) -> str:
    """"Three" and the word for persons are one word in some of the languages."""
    number = next((NUMBERS_AS_SAID[one] for one in (word, *map(word.removesuffix, COUNTING)) if one in NUMBERS_AS_SAID), PEOPLE.get(word))
    return str(number or word)


def apart(word: str) -> list[str]:
    """Four hundred and fifty is also one word: साडेचारशे."""
    return next(([part, word.removeprefix(part)] for part in PARTS if word.startswith(part) and word.removeprefix(part) in NUMBERS_AS_SAID), [word])


def with_parts(words: list[str]) -> set[float]:
    """Two and a half hundred is one word for the part and one for the hundred in many of the languages."""
    found, words = set(), [part for word in words for part in apart(word)]
    for at, word in enumerate(words):
        if word in PART:
            found |= {one + PART[word] for one in (0, *numbers(" ".join(words[max(at - 3, 0) : at])))}
        if word not in PARTS:
            continue
        sign, part = PARTS[word]
        after = [NUMBERS_AS_SAID.get(one) or (int(one) if one.isdecimal() else 0) for one in words[at + 1 : at + 3]]
        count = 0 if sign == "*" or not after or after[0] in (100, 1000) else after.pop(0)
        size = after[0] if after and after[0] in (100, 1000) else 1
        if count > 100 and count % 100 == 0:
            # Four hundred is one word in some of the languages.
            count, size = count // 100, 100
        found.add((part if sign == "*" else (count or 1) + (part if sign == "+" else -part)) * size)
    return found


def numbers_said(words: str) -> set[float]:
    """Numbers in words or digits, also 2.5 and 3rd."""
    spoken = plain_words(letters(AND.sub(r"\1 ", words)))
    digits = {float(one) for one in re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d)", "", words))}
    return digits | set(map(float, numbers(" ".join(map(in_digits, spoken))))) | with_parts(spoken)


def is_said(number: float, words: str) -> bool:
    """A model says 1 when no number was said."""
    return number in numbers_said(words) or (number == 1 and says_one(words))


def number_in(words: str, understood: float) -> float:
    """What the model understood, if it was said. If not, the only number in the words counts, or none."""
    if understood > 0 and is_said(understood, words):
        return understood
    found = with_parts(plain_words(letters(words))) or numbers_said(words)
    return found.pop() if len(found) == 1 else 0


def true_to(english: str, said: str) -> bool:
    """Whether every material, floor and number of an English line was named by the speaker too."""
    floors = named(said, FLOORS) | {str(int(one)) for one in numbers_said(said)}
    counted = FLOOR.sub(" ", english.lower())
    return (
        named(english, GOODS) <= named(said, GOODS)
        and floors_in(english) <= floors
        and all(is_said(number, said) for number in numbers_said(counted) - {1})
    )


def another_trade(english: str, quote: str) -> bool:
    """Workers and people are the same here."""
    ours, theirs = named(english, TRADES), named(quote, TRADES)
    return another_name(english, quote, TRADES) and not ours | theirs <= {"Labour", "People"}


def another_name(english: str, quote: str, names: dict[str, tuple[str, ...]]) -> bool:
    """The line says plaster where the words say paint."""
    ours, theirs = named(english, names), named(quote, names)
    return bool(ours and theirs) and not ours & theirs


def same(spoken: str, quoted: str) -> bool:
    """A quote sometimes leaves off the ending: மாடி for மாடியில்."""
    return spoken == quoted or (len(quoted) > 2 and not quoted.isdecimal() and quoted not in NUMBERS_AS_SAID and spoken.startswith(quoted))


def says_something(words: str) -> bool:
    return bool(numbers_said(words) or named(words, GOODS | TRADES | WORKS))


class Said:
    """All words of a report, and which of them stand behind a line."""

    def __init__(self, said: list[str], first: int = 0):
        self.said, self.first = said, first
        self.whole = " ".join(said)
        # Each spoken word with its turn and where it stands there.
        self.words: list[tuple[str, int, int, int]] = []
        for turn, text in enumerate(said):
            for found in re.finditer(r"\S+", text):
                self.words += [(word, turn, found.start(), found.end()) for word in plain_words(letters(found[0]))]

    def quote(self, place: range) -> list:
        """The words, and in which recording of the report they are."""
        return [self.first + self.words[place[0]][1], self.text(place)]

    def find(self, quote: str, taken: Iterable[int] = (), turn: int | None = None) -> range | None:
        """Where these words were said together. A place that no other line uses comes first."""
        wanted, taken = plain_words(letters(quote)), set(taken)
        wrong = [word for word in wanted if not any(same(spoken, word) for spoken, *_ in self.words)]
        if len(wrong) == 1 and len(wanted) > MAY_SKIP:
            # In a longer quote a single word may be written wrong.
            wanted = [word for word in wanted if word not in wrong]
        places = list(filter(None, (self.from_here(start, wanted) for start in range(len(self.words) if wanted else 0))))
        places = [one for one in places if turn in (None, self.words[one[0]][1])]
        return min(places, key=lambda found: (len(taken & set(found)), len(found)), default=None)

    def from_here(self, start: int, wanted: list[str]) -> range | None:
        left, last = list(wanted), start
        for place in range(start, min(start + len(wanted) + MAY_SKIP, len(self.words))):
            word, turn, *_ = self.words[place]
            if turn != self.words[start][1]:
                break
            if (found := next((one for one in left if same(word, one)), None)) is not None:
                left.remove(found)
                last = place
            elif place == start:
                break
        return None if left else range(start, last + 1)

    def number_beside(self, number: float, place: range) -> range | None:
        """The model sometimes quotes an amount in English. The number itself stands next to the work it was said with."""
        near = (one for one in range(max(place.start - 1, 0), min(place.stop + 2, len(self.words))) if self.words[one][1] == self.words[place[0]][1])
        return next((range(one, one + 1) for one in near if number and in_digits(self.words[one][0]) == f"{number:g}"), None)

    def text(self, place: range) -> str:
        """The words as they were said, with everything between them."""
        _, turn, start, _ = self.words[place[0]]
        return self.said[turn][start : self.words[place[-1]][3]].strip(AROUND)

    def free(self, held: set[int]) -> list[range]:
        """The words that stand behind no line, one run after the other."""
        runs = []
        for place in (one for one in range(len(self.words)) if one not in held):
            if runs and runs[-1].stop == place and self.words[place][1] == self.words[place - 1][1]:
                runs[-1] = range(runs[-1].start, place + 1)
            else:
                runs.append(range(place, place + 1))
        return runs

    def is_worth_showing(self, run: range) -> bool:
        """In words that put a report right, less is enough."""
        return len(run) > (FEW if self.words[run[0]][1] else MAY_SKIP) or bool(numbers_said(self.text(run)))

    def with_small_words(self, held: set[int]) -> set[int]:
        few = [run for run in self.free(held) if len(run) <= FEW and not self.words[run[0]][1] and not says_something(self.text(run))]
        return held.union(*few)


def tidy(english: str) -> str:
    english = re.sub(r"^(on|in|at) (the )?", "", english.strip(AROUND), flags=re.IGNORECASE)
    return english[:1].upper() + english[1:]


def trade_in_english(line: PeopleLine, quote: str) -> str:
    """The name on our list, if the model left it in the other language or wrote something that nobody said."""
    given, spoken = named(line.trade_en, TRADES), named(quote, TRADES)
    known = sorted(spoken - {"People"} or spoken)
    return known[0] if len(known) == 1 and not (given and line.trade_en.isascii()) else tidy(line.trade_en)


def one_thing(work: str) -> frozenset[str]:
    words = re.findall(r"[a-z]+", work.lower().replace("masonry", "brick"))
    return frozenset(word.removesuffix("ing").removesuffix("s") for word in words) - NOTHING_NEW - SMALL_WORDS


def same_thing(work: str, other: str) -> bool:
    return one_thing(work) == one_thing(other) or bool(named(work, WORKS)) and named(work, WORKS) == named(other, WORKS)


def is_repeat(line: dict, others: list[dict]) -> bool:
    """The same work at the same place, once with its number and once without."""
    return not line["quantity"] and any(
        same_thing(line["work_en"], other["work_en"]) and line["place_en"] in ("", other["place_en"])
        and (other["quantity"] or others.index(other) < others.index(line))
        for other in others if other is not line
    )


def one_trade(name: str) -> frozenset[str]:
    return frozenset(named(name, TRADES) or {name.lower()})


def beside_its_trade(count: int, trade: str, place: range, words: Said) -> bool:
    """Of two trades in the same words, each has the number that stands next to it."""
    spoken = [words.words[one][0] for one in place]
    starts = [start for name in named(trade, TRADES) for start in TRADES[name]]
    trades = [at for at, word in enumerate(spoken) if word.startswith(tuple(starts))] if starts else []
    away = {at: min(abs(at - one) for one in trades) for at, word in enumerate(spoken) if in_digits(word).isdecimal()} if trades else {}
    here = [away[at] for at in away if in_digits(spoken[at]) == str(count)]
    return not here or min(here) == min(away.values())


def the_people(shape: DailyReportShape, words: Said) -> tuple[list[dict], dict[int, frozenset[str]]]:
    """The model sometimes puts the people among the work, with their number as the amount."""
    among_work = [PeopleLine(trade_en=line.unit_en, count=int(line.quantity), said=line.quantity_said) for line in shape.work if named(line.unit_en, TRADES)]
    kept, used, trades = [], {}, set()
    for line in [*shape.people, *among_work]:
        place, trade = words.find(line.said, used), one_trade(line.trade_en)
        count = int(number_in(words.text(place), line.count)) if place else 0
        if not count or trade in trades or not beside_its_trade(count, line.trade_en, place, words):
            continue
        quote = words.text(place)
        # The same words count two trades only if they name both.
        again = set(place) <= used.keys() and not (trade & named(quote, TRADES) and all(used[one] != trade for one in place))
        if again or another_trade(line.trade_en, quote):
            continue
        trades.add(trade)
        used |= dict.fromkeys(place, trade)
        kept.append({"trade_en": trade_in_english(line, quote), "count": count, "said": {"people": words.quote(place)}})
    return without_total(kept), used


def without_total(people: list[dict]) -> list[dict]:
    """"Eight people came, two plumbers and six helpers" are eight people and not sixteen."""
    everyone = sum(line["count"] for line in people)
    return [line for line in people if len(people) < 3 or line["count"] * 2 != everyone or one_trade(line["trade_en"]) != {"People"}]


def is_no_work(line: WorkLine, place: range, words: Said, people: dict[int, frozenset[str]], stuck: list[range]) -> bool:
    """Such as "six masons came" or "cement is low"."""
    if len(line.work_en.split()) == 1 and named(line.work_en, GOODS) and not line.quantity:
        return True
    if place in stuck or (set(place) <= {one for part in stuck for one in part} and not named(words.text(place), WORKS)):
        return True
    rest = " ".join(words.words[one][0] for one in place if one not in people)
    return bool(people.keys() & set(place)) and len(rest.split()) <= FEW and not named(rest, WORKS)


def at_its_own_work(lines: list[dict], places: list[tuple[range | None, range | None]]) -> None:
    """An amount belongs to the work that it was said with. The model sometimes gives it to the line before."""
    for at, (line, (place, amount)) in enumerate(zip(lines, places, strict=True)):
        if not place or not amount:
            continue
        away = [max(work.start - amount.stop, amount.start - work.stop, -1) if work else len(lines) + amount.stop for work, _ in places]
        nearest = lines[away.index(min(away))]
        if away[at] == min(away):
            continue
        if not nearest["quantity"]:
            nearest |= {"quantity": line["quantity"], "unit_en": line["unit_en"], "said": nearest["said"] | {"amount": line["said"]["amount"]}}
        line |= {"quantity": 0, "unit_en": "", "said": {key: quote for key, quote in line["said"].items() if key != "amount"}}


def the_work(lines: list[WorkLine], words: Said, people: dict[int, frozenset[str]], stuck: list[range], unsure: list) -> list[dict]:
    """A line whose work was not said, but its place or its amount was, stays without a name. It can put another one right."""
    kept, places, counted, used = [], [], set(people), set()
    for line in lines:
        if named(line.unit_en, TRADES) or named(line.work_en, TRADES) and not named(line.work_en, WORKS):
            continue
        place = words.find(line.said, used)
        if place and (not line.work_en or tidy(line.work_en) == tidy(line.place_en) or is_no_work(line, place, words, people, stuck) or another_name(line.work_en, words.text(place), WORKS) or not true_to(line.work_en, words.whole)):
            place = None
        where = words.find(line.place_said) if line.place_en else None
        if where and not true_to(line.place_en, words.text(where)):
            where = None
        if place and not where and floors_in(line.place_en) and true_to(line.place_en, words.text(place)):
            # The floor was not quoted well, and stands in the words about the work.
            where = place
        amount = words.find(line.quantity_said, counted) or (words.number_beside(line.quantity, place) if place else None)
        quantity = number_in(words.text(amount), line.quantity) if amount else 0
        # A number of people is no amount of work, and one amount is not told twice.
        if amount and (not quantity or set(amount) <= counted or not true_to(line.unit_en, words.whole)):
            unsure += [words.quote(amount)] if line.quantity > 0 and not quantity else []
            amount = None
        unit = line.unit_en if amount and not another_name(line.unit_en, words.text(amount), UNITS) else ""
        if place and not amount and numbers_said(words.text(place)) and not set(place) & people.keys():
            # There is a number in these words that the line does not show.
            unsure.append(words.quote(place))
        counted |= set(amount or ())
        used |= set(place or ())
        kept.append({
            "work_en": tidy(line.work_en) if place else "", "place_en": tidy(line.place_en) if where else "",
            "quantity": quantity if amount else 0, "unit_en": unit,
            "said": {key: words.quote(one) for key, one in (("work", place), ("place", where), ("amount", amount)) if one},
        })
        places.append((place, amount))
    at_its_own_work(kept, places)
    named_lines = [line for line in kept if line["work_en"]]
    return [line for line in kept if line["said"] and not (line["work_en"] and is_repeat(line, named_lines))]


def in_english_or_as_said(english: str, quote: str, whole: str) -> str:
    """The English line if it names the same things, or else the spoken words themselves. The page translates those."""
    works = named(quote, WORKS)
    fits = (
        english and true_to(english, whole) and named(quote, GOODS) <= named(english, GOODS)
        and (not works or works & named(english, WORKS)) and not another_name(english, quote, STATES)
    )
    return tidy(english) if fits else quote


def backed(shape: DailyReportShape, said: str, turn: int) -> dict:
    """The lines of one recording, with nothing in them that its words do not hold."""
    words = Said([said], turn)
    people, used = the_people(shape, words)
    urgent = words.find(shape.urgent_said)
    # What is urgent is not told a second time.
    blocked = [(line, place) for line in shape.blocked_by if (place := words.find(line.said)) and place != urgent]
    unsure = []
    work = the_work(shape.work, words, used, [place for _, place in blocked] + ([urgent] if urgent else []), unsure)
    return {
        # Only words that put a report right can leave out which work they are about.
        "work": [line for line in work if line["work_en"] or turn], "people": people, "unsure": unsure,
        "blocked_by_en": [in_english_or_as_said(line.en, words.text(place), said) for line, place in blocked],
        "blocked_said": [words.quote(place) for _, place in blocked],
        "urgent_en": in_english_or_as_said(shape.urgent_en, words.text(urgent), said) if urgent else "",
        "urgent_said": words.quote(urgent) if urgent else None,
    }


# Words around a place. A quote can hold them, and the next sentence says them in another way.
BESIDE_A_PLACE = frozenset(plain_words(letters("in on at the of में पर के की का मध्ये वर এ তে માં પર ਵਿੱਚ ਤੇ ରେ")))


def names_the_place(line: dict, new: dict, said: str) -> bool:
    """A floor can be named in other words. Two blocks differ only in the words themselves."""
    if floors_in(line["place_en"]) - floors_in(new["place_en"]):
        return true_to(line["place_en"], said)
    words, quote = Said([said]), line.get("said", {}).get("place", [0, ""])[1]
    needed = [word for word in plain_words(letters(quote)) if word not in BESIDE_A_PLACE]
    found = words.find(" ".join(needed)) if needed else None
    spoken = plain_words(letters(words.text(found))) if found else []
    return bool(found) and all(any(same(one, word) for one in spoken) for word in needed)


def is_same_matter(line: str, other: str) -> bool:
    """Whether two urgent lines are about one thing, so that the newer one counts."""
    here = GOODS | WORKS
    return bool(named(line, here) & named(other, here) or (words := one_thing(line) - WHAT_AND_WHEN) and words == one_thing(other) - WHAT_AND_WHEN)


def puts_right(new: dict, line: dict, said: str, turn: int) -> bool:
    """The same work again. Another place is a second line, unless later words name the old place too: not the third floor, the second."""
    if new["work_en"] and not same_thing(new["work_en"], line["work_en"]):
        return False
    one_place = new["place_en"] in ("", line["place_en"]) or not line["place_en"]
    if line.get("said", {}).get("work", [None])[0] == turn:
        # In one recording, two amounts are two lines.
        return one_place and (not new["quantity"] or line["quantity"] in (0, new["quantity"]))
    return one_place or names_the_place(line, new, said)


def another_number(said: str, before: float) -> float:
    """The new number, if these words name the old one and one more, or else none."""
    found = (with_parts(plain_words(letters(said))) or numbers_said(said)) - {before}
    return found.pop() if len(found) == 1 and before in numbers_said(said) else 0


def by_plain_code(record: dict, new: dict, said: str, turn: int) -> dict:
    """Finds what short words put right, such as "not three hundred bricks, two hundred". The model sometimes finds nothing there."""
    here, quote = GOODS | WORKS, [turn, said]
    if not new["people"] and not any(line["quantity"] for line in new["work"]):
        about = [line for line in record["people"] if one_trade(line["trade_en"]) & named(said, TRADES)]
        if len(about) == 1 and (count := another_number(said, about[0]["count"])):
            return new | {"unsure": [], "people": [{"trade_en": about[0]["trade_en"], "count": int(count), "said": {"people": quote}}]}
        about = [line for line in record["work"] if line["quantity"] and named(f"{line['work_en']} {line['unit_en']}", here) & named(said, here)]
        if len(about) == 1 and (quantity := another_number(said, about[0]["quantity"])):
            return new | {"unsure": [], "work": [{"work_en": about[0]["work_en"], "place_en": "", "quantity": quantity, "unit_en": "", "said": {"amount": quote}}]}
    if not new["work"]:
        floors = named(said, FLOORS)
        about = [line for line in record["work"] if line["place_en"] and floors_in(line["place_en"]) & floors]
        if len(about) == 1 and len(other := floors - floors_in(about[0]["place_en"])) == 1:
            place = tidy(f"{FLOORS[other.pop()][0]} floor")
            return new | {"unsure": [], "work": [{"work_en": about[0]["work_en"], "place_en": place, "quantity": 0, "unit_en": "", "said": {"place": quote}}]}
    return new


def joined(before: dict, new: dict, said: str, turn: int) -> dict:
    """What was said later adds to the report or puts a line of it right. All other lines stay as they were."""
    work, people = [dict(line) for line in before["work"]], [dict(line) for line in before["people"]]
    gone = list(before.get("put_right", []))

    def stands(line: dict) -> bool:
        """A place told in these words, for this work, is not corrected by them."""
        if line.get("said", {}).get("place", [None])[0] == turn:
            return True
        return any(one["work_en"] and one["place_en"] == line["place_en"] and same_thing(one["work_en"], line["work_en"]) for one in new["work"])

    def put(line: dict, given: dict, quotes: dict) -> None:
        old = line.get("said", {})
        gone.extend(old[key] for key in quotes if key in old)
        line |= given | {"said": old | quotes}

    for line in new["work"]:
        same_work = [other for other in work if puts_right(line, other, "" if stands(other) else said, turn)]
        if not line["work_en"] and line["quantity"]:
            same_work = [other for other in same_work if other["quantity"]] or same_work
        if len(same_work) == 1:
            quotes = {key: quote for key, quote in line["said"].items() if key != "work"}
            put(same_work[0], {key: line[key] for key in ("place_en", "quantity", "unit_en") if line[key]}, quotes)
        elif line["work_en"]:
            work.append(line)
    for line in new["people"]:
        other = next((other for other in people if one_trade(other["trade_en"]) == one_trade(line["trade_en"])), None)
        if other:
            put(other, {"count": line["count"]}, line["said"])
        else:
            people.append(line)
    both = {key: [*before.get(key, []), *new[key]] for key in ("blocked_by_en", "blocked_said")}
    # Another matter stays. Each has its own line, so the morning summary can tell them apart.
    urgent = before.get("urgent_lines") or ([[before["urgent_en"], before.get("urgent_said")]] if before["urgent_en"] else [])
    if new["urgent_en"]:
        gone.extend(quote for line, quote in urgent if quote and is_same_matter(line, new["urgent_en"]))
        urgent = [*(one for one in urgent if not is_same_matter(one[0], new["urgent_en"])), [new["urgent_en"], new["urgent_said"]]]
    words = ".\n".join(without_repeats([line for line, _ in urgent])) if len(urgent) > 1 else "".join(line for line, _ in urgent)
    return {"work": work, "people": people, **both, "unsure": new["unsure"], "urgent_en": words, "urgent_lines": urgent, "put_right": gone}


def in_english(record: dict) -> str:
    """Put together from the lines, so it cannot say more than they do."""
    people = ", ".join(f"{line['trade_en']}: {line['count']}" for line in record["people"])
    lines = [*work_lines(record), people, *without_repeats([*record["blocked_by_en"], record["urgent_en"]])]
    return "".join(f"{line.strip(' .')}. " for line in lines if line).strip()


def ask_again(record: dict) -> str:
    """What is worth a second look of the model, because it read over it the first time."""
    return ". ".join(record["left_out"])


def read(ask: Callable[[str], DailyReportShape], said: list[str], before: dict | None = None) -> dict:
    record = checked(ask(said[-1]), said, before)
    if again := ask_again(record):
        try:
            record = checked(ask(again), said, record, again=True)
        except SarvamUnavailable:
            pass
    return record


def checked(shape: DailyReportShape, said: list[str], before: dict | None = None, again: bool = False) -> dict:
    """The record of a report after its newest words. The summary is what was said, so it needs no check."""
    turn = len(said) - 1
    before = before or {"work": [], "people": [], "blocked_by_en": [], "urgent_en": ""}
    new = backed(shape, said[-1], turn)
    record = joined(before, new if again else by_plain_code(before, new, said[-1], turn), said[-1], turn)
    words = Said(said)

    def places(quotes: list) -> set[int]:
        return {place for quote in quotes if quote for place in words.find(quote[1], turn=quote[0]) or ()}

    behind = places([*(quote for line in [*record["work"], *record["people"]] for quote in line.get("said", {}).values()), *record["blocked_said"], *(quote for _, quote in record["urgent_lines"])])
    held = words.with_small_words(behind) if behind else behind
    # Words that were put right later are not read back again, and nobody has to say them again.
    old = places(record["put_right"]) - behind
    unsure = places(record["unsure"])
    told = words.free({place for run in words.free(held - old) for place in run})
    return record | {
        "summary": words.whole, "summary_en": in_english(record),
        "told": ", ".join(words.text(run) for run in told) or words.whole,
        "left_out": [words.text(run) for run in words.free((held | old) - unsure) if words.is_worth_showing(run) or unsure & set(run)],
    }
