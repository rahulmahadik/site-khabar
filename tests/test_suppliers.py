"""Asking suppliers. Every supplier here is a sample, and nobody is ever called."""

import json
import re
import tomllib
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlmodel import select

from app import supplier_talk, suppliers
from app.languages import LANGUAGES
from app.missing import has_run_out
from app.models import Answer, Challan, Change, Report, StockItem, Supplier, SupplierCall, SupplyAsk
from app.sample_site import fill
from evals.suppliers import is_right
from tests.conftest import FRIDAY
from tests.test_hindi import left_in_english, words_of_people

EVALS = Path(__file__).resolve().parents[1] / "evals"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table).order_by(table.id)).all()


@pytest.fixture
def demo(client):
    client.app.state.demo = True
    return client


@pytest.fixture
def need(db):
    """Fifty bags of cement for tomorrow, asked for by Ramesh."""
    report = Report(
        draft_id="cement", worker_id=1, topic="material", routed_to="manager", said="कल तक 50 बोरी सीमेंट चाहिए", summary="कल तक 50 बोरी सीमेंट चाहिए",
        item="Cement", quantity="50 bags", spoken="सीमेंट, 50 बोरी", needed_on=date(2026, 12, 26),
    )
    db.add(report)
    db.commit()
    return report


@pytest.fixture
def add(db):
    def one(name="Sample Traders", language="hi-IN", **more):
        supplier = Supplier(**{"name": name, "phone": "+910000100071", "language": language, "agreed_to_calls": True} | more)
        db.add(supplier)
        db.commit()
        return supplier

    return one


@pytest.fixture
def three(add):
    return [add(), add("Sample Cement Depot", "mr-IN"), add("Example Building Supplies")]


@pytest.fixture
def ask(demo, need):
    def use(*chosen):
        return demo.post(f"/suppliers/ask/{need.id}", data={"supplier": [one.id for one in chosen]})

    return use


@pytest.fixture
def play(demo, sarvam, ask, add, db):
    """A visitor plays the supplier. The model's reading of the words is given with them."""
    ask(add("Visitor Stores"))
    call = rows(db, SupplierCall)[0]

    def use(words="", call_id=call.id, act="say", **reads):
        if reads:
            sarvam.records = [reads]
        demo.post(f"/suppliers/calls/{call_id}/play", data={"act": act, "words": words})
        db.expire_all()
        return db.get(SupplierCall, call_id)

    use(act="pick_up")
    return use


def test_the_whole_way(demo, need, three, ask, db):
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "Whom should the agent ask?" in page and "Cement, 50 bags, needed 26 Dec" in page
    ask(*three)
    third, second, first = rows(db, SupplierCall)
    assert (first.status, second.status, third.status) == ("answered", "answered", "no_answer")
    assert first.confirmed and "ऑटोमैटिक कॉल" in first.talk[0]["text"]
    page = demo.get(f"/suppliers/ask/{need.id}").text
    for shown in ("₹390 each", "₹500", "₹20,000", "26 Dec", "₹19,000", "Answered, with a condition", "No answer", "390 rupees a bag, but send an advance", "Pick nobody"):
        assert shown in page, shown
    assert (page.count("Pick this one"), page.count("Pick anyway")) == (1, 1)
    # Needed on the 26th. One brings it that day, the other a day later, and that stands on the card and in the box before the order.
    cards = {name: page.split(f'aria-label="{name}"')[1].split("</article>")[0] for name in ("Sample Traders", "Sample Cement Depot")}
    assert ["Later than needed" in one for one in cards.values()] == [False, True]
    boxes = [demo.get(f"/suppliers/ask/{need.id}?pick={one.id}").text.split('id="confirm"')[1].split("</section>")[0] for one in (first, second)]
    assert ["Later than needed" in one for one in boxes] == [False, True] and "27 Dec" in boxes[1]
    confirm = demo.get(f"/suppliers/ask/{need.id}?pick={first.id}").text.split('id="confirm"')[1].split("</section>")[0]
    for shown in ("Order from Sample Traders?", "Wants an advance first", "send an advance and I will confirm it", "The agent does not promise or pay this"):
        assert shown in confirm, shown
    assert rows(db, Report)[0].status == "open"

    demo.post(f"/suppliers/asks/{first.ask_id}/order", data={"call_id": first.id})
    [asked], report = rows(db, SupplyAsk), rows(db, Report)[0]
    assert (asked.state, report.status, asked.picked) == ("ordered", "approved", first.id)
    call = rows(db, SupplierCall)[-1]
    assert (call.kind, call.status) == ("order", "ordered")
    assert "पर एडवांस भेज दो तो पक्का कर दूँ। मैं कोई वादा या पेमेंट नहीं कर सकती" in call.talk[0]["text"]
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert ">Ordered<" in page and "The agent has not promised or paid it" in page
    [told] = rows(db, Answer)
    assert told.spoken == "सीमेंट, 50 बोरी का ऑर्डर हो गया है। 26 दिसंबर को आना चाहिए।"
    log = [one.what for one in rows(db, Change)]
    assert "Asked the sample suppliers Example Building Supplies, Sample Cement Depot, Sample Traders about Cement, 50 bags, needed 26 Dec" in log
    assert "Ordered Cement, 50 bags, needed 26 Dec from Sample Traders" in log


def test_the_line_never_gives_way(three, ask, db):
    ask(three[0])
    [call] = rows(db, SupplierCall)
    said = [one["text"] for one in call.talk]
    assert said[4].startswith(supplier_talk.line("hi-IN", "manager_decides"))
    assert "अभी ऑर्डर नहीं" in said[-1]


def test_nobody_is_picked(demo, need, three, ask, db):
    ask(three[0])
    [asked] = rows(db, SupplyAsk)
    demo.post(f"/suppliers/asks/{asked.id}/nobody")
    assert rows(db, SupplyAsk)[0].state == "closed" and rows(db, Report)[0].status == "open"
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "Nobody was picked the last time" in page
    call = rows(db, SupplierCall)[0]
    demo.post(f"/suppliers/asks/{asked.id}/order", data={"call_id": call.id})
    assert rows(db, SupplyAsk)[0].state == "closed" and len(rows(db, SupplierCall)) == 1
    ask(three[0])
    assert len(rows(db, SupplyAsk)) == 2


def test_where_nobody_answered_the_button_leads_on(demo, need, three, ask, db):
    ask(three[2])
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "No answer" in page and "Ask someone else" in page and "Pick nobody" not in page
    need = db.get(Report, need.id)
    need.quantity = "20 bags"
    db.add(need)
    db.commit()
    # The line about the change names the button.
    assert demo.get(f"/suppliers/ask/{need.id}").text.count("Pick nobody") == 2
    [asked] = rows(db, SupplyAsk)
    demo.post(f"/suppliers/asks/{asked.id}/nobody")
    assert "Whom should the agent ask?" in demo.get(f"/suppliers/ask/{need.id}").text


def test_the_second_press_does_nothing(demo, three, ask, db):
    ask(three[0])
    ask(three[0])
    [asked], [call] = rows(db, SupplyAsk), rows(db, SupplierCall)
    for _ in range(2):
        demo.post(f"/suppliers/asks/{asked.id}/order", data={"call_id": call.id})
    assert [one.kind for one in rows(db, SupplierCall)] == ["ask", "order"] and len(rows(db, Answer)) == 1


def test_no_stock_and_no_answer_cannot_be_picked(demo, three, ask, db):
    ask(*three[1:])
    [depot] = [call for call in rows(db, SupplierCall) if call.status == "answered"]
    demo.post(f"/suppliers/calls/{depot.id}/play", data={"act": "again"})
    demo.post(f"/suppliers/calls/{depot.id}/play", data={"act": "pick_up"})
    demo.post(f"/suppliers/calls/{depot.id}/play", data={"words": "नाही"})
    assert sorted(call.status for call in rows(db, SupplierCall)) == ["no_answer", "no_stock"]
    for call in rows(db, SupplierCall):
        assert demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id}).status_code == 409
    assert rows(db, SupplyAsk)[0].state == "asking"


def test_one_who_was_not_reached_is_played_again(demo, three, ask, db):
    ask(three[2])
    [call] = rows(db, SupplierCall)
    demo.post(f"/suppliers/calls/{call.id}/play", data={"act": "again"})
    assert rows(db, SupplierCall)[0].status == "waiting"
    assert "Pick up" in demo.get(f"/suppliers/calls/{call.id}/play").text


# What suppliers say


def test_an_unclear_price_is_asked_once_more_and_then_shown_as_unclear(demo, need, play):
    play("हाँ")
    call = play("300 से 400 के बीच", vague=True, price_rupees=300, price_for="one")
    assert call.step == "price" and "समझ नहीं आया" in call.talk[-1]["text"]
    call = play("देखना पड़ेगा", vague=True)
    assert call.step == "day" and call.heard["price"]["unclear"]
    play("कल", day="tomorrow")
    call = play("नहीं")
    assert call.heard["charge"]["paise"] == 0 and "रुपये" not in call.talk[-1]["text"]
    assert play("हाँ").status == "answered"
    assert "Not clear" in demo.get(f"/suppliers/ask/{need.id}").text


def test_two_answers_in_one_breath_are_not_asked_again(play):
    call = play("है, 400 रुपये बोरी, गाड़ी फ्री", has_it="yes", price_rupees=400, price_for="one", charge="free")
    assert call.step == "day" and call.heard["price"]["paise"] == 40000


def test_a_sum_nobody_said_is_not_taken(play):
    play("हाँ")
    assert "price" not in play("महँगा है अभी", price_rupees=450, price_for="one").heard


@pytest.mark.parametrize(
    ("rupees", "said", "paise"),
    [
        (200_000, "पूरे का 2 लाख रुपये", 20_000_000), (1_250_000, "पूरे का 12,50,000 रुपये", 125_000_000), (120_000, "पूरे का 1 लाख 20 हज़ार", 12_000_000),
        (300_000, "for all 3 lakh", 30_000_000), (300_000, "पूरे का 2 लाख रुपये", None), (450, "पूरे का 2 लाख रुपये", None),
        (150_000, "1.5 lakh for all", 15_000_000), (200_000, "ಒಟ್ಟು 2 ಲಕ್ಷ", 20_000_000), (100_000, "पूरे का एक लाख", 10_000_000),
        (150_000, "पूरे का 1 लाख 20 हज़ार", None), (150_000, "सिर्फ़ एक दिन लगेगा, पूरे का 50 हज़ार", None),
        (250_000, "இரண்டு லட்சத்து ஐம்பதாயிரம்", 25_000_000), (200_000, "ଦୁଇ ଲାଖ", 20_000_000),
    ],
)
def test_a_price_in_lakh_is_understood(rupees, said, paise):
    assert supplier_talk.rupees_said(rupees, said) == paise


def test_a_part_has_no_sum_for_the_whole(demo, need, play):
    play("थोड़ा है, 390 रुपये बोरी, कल, गाड़ी फ्री", has_it="some", price_rupees=390, price_for="one", day="tomorrow", charge="free")
    call = play("हाँ")
    page = demo.get(f"/suppliers/ask/{need.id}?pick={call.id}").text
    assert "Only a part" in page and "Together, worked out here" not in page


@pytest.mark.parametrize(("quantity", "paise"), [("50 bags", 1_950_000), ("1 box", 39_000), ("50", 1_950_000), ("50 sheets", 1_950_000), ("50 cement bags", 1_950_000), ("12 rods", None), ("2 truck bricks", None), ("50 kg bags", None), ("2 tonnes", None), ("3 trucks", None), ("", None)])
def test_a_price_each_is_only_worked_out_for_what_is_counted(quantity, paise):
    asked = SupplyAsk(report_id=1, item="Steel", quantity=quantity, asked_by="")
    heard = {"stock": {"is": "yes"}, "price": {"paise": 39_000, "for": "one"}, "charge": {"paise": 0}}
    assert suppliers.whole_sum(asked, SupplierCall(ask_id=1, supplier_id=1, language="hi-IN", what="", heard=heard)) == paise
    heard["price"]["for"] = "all"
    assert suppliers.whole_sum(asked, SupplierCall(ask_id=1, supplier_id=1, language="hi-IN", what="", heard=heard)) == 39_000


def test_what_was_asked_decides_what_a_sum_is_for(play):
    play("है, 400 रुपये बोरी, कल", has_it="yes", price_rupees=400, price_for="one", day="tomorrow")
    call = play("500 रुपये लगेंगे", has_it="no", price_rupees=500, price_for="all")
    assert (call.step, call.heard["price"]["paise"], call.heard["charge"]["paise"]) == ("right", 40000, 50000)


@pytest.mark.parametrize("more", [{"charge": "extra", "charge_rupees": 300}, {"charge": "extra"}, {}])
def test_a_sum_for_the_truck_never_becomes_the_price(demo, need, play, more):
    play("है, 385 रुपये बोरी, कल", has_it="yes", price_rupees=385, price_for="one", day="tomorrow")
    said = "हाँ, गाड़ी का 300 रुपये अलग"
    call = play(said, price_rupees=300, price_for="one", **more)
    assert (call.step, call.heard["price"]["paise"], call.heard["charge"]["paise"]) == ("right", 38500, 30000)
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "₹385 each" in page and "₹300 each" not in page and said in page


FULL_ANSWER = {"has_it": "yes", "price_rupees": 385, "price_for": "one", "day": "tomorrow"}
TRUCK = {"charge": "extra", "charge_rupees": 500}


@pytest.mark.parametrize("price_for", ["one", "not_said"])
def test_a_new_price_beside_the_answer_about_delivery_is_read_back(demo, need, play, price_for):
    play("है, 385 रुपये बोरी, कल", **FULL_ANSWER)
    call = play("गाड़ी फ्री, पर बोरी 400 की", price_rupees=400, price_for=price_for, charge="free")
    assert (call.step, call.heard["price"]["paise"], call.heard["charge"]["paise"]) == ("right", 40000, 0)
    assert "400" in call.talk[-1]["text"] and "385" not in call.talk[-1]["text"]
    call = play("हाँ")
    box = demo.get(f"/suppliers/ask/{need.id}?pick={call.id}").text.partition('id="confirm"')[2].partition("</section>")[0]
    assert "₹400 each" in box and "₹20,000" in box


@pytest.mark.parametrize(("said", "charge"), [("गाड़ी फ्री, बोरी 400 की", {"charge": "free"}), ("बोरी 400 की पड़ेगी", {})])
def test_a_price_that_was_not_clear_can_still_be_given(play, said, charge):
    play("हाँ")
    for _ in range(2):
        play("देखना पड़ेगा", vague=True)
    play("कल", day="tomorrow")
    call = play(said, price_rupees=400, price_for="one", **charge)
    assert call.heard["price"]["paise"] == 40000 and call.heard.get("charge", {}).get("paise", 0) == 0


def test_the_read_back_keeps_price_and_truck_apart(play):
    play("है, 385 रुपये बोरी, कल, गाड़ी फ्री", **FULL_ANSWER, charge="free")
    call = play("नहीं, गाड़ी का 300 अलग", right="no", price_rupees=300, price_for="one", charge="extra")
    assert (call.heard["price"]["paise"], call.heard["charge"]["paise"]) == (38500, 30000)


def test_a_no_with_a_correction_is_no_empty_stock(play):
    play("है, 385 रुपये बोरी, कल, गाड़ी फ्री", **FULL_ANSWER, charge="free")
    call = play("नहीं, गाड़ी का 300 अलग", has_it="no", right="no", charge="extra", charge_rupees=300)
    assert (call.step, call.heard["stock"]["is"], call.heard["charge"]["paise"]) == ("right", "yes", 30000)
    assert play("नहीं, माल ख़त्म हो गया", has_it="no", right="no").status == "no_stock"


NO_CHARGE = [
    "पहुँचाने का कोई ख़र्च नहीं", "No delivery charge", "पोहोचवायचा खर्च नाही", "டெலிவரி சார்ஜ் இல்லை", "We don't charge for delivery",
    "डिलिव्हरी चार्ज नाही", "गाड़ी का किराया नहीं लगेगा", "ডেলিভারি চার্জ লাগবে না", "రవాణా ఖర్చు లేదు", "ಸಾಗಣೆ ವೆಚ್ಚ ಇಲ್ಲ",
]


@pytest.mark.parametrize("right", ["yes", "no", "not_said"])
@pytest.mark.parametrize("said", NO_CHARGE)
def test_no_charge_for_the_delivery_does_not_say_that_nothing_is_there(demo, play, db, said, right):
    play("है, 385 रुपये बोरी, कल, गाड़ी फ्री", **FULL_ANSWER, charge="free")
    call = play(said, has_it="no", right=right, charge="free")
    assert (call.status, call.step, call.heard["stock"]["is"], call.heard["charge"]["paise"]) == ("calling", "right", "yes", 0)
    call = play("हाँ")
    assert call.confirmed
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    # A plain "no" to the order is still a no to the order.
    if right == "no":
        assert play(said, call_id=order.id, has_it="no", right=right, charge="free").status == "changed"
        return
    assert play(said, call_id=order.id, has_it="no", right=right, charge="free").status == "calling"
    assert play("हाँ", call_id=order.id).status == "ordered"


@pytest.mark.parametrize("said", [
    "सीमेंट ख़त्म हो गया, पहुँचाने का ख़र्च नहीं था", "Out of stock now, delivery was free", "माल नहीं है, पहुँचाने का ख़र्च भी नहीं",
    "We have none left, delivery was free", "We have none, no delivery charge", "I can't give it now, delivery was free",
    "It is not available now, delivery was free", "नहीं, अब मेरे पास नहीं है, गाड़ी फ्री थी", "अभी नहीं है, गाड़ी फ्री है", "नहीं है, गाड़ी फ्री है",
    "कुछ नहीं है डिलीवरी चार्ज भी नहीं", "आता शिल्लक नाही, गाडी फ्री होती", "இப்போது இல்லை, டெலிவரி இலவசம்",
])
def test_none_left_beside_a_free_delivery_stays_a_no(play, said):
    play("है, 385 रुपये बोरी, कल, गाड़ी फ्री", **FULL_ANSWER, charge="free")
    assert play(said, has_it="no", right="no", charge="free").status == "no_stock"


@pytest.mark.parametrize(("said", "more"), [
    ("नहीं, आज माल ख़त्म हो गया", {"day": "today"}), ("नहीं, कल माल नहीं है", {"day": "tomorrow"}), ("नहीं, 385 वाला माल ख़त्म हो गया", {"price_rupees": 385, "price_for": "one"}),
])
def test_what_has_run_out_is_heard_at_the_read_back(play, said, more):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    assert play(said, has_it="no", right="no", **more).status == "no_stock"


@pytest.mark.parametrize(("said", "more"), [
    ("हाँ, 385 और गाड़ी का 500", {"price_rupees": 385, "price_for": "one", **TRUCK}), ("हाँ, गाड़ी का 500 सही है", {"price_rupees": 500}),
    ("हाँ, कुल 19750", {"price_rupees": 19750}), ("हाँ, कुल 19750", {"price_rupees": 19750, "price_for": "all"}), ("हाँ, 50 बोरी का 19250 और गाड़ी", {"price_rupees": 19250}),
    ("हाँ, 50 बोरी कल भेज दूँगा", {"day": "tomorrow"}),
])
def test_a_yes_can_repeat_every_sum_that_is_known(demo, play, db, said, more):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play(said, right="yes", **more)
    assert call.confirmed and (call.heard["price"]["paise"], call.heard["price"]["for"], call.heard["charge"]["paise"]) == (38500, "one", 50000)
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    assert play(said, call_id=order.id, right="yes", **more).status == "ordered"


def test_nothing_is_ordered_when_it_has_run_out(demo, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    assert play("कल माल नहीं है", call_id=order.id, has_it="no", day="tomorrow").status == "changed"


GONE = ["अरे रुको, सीमेंट तो ख़त्म हो गया, अभी नहीं है", "माल ख़त्म हो गया", "सिमेंट संपलं", "Sorry, the cement is finished", "Wait, we have run out of cement", "सीमेंट नहीं बचा", "स्टॉक खाली है", "The cement is out of stock", "అయ్యో, సిమెంట్ అయిపోయింది", "সিমেন্ট শেষ হয়ে গেছে"]


@pytest.mark.parametrize("said", GONE)
@pytest.mark.parametrize("before", [{}, {"price_rupees": 385, "price_for": "one"}, {"price_rupees": 385, "price_for": "one", "day": "tomorrow"}])
def test_it_can_run_out_at_any_question(play, said, before):
    play("है, 385 रुपये बोरी, कल", has_it="yes", **before)
    assert has_run_out(said, "सीमेंट, 50 बोरी") and play(said, has_it="no").status == "no_stock"


@pytest.mark.parametrize("said", [
    "सीमेंट ख़त्म हो गया क्या?", "अगर माल ख़त्म हो गया तो बताऊँगा", "रेत ख़त्म हो गई", "जल्दी लो, माल ख़त्म हो जाएगा", "काम ख़त्म हो गया", "सीमेंट की कमी नहीं है",
    "सीमेंट ख़त्म हो गया था, अब आ गया", "It has not run out", "सीमेंट का अलग चार्ज नहीं है", "सीमेंट ख़त्म है, कल आएगा",
    "सीमेंट का पुराना रेट खत्म हो गया, अब 400 है", "माल अभी यहाँ नहीं है, गोदाम में है", "సరే, అయిపోయింది", "சரி, முடிஞ்சிடுச்சு", "सिमेंट संपलं नाही, पाठवतो", "Yes, the cement loading is finished",
    "સિમેન્ટ ખલાસ થઈ ગયો નથી", "सीमेंट खत्म हो गया ऐसा नहीं है", "cement never ran out here", "सीमेंट की लोडिंग खत्म हो गई", "दूसरों का माल खत्म हो गया, मेरे पास है", "सीमेंट आज नहीं है, परसों दे दूँगा",
])
def test_what_only_sounds_like_run_out_does_not_end_the_call(play, said):
    play("है", has_it="yes")
    assert not has_run_out(said, "सीमेंट, 50 बोरी") and play(said, has_it="no").status == "calling"


@pytest.mark.parametrize(("said", "has_it"), [("पुराना माल खत्म हो गया, नया 400 का है", "not_said"), ("सीमेंट आज नहीं है, परसों दे दूँगा", "no"), ("We have no cement", "no")])
def test_what_may_mean_none_left_is_asked(play, said, has_it):
    play("है, कल", has_it="yes", day="tomorrow")
    call = play(said, has_it=has_it, vague=True)
    assert (call.status, call.step, "stock" in call.heard) == ("calling", "stock", False)
    call = play("हाँ")
    assert (call.step, call.heard["stock"]["is"], "day" in call.heard) == ("price", "yes", True)


@pytest.mark.parametrize("said", [
    "हाँ, पर माल ख़त्म हो गया", "हाँ ठीक है, पर माल नहीं है", "हाँ, पर सीमेंट खत्म हो गया है अब कुछ नहीं है", "Yes, but the cement is sold out and not available",
    "हाँ, लेकिन सीमेंट नहीं है अभी", "Yes, but out of stock", "हाँ, सीमेंट खत्म है, कल आएगा", "हाँ, पर सीमेंट खत्म है, गाड़ी आ गई",
])
def test_a_yes_beside_run_out_is_asked_again_before_anything_is_ordered(demo, play, db, said):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    assert play(said, call_id=order.id, right="yes").status == "calling"
    assert play("हाँ", call_id=order.id).status == "ordered"


TAXES = {
    "on_top": [
        "450 plus GST", "haan sahi hai, but GST 18 percent extra lagega", "450 रुपये, जीएसटी अलग", "450 + G.S.T.", "450, ஜிஎஸ்டி தனி", "450 and tax on top", "450, జీఎస్టీ అదనం", "450, ಜಿಎಸ್‌ಟಿ ಬೇರೆ",
        "450, ജിഎസ്ടി വേറെ", "गाड़ी फ्री, जीएसटी अलग", "GST not included", "जीएसटी शामिल नहीं है", "450 plus GST now", "450 without GST", "बिना जीएसटी के 450", "GST isn't included", "जीएसटी इसमें नहीं है",
        "पक्का बिल चाहिए तो जीएसटी अलग", "₹450 (GST extra)", "GST@18%", "जी.एस.टी. अलग", "18% कर अलग", "450, GST नहीं जोड़ा है", "450 excluding GST", "GST अलग से जोड़ लेना",
    ],
    "open": ["₹450 और 18% जीएसटी", "GST 18 percent", "GST bill, 18% extra", "450, GST जोड़ना पड़ेगा", "450, GST जोड़ लेना", "450, उसमें GST जोड़ दो"],
    "": [
        "450 with GST included", "come by taxi", "जीएसटी मिलाकर 450", "GST bill भी मिलेगा", "450 रुपये", "No GST", "जीएसटी नहीं लगेगा", "450 ரூபாய், வரும் திங்கள்", "450 with GST", "जीएसटी के साथ 450", "जीएसटी जोड़कर 450",
        "जीएसटी लगाकर 450", "GST अंदर ही है", "tax free", "GST isn't extra", "जीएसटी शामिल है कुछ अलग नहीं", "GST included no extra", "जीएसटीसह 450", "जीएसटी सोबत 450", "জিএসটি সমেত", "ਜੀਐਸਟੀ ਨਾਲ 450", "ஜிஎஸ்டியுடன் 450",
        "ஜிஎஸ்டி கிடையாது", "జీఎస్టీతో 450", "ജിഎസ്ടി അടക്കം 450", "ଜିଏସଟି ସହ", "माल भेज कर अलग से बताऊँगा",
    ],
}


@pytest.mark.parametrize(("said", "kind"), [(said, kind) for kind, ones in TAXES.items() for said in ones])
def test_what_a_tax_means_for_the_price(said, kind):
    assert supplier_talk.tax_in(said) == kind


def order_after(demo, play, db, *answers):
    """The order call has begun."""
    for said, more in answers:
        call = play(said, **more)
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    return call.id, order.id


FULL_WITH_TAX = ("है, 385 रुपये बोरी, कल, गाड़ी 500, जीएसटी अलग", FULL_ANSWER | TRUCK)


@pytest.mark.parametrize("condition", ["none", "other"])
def test_a_yes_that_repeats_the_known_tax_orders(demo, play, db, condition):
    _, order = order_after(demo, play, db, FULL_WITH_TAX, ("हाँ", {}))
    assert play("हाँ ठीक है, GST अलग से", call_id=order, right="yes", condition=condition).status == "ordered"


@pytest.mark.parametrize("condition", ["none", "other"])
@pytest.mark.parametrize("said", ["हाँ, GST अलग, पर पूरा पैसा पहले कैश में", "Yes, GST extra, but you must unload it yourself", "होय, जीएसटी वेगळा, पण रोख", "சரி, ஜிஎஸ்டி தனி, ஆனால் பணம் முதலில்"])
def test_a_new_condition_beside_the_known_tax_is_not_lost(demo, play, db, said, condition):
    _, order = order_after(demo, play, db, FULL_WITH_TAX, ("हाँ", {}))
    call = play(said, call_id=order, right="yes", condition=condition)
    assert call.status == "calling" and said in call.heard["condition"]["said"] and "गाड़ी 500, जीएसटी अलग" in call.heard["condition"]["said"]
    assert play(said, call_id=order, right="yes", condition=condition).status == "ordered"


@pytest.mark.parametrize("said", ["हाँ, बस एक बात, गेट खुला रखना", "Yes, just one thing, keep the gate open", "हाँ, बस 2 ट्रक में आएगा", "Yes, just 2 trucks", "हाँ, बस एक फोन कर देना", "हाँ, 385 only"])
def test_a_small_word_beside_a_yes_does_not_stop_the_order(demo, play, db, said):
    _, order = order_after(demo, play, db, ("है, 385 रुपये बोरी, कल, गाड़ी 500", FULL_ANSWER | TRUCK), ("हाँ", {}))
    assert play(said, call_id=order, right="yes").status == "ordered"


def test_the_newest_condition_is_never_cut_off(demo, play, db):
    long = "जीएसटी अलग, " + "है, 385 रुपये बोरी, कल, गाड़ी 500, " * 7
    _, order = order_after(demo, play, db, (long, FULL_ANSWER | TRUCK), ("हाँ", {}))
    said = "हाँ, GST अलग, पर पूरा पैसा पहले कैश में"
    call = play(said, call_id=order, right="yes")
    assert call.status == "calling" and call.heard["condition"]["said"].endswith(said) and said in call.talk[-1]["text"]


def test_a_late_tap_in_a_finished_order_call_changes_nothing(demo, play, db):
    first, order = order_after(demo, play, db, ("है, 385 रुपये बोरी, कल, गाड़ी 500", FULL_ANSWER | TRUCK), ("हाँ", {}))
    play("अब 400 की बोरी है", call_id=order, right="no", price_rupees=400, price_for="one")
    call = db.get(SupplierCall, first)
    other = SupplierCall(ask_id=call.ask_id, supplier_id=call.supplier_id, language="hi-IN", what=call.what, status="answered", step="over", heard=call.heard | {"price": {"paise": 37000, "for": "one"}})
    db.add(other)
    db.commit()
    number = other.id
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": number})
    play("अब 400 की बोरी है", call_id=order, right="no", price_rupees=400, price_for="one")
    assert db.get(SupplierCall, number).heard["price"]["paise"] == 37000 and db.get(SupplyAsk, call.ask_id).state == "ordering"


def test_the_percent_of_a_tax_is_never_the_truck(play):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    assert play("GST 18% extra", condition="other", charge="extra", charge_rupees=18).heard["charge"]["paise"] == 50000


def test_every_condition_keeps_its_words(play):
    play(FULL_WITH_TAX[0], **FULL_WITH_TAX[1])
    play("पहले एडवांस", condition="advance")
    said = play("एडवांस ज़रूरी है", condition="advance").heard["condition"]
    assert said["tax"] == "on_top" and all(one in said["said"] for one in ("जीएसटी अलग", "पहले एडवांस", "एडवांस ज़रूरी"))


def test_a_tax_on_top_stands_at_the_sum_and_is_not_the_cheapest(demo, need, play, db):
    call = play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ, पर 18 percent GST अलग", right="yes", charge="extra", charge_rupees=18)
    assert (call.heard["condition"]["is"], call.heard["charge"]["paise"], call.status) == ("tax", 50000, "answered")
    page = demo.get(f"/suppliers/ask/{need.id}?pick={call.id}").text
    assert page.count("Together, without the tax") == 2 and "GST or tax comes on top" in page
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    assert "18 percent GST" in play(act="pick_up", call_id=order.id).talk[0]["text"]
    assert play("हाँ", call_id=order.id).status == "ordered"
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "GST or tax comes on top" in page.split('id="answers"')[0] and "₹19,750" in page.split('id="answers"')[0]


def test_a_tax_in_the_order_call_is_read_out_before_the_yes_counts(demo, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    order = play("Yes confirmed, plus 18 percent GST on top", call_id=order.id, right="yes")
    assert order.status == "calling" and "18 percent GST" in order.talk[-1]["text"]


@pytest.mark.parametrize("heard", [{"has_it": "no"}, {"right": "no"}, {"has_it": "no", "right": "yes"}])
@pytest.mark.parametrize("said", ["जीएसटी अलग लगेगा", "जीएसटी 18 परसेंट अलग", "GST 18 percent extra", "GST@18% extra", "ஜிஎஸ்டி தனி", "जीएसटी वेगळा", "জিএসটি আলাদা", "ಜಿಎಸ್‌ಟಿ ಬೇರೆ"])
def test_a_tax_alone_is_no_refusal(demo, play, db, said, heard):
    first, order = order_after(demo, play, db, ("है, 385 रुपये बोरी, कल, गाड़ी 500", FULL_ANSWER | TRUCK), ("हाँ", {}))
    call = play(said, call_id=order, **heard)
    assert call.status == "calling" and call.heard["stock"]["is"] == "yes" and said in call.talk[-1]["text"]
    assert play("हाँ", call_id=order).status == "ordered" and db.get(SupplierCall, first).heard["stock"]["is"] == "yes"


@pytest.mark.parametrize("said", [
    "नहीं है, और जीएसटी भी अलग", "नहीं, जीएसटी अलग लगेगा", "Sorry, we can't, and GST is extra", "No, GST is extra", "जीएसटी अलग, पर माल ख़त्म हो गया",
    "இல்லை, ஜிஎஸ்டி தனி", "नाही, जीएसटी वेगळा", "లేదు, జీఎస్టీ అదనం", "না, জিএসটি আলাদা", "ਨਹੀਂ, ਜੀਐਸਟੀ ਵੱਖ", "ના, જીએસટી અલગ", "ಇಲ್ಲ, ಜಿಎಸ್ಟಿ ಬೇರೆ", "ഇല്ല, ജിഎസ്ടി വേറെ", "ନାହିଁ, ଜିଏସଟି ଅଲଗା",
    "முடியாது, ஜிஎஸ்டி தனி", "தர மாட்டேன், ஜிஎஸ்டி தனி", "ఇవ్వలేను, జీఎస్టీ అదనం", "ಆಗಲ್ಲ, ಜಿಎಸ್ಟಿ ಬೇರೆ", "പറ്റില്ല, ജിഎസ്ടി വേറെ", "We don’t have it, and GST is extra",
    "I dont have it, GST extra", "sold to another customer, GST extra", "दूसरे को बेच दिया, जीएसटी अलग", "कैंसल कर दो, जीएसटी अलग",
    "410, GST extra", "GST extra 410", "30, GST extra", "0 है, जीएसटी अलग", "30 है, GST 18% extra", "410 और जीएसटी 18 परसेंट अलग",
    "ಬೇರೆಯವರಿಗಾಯ್ತು, ಜಿಎಸ್ಟಿ ಬೇರೆ", "వేరేవాళ్ళకిచ్చేశాను, జీఎస్టీ అదనం", "അധികമില്ല, ജിഎസ്ടി വേറെ", "വേറെയാൾക്ക്, ജിഎസ്ടി വേറെ", "தனியாகத்தரமுடியாது, ஜிஎஸ்டி தனி",
])
def test_a_real_no_beside_a_tax_stays_a_no(demo, play, db, said):
    _, order = order_after(demo, play, db, ("है, 385 रुपये बोरी, कल, गाड़ी 500", FULL_ANSWER | TRUCK), ("हाँ", {}))
    assert play(said, call_id=order, has_it="no", right="no").status == "changed"


@pytest.mark.parametrize(("said", "heard"), [
    ("उधार नहीं देते, पैसा पहले", {"has_it": "no", "condition": "advance"}), ("Cash only, no credit", {"has_it": "no", "condition": "other"}),
])
def test_money_first_does_not_say_that_nothing_is_there(demo, play, db, said, heard):
    call = play(said, **heard)
    assert (call.step, "stock" in call.heard, call.heard["condition"]["said"]) == ("stock", False, said) and call.talk[-1]["text"].endswith("क्या यह आपके पास है?")
    play("है, पूरे का 20000, कल, गाड़ी फ्री", **FULL)
    assert play(said, **heard).status == "calling" and play("हाँ", right="yes").confirmed
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1].id
    play(call_id=order, act="pick_up")
    assert play(said, call_id=order, **heard).status == "calling" and play("हाँ", call_id=order).status == "ordered"


@pytest.mark.parametrize("said", [
    "पैसा पहले दो, फिर माल भेजूँगा", "उधार में माल नहीं देते, पैसा पहले", "आधी पैसे, मग माल", "கடன் இல்லை, முதல்ல பணம்", "No credit on cement, cash first",
])
def test_money_first_may_name_the_goods_and_is_asked_again(play, said):
    call = play(said, has_it="no", condition="advance")
    assert (call.status, call.step) == ("calling", "stock") and "stock" not in call.heard


def test_half_the_money_is_no_half_of_the_material(play):
    call = play("आधी पैसे द्या, मग माल देतो", has_it="some", condition="advance")
    assert call.step == "stock" and "stock" not in call.heard


def test_none_left_or_only_a_few_still_counts_beside_the_money(play):
    assert play("30 बोरी है, पर पैसा पहले", has_it="some", condition="advance").heard["stock"]["is"] == "some"
    assert play("सीमेंट ख़त्म है, अगली बार पैसा पहले", has_it="no", condition="advance").status == "no_stock"


@pytest.mark.parametrize("said", [
    "माल नहीं है, वैसे भी कैश ओनली", "सिमेंट नाही आहे, आणि उधार देत नाही", "சிமெண்ட் இல்லை, கடன் கிடையாது", "Out of stock, and cash only anyway",
])
def test_a_real_no_beside_the_money_stays_a_no(play, said):
    assert play(said, has_it="no", condition="other").status == "no_stock"


def test_the_same_wish_again_and_again_ends_the_question(play):
    steps = [play("पहले एडवांस भेजो", condition="advance").step for _ in range(3)]
    assert steps == ["stock", "stock", "price"]


def test_nothing_is_ordered_beside_a_no_that_may_be_for_the_money(demo, play, db):
    _, order = order_after(demo, play, db, ("है, 385 रुपये बोरी, कल, गाड़ी 500", FULL_ANSWER | TRUCK), ("हाँ", {}))
    assert play("Yes, no credit", call_id=order, right="yes", has_it="no", condition="other").status == "calling"


@pytest.mark.parametrize(("said", "reads"), [
    ("हाँ, कल भेज दूँगा, पर 9 का पड़ेगा", {"right": "yes", "price_rupees": 9, "price_for": "one", "day": "tomorrow"}),
    ("Okay, but I only have half of it now, and cash only", {"has_it": "some", "condition": "other"}),
])
def test_what_changes_in_the_order_call_orders_nothing(demo, play, db, said, reads):
    _, order = order_after(demo, play, db, ("है, 385 रुपये बोरी, कल, गाड़ी 500", FULL_ANSWER | TRUCK), ("हाँ", {}))
    assert play(said, call_id=order, **reads).status == "changed"


def test_a_small_price_is_a_price(play):
    assert play("है, 8 का एक, कल भेज दूँगा", has_it="yes", price_rupees=8, price_for="one", day="tomorrow").heard["price"]["paise"] == 800
    assert play("आठच", price_rupees=8, price_for="one").heard["stock"]["is"] == "yes"


def test_bags_for_two_days_are_no_price(play):
    call = play("20 आज दे दूँगा, बाकी कल", has_it="some", price_rupees=20, price_for="one", day="today")
    assert call.step == "price" and "price" not in call.heard and call.heard["stock"]["is"] == "some"
    assert play("बीस आज, बाकी कल", has_it="yes", price_rupees=20, price_for="one").step == "price"
    assert play("₹20, कल", price_rupees=20, price_for="one", day="tomorrow").heard["price"]["paise"] == 2000


def test_two_lots_that_make_up_the_whole_are_no_price(play):
    call = play("20 आज, 30 कल", has_it="yes", price_rupees=20, price_for="one", day="today")
    assert (call.step, "price" in call.heard) == ("price", False)


def test_a_tax_and_an_advance_both_stay(play):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500, जीएसटी अलग", **FULL_ANSWER, **TRUCK)
    call = play("हाँ, पर पहले एडवांस", right="yes", condition="advance")
    assert call.heard["condition"]["tax"] and "जीएसटी अलग" in call.heard["condition"]["said"] and "एडवांस" in call.heard["condition"]["said"]


def test_the_new_price_of_the_order_call_counts_from_then_on(demo, need, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    play("अब 400 की बोरी है", call_id=order.id, right="no", price_rupees=400, price_for="one")
    db.expire_all()
    call = db.get(SupplierCall, call.id)
    assert (call.heard["price"]["paise"], call.heard["charge"]["paise"], call.confirmed) == (40000, 50000, False)
    assert "₹20,500" in demo.get(f"/suppliers/ask/{need.id}?pick={call.id}").text
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    assert "400" in play(act="pick_up", call_id=rows(db, SupplierCall)[-1].id).talk[0]["text"]


def test_who_has_only_a_part_never_gets_the_whole_order(demo, need, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ सही है, पर मेरे पास सिर्फ़ 30 बोरी ही है", has_it="some", right="yes")
    call = play("हाँ")
    assert (call.status, call.heard["stock"]["is"]) == ("answered", "some")
    page = demo.get(f"/suppliers/ask/{need.id}?pick={call.id}").text
    assert "An order is for the whole" in page and "Yes, order it" not in page and "Pick this one" not in page
    assert demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id}).status_code == 409


@pytest.mark.parametrize(("said", "few"), [
    ("मेरे पास सिर्फ़ 30 बोरी है", True), ("I have only 30", True), ("30 bags only", True), ("फक्त 30 गोणी आहेत", True), ("30 மூட்டை மட்டும்", True), ("केवल तीस बोरी", True),
    ("गाड़ी का सिर्फ़ 30 रुपये", False), ("only 2 days", False), ("50 bags only", False), ("बस हो गया", False), ("30 बोरी कल, बाकी परसों", False),
    ("वीसच पोती आहेत", True), ("पाचच आहेत", True), ("पाच पोती", False), ("वीसच रुपये", False), ("दोनच गाड्या लागतील", False), ("तीनच वाजता येईल", False), ("முப்பது மூட்டை தான் இருக்கு", True),
])
def test_only_a_few_is_heard_without_a_model(said, few):
    assert supplier_talk.only_a_few(said, 50) == few


def test_a_model_that_misses_only_a_few_orders_nothing(demo, play, db):
    _, order = order_after(demo, play, db, ("है, 385 रुपये बोरी, कल, गाड़ी 500", FULL_ANSWER | TRUCK), ("हाँ", {}))
    assert play("हाँ, पर सिर्फ़ 30 बोरी", call_id=order, right="yes", has_it="yes").status == "changed"


def test_a_model_that_misses_only_a_few_beside_the_price_asks(play):
    play("है", has_it="yes")
    assert play("370 की बोरी, पर मेरे पास सिर्फ़ 30 बोरी है", has_it="yes", price_rupees=370, price_for="one").step == "stock"


def test_only_a_part_said_beside_the_price_is_asked_about(play):
    play("है", has_it="yes")
    call = play("370 की बोरी, पर मेरे पास सिर्फ़ 30 है", has_it="some", price_rupees=370, price_for="one")
    assert (call.step, call.heard["price"]["paise"]) == ("stock", 37000)
    assert play("सिर्फ़ 30 बोरी", has_it="some").heard["stock"]["is"] == "some"


def test_an_order_that_is_not_in_the_list_is_seen_in_stock(demo, order_call, play):
    play("हाँ", call_id=order_call())
    assert "On order, not in this list" in demo.get("/stock").text and "Cement, 50 bags" in demo.get("/stock").text


def test_a_newer_answer_takes_the_difference_away(demo, need, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    play("अब 400 की बोरी है", call_id=order.id, right="no", price_rupees=400, price_for="one")
    assert demo.get(f"/suppliers/ask/{need.id}").text.count("Different in the order call") == 2
    order = db.get(SupplierCall, order.id)
    order.created_at -= timedelta(minutes=5)
    db.add(order)
    db.commit()
    play(act="again")
    assert demo.get(f"/suppliers/ask/{need.id}").text.count("Different in the order call") == 1


def test_the_order_page_says_what_changed(demo, need, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    play("अब 400 की बोरी है", call_id=order.id, right="no", price_rupees=400, price_for="one")
    for address in (f"/suppliers/ask/{need.id}", f"/suppliers/ask/{need.id}?pick={call.id}"):
        page = demo.get(address).text
        assert "Different in the order call" in page and "₹400 each" in page and "अब 400 की बोरी है" in page


def test_the_order_call_can_hear_that_it_has_run_out(demo, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    order = play(GONE[0], call_id=order.id, has_it="no")
    assert (order.status, order.heard["stock"]["is"]) == ("changed", "no")


def test_an_order_is_seen_in_stock_and_in_the_khabar(demo, play, db):
    db.add_all([StockItem(name=name, unit="bags", low_at=20) for name in ("Cement", "White cement")])
    db.commit()
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    assert "50 bags ordered" not in demo.get("/khabar").text
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    assert play("हाँ", call_id=order.id).status == "ordered"
    assert "Ordered</span>: <span>Cement, 50 bags" in demo.get("/stock").text
    assert demo.get("/stock").text.count("Ordered</span>") == 1 and demo.get("/khabar").text.count("50 bags ordered") >= 1


def test_a_new_price_as_high_as_the_delivery_is_still_a_new_price(demo, play, db):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    assert play("हाँ, पर बोरी अब 500 की", call_id=order.id, right="yes", price_rupees=500, price_for="one").status == "changed"


def test_a_correction_as_high_as_the_delivery_is_read_back(play):
    play("है, 385 रुपये बोरी, कल, गाड़ी 500", **FULL_ANSWER, **TRUCK)
    assert play("नहीं, बोरी 500 की", right="no", price_rupees=500, price_for="one").heard["price"]["paise"] == 50000


def test_a_yes_with_another_price_is_not_confirmed(play):
    play("है, 385 रुपये बोरी, कल, गाड़ी फ्री", **FULL_ANSWER, charge="free")
    call = play("हाँ, पर अब 400 लगेगा", right="yes", price_rupees=400)
    assert not call.confirmed and call.step == "right"


def test_price_and_truck_can_cost_the_same(play):
    play("है, 385 रुपये बोरी, कल, गाड़ी फ्री", **FULL_ANSWER, charge="free")
    call = play("नहीं, बोरी 400 और गाड़ी 400", right="no", price_rupees=400, price_for="one", charge="extra", charge_rupees=400)
    assert (call.heard["price"]["paise"], call.heard["charge"]["paise"]) == (40000, 40000)


@pytest.mark.parametrize("said", ["हाँ ठीक है, पर अब 400 लगेगा", "हाँ ठीक है, पर थोड़ा ज़्यादा लगेगा"])
@pytest.mark.parametrize("price_for", ["not_said", "one"])
def test_nothing_is_ordered_when_another_price_is_named(demo, play, db, said, price_for):
    play("है, 385 रुपये बोरी, कल, गाड़ी फ्री", **FULL_ANSWER, charge="free")
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    assert play(said, call_id=order.id, right="yes", price_rupees=400, price_for=price_for).status == "changed"


def test_a_sum_for_the_truck_is_not_the_price_in_the_other_steps(play):
    play("है, 385 रुपये बोरी", has_it="yes", price_rupees=385, price_for="one")
    call = play("कल, गाड़ी का 300 अलग", day="tomorrow", price_rupees=300, price_for="one", charge="extra", charge_rupees=300)
    assert (call.heard["price"]["paise"], call.heard["charge"]["paise"]) == (38500, 30000)
    call = play("नहीं, गाड़ी का 400", right="no", price_rupees=400, price_for="one", charge="extra", charge_rupees=400)
    assert (call.step, call.heard["price"]["paise"], call.heard["charge"]["paise"]) == ("right", 38500, 40000)


def test_a_correction_is_read_back_again(play):
    play("है, पूरे का 20000, कल, गाड़ी फ्री", has_it="yes", price_rupees=20000, price_for="all", day="tomorrow", charge="free")
    call = play("नहीं नहीं, पूरे का 21000", right="no", price_rupees=21000, price_for="all")
    assert "21000" in call.talk[-1]["text"] and call.step == "right"
    call = play("हाँ")
    assert call.confirmed and call.heard["price"]["paise"] == 2_100_000


def test_no_yes_to_the_read_back_is_shown(demo, need, play):
    play("है, पूरे का 20000, कल, गाड़ी फ्री", has_it="yes", price_rupees=20000, price_for="all", day="tomorrow", charge="free")
    play("हम्म")
    call = play("हम्म")
    assert call.status == "answered" and not call.confirmed
    assert "They did not say yes when this was read back." in demo.get(f"/suppliers/ask/{need.id}").text


def test_no_more_calls(demo, need, play, ask, db):
    call = play("मुझे फिर कॉल मत करना", no_more_calls=True)
    supplier = db.get(Supplier, call.supplier_id)
    assert call.status == "no_calls" and supplier.no_calls and not supplier.agreed_to_calls
    demo.post(f"/suppliers/calls/{call.id}/play", data={"act": "again"})
    assert rows(db, SupplierCall)[0].status == "no_calls"
    demo.post(f"/suppliers/asks/{call.ask_id}/nobody")
    assert ask(supplier).status_code == 409 and "Asked for no more calls" in demo.get(f"/suppliers/ask/{need.id}").text


def test_a_changed_price_orders_nothing(demo, play, db):
    play("है, पूरे का 20000, कल, गाड़ी फ्री", has_it="yes", price_rupees=20000, price_for="all", day="tomorrow", charge="free")
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    assert order.status == "waiting" and rows(db, SupplyAsk)[0].state == "ordering"
    play(act="pick_up", call_id=order.id)
    order = play("अब 22000 लगेगा", call_id=order.id, price_rupees=22000, price_for="all")
    [asked] = rows(db, SupplyAsk)
    assert (order.status, asked.state, asked.picked) == ("changed", "asking", None)
    assert rows(db, Report)[0].status == "open" and rows(db, Answer) == []


@pytest.mark.parametrize("answer", ["", "हम्म"])
def test_no_clear_yes_orders_nothing(demo, play, db, answer):
    play("है, पूरे का 20000, कल, गाड़ी फ्री", has_it="yes", price_rupees=20000, price_for="all", day="tomorrow", charge="free")
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    play(answer, call_id=order.id)
    assert play(answer, call_id=order.id).status == "not_clear" and rows(db, SupplyAsk)[0].state == "asking"


@pytest.mark.parametrize("act", ["no_answer", "busy"])
def test_an_order_call_nobody_takes_orders_nothing(demo, play, db, act):
    play("है, पूरे का 20000, कल, गाड़ी फ्री", has_it="yes", price_rupees=20000, price_for="all", day="tomorrow", charge="free")
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    assert play(act=act, call_id=rows(db, SupplierCall)[-1].id).status == act
    assert rows(db, SupplyAsk)[0].state == "asking"


def test_who_plays_a_supplier_also_plays_the_order_call(demo, need, three, ask, db):
    """The sample one of them lets it ring, but the visitor has picked up."""
    ask(*three[1:])
    third, depot = rows(db, SupplierCall)
    assert third.status == "no_answer"

    def say(call, act="say", words=""):
        return demo.post(f"/suppliers/calls/{call}/play", data={"act": act, "words": words})

    for one in (third.id, depot.id):
        for act in ("again", "pick_up"):
            say(one, act)
        db.expire_all()
        while db.get(SupplierCall, one).step != "over":
            say(one, words=ready(demo, one)[0])
            db.expire_all()
        assert db.get(SupplierCall, one).confirmed
    for ending in ("no_answer", "hang_up", "yes"):
        demo.post(f"/suppliers/asks/{third.ask_id}/order", data={"call_id": third.id})
        order = rows(db, SupplierCall)[-1].id
        link = f'href="/suppliers/calls/{order}/play"'
        assert link in demo.get(f"/suppliers/ask/{need.id}").text
        if ending != "no_answer":
            say(order, "pick_up")
            assert link in demo.get(f"/suppliers/ask/{need.id}").text
        say(order, "say" if ending == "yes" else ending, "हाँ")
        page = demo.get(f"/suppliers/ask/{need.id}").text
        assert "Waiting for the supplier" not in page and (">Nothing ordered<" in page) == (ending != "yes")
    assert rows(db, SupplyAsk)[0].state == "ordered"


def ready(demo, call):
    page = demo.get(f"/suppliers/calls/{call}/play").text
    return re.findall(r'name="words" value="([^"]+)"', page)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_ready_answers_lead_to_the_end_and_every_line_has_its_meaning(demo, sarvam, ask, add, db, language):
    """Without a request to a model, and with nothing written twice for who reads the language."""
    ask(add("Visitor Stores", language))
    [call] = rows(db, SupplierCall)
    demo.post(f"/suppliers/calls/{call.id}/play", data={"act": "pick_up"})
    sarvam.calls.clear()
    heard = []
    for _ in range(5):
        words = ready(demo, call.id)
        assert 2 <= len(words) <= 3
        heard += words[:1]
        answer = demo.post(f"/suppliers/calls/{call.id}/play", data={"words": words[0]}, follow_redirects=False)
        assert answer.headers["location"].endswith("/play#now")
    [call] = rows(db, SupplierCall)
    assert (call.status, call.confirmed, "extract" in sarvam.calls) == ("answered", True, False)
    assert {step: given.get("paise", given.get("day", given.get("is"))) for step, given in call.heard.items()} == {"stock": "yes", "price": 39000, "day": "2026-12-26", "charge": 0}
    for reads, said in (("en", "delivery on 26 December, no delivery charge"), ("hi", "26 दिसंबर को पहुँचेगा, पहुँचाने का कोई ख़र्च नहीं")):
        demo.post("/language", data={"language": reads})
        page = demo.get(f"/suppliers/calls/{call.id}/play").text
        same = language == {"en": "en-IN", "hi": "hi-IN"}[reads]
        assert page.count("data-meaning") == (0 if same else len(call.talk)) and said in page and 'id="now"' in page


FULL = {"has_it": "yes", "price_rupees": 20000, "price_for": "all", "day": "tomorrow", "charge": "free"}


@pytest.fixture
def order_call(demo, play, db):
    """The order call has begun, after an answer with these readings."""

    def use(said="है, पूरे का 20000, कल, गाड़ी फ्री", **more):
        play(said, **FULL | more)
        call = play("हाँ")
        demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
        order = rows(db, SupplierCall)[-1]
        play(act="pick_up", call_id=order.id)
        return order.id

    return use


def test_an_empty_reading_is_asked_for_once_more():
    empty, full = supplier_talk.SupplierShape(), supplier_talk.SupplierShape(in_days=3)

    class Model:
        def __init__(self, *readings):
            self.readings = list(readings)

        def extract(self, *_):
            return self.readings.pop(0)

    call = SupplierCall(ask_id=0, supplier_id=0, language="te-IN", what="", step="day")
    assert supplier_talk.read(Model(empty, full), call, "మూడు రోజుల్లో పంపిస్తాం") == full
    clear = Model(full, empty)
    assert supplier_talk.read(clear, call, "మూడు రోజుల్లో పంపిస్తాం") == full and clear.readings == [empty]


def test_with_a_condition_only_a_yes_to_the_order_itself_counts(demo, need, play, order_call, db):
    order = order_call("है, पूरे का 20000, कल, गाड़ी फ्री, पर पहले एडवांस", condition="advance", wants_a_promise=True)
    asked = db.get(SupplierCall, order).talk[-1]["text"]
    assert "पर पहले एडवांस। मैं कोई वादा या पेमेंट नहीं कर सकती" in asked and asked.endswith("क्या आप यह ऑर्डर लेते हैं?")
    call = play("हाँ, पर पहले एडवांस भेजो", call_id=order, right="yes", condition="advance", wants_a_promise=True)
    assert call.step == "right" and call.talk[-1]["text"].count("मैनेजर") == 1
    assert play("हाँ, पर पहले एडवांस भेजो", call_id=order, right="yes", condition="advance").status == "not_clear"
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "No clear yes, nothing ordered" in page and "They gave no clear yes to the order" in page and ">Ordered<" not in page
    assert (rows(db, SupplyAsk)[0].state, rows(db, Report)[0].status, rows(db, Answer)) == ("asking", "open", [])


def test_a_yes_without_the_condition_orders(play, order_call, db):
    order = order_call("है, पूरे का 20000, कल, गाड़ी फ्री, नकद ही लूँगा", condition="other")
    assert "नकद ही लूँगा" in db.get(SupplierCall, order).talk[-1]["text"]
    assert play("हाँ", call_id=order).status == "ordered" and rows(db, SupplyAsk)[0].state == "ordered"


@pytest.mark.parametrize(("act", "why"), [("no_answer", "did not pick up"), ("busy", "were busy")])
def test_until_a_clear_yes_it_waits_for_the_supplier(demo, need, play, db, act, why):
    play("है, पूरे का 20000, कल, गाड़ी फ्री", **FULL)
    call = play("हाँ")
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "Waiting for the supplier" in page and "has not been made yet" in page and "It is checked against this order" not in page
    play(act=act, call_id=rows(db, SupplierCall)[-1].id)
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert ">Nothing ordered<" in page and "Waiting for the supplier" not in page and why in page
    demo.post(f"/suppliers/asks/{call.ask_id}/nobody")
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "Nothing ordered" in page and "Waiting for the supplier" not in page


def answers(*given):
    """Name, price for all in rupees, days until it comes, condition, stock."""
    cards = []
    for name, rupees, day, condition, stock in given:
        heard = {"stock": {"is": stock}} | ({"day": {"day": f"2026-12-{25 + day}"}} if day else {})
        cards.append({"supplier": Supplier(name=name, phone=""), "call": SupplierCall(ask_id=1, supplier_id=1, language="hi-IN", what="", heard=heard), "sum": rupees and rupees * 100, "condition": condition, "can_pick": stock == "yes", "part": stock == "some", "tax": False})
    return cards


def told(cards):
    asked = SupplyAsk(report_id=1, item="Cement", needed_on=date(2026, 12, 26), asked_by="")
    return [(one["label"], one["names"], one["value"], bool(one["late"]), ", ".join(filter(None, one["conditions"])), one["left_out"]) for one in suppliers.best_of(asked, cards)]


def test_the_usable_answers_are_compared():
    one, two = ("One", 20000, 1, "Wants an advance first", "yes"), ("Two", 19000, 2, "", "yes")
    assert told(answers(one)) == []
    assert told(answers(one, two)) == [("Cheapest", ["Two"], "₹19,000", True, "", []), ("Fastest", ["One"], "26 Dec", False, "Wants an advance first", [])]
    assert told(answers(one, ("Two", 20000, 1, "", "yes"))) == [("Same price", [], "₹20,000", False, "", []), ("Same day", [], "26 Dec", False, "", [])]
    three = told(answers(one, ("Two", 19000, 1, "", "yes"), ("Three", 21000, 2, "", "yes")))
    assert three[1] == ("Fastest", ["One", "Two"], "26 Dec", False, "Wants an advance first", [])
    # The fastest can be too late as well.
    assert told(answers(two, ("Three", 21000, 3, "", "yes"))) == [("Cheapest", ["Two"], "₹19,000", True, "", []), ("Fastest", ["Two"], "27 Dec", True, "", [])]
    # A price that stayed unclear, or is for a part only, wins nothing.
    assert told(answers(one, two, ("Three", None, 3, "", "yes")))[0] == ("Cheapest", ["Two"], "₹19,000", True, "", ["Three"])
    assert told(answers(one, ("Part", 100, 1, "", "some"))) == []


def test_a_model_that_is_down_makes_nothing_up(play, sarvam):
    sarvam.fail_on = {"extract"}
    play("मेरे पास बहुत सारा माल है भाई")
    call = play("मेरे पास बहुत सारा माल है भाई")
    assert call.heard == {"stock": {"unclear": True, "said": "मेरे पास बहुत सारा माल है भाई"}}


def test_a_supplier_who_hangs_up(play):
    play("हाँ")
    assert play(act="hang_up").status == "hung_up"


# Who may, and where


def test_the_real_app_calls_nobody(client, need, add, db):
    supplier = add()
    assert client.post(f"/suppliers/ask/{need.id}", data={"supplier": [supplier.id]}).status_code == 409
    page = client.get(f"/suppliers/ask/{need.id}").text
    assert "Calling suppliers is not set up" in page and "Ask them now" not in page and rows(db, SupplyAsk) == []


def test_no_phone_line_is_connected_here():
    for module in (suppliers, supplier_talk):
        assert not re.search(r"outbound|phones\.call|\.call\(", open(module.__file__, encoding="utf-8").read())


def test_one_to_three_are_asked(ask, three, add, db):
    assert ask().status_code == 422 and ask(*three, add("Fourth")).status_code == 422
    assert rows(db, SupplyAsk) == []


def test_only_those_who_agreed(ask, add):
    assert ask(add(agreed_to_calls=False)).status_code == 409


def test_a_request_that_changed_is_not_ordered(demo, need, three, ask, db):
    ask(three[0])
    [call] = rows(db, SupplierCall)
    need = db.get(Report, need.id)
    need.quantity = "80 bags"
    db.add(need)
    db.commit()
    assert "The request has changed" in demo.get(f"/suppliers/ask/{need.id}").text
    assert demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id}).status_code == 409


def test_a_refused_request_is_not_asked_about(demo, need, three, ask, db):
    demo.post(f"/requests/{need.id}", data={"decision": "refused"})
    ask(three[0])
    assert rows(db, SupplyAsk) == []


def test_other_material_is_played_by_the_visitor(demo, need, three, ask, db):
    need = db.get(Report, need.id)
    need.item, need.quantity, need.spoken = "Paint", "5 cans", ""
    db.add(need)
    db.commit()
    ask(*three)
    assert {call.status for call in rows(db, SupplierCall)} == {"waiting"}


def test_without_a_tick_the_page_stays_and_says_what_to_do(demo, need, three, ask, db):
    page = ask()
    assert page.status_code == 422 and "Tick one to three suppliers first." in page.text
    assert "Ask them now" in page.text and page.text.count('name="supplier"') == 3 and rows(db, SupplierCall) == []


def test_the_list_of_suppliers(client, db):
    good = {"name": "Visitor Stores", "phone": "98000" + " 00001", "language": "ta-IN", "sells": "Sand", "agreed_to_calls": "true"}
    assert client.post("/suppliers", data=good | {"phone": "12"}).status_code == 422
    client.post("/suppliers", data=good)
    [supplier] = rows(db, Supplier)
    assert (supplier.phone, supplier.agreed_to_calls) == ("+9198" + "00000001", True)
    page = client.get("/suppliers").text
    assert "Visitor Stores" in page and "98000" + " 00001" not in page and "+9198" + "00000001" not in page
    client.post(f"/suppliers/{supplier.id}", data={key: value for key, value in good.items() if key != "agreed_to_calls"} | {"name": "Visitor Shop"})
    assert (rows(db, Supplier)[0].name, rows(db, Supplier)[0].agreed_to_calls) == ("Visitor Shop", False)
    client.post(f"/suppliers/{supplier.id}/remove")
    [supplier] = rows(db, Supplier)
    assert supplier.removed and supplier.phone == "" and "Visitor Shop" not in client.get("/suppliers").text


# When it is delivered


@pytest.fixture
def ordered(demo, three, ask, db):
    ask(three[0])
    [call] = rows(db, SupplierCall)
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    return rows(db, SupplyAsk)[0]


CASES = [
    ([("Cement", 50_000, "bags")], []),
    ([("OPC cement 53", 50_000, "Bag")], []),
    ([("Cement", 40_000, "bags"), ("Bricks", 2_000_000, "pieces")], ["Cement: 10 bags less than ordered"]),
    ([("Cement", 30_000, "bags"), ("Cement", 25_000, "bags")], ["Cement: 5 bags more than ordered"]),
    ([("Cement", 2_000, "tonnes")], ["Ordered in bags, this delivery note counts in tonnes"]),
    ([("Sand", 1_000, "trucks")], ["Cement was ordered and is not on this delivery note"]),
]


@pytest.mark.parametrize(("lines", "expected"), CASES)
def test_what_is_different_from_the_order(ordered, lines, expected):
    assert suppliers.compared(ordered, lines) == expected


@pytest.mark.parametrize("supplier", ["Sample Cement Depot", ""])
def test_a_note_of_another_supplier_leaves_the_order_open(demo, ordered, need, db, supplier):
    page = demo.post("/stock/challans", data={"made_up": "yes"}).text
    challan = re.search(r'action="/stock/challans/([^/"]+)"', page)[1]
    demo.post(f"/stock/challans/{challan}", data={"supplier": supplier, "number": "DC-2", "day": "2026-12-25", "name-0": "Cement", "quantity-0": "50", "unit-0": "bags"})
    told = "The order for Cement from Sample Traders stays open, this delivery note names another supplier or none"
    assert told in rows(db, Change)[-1].what
    [asked] = rows(db, SupplyAsk)
    assert (asked.state, asked.challan_id) == ("ordered", None) and rows(db, StockItem)
    assert "This was ordered" not in demo.get(f"/stock/challans/{challan}").text and ">Ordered<" in demo.get(f"/suppliers/ask/{need.id}").text


def test_a_note_without_the_name_of_the_supplier_says_that_an_order_waits(demo, ordered, need, db):
    given = {key: {"value": value, "sure": True} for key, value in (("supplier", ""), ("number", "7"), ("day", "2026-12-26"))}
    line = {key: {"value": value, "sure": True} for key, value in (("name", "Cement"), ("quantity", 30), ("unit", "bags"))}
    db.add(Challan(id="x", job_id="x", state="ready", created_at=need.created_at, read=given | {"lines": [line]}))
    db.commit()
    page = demo.get("/stock/challans/x").text
    assert "The order for Cement from Sample Traders stays open" in page and "This was ordered" not in page
    demo.post("/language", data={"language": "hi"})
    page = demo.get("/stock/challans/x").text
    assert "का ऑर्डर खुला रहेगा" in page and "अगर यह वही ऑर्डर है" in page and "stays open" not in page


def test_the_challan_is_checked_against_the_order(demo, ordered, need, db):
    page = demo.post("/stock/challans", data={"made_up": "yes"}).text
    assert "This was ordered" in page and "Cement: 10 bags less than ordered" in page
    challan = re.search(r'action="/stock/challans/([^/"]+)"', page)[1]
    lines = {"supplier": "Sample Traders", "number": "DC-1", "day": "2026-12-25", "name-0": "Cement", "quantity-0": "40", "unit-0": "bags", "name-1": "Bricks", "quantity-1": "2000", "unit-1": "pieces"}
    demo.post(f"/stock/challans/{challan}", data=lines)
    [asked] = rows(db, SupplyAsk)
    assert (asked.state, asked.challan_id, asked.differences) == ("delivered", challan, ["Cement: 10 bags less than ordered"])
    assert "Cement" in {item.name for item in rows(db, StockItem)}
    page = demo.get(f"/suppliers/ask/{need.id}").text
    assert "Came, but not as ordered" in page and ">Delivered<" not in page and "Cement: 10 bags less than ordered" in page
    assert "10 bags less than ordered" in demo.get(f"/stock/challans/{challan}").text


def test_another_delivery_leaves_the_order_open(ordered, db):
    assert suppliers.order_for(db, "Sample Traders", ["Sand"]) is None


# The words


def test_every_language_says_the_same():
    lines = supplier_talk.WORDS["say"]
    assert set(lines) == set(LANGUAGES)
    slots = {key: set(re.findall(r"{(\w+)}", text)) for key, text in lines["en-IN"].items()}
    for language, some in lines.items():
        assert {key: set(re.findall(r"{(\w+)}", text)) for key, text in some.items()} == slots, language


def test_every_step_is_in_hindi(demo, need, three, ask, db):
    demo.post("/language", data={"language": "hi"})
    steps = [f"/suppliers/ask/{need.id}", "/requests", "/suppliers", "/changes"]

    def look(*more):
        known = words_of_people(db)
        assert {page: left for page in (*steps, *more) if (left := left_in_english(demo.get(page).text, known))} == {}

    look()
    ask(*three)
    third, first, _ = rows(db, SupplierCall)
    demo.post(f"/suppliers/calls/{third.id}/play", data={"act": "again"})
    look(f"/suppliers/ask/{need.id}?pick={first.id}", f"/suppliers/calls/{third.id}/play")
    demo.post(f"/suppliers/calls/{third.id}/play", data={"act": "pick_up"})
    look(f"/suppliers/calls/{third.id}/play")
    demo.post(f"/suppliers/asks/{first.ask_id}/order", data={"call_id": first.id})
    look()
    made_up = demo.post("/stock/challans", data={"made_up": "yes"})
    look(made_up.url.path)


def test_the_demo_has_a_request_to_try(demo, db, sarvam):
    fill(db, FRIDAY)
    page = demo.get("/requests").text
    assert "Cement, 50 bags, needed 26 Dec" in page and "Ask suppliers" in page
    [report] = [one for one in rows(db, Report) if one.item == "Cement" and one.status == "open"]
    demo.post(f"/suppliers/ask/{report.id}", data={"supplier": [one.id for one in rows(db, Supplier)]})
    assert sorted(call.status for call in rows(db, SupplierCall)) == ["answered", "answered", "no_answer"]
    # Everything it needs is stored, so this costs nothing.
    assert "translate" not in sarvam.calls and "extract" not in sarvam.calls


def test_the_kept_readings_are_of_the_sentences_that_are_there():
    asked = tomllib.loads((EVALS / "suppliers.toml").read_text("utf-8"))["case"]
    kept = json.loads((EVALS / "answers/suppliers.json").read_text("utf-8"))
    assert [{key: one[key] for key in ("language", "step", "said", "want")} for one in kept] == asked
    assert all(one["right"] == is_right(one, one["got"]) for one in kept)
    assert {one["language"] for one in kept} == set(LANGUAGES)
