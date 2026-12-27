"""Sums as people say them. Plain code has to know them, or a right sum is thrown away."""

import pytest

from app.amounts import amounts, has_a_half
from app.sarvam import plain_schema
from app.supplier_talk import SupplierShape
from app.topics import SHAPES


@pytest.mark.parametrize(
    ("words", "number"),
    [
        ("चार सौ दस रुपये", 410), ("नौ हज़ार पाँच सौ", 9500), ("चारशे वीस", 420), ("नऊ हजार चारशे पन्नास", 9450), ("চারশো টাকা", 400),
        ("নয়শো", 900), ("ଚାରିଶହ ଟଙ୍କା", 400), ("நானூற்று இருபது", 420), ("மூவாயிரம் ரூபாய்", 3000), ("మూడు వందల తొంభై", 390),
        ("నాలుగొందలు", 400), ("ನಾನೂರ ಇಪ್ಪತ್ತು", 420), ("ਚਾਰ ਸੌ ਰੁਪਏ", 400), ("પાંચસો", 500), ("നാനൂറ്റി മുപ്പത്", 430),
        ("four hundred ten", 410), ("one hundred and fifty", 150), ("Two hundred and fifty", 250), ("₹21,000", 21000), ("३९०", 390),
        ("four hundred and eighty", 480), ("sixteen hundred", 1600), ("सोलह सौ रुपये", 1600), ("चार सौ सोलह", 416), ("उन्नीस हज़ार", 19000),
    ],
)
def test_a_sum_in_words(words, number):
    assert amounts(words) == {number}


def test_two_sums_stay_two():
    assert amounts("বস্তা চারশো টাকা, গাড়ি ছয়শো") == {400, 600}
    assert amounts("एक हज़ार, फिर दो हज़ार") >= {1000}
    assert amounts("between one hundred and two hundred") == {100, 200}
    assert amounts("Bricks one hundred, and two masons") == {100, 2}


def test_a_half_is_known_as_one():
    assert has_a_half("साढ़े तीन सौ") and has_a_half("আড়াই হাজার") and not has_a_half("तीन सौ")


@pytest.mark.parametrize("shape", [SupplierShape, *SHAPES.values()])
def test_the_model_is_asked_for_every_field(shape):
    def look(node):
        if isinstance(node, dict):
            if isinstance(node.get("properties"), dict):
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                look(value)
        for value in node if isinstance(node, list) else []:
            look(value)

    look(plain_schema(shape))
