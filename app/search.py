"""One box that looks through pages, workers, requests, reports, calls, stock and gear."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlmodel import Session, col, or_, select

from app import rules
from app.auth import signed_in
from app.callers import with_giver
from app.deps import Db
from app.hindi import phrase
from app.models import Call, GearIssue, Report, StockItem, Turn, Worker
from app.reading import Reader
from app.templating import CLOSED_TO_GUESTS, MENU, templates
from app.topics import LABELS, NEED_ANSWER

router = APIRouter(prefix="/search", dependencies=[Depends(signed_in)])

MAX_EACH = 6
Words = Annotated[str, Query(max_length=80)]


def like(column, words: str):
    """Letters such as % are looked for as they are."""
    return col(column).icontains(words, autoescape=True)


def pages(words: str, can_edit: bool) -> list[dict]:
    """By their name in either language of the console."""
    return [
        {"title": label, "text": group, "path": path, "icon": icon}
        for group, items in MENU
        for path, label, icon in items
        if path != "/search" and (can_edit or path not in CLOSED_TO_GUESTS)
        if words.lower() in label.lower() or words in (phrase(label) or "")
    ][:MAX_EACH]


def workers(session: Session, words: str) -> list[dict]:
    digits = rules.digits_in(words)
    by_number = [Worker.number == int(digits)] if digits and len(digits) <= 6 else []
    by_phone = [col(Worker.phone).endswith(digits)] if len(digits) >= 4 else []
    found = session.exec(
        select(Worker)
        .where(or_(like(Worker.name, words), like(Worker.trade, words), *by_number, *by_phone))
        .order_by(Worker.name)
        .limit(MAX_EACH)
    )
    return [
        {
            "title": worker.label,
            "text": worker.trade,
            "phone": rules.mask_phone(worker.phone) if by_phone and worker.phone.endswith(digits) else "",
            "path": f"/workers/{worker.id}",
            "icon": "users",
        }
        for worker in found
    ]


def report_page(report: Report) -> str:
    if report.topic in NEED_ANSWER and report.status != "cancelled":
        return f"/requests?show={report.status}"
    if report.status in ("noted", "cancelled"):
        return f"/workers/{report.worker_id}?kind={'requests' if report.topic in NEED_ANSWER else 'reports'}"
    return f"/issues?topic={report.topic}&show={report.status}"


def reports(session: Session, reader: Reader, words: str, asked: bool) -> list[dict]:
    topics = [topic for topic, label in LABELS.items() if words.lower() in label.lower()]
    is_request = Report.topic.in_(NEED_ANSWER)
    found = session.exec(
        select(Report, Worker)
        .outerjoin(Worker, Worker.id == Report.worker_id)
        .where(
            is_request if asked else ~is_request,
            or_(
                Report.topic.in_(topics),
                *(like(column, words) for column in (Report.summary, Report.summary_en, Report.item)),
            ),
        )
        .order_by(Report.id.desc())
        .limit(MAX_EACH)
    )
    return [
        {
            "title": rules.describe_request(report) if asked else LABELS[report.topic],
            "who": worker.label,
            "words": reader.report(report, worker) if report.summary or report.summary_en else None,
            "path": report_page(report),
            "icon": "inbox" if asked else "triangle-alert" if report.danger else "file-text",
        }
        for report, worker in with_giver(found)
    ]


def calls(session: Session, reader: Reader, words: str) -> list[dict]:
    found = session.exec(
        select(Turn, Call, Worker)
        .join(Call, Call.id == Turn.call_id)
        .outerjoin(Worker, Worker.id == Call.worker_id)
        .where(like(Turn.said, words))
        .order_by(Turn.started_at.desc())
        .limit(MAX_EACH)
    )
    return [
        {
            "title": worker.label if worker else "Unknown number",
            "words": reader.read(turn.said, spoken=call.language),
            "path": f"/calls/{call.id}",
            "icon": "phone",
        }
        for turn, call, worker in found
    ]


def gear(session: Session, words: str) -> list[dict]:
    found = session.exec(
        select(GearIssue, Worker)
        .join(Worker, Worker.id == GearIssue.worker_id)
        .where(like(GearIssue.item, words), GearIssue.status == "out")
        .limit(MAX_EACH)
    )
    return [
        {"title": issue.item, "text": f"With {worker.label}", "path": "/gear", "icon": "hard-hat"}
        for issue, worker in found
    ]


def stock(session: Session, words: str) -> list[dict]:
    found = session.exec(select(StockItem).where(like(StockItem.name, words)).limit(MAX_EACH))
    return [{"title": item.name, "text": "In stock", "path": "/stock", "icon": "package"} for item in found]


def find_all(session: Session, reader: Reader, words: str, can_edit: bool) -> dict:
    groups = [
        ("Workers", workers(session, words)),
        ("Requests", reports(session, reader, words, asked=True)),
        ("Reports", reports(session, reader, words, asked=False)),
        ("Calls", calls(session, reader, words)),
        ("Stock", stock(session, words)),
        ("Safety gear", gear(session, words)),
        ("Pages", pages(words, can_edit)),
    ]
    return {"groups": [(title, found) for title, found in groups if found], "digits": rules.digits_in(words)}


@router.get("")
def search_page(request: Request, session: Db, q: Words = ""):
    return show(request, session, "search.html", q)


@router.get("/results")
def search_results(request: Request, session: Db, q: Words = ""):
    return show(request, session, "_search_results.html", q)


def show(request: Request, session: Session, page: str, q: str):
    words = q.strip()
    found = find_all(session, request.state.reader, words, request.state.can_edit) if words else {"groups": []}
    return templates.TemplateResponse(request, page, {"q": words} | found)
