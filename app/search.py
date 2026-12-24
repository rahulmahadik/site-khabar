"""One box that looks through workers, reports, calls, stock and gear."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlmodel import Session, col, or_, select

from app import rules
from app.auth import signed_in
from app.deps import Db
from app.models import Call, GearIssue, Report, StockItem, Turn, Worker
from app.templating import templates
from app.topics import LABELS, NEED_ANSWER

router = APIRouter(prefix="/search", dependencies=[Depends(signed_in)])

MAX_EACH = 10


def like(column, words: str):
    """Letters such as % are looked for as they are."""
    return col(column).icontains(words, autoescape=True)


def find_all(session: Session, words: str) -> list[tuple[str, list[dict]]]:
    digits = "".join(character for character in words if character.isdigit())
    by_number = [Worker.number == int(digits)] if digits and len(digits) <= 6 else []
    by_phone = [col(Worker.phone).endswith(digits)] if len(digits) >= 4 else []
    people = session.exec(
        select(Worker)
        .where(or_(like(Worker.name, words), like(Worker.trade, words), *by_number, *by_phone))
        .order_by(Worker.name)
        .limit(MAX_EACH)
    )
    reports = session.exec(
        select(Report, Worker)
        .join(Worker, Worker.id == Report.worker_id)
        .where(or_(*(like(column, words) for column in (Report.summary, Report.summary_en, Report.item))))
        .order_by(Report.id.desc())
        .limit(MAX_EACH)
    )
    turns = session.exec(
        select(Turn, Call, Worker)
        .join(Call, Call.id == Turn.call_id)
        .outerjoin(Worker, Worker.id == Call.worker_id)
        .where(like(Turn.said, words))
        .order_by(Turn.started_at.desc())
        .limit(MAX_EACH)
    )
    materials = session.exec(select(StockItem).where(like(StockItem.name, words)).limit(MAX_EACH))
    gear = session.exec(
        select(GearIssue, Worker)
        .join(Worker, Worker.id == GearIssue.worker_id)
        .where(like(GearIssue.item, words), GearIssue.status == "out")
        .limit(MAX_EACH)
    )
    groups = [
        (
            "Workers",
            [
                {"title": worker.label, "text": worker.trade, "path": f"/workers/{worker.id}", "icon": "users"}
                for worker in people
            ],
        ),
        (
            "Reports and requests",
            [
                {
                    "title": rules.describe_request(report) if report.topic in NEED_ANSWER else LABELS[report.topic],
                    "text": f"{worker.label}: {report.summary_en or report.summary}",
                    "path": "/requests" if report.topic in NEED_ANSWER else f"/workers/{worker.id}?kind=reports",
                    "icon": "file-text",
                }
                for report, worker in reports
            ],
        ),
        (
            "Calls",
            [
                {
                    "title": worker.label if worker else "Unknown number",
                    "text": turn.said,
                    "path": f"/calls/{call.id}",
                    "icon": "phone",
                }
                for turn, call, worker in turns
            ],
        ),
        (
            "Stock and gear",
            [{"title": item.name, "text": "In stock", "path": "/stock", "icon": "package"} for item in materials]
            + [
                {"title": issue.item, "text": f"With {worker.label}", "path": "/gear", "icon": "hard-hat"}
                for issue, worker in gear
            ],
        ),
    ]
    return [(title, found) for title, found in groups if found]


@router.get("")
def search_page(request: Request, session: Db, q: Annotated[str, Query(max_length=80)] = ""):
    words = q.strip()
    page = {"q": words, "groups": find_all(session, words) if words else []}
    return templates.TemplateResponse(request, "search.html", page)
