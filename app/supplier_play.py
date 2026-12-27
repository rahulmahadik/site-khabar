"""What helps a visitor of the demo to play a supplier whose language they do not read: ready answers, and what every line means."""

from collections.abc import Callable
from datetime import date, timedelta
from typing import NamedTuple

from app import rules
from app.languages import say_date
from app.models import SupplierCall, SupplyAsk
from app.reading import Reader
from app.same_line import in_other_words
from app.supplier_talk import CHARGE, CONDITION, DAY, PRICE, RIGHT, STOCK, SupplierShape, line
from app.topics import SITE_WORDS

# How far ahead a day can be named.
A_YEAR = 370


class ReadyAnswer(NamedTuple):
    says: str
    reads: SupplierShape


def yes_or_no(kind: str, language: str) -> str:
    return SITE_WORDS[kind][language][0]


def ready_answers(call: SupplierCall, today: date) -> list[ReadyAnswer]:
    """In the words that the agent itself has for them in this language."""
    if call.step in (STOCK, RIGHT):
        field = "has_it" if call.step == STOCK else "right"
        return [ReadyAnswer(yes_or_no(kind, call.language), SupplierShape(**{field: kind})) for kind in ("yes", "no")]
    given = {
        PRICE: [("price_one", {"amount": 390}, {"price_rupees": 390, "price_for": "one"}), ("price_all", {"amount": 20000}, {"price_rupees": 20000, "price_for": "all"})],
        DAY: [("comes", {"day": say_date(call.language, today + timedelta(days))}, {"in_days": days}) for days in (1, 2)],
        CHARGE: [("free", {}, {"charge": "free"}), ("costs", {"amount": 500}, {"charge": "extra", "charge_rupees": 500})],
    }
    return [ReadyAnswer(line(call.language, key, **values), SupplierShape(**reads)) for key, values, reads in given.get(call.step, [])]


def with_a_capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def meaning_of(call: SupplierCall, answer: ReadyAnswer, wanted: str) -> str:
    """What a ready answer means. Nothing for who reads the language anyway."""
    if call.language == wanted:
        return ""
    kind = next((kind for kind in ("yes", "no") if answer.says == yes_or_no(kind, call.language)), "")
    return with_a_capital(yes_or_no(kind, wanted) if kind else in_the_other_language(call, answer.says, wanted))


def in_the_other_language(call: SupplierCall, said: str, wanted: str, known: Callable[[str], str] = str) -> str:
    """A line or a ready answer of this call, or nothing if it is not one of ours. `known` gives what only this request can tell."""
    first_day = call.created_at.date() - timedelta(1)

    def fill(value: str) -> str:
        if (told := known(value)) != value or value.isdecimal():
            return told
        if day := next((day for days in range(A_YEAR) if say_date(call.language, day := first_day + timedelta(days)) == value), None):
            return say_date(wanted, day)
        return ", ".join(in_other_words(part, call.language, wanted, fill, supplier=True) or part for part in value.split(", "))

    return in_other_words(said, call.language, wanted, fill, supplier=True)


def meanings(reader: Reader, ask: SupplyAsk, call: SupplierCall) -> dict[str, str]:
    """What was said, in the language of the reader. A line whose meaning is not known is left out."""
    wanted = reader.language
    if call.language == wanted:
        return {}
    what = reader.line(rules.with_quantity(ask.item, ask.quantity)).first
    if ask.needed_on:
        what = f"{what}, {say_date(wanted, ask.needed_on)}"
    condition = call.heard.get(CONDITION, {}).get("said", "")

    def known(value: str) -> str:
        if value == condition.rstrip(" .।?"):
            return reader.read(condition, spoken=call.language).first if condition else ""
        if not value.startswith(call.what):
            return value
        rest = value.removeprefix(call.what).removeprefix(", ")
        return f"{what}, {facts_in(call, rest, wanted)}" if rest else what

    def meaning(said: str, who: str) -> str:
        if found := in_the_other_language(call, said, wanted, known):
            return with_a_capital(found)
        read = reader.read(said, spoken=call.language) if who == "supplier" else None
        return read.first if read and read.original else ""

    return {one["text"]: meaning(one["text"], one["who"]) for one in call.talk}


def facts_in(call: SupplierCall, facts: str, wanted: str) -> str:
    return ", ".join(in_the_other_language(call, part, wanted) or part for part in facts.split(", "))
