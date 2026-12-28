"""The stock register. Material comes in by hand or from a photo of the delivery note."""

import secrets
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import Field, field_validator
from sqlmodel import Session, func, select, update

from app import supplier_talk, suppliers
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.budget import LimitReached
from app.db import write_alone
from app.deps import Db, Now, Voice, site_now
from app.forms import ConsoleForm, Given, check
from app.models import Challan, StockItem, StockUpdate
from app.samples import CHALLAN
from app.sarvam import SarvamUnavailable
from app.templating import templates
from app.visits import deliveries

router = APIRouter(prefix="/stock", dependencies=[Depends(signed_in)])

MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_QUANTITY = 10_000_000
MAX_LINES = 50
SURE_ENOUGH = 0.8
KINDS = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png", b"%PDF-": "application/pdf"}


def thousandths(given: str) -> int:
    """Quantities are kept as whole thousandths, so nothing is lost to rounding."""
    try:
        amount = Decimal(str(given).replace(",", "").strip())
    except InvalidOperation:
        raise ValueError("Enter a number.") from None
    if not amount.is_finite() or not 0 <= amount <= MAX_QUANTITY:
        raise ValueError("Enter a number of zero or more.")
    return int((amount * 1000).to_integral_value())


class ItemForm(ConsoleForm):
    name: str = Field(min_length=1, max_length=60)
    unit: str = Field(min_length=1, max_length=20)
    low_at: int

    read_low_at = field_validator("low_at", mode="before")(thousandths)


class MoveForm(ConsoleForm):
    kind: Literal["used", "received"]
    quantity: int = Field(gt=0)

    read_quantity = field_validator("quantity", mode="before")(thousandths)


def levels(session: Session) -> list[dict]:
    total = func.coalesce(func.sum(StockUpdate.change), 0)
    rows = session.exec(
        select(StockItem, total)
        .outerjoin(StockUpdate, StockUpdate.item_id == StockItem.id)
        .group_by(StockItem.id)
        .order_by(func.lower(StockItem.name))
    ).all()
    return [
        {"item": item, "left": left, "low": item.low_at > 0 and left <= item.low_at}
        for item, left in rows
    ]


def find_item(session: Session, name: str) -> StockItem | None:
    return session.exec(
        select(StockItem).where(func.lower(StockItem.name) == name.strip().lower())
    ).first()


def show(request: Request, session: Session, status: int = 200, **more):
    recent = session.exec(
        select(StockUpdate, StockItem)
        .join(StockItem, StockItem.id == StockUpdate.item_id)
        .order_by(StockUpdate.at.desc(), StockUpdate.id.desc())
        .limit(15)
    ).all()
    waiting = session.exec(
        select(Challan).where(Challan.state.in_(("reading", "ready"))).order_by(Challan.created_at)
    ).all()
    listed = levels(session)
    ordered = {level["item"].id: [supplier_talk.ask_text(ask) for ask in suppliers.on_order(session, level["item"].name)] for level in listed}
    in_list = {one for ones in ordered.values() for one in ones}
    others = [text for ask in suppliers.waiting_orders(session) if (text := supplier_talk.ask_text(ask)) not in in_list]
    page = {"levels": listed, "ordered": ordered, "other_orders": others, "recent": recent, "waiting": waiting, "deliveries": deliveries(session), "given": {}, "problems": {}}
    return templates.TemplateResponse(request, "stock.html", page | more, status_code=status)


@router.get("")
def stock_page(request: Request, session: Db):
    return show(request, session)


@router.post("/items", dependencies=[Depends(staff_only)])
def add_item(request: Request, session: Db, who: Who, given: Given):
    form, problems = check(ItemForm, given)
    write_alone(session)
    if form and find_item(session, form.name):
        problems = {"name": "This material is already in the list."}
    if problems:
        session.rollback()
        return show(request, session, 422, given=given, problems=problems)
    session.add(StockItem(name=form.name, unit=form.unit, low_at=form.low_at))
    note(session, who, f"Added {form.name} to stock")
    session.commit()
    return RedirectResponse("/stock", 303)


@router.post("/items/{item_id}", dependencies=[Depends(staff_only)])
def move(request: Request, session: Db, who: Who, item_id: int, given: Given):
    item = session.get(StockItem, item_id)
    if item is None:
        raise HTTPException(404, "No such material")
    form, problems = check(MoveForm, given)
    write_alone(session)
    left = next(level["left"] for level in levels(session) if level["item"].id == item_id)
    if form and form.kind == "used" and form.quantity > left:
        problems = {"quantity": "That is more than what is left."}
    if problems:
        session.rollback()
        return show(request, session, 422, moving=item_id, move_problems=problems)
    change = form.quantity if form.kind == "received" else -form.quantity
    session.add(StockUpdate(item_id=item.id, change=change, source="console"))
    amount = f"{form.quantity / 1000:g} {item.unit}"
    note(session, who, f"{form.kind.capitalize()} {amount} of {item.name}")
    session.commit()
    return RedirectResponse("/stock", 303)


@router.post("/challans", dependencies=[Depends(staff_only)])
def upload(request: Request, session: Db, sarvam: Voice, photo: UploadFile | None = None, made_up: Annotated[str, Form()] = ""):
    if made_up and request.app.state.demo:
        return wait_for_check(session, "sample", state="ready", read=tidy(CHALLAN | {"day": site_now().date().isoformat()}, {}))
    content = photo.file.read(MAX_PHOTO_BYTES + 1) if photo else b""
    kind = next((kind for start, kind in KINDS.items() if content.startswith(start)), None)
    # A PDF can have many pages, and each one costs.
    if request.app.state.visitor and kind == "application/pdf":
        return show(request, session, 422, photo_problem="The demo reads photos only. Choose a JPEG or PNG file.")
    if kind is None:
        return show(request, session, 422, photo_problem="Choose a JPEG, PNG or PDF file.")
    if len(content) > MAX_PHOTO_BYTES:
        return show(request, session, 413, photo_problem="That file is over 10 MB.")
    try:
        job_id = sarvam.read_challan(content, kind)
    except LimitReached:
        raise
    except SarvamUnavailable:
        problem = "The photo could not be sent for reading. Nothing was saved. Try again."
        return show(request, session, 503, photo_problem=problem)
    return wait_for_check(session, job_id)


def wait_for_check(session: Session, job_id: str, **more) -> RedirectResponse:
    challan = Challan(id=secrets.token_urlsafe(8), job_id=job_id, **more)
    session.add(challan)
    session.commit()
    return RedirectResponse(f"/stock/challans/{challan.id}", 303)


def find_challan(session: Db, challan_id: str) -> Challan:
    challan = session.get(Challan, challan_id)
    if challan is None:
        raise HTTPException(404, "No such delivery note")
    return challan


Found = Annotated[Challan, Depends(find_challan)]


def tidy(result: dict, marks: dict) -> dict:
    """Keeps what was read, and marks every field that needs a second look."""

    def sure(mark) -> bool:
        return isinstance(mark, dict) and (mark.get("confidence") or 0) >= SURE_ENOUGH

    line_marks = marks.get("items") or []
    lines = []
    for number, line in enumerate((result.get("items") or [])[:MAX_LINES]):
        mark = line_marks[number] if number < len(line_marks) else {}
        lines.append(
            {
                key: {"value": line.get(key) if line.get(key) is not None else "", "sure": sure(mark.get(key))}
                for key in ("name", "quantity", "unit")
            }
        )
    heads = ("supplier", "number", "day")
    return {key: {"value": result.get(key) or "", "sure": sure(marks.get(key))} for key in heads} | {
        "lines": lines
    }


@router.get("/challans/{challan_id}")
def challan_page(request: Request, session: Db, sarvam: Voice, challan: Found):
    if challan.state == "reading":
        try:
            answer = sarvam.challan_result(challan.job_id)
        except SarvamUnavailable:
            answer = None
        if answer:
            read = tidy(answer.result, answer.annotations) if answer.result.get("items") else None
            # Another tab may have read and saved it in the meantime.
            still = update(Challan).where(Challan.id == challan.id, Challan.state == "reading")
            session.exec(still.values(state="ready" if read else "failed", read=read))
            session.commit()
    names = session.exec(select(StockItem.name).order_by(StockItem.name)).all()
    template = "_challan.html" if "HX-Request" in request.headers else "challan.html"
    return templates.TemplateResponse(request, template, {"challan": challan, "names": names, "problems": {}, "order": suppliers.on_challan(session, challan)})


@router.post("/challans/{challan_id}/cancel", dependencies=[Depends(staff_only)])
def cancel(session: Db, challan: Found):
    session.exec(update(Challan).where(Challan.id == challan.id, Challan.state != "saved").values(state="cancelled"))
    session.commit()
    return RedirectResponse("/stock", 303)


def read_lines(given) -> tuple[list[tuple[str, int, str]], dict[str, str]]:
    lines, problems = [], {}
    for number in range(MAX_LINES):
        name = str(given.get(f"name-{number}", "")).strip()[:60]
        unit = str(given.get(f"unit-{number}", "")).strip()[:20]
        amount = str(given.get(f"quantity-{number}", "")).strip()
        if not name and not amount:
            continue
        try:
            quantity = thousandths(amount)
            if not (name and unit and quantity):
                raise ValueError("Fill in the material, quantity and unit, or empty the line.")
            lines.append((name, quantity, unit))
        except ValueError as problem:
            problems[str(number)] = str(problem)
    return lines, problems


def already_saved(session: Session, supplier: str, number: str) -> bool:
    same = Challan.state == "saved", Challan.supplier == supplier, Challan.number == number
    return bool(number) and session.exec(select(Challan.id).where(*same)).first() is not None


def as_day(given: str) -> date | None:
    try:
        return date.fromisoformat(given)
    except ValueError:
        return None


@router.post("/challans/{challan_id}", dependencies=[Depends(staff_only)])
def save_challan(request: Request, session: Db, now: Now, who: Who, challan: Found, given: Given):
    lines, problems = read_lines(given)
    supplier = str(given.get("supplier", "")).strip()[:80]
    number = str(given.get("number", "")).strip()[:40]
    if not lines and not problems:
        problems["all"] = "There is nothing to add."
    write_alone(session)
    units = {}
    for name, _quantity, unit in lines:
        item = find_item(session, name)
        counted_in = units.setdefault(name.lower(), item.unit if item else unit)
        if counted_in.lower() != unit.lower():
            known_as = item.name if item else name
            problems["all"] = f"{known_as} is counted in {counted_in}, not {unit}. Change the line to match."
    if already_saved(session, supplier, number):
        problems["all"] = "This delivery note from this supplier is already in stock."
    if problems:
        session.rollback()
        page = {"challan": challan, "names": [], "problems": problems, "given": given, "order": suppliers.on_challan(session, challan)}
        return templates.TemplateResponse(request, "challan.html", page, status_code=422)

    claimed = session.exec(
        update(Challan)
        .where(Challan.id == challan.id, Challan.state == "ready")
        .values(
            state="saved",
            supplier=supplier,
            number=number,
            day=as_day(str(given.get("day", ""))) or now.date(),
        )
    )
    if claimed.rowcount:
        for name, quantity, unit in lines:
            item = find_item(session, name) or StockItem(name=name, unit=unit)
            session.add(item)
            session.flush()
            session.add(
                StockUpdate(item_id=item.id, change=quantity, source="challan", challan_id=challan.id)
            )
        count = f"{len(lines)} {'line' if len(lines) == 1 else 'lines'}"
        differences = suppliers.delivered(session, challan.id, supplier, lines, now)
        note(session, who, f"Added a delivery from {supplier or 'an unnamed supplier'} to stock, {count}" + (f". {'. '.join(differences)}" if differences else ""))
    session.commit()
    return RedirectResponse("/stock", 303)
