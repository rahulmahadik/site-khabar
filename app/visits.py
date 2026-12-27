"""People from outside: a delivery driver, a supplier, a neighbour or a client. What they tell never changes attendance,
wages, stock or issues by itself."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, delete, func, select

from app.audit import Who, note
from app.auth import manager_only, not_for_guests, signed_in, staff_only
from app.deps import Db, Now
from app.identity import plain
from app.models import Call, CallEnd, Report, Site, Turn, Visit
from app.reading import forget
from app.sites import this_site
from app.templating import templates

router = APIRouter(prefix="/visitors", dependencies=[Depends(signed_in), Depends(not_for_guests)])

ABOUT = {
    "delivery": "Delivery", "feedback": "Feedback", "complaint": "Complaint", "work": "Looking for work", "question": "Question",
    "other": "Other",
}
LOW = 2
MOST_SHOWN = 100
Show = Literal["open", "follow_up", "closed"]


def site_named(session: Session, name: str) -> int | None:
    sites = session.exec(select(Site)).all()
    if len(sites) == 1:
        return sites[0].id
    return next((site.id for site in sites if name and plain(site.name) == plain(name)), None)


def needs_follow_up(about: str, rating: int | None) -> bool:
    return about == "complaint" or (rating is not None and rating <= LOW)


def keep(session: Session, call: Call, draft: dict, now: datetime, follow_up: bool = False, call_back: bool = False) -> None:
    fields = draft["fields"]
    session.add(
        Visit(
            draft_id=draft["id"], site_id=site_named(session, fields["site"]), name=fields["name"], name_en=fields["name_en"],
            about=fields["about"], said="\n".join(draft["said"]), summary=fields["summary"], summary_en=fields["summary_en"],
            rating=fields["rating"], language=call.language, phone=call.phone, source=call.source, call_id=call.id,
            follow_up=follow_up or call_back or needs_follow_up(fields["about"], fields["rating"]), call_back=call_back,
            created_at=now,
        )
    )


@router.get("")
def visitors_page(request: Request, session: Db, show: Show = "open"):
    is_shown = {
        "open": Visit.status == "open",
        "follow_up": (Visit.status == "open") & Visit.follow_up,
        "closed": Visit.status == "closed",
    }
    count = {key: session.exec(select(func.count()).select_from(Visit).where(rule)).one() for key, rule in is_shown.items()}
    rated, average = session.exec(select(func.count(Visit.rating), func.avg(Visit.rating))).one()
    found = session.exec(select(Visit).where(is_shown[show]).order_by(Visit.id.desc()).limit(MOST_SHOWN)).all()
    page = {
        "rows": [(visit, request.state.reader.read(visit.summary, visit.summary_en, visit.language)) for visit in found],
        "chips": [("open", "Open", count["open"]), ("follow_up", "To follow up", count["follow_up"]), ("closed", "Closed", count["closed"])],
        "total": count["open"] + count["closed"],
        "rated": rated,
        "average": average,
        "about": ABOUT,
        "show": show,
    }
    return templates.TemplateResponse(request, "visitors.html", page)


def find(session: Db, visit_id: int) -> Visit:
    visit = session.get(Visit, visit_id)
    if visit is None:
        raise HTTPException(404, "No such visitor")
    return visit


Found = Annotated[Visit, Depends(find)]


def close(visit: Visit, who: str, now: datetime) -> None:
    visit.status, visit.follow_up, visit.call_back, visit.decided_by, visit.decided_at = "closed", False, False, who, now


@router.post("/{visit_id}", dependencies=[Depends(staff_only)])
def change(session: Db, now: Now, who: Who, visit: Found, step: Annotated[Literal["close", "reopen", "follow_up", "issue", "delivery"], Form()]):
    if step == "close":
        close(visit, who, now)
        what = f"Closed what visitor {visit.id} told"
    elif step == "reopen":
        visit.status, visit.decided_by, visit.decided_at = "open", who, now
        what = f"Opened again what visitor {visit.id} told"
    elif step == "follow_up":
        visit.follow_up = not visit.follow_up
        what = f"{'Marked' if visit.follow_up else 'No longer marked'} visitor {visit.id} to follow up"
    elif step == "delivery":
        if visit.delivery_noted_at:
            return RedirectResponse("/visitors", 303)
        visit.delivery_noted_at = now
        close(visit, who, now)
        what = f"Noted a delivery from visitor {visit.id}"
    else:
        if visit.report_id:
            return RedirectResponse("/issues", 303)
        report = as_issue(session, visit, who, now)
        session.add(report)
        session.flush()
        visit.report_id = report.id
        close(visit, who, now)
        what = f"Made an issue of what visitor {visit.id} told"
    session.add(visit)
    note(session, who, what)
    session.commit()
    return RedirectResponse({"issue": "/issues", "delivery": "/stock"}.get(step, "/visitors"), 303)


def as_issue(session: Session, visit: Visit, who: str, now: datetime) -> Report:
    return Report(
        draft_id=str(uuid5(NAMESPACE_URL, f"visit {visit.id}")), topic="work_update", routed_to="supervisor", said=visit.said,
        summary=visit.summary, summary_en=visit.summary_en, from_outside=visit.name_en or visit.name or "A visitor",
        site_id=this_site(session).id, call_id=visit.call_id, source=visit.source, decided_by=who, created_at=now,
    )


@router.post("/{visit_id}/delete", dependencies=[Depends(manager_only)])
def remove(session: Db, who: Who, visit: Found):
    """Removes the words of the call as well. An issue made from it stays until it is removed as an issue."""
    # The change log keeps only the number of a visitor, so nothing about them is left there.
    said = {visit.said, visit.summary, visit.summary_en}
    number, call_id = visit.id, visit.call_id
    session.delete(visit)
    session.flush()
    others = select(Visit.id).where(Visit.call_id == call_id)
    if call_id and session.exec(others).first() is None:
        for turn in session.exec(select(Turn).where(Turn.call_id == call_id)):
            said |= {turn.said, turn.reply}
            turn.said = turn.reply = ""
            turn.record = None
            session.add(turn)
        if call := session.get(Call, call_id):
            call.guest = call.before = call.draft = None
            call.waiting, call.noted, call.last_line = [], [], ""
            session.add(call)
        session.exec(delete(CallEnd).where(CallEnd.call_id == call_id))
    forget(session, said)
    note(session, who, f"Deleted what visitor {number} told")
    session.commit()
    return RedirectResponse("/visitors", 303)


def deliveries(session: Session) -> list[Visit]:
    noted = select(Visit).where(Visit.delivery_noted_at.is_not(None))
    return list(session.exec(noted.order_by(Visit.delivery_noted_at.desc()).limit(5)))
