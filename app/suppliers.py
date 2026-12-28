"""Asks suppliers about material that someone on the site needs. The manager starts it, chooses whom to ask, picks an answer and
confirms the order. Outside the demo nobody is called: no phone line is connected here."""

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import Field, ValidationInfo, field_validator
from sqlalchemy import event
from sqlmodel import Session, delete, select, update

from app import call_back, rules, supplier_play, supplier_talk
from app.audit import Who, note
from app.auth import manager_only, signed_in
from app.db import write_alone
from app.deps import Db, Now, Voice
from app.forms import ConsoleForm, Given, check
from app.languages import ENGLISH, HINDI, NAMES, say_date
from app.models import Challan, Report, Site, Supplier, SupplierCall, SupplyAsk, Translation, Worker
from app.phones import is_full, typed_phone
from app.sample_numbers import only_a_sample, sample_phone
from app.sarvam import Sarvam, SarvamUnavailable
from app.supplier_talk import CHARGE, CONDITION, DAY, OVER, PRICE, STEPS, STOCK, WORDS, SupplierShape, number_of
from app.templating import templates
from app.voice import speak_on_the_line

router = APIRouter(prefix="/suppliers", dependencies=[Depends(signed_in), Depends(manager_only)])

MOST_AT_ONCE = 3
MADE_UP = {given["name"]: given for given in WORDS["made_up"]}
CAN_BE_ASKED = ("open", "approved")
RUNNING = ("asking", "ordering")
# A price for one is for one of these. Of 2 tonnes it can be for a kilo.
COUNTED = set("bag bags sack sacks piece pieces box boxes packet packets sheet sheets roll rolls pair pairs brick bricks block blocks tile tiles can cans bucket buckets".split())
# A price for one is not for a load, a weight or a thousand.
LOADS = set("truck trucks load loads tonne tonnes ton tons kg kilo kilos gram grams litre litres hundred thousand lakh dozen dozens".split())
STATUS = {
    "waiting": ("Not called yet", "wait"), "calling": ("In the call", "wait"), "answered": ("Answered", "good"),
    "no_stock": ("Has none", "off"), "no_answer": ("No answer", "bad"), "busy": ("Busy", "bad"), "hung_up": ("Hung up", "bad"),
    "no_calls": ("Asked for no more calls", "bad"), "ordered": ("Ordered", "good"), "changed": ("Something changed, nothing ordered", "bad"),
    "not_clear": ("No clear yes, nothing ordered", "bad"),
}
CONDITIONS = {"advance": "Wants an advance first", "other": "Has a condition", "on_top": "GST or tax comes on top", "open": "GST or tax named, not clear if on top"}
# Without a clear yes the order still depends on the supplier.
STILL_OPEN = {
    "waiting": "The order call has not been made yet.", "calling": "The order call is not over yet.",
    "not_clear": "They gave no clear yes to the order, so nothing is ordered.", "no_answer": "They did not pick up the order call, so nothing is ordered.",
    "busy": "They were busy, so nothing is ordered.", "hung_up": "They hung up before a clear yes, so nothing is ordered.",
}
NOT_SET_UP = "Calling suppliers is not set up"


@event.listens_for(Report, "before_delete")
def forget_asks(_mapper, connection, report) -> None:
    """The next request can get the same number, and must not find the answers for another one."""
    asks = select(SupplyAsk.id).where(SupplyAsk.report_id == report.id)
    connection.execute(delete(SupplierCall).where(SupplierCall.ask_id.in_(asks)))
    connection.execute(delete(SupplyAsk).where(SupplyAsk.report_id == report.id))


# The saved suppliers


class SupplierForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=60)
    phone: str = Field(max_length=20)
    language: str = "hi-IN"
    sells: str = Field(default="", max_length=120)
    agreed_to_calls: bool = False

    @field_validator("phone")
    @classmethod
    def full(cls, given: str, info: ValidationInfo) -> str:
        if not is_full(given):
            raise ValueError("Enter a full phone number.")
        return only_a_sample(typed_phone(given), info)

    @field_validator("language")
    @classmethod
    def known(cls, given: str) -> str:
        if given not in NAMES:
            raise ValueError("Choose one from the list.")
        return given


def saved(session: Session) -> list[Supplier]:
    return list(session.exec(select(Supplier).where(~Supplier.removed).order_by(Supplier.name)).all())


def find_supplier(session: Db, supplier_id: int) -> Supplier:
    supplier = session.get(Supplier, supplier_id)
    if supplier is None or supplier.removed:
        raise HTTPException(404, "No such supplier")
    return supplier


FoundSupplier = Annotated[Supplier, Depends(find_supplier)]


def show_list(request: Request, session: Session, status: int = 200, **more):
    demo = request.app.state.demo
    first = {"language": "hi-IN", "phone": sample_phone() if demo else ""}
    page = {"suppliers": saved(session), "given": first, "problems": {}, "changing": None, "demo": demo}
    return templates.TemplateResponse(request, "suppliers.html", page | more, status_code=status)


@router.get("")
def suppliers_page(request: Request, session: Db):
    return show_list(request, session)


@router.post("")
def add(request: Request, session: Db, who: Who, given: Given):
    form, problems = check(SupplierForm, given, request.app.state.demo)
    if problems:
        return show_list(request, session, 422, given=given, problems=problems)
    session.add(Supplier(**form.model_dump()))
    note(session, who, f"Added the supplier {form.name}")
    session.commit()
    return RedirectResponse(back_to(given), 303)


def back_to(given) -> str:
    """Whoever came from a request goes back to it."""
    report = str(given.get("for_request", ""))
    return f"/suppliers/ask/{report}" if report.isdecimal() else "/suppliers"


@router.get("/{supplier_id:int}")
def change_page(request: Request, session: Db, supplier: FoundSupplier):
    return show_list(request, session, changing=supplier.id, given=supplier.model_dump())


@router.post("/{supplier_id:int}")
def change(request: Request, session: Db, who: Who, supplier: FoundSupplier, given: Given):
    form, problems = check(SupplierForm, given, request.app.state.demo)
    if problems:
        return show_list(request, session, 422, changing=supplier.id, given=given, problems=problems)
    supplier.sqlmodel_update(form.model_dump())
    if form.agreed_to_calls:
        supplier.no_calls = False
    session.add(supplier)
    note(session, who, f"Changed the supplier {supplier.name}")
    session.commit()
    return RedirectResponse("/suppliers", 303)


@router.post("/{supplier_id:int}/remove")
def remove(session: Db, who: Who, supplier: FoundSupplier):
    """What they answered stays with the request. Their number goes."""
    supplier.removed, supplier.phone, supplier.agreed_to_calls = True, "", False
    session.add(supplier)
    note(session, who, f"Took out the supplier {supplier.name}")
    session.commit()
    return RedirectResponse("/suppliers", 303)


# Asking


def find_request(session: Db, report_id: int) -> Report:
    report = session.get(Report, report_id)
    if report is None or report.topic != "material" or report.worker_id is None:
        raise HTTPException(404, "No such request")
    return report


Request_ = Annotated[Report, Depends(find_request)]


def newest(session: Session, report: Report) -> SupplyAsk | None:
    return session.exec(select(SupplyAsk).where(SupplyAsk.report_id == report.id).order_by(SupplyAsk.id.desc())).first()


def newest_for(session: Session, reports: list[Report]) -> dict[int, SupplyAsk]:
    asks = session.exec(select(SupplyAsk).where(SupplyAsk.report_id.in_([report.id for report in reports])).order_by(SupplyAsk.id)).all()
    return {ask.report_id: ask for ask in asks}


def has_changed(ask: SupplyAsk, report: Report) -> bool:
    return (ask.item, ask.quantity, ask.needed_on) != (report.item, report.quantity, report.needed_on)


def why_not(supplier: Supplier) -> str:
    if supplier.no_calls:
        return "Asked for no more calls"
    return "" if supplier.agreed_to_calls else "Has not agreed to calls"


def in_their_language(session: Session, sarvam: Sarvam, report: Report, supplier: Supplier) -> str:
    """The material as the worker named it, or else translated. English stays if that fails."""
    worker = session.get(Worker, report.worker_id)
    what = rules.with_quantity(report.item, report.quantity)
    if supplier.language == worker.language and report.spoken:
        what = report.spoken
    elif kept := session.get(Translation, (what, supplier.language)):
        what = kept.text
    elif supplier.language != ENGLISH:
        try:
            what = sarvam.translate(what, ENGLISH, supplier.language).strip() or what
        except SarvamUnavailable:
            pass
    return f"{what}, {say_date(supplier.language, report.needed_on)}" if report.needed_on else what


@router.get("/ask/{report_id:int}")
def ask_page(request: Request, session: Db, report: Request_, pick: int = 0):
    return show_ask(request, session, report, pick)


def show_ask(request: Request, session: Session, report: Report, pick: int = 0, problem: str = ""):
    ask = newest(session, report)
    calls = calls_of(session, ask) if ask else []
    cards = [card(request, session, ask, call) for call in calls if call.kind == "ask"]
    chosen = next((one for one in cards if one["call"].id == pick and one["can_pick"]), None) if ask and ask.state == "asking" else None
    orders = [call for call in calls if call.kind == "order"]
    for one in cards:
        # They were asked for the order later than this answer, and said something else then.
        one["since"] = next((news(request, call) for call in reversed(orders) if call.supplier_id == one["call"].supplier_id and call.created_at >= one["call"].created_at), None)
    page = {
        "report": report, "worker": session.get(Worker, report.worker_id), "ask": ask, "cards": cards, "chosen": chosen,
        "order": orders[-1] if orders else None, "order_state": order_state(ask, orders[-1]) if orders else None,
        "news": news(request, orders[-1]) if orders else None,
        "order_facts": {step: shown(step, orders[-1].heard.get(step)) for step in STEPS} if orders else {}, "order_sum": whole_sum(ask, orders[-1]) if orders else None, "order_tax": has_tax(orders[-1]) if orders else "", "meanings": lambda call: supplier_play.meanings(request.state.reader, ask, call),
        "had_condition": condition_of(orders[-1]) if orders else "",
        "still_open": STILL_OPEN.get(orders[-1].status, "") if orders and ask.state in RUNNING else "", "compared": best_of(ask, cards) if ask else [], "suppliers": [(one, why_not(one)) for one in saved(session)],
        "changed": bool(ask and ask.state in RUNNING and has_changed(ask, report)), "demo": request.app.state.demo,
        "can_ask": report.status in CAN_BE_ASKED and (ask is None or ask.state == "closed"), "most": MOST_AT_ONCE,
        "by": session.get(Supplier, orders[-1].supplier_id) if orders else None, "running": bool(ask and ask.state in RUNNING),
        "asked": supplier_talk.ask_text(ask) if ask else "", "may_be_picked": may_be_picked, "given": {}, "problems": {}, "problem": problem,
    }
    return templates.TemplateResponse(request, "supply.html", page, status_code=422 if problem else 200)


def calls_of(session: Session, ask: SupplyAsk) -> list[SupplierCall]:
    return list(session.exec(select(SupplierCall).where(SupplierCall.ask_id == ask.id).order_by(SupplierCall.id)).all())


def may_be_picked(call: SupplierCall) -> bool:
    """Someone who has all of it, because an order is always for the whole. What stayed unclear is shown, and the manager
    decides with that."""
    return call.kind == "ask" and call.status == "answered" and call.heard.get(STOCK, {}).get("is") == "yes"


def has_a_part(call: SupplierCall) -> bool:
    return call.kind == "ask" and call.status == "answered" and call.heard.get(STOCK, {}).get("is") == "some"


def card(request: Request, session: Session, ask: SupplyAsk, call: SupplierCall) -> dict:
    supplier, read = session.get(Supplier, call.supplier_id), request.state.reader.read
    words = {step: read(given["said"], spoken=call.language) for step, given in call.heard.items() if given.get("said")}
    condition = condition_of(call)
    status = ("Answered, with a condition", "wait") if condition and call.status == "answered" else ("Has only a part", "wait") if has_a_part(call) else STATUS[call.status]
    return {
        "call": call, "supplier": supplier, "status": status, "condition": condition, "words": words, "can_pick": may_be_picked(call), "part": has_a_part(call),
        "facts": {step: shown(step, call.heard.get(step)) for step in STEPS}, "sum": whole_sum(ask, call), "tax": has_tax(call),
        "late": is_late(ask, call),
    }


def news(request: Request, call: SupplierCall) -> dict | None:
    """What was different in the order call, and their own words."""
    if call.status != "changed":
        return None
    facts = {step: shown(step, call.heard[step]) for step in STEPS if call.heard.get(step, {}).get("changed")}
    said = call.heard.get("last", {}).get("said")
    return {"facts": facts, "words": request.state.reader.read(said, spoken=call.language) if said else None}


def shown(step: str, given: dict | None) -> tuple[str, str]:
    """What stands on the card, and its colour. Nothing is filled in for what was not said."""
    if not given:
        return "Not said", "off"
    if given.get("unclear"):
        return "Not clear", "wait"
    if step == STOCK:
        return {"yes": ("Yes", "good"), "some": ("Only a part", "wait"), "no": ("No", "bad")}[given["is"]]
    if step == PRICE:
        return f"{rules.money(given['paise'])} {'each' if given['for'] == 'one' else 'for all'}", ""
    if step == DAY:
        return f"{datetime.fromisoformat(given['day']):%d %b}", ""
    return (rules.money(given["paise"]), "") if given["paise"] else ("Free", "good")


def is_counted(unit: str) -> bool:
    words = unit.split()
    return words[-1] in COUNTED and not LOADS & set(words)


def whole_sum(ask: SupplyAsk, call: SupplierCall) -> int | None:
    """Price and delivery together, in paise, only if both were clear and are for everything."""
    price, charge, (count, unit) = call.heard.get(PRICE, {}), call.heard.get(CHARGE, {}), number_of(ask.quantity)
    if not price.get("paise") or charge.get("paise") is None or (price["for"] == "one" and not (count and (not unit or is_counted(unit)))):
        return None
    if call.heard.get(STOCK, {}).get("is") == "some":
        return None
    return round(price["paise"] * (count if price["for"] == "one" else 1)) + charge["paise"]


def has_tax(call: SupplierCall) -> str:
    return call.heard.get(CONDITION, {}).get(supplier_talk.TAX, "")


def condition_of(call: SupplierCall) -> str:
    kind = call.heard.get(CONDITION, {}).get("is")
    return CONDITIONS.get(has_tax(call) if kind == supplier_talk.TAX else kind, "")


def order_state(ask: SupplyAsk, call: SupplierCall) -> tuple[str, str]:
    """Ordered only after the supplier's clear yes."""
    if ask.state == "delivered":
        return ("Came, but not as ordered", "wait") if ask.differences else ("Delivered", "good")
    if ask.state == "ordered":
        return "Ordered", "good"
    if ask.state == "ordering":
        return "Waiting for the supplier", "wait"
    return ("Nothing ordered", "off") if ask.state == "closed" or call.status in ("no_answer", "busy", "hung_up") else STATUS[call.status]


def best_of(ask: SupplyAsk, cards: list[dict]) -> list[dict]:
    """The cheapest and the fastest of two or more usable answers. Only what was clear is compared, and a part is not the whole."""
    usable = [one for one in cards if one["can_pick"] or one["part"]]
    if ask.state != "asking" or len(usable) < 2:
        return []
    whole = [one for one in usable if one["call"].heard[STOCK]["is"] == "yes"]
    sums = [(one["sum"], one) for one in whole if one["sum"] is not None and not one["tax"]]
    days = [(day, one) for one in whole if (day := day_of(one["call"]))]
    found = []
    for name, same, given, show in (("Cheapest", "Same price", sums, rules.money), ("Fastest", "Same day", days, lambda day: f"{day:%d %b}")):
        if len(given) < 2:
            continue
        best = min(value for value, _ in given)
        winners = [one for value, one in given if value == best]
        named = winners if len(winners) < len(given) else []
        found.append({
            "label": name if named else same, "value": show(best), "names": [one["supplier"].name for one in named], "conditions": [one["condition"] for one in named], "late": all(is_late(ask, one["call"]) for one in winners), "left_out": [one["supplier"].name for one in usable if all(one is not other for _, other in given)],
        })
    return found


def day_of(call: SupplierCall) -> date | None:
    day = call.heard.get(DAY, {}).get("day")
    return date.fromisoformat(day) if day else None


def is_late(ask: SupplyAsk, call: SupplierCall) -> bool:
    """They named a day after the one it is needed on."""
    day = day_of(call)
    return bool(day and ask.needed_on and day > ask.needed_on)


@router.post("/ask/{report_id:int}")
def ask_suppliers(request: Request, session: Db, sarvam: Voice, now: Now, who: Who, report: Request_, supplier: Annotated[list[int] | None, Form()] = None):
    """Pressed by the manager, for the suppliers they ticked."""
    if not request.app.state.demo:
        raise HTTPException(409, NOT_SET_UP)
    chosen = [one for one in saved(session) if one.id in set(supplier or [])]
    if not 1 <= len(chosen) <= MOST_AT_ONCE:
        return show_ask(request, session, report, problem="Tick one to three suppliers first.")
    if refused := next((one for one in chosen if why_not(one)), None):
        raise HTTPException(409, f"{refused.name}: {why_not(refused)}")
    before = newest(session, report)
    if report.status not in CAN_BE_ASKED or (before and before.state != "closed"):
        return RedirectResponse(f"/suppliers/ask/{report.id}", 303)
    # Before anything is written, because a model may take a moment.
    named = {one.id: in_their_language(session, sarvam, report, one) for one in chosen}
    wanted = report.item, report.quantity, report.needed_on
    write_alone(session)
    before = newest(session, report)
    if wanted != (report.item, report.quantity, report.needed_on) or report.status not in CAN_BE_ASKED or (before and before.state != "closed"):
        return RedirectResponse(f"/suppliers/ask/{report.id}", 303)
    ask = SupplyAsk(report_id=report.id, item=report.item, quantity=report.quantity, needed_on=report.needed_on, asked_by=who, created_at=now, moved_at=now)
    session.add(ask)
    session.flush()
    for one in chosen:
        call = SupplierCall(ask_id=ask.id, supplier_id=one.id, language=one.language, what=named[one.id], created_at=now)
        session.add(call)
        session.flush()
        play_made_up(session, call, one, now)
    names = ", ".join(one.name for one in chosen)
    note(session, who, f"Asked the sample suppliers {names} about {supplier_talk.ask_text(ask)}")
    session.commit()
    return RedirectResponse(f"/suppliers/ask/{report.id}", 303)


def find_ask(session: Db, ask_id: int) -> SupplyAsk:
    ask = session.get(SupplyAsk, ask_id)
    if ask is None or session.get(Report, ask.report_id) is None:
        raise HTTPException(404, "No such question")
    return ask


FoundAsk = Annotated[SupplyAsk, Depends(find_ask)]


def move(session: Session, ask: SupplyAsk, before: str, after: str, now: datetime, **more) -> bool:
    """Only the first press counts."""
    moved = session.exec(update(SupplyAsk).where(SupplyAsk.id == ask.id, SupplyAsk.state == before).values(state=after, moved_at=now, **more))
    session.refresh(ask)
    return bool(moved.rowcount)


@router.post("/asks/{ask_id:int}/nobody")
def pick_nobody(session: Db, now: Now, who: Who, ask: FoundAsk):
    """Nothing is ordered, and the request stays as it was."""
    if move(session, ask, "asking", "closed", now):
        note(session, who, f"Picked no supplier for {supplier_talk.ask_text(ask)}")
    session.commit()
    return RedirectResponse(f"/suppliers/ask/{ask.report_id}", 303)


@router.post("/asks/{ask_id:int}/order")
def order(request: Request, session: Db, now: Now, who: Who, ask: FoundAsk, call_id: Annotated[int, Form()]):
    """The second press. Only then the supplier is called with the order."""
    report, picked = session.get(Report, ask.report_id), session.get(SupplierCall, call_id)
    if not request.app.state.demo:
        raise HTTPException(409, NOT_SET_UP)
    if picked is None or picked.ask_id != ask.id or not may_be_picked(picked):
        raise HTTPException(409, "This supplier cannot be picked")
    if report.status not in CAN_BE_ASKED or has_changed(ask, report):
        raise HTTPException(409, "The request has changed. Ask the suppliers again")
    supplier = session.get(Supplier, picked.supplier_id)
    if supplier.removed or why_not(supplier):
        raise HTTPException(409, f"{supplier.name}: {why_not(supplier) or 'was taken out'}")
    if move(session, ask, "asking", "ordering", now, picked=picked.id, picked_by=who):
        facts = {step: given for step, given in picked.heard.items() if step in (*STEPS, CONDITION)}
        call = SupplierCall(ask_id=ask.id, supplier_id=supplier.id, kind="order", language=picked.language, what=picked.what, heard=facts, created_at=now)
        session.add(call)
        session.flush()
        note(session, who, f"Picked {supplier.name} for {supplier_talk.ask_text(ask)}")
        if not was_played(picked, supplier):
            play_made_up(session, call, supplier, now)
        settle(session, call, now)
    session.commit()
    return RedirectResponse(f"/suppliers/ask/{ask.report_id}#order", 303)


def settle(session: Session, call: SupplierCall, now: datetime) -> None:
    """After an order call. Without a clear yes nothing is ordered, and the manager can pick again."""
    if call.kind != "order" or call.step != OVER:
        return
    ask, supplier = session.get(SupplyAsk, call.ask_id), session.get(Supplier, call.supplier_id)
    what = supplier_talk.ask_text(ask)
    if call.status != "ordered":
        take_over(session, ask, call)
        if move(session, ask, "ordering", "asking", now, picked=None):
            note(session, call_back.BY_AGENT, f"Nothing ordered from {supplier.name}: {STATUS[call.status][0].lower()}")
        return
    report = session.get(Report, ask.report_id, populate_existing=True)
    if report.status not in CAN_BE_ASKED or has_changed(ask, report):
        # The manager or the worker was faster than the supplier.
        call.status = "changed"
        session.add(call)
        if move(session, ask, "ordering", "closed", now):
            note(session, call_back.BY_AGENT, f"Nothing ordered from {supplier.name}: the request has changed")
        return
    if move(session, ask, "ordering", "ordered", now):
        note(session, call_back.BY_AGENT, f"Ordered {what} from {supplier.name}")
        tell_who_asked(session, ask, call, now)


def take_over(session: Session, ask: SupplyAsk, call: SupplierCall) -> None:
    """What they changed in the order call counts from now on, also for the comparison and the next call."""
    answered = session.get(SupplierCall, ask.picked) if ask.picked else None
    changed = {step: {key: value for key, value in given.items() if key != "changed"} for step, given in call.heard.items() if step in STEPS and given.get("changed")}
    if CONDITION in call.heard:
        changed[CONDITION] = call.heard[CONDITION]
    if answered and (call.status == "changed" or any(answered.heard.get(step) != given for step, given in changed.items())):
        answered.heard, answered.confirmed = answered.heard | changed, False
        session.add(answered)


def tell_who_asked(session: Session, ask: SupplyAsk, call: SupplierCall, now: datetime) -> None:
    """The request is approved with the order. The worker hears it on their next call, or if the manager calls them."""
    report = session.get(Report, ask.report_id)
    worker = session.get(Worker, report.worker_id)
    day, what = call.heard.get(DAY, {}).get("day"), report.spoken or rules.with_quantity(ask.item, ask.quantity)

    def coming(language: str, named: str) -> str:
        if not day:
            return supplier_talk.line(language, "coming_some_day", what=named)
        return supplier_talk.line(language, "coming", what=named, day=say_date(language, datetime.fromisoformat(day).date()))

    if report.status == "open":
        report.status, report.decided_at, report.decided_by = "approved", now, ask.picked_by
    # They may have heard the approval already. That it is coming is new.
    report.told_in_call = ""
    session.add(report)
    words = coming(ENGLISH, rules.with_quantity(ask.item, ask.quantity))
    call_back.write(session, report, "approved", words, coming(worker.language, what), ask.picked_by, now)


# The played call of the demo


def was_played(call: SupplierCall, supplier: Supplier) -> bool:
    """The visitor answered for this supplier, so they also answer the call with the order."""
    own = [given["said"] for given in MADE_UP.get(supplier.name, {}).get("answers", [])]
    return [one["text"] for one in call.talk if one["who"] == "supplier"] != own


def play_made_up(session: Session, call: SupplierCall, supplier: Supplier, now: datetime) -> None:
    """A sample supplier plays its part by itself, with stored readings. For anything else the visitor plays the supplier."""
    part = MADE_UP.get(supplier.name)
    if part is None or part["language"] != supplier.language or not same_thing(session.get(SupplyAsk, call.ask_id).item, part["answers_about"]):
        return
    if not part.get("picks_up", True):
        supplier_talk.ended(call, "no_answer")
        session.add(call)
        return
    supplier_talk.begin(session, call)
    today = rules.site_day(now)
    if call.kind == "order":
        says = [{"said": part["again"], "english": part["again_english"], "hindi": part.get("again_hindi"), "reads": part["again_reads"]}]
    else:
        says = part["answers"]
    for given in says:
        if call.step != OVER:
            supplier_talk.hear(session, None, call, given["said"], today, SupplierShape(**given["reads"]))
            session.merge(Translation(said=given["said"], language=ENGLISH, text=given["english"]))
            if given.get("hindi"):
                session.merge(Translation(said=given["said"], language=HINDI, text=given["hindi"]))


def played(request: Request, session: Db, call_id: int) -> SupplierCall:
    call = session.get(SupplierCall, call_id)
    if not request.app.state.demo or call is None or session.get(SupplyAsk, call.ask_id).state not in RUNNING:
        raise HTTPException(404, "There is no such call")
    return call


Played = Annotated[SupplierCall, Depends(played)]


@router.get("/calls/{call_id:int}/play")
def play_page(request: Request, session: Db, sarvam: Voice, now: Now, call: Played):
    lines = [one["text"] for one in call.talk if one["who"] == "line"]
    talking, ask, reader = call.status == "calling", session.get(SupplyAsk, call.ask_id), request.state.reader
    page = {
        "call": call, "supplier": session.get(Supplier, call.supplier_id), "site": session.get(Site, call.site_id), "talking": talking,
        "ringing": call.status == "waiting", "back": f"/suppliers/ask/{ask.report_id}", "status": STATUS[call.status],
        "meaning": supplier_play.meanings(reader, ask, call),
        "ready": [(one.says, supplier_play.meaning_of(call, one, reader.language)) for one in supplier_play.ready_answers(call, rules.site_day(now))] if talking else [],
        "clips": speak_on_the_line(session, sarvam, lines[-1], call.language) if talking and lines and sarvam.ready else [],
    }
    return templates.TemplateResponse(request, "supplier_play.html", page)


@router.post("/calls/{call_id:int}/play")
def play(
    request: Request, session: Db, sarvam: Voice, now: Now, call: Played,
    act: Annotated[Literal["again", "pick_up", "no_answer", "busy", "hang_up", "say"], Form()] = "say",
    words: Annotated[str, Form(max_length=300)] = "",
):
    """The visitor plays the supplier in their own words. It takes the same way as every call, only the phone is missing."""
    ask, was_over = session.get(SupplyAsk, call.ask_id), call.step == OVER
    if act == "again" and call.kind == "ask" and ask.state == "asking" and call.step == OVER and call.status != "no_calls":
        call.status, call.step, call.heard, call.talk, call.confirmed, call.created_at = "waiting", "", {}, [], False, now
    elif act == "pick_up" and call.status == "waiting":
        supplier_talk.begin(session, call)
    elif (act in ("no_answer", "busy") and call.status == "waiting") or (act == "hang_up" and call.status == "calling"):
        supplier_talk.ended(call, "hung_up" if act == "hang_up" else act)
    elif act == "say" and call.status == "calling":
        today = rules.site_day(now)
        ready = next((one for one in supplier_play.ready_answers(call, today) if one.says == words), None)
        if ready:
            keep_the_meaning(session, call, ready)
        supplier_talk.hear(session, sarvam, call, words, today, ready.reads if ready else None)
    session.add(call)
    if not was_over:
        # A late tap in a call that is over changes nothing.
        settle(session, call, now)
    session.commit()
    over = call.kind == "order" and call.step == OVER
    return RedirectResponse(f"/suppliers/ask/{ask.report_id}#order" if over else f"/suppliers/calls/{call.id}/play#now", 303)


def keep_the_meaning(session: Session, call: SupplierCall, ready: supplier_play.ReadyAnswer) -> None:
    """The card of this supplier shows it below their words."""
    for language in (ENGLISH, HINDI):
        if text := supplier_play.meaning_of(call, ready, language):
            session.merge(Translation(said=ready.says, language=language, text=text))


# On delivery


def waiting_orders(session: Session) -> list[SupplyAsk]:
    return list(session.exec(select(SupplyAsk).where(SupplyAsk.state == "ordered").order_by(SupplyAsk.id)).all())


def supplier_of(session: Session, ask: SupplyAsk) -> Supplier:
    return session.get(Supplier, session.get(SupplierCall, ask.picked).supplier_id)


def same_thing(one: str, other: str) -> bool:
    one, other = one.strip().lower(), other.strip().lower()
    return bool(one and other) and (one in other or other in one)


def orders_of(session: Session, names: list[str]) -> list[SupplyAsk]:
    return [ask for ask in waiting_orders(session) if any(same_thing(ask.item, name) for name in names)]


def on_order(session: Session, name: str) -> list[SupplyAsk]:
    """For a line of the stock only the very same name counts. White cement is not cement."""
    plain = name.strip().lower().removesuffix("s")
    return [ask for ask in waiting_orders(session) if ask.item.strip().lower().removesuffix("s") == plain]


def order_for(session: Session, supplier: str, names: list[str]) -> SupplyAsk | None:
    """The order this delivery belongs to: the same material from the same supplier."""
    return next((ask for ask in orders_of(session, names) if same_thing(supplier_of(session, ask).name, supplier)), None)


def still_waiting(session: Session, names: list[str]) -> list[str]:
    """The name on a delivery note can be missing or read wrong. Then no order is closed, and the manager is told."""
    return [f"The order for {ask.item} from {supplier_of(session, ask).name} stays open, this delivery note names another supplier or none" for ask in orders_of(session, names)]


def compared(ask: SupplyAsk, lines: list[tuple[str, int, str]]) -> list[str]:
    """What is different from the order. Quantities are whole thousandths. Nothing means that it fits."""
    count, unit = number_of(ask.quantity)
    mine = [(quantity, its_unit.strip().lower()) for name, quantity, its_unit in lines if same_thing(ask.item, name)]
    if not mine:
        return [f"{ask.item} was ordered and is not on this delivery note"]
    if not count:
        return ["The order named no quantity, so it cannot be compared"]
    if unit and any(unit.rstrip("s") != its_unit.rstrip("s") for _, its_unit in mine):
        return [f"Ordered in {unit}, this delivery note counts in {mine[0][1] or 'nothing named'}"]
    came, wanted = sum(quantity for quantity, _ in mine), round(count * 1000)
    if came != wanted:
        less = f"{abs(came - wanted) / 1000:g} {unit} {'less' if came < wanted else 'more'} than ordered"
        return [f"{ask.item}: {less.replace('  ', ' ')}"]
    return []


def on_challan(session: Session, challan: Challan) -> dict | None:
    """For the page of a delivery that waits to be checked: the order, and what is different in what was read."""
    if challan.state != "ready":
        done = session.exec(select(SupplyAsk).where(SupplyAsk.challan_id == challan.id)).first()
        return {"ask": done, "what": supplier_talk.ask_text(done), "supplier": supplier_of(session, done), "differences": done.differences} if done else None
    read = challan.read
    lines = [(str(one["name"]["value"]), amount_read(one["quantity"]["value"]), str(one["unit"]["value"])) for one in read["lines"]]
    names = [name for name, _, _ in lines]
    ask = order_for(session, str(read["supplier"]["value"]), names)
    if ask is None:
        waiting = still_waiting(session, names)
        return {"waiting": waiting} if waiting else None
    differences = compared(ask, lines)
    return {"ask": ask, "what": supplier_talk.ask_text(ask), "supplier": supplier_of(session, ask), "differences": differences}


def amount_read(value) -> int:
    try:
        return round(float(value) * 1000)
    except (TypeError, ValueError):
        return 0


def delivered(session: Session, challan_id: str, supplier: str, lines: list, now: datetime) -> list[str]:
    """After a person has saved the delivery: what they saved is compared, not what was read."""
    names = [name for name, _, _ in lines]
    ask = order_for(session, supplier, names)
    if ask is None:
        return still_waiting(session, names)
    differences = compared(ask, lines)
    move(session, ask, "ordered", "delivered", now, challan_id=challan_id, differences=differences)
    return differences
