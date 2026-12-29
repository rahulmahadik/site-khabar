"""Every call, what was said in it, and which records came out of it."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session, or_, select

from app import records, rules, visits
from app.auth import not_for_guests, signed_in
from app.callers import is_blocked
from app.deps import Db
from app.models import Attendance, Call, CallEnd, DayTimes, EmergencyCall, Report, Ride, Turn, Visit, Worker
from app.reading import Reader, Words
from app.templating import templates
from app.topics import LABELS, NEED_ANSWER

router = APIRouter(prefix="/calls", dependencies=[Depends(signed_in), Depends(not_for_guests)])

LIST_LENGTH = 50
Show = Literal["all", "phone", "app", "browser"]


@router.get("")
def calls_page(request: Request, session: Db, show: Show = "all"):
    query = (
        select(Call, Worker, CallEnd)
        .outerjoin(Worker, Worker.id == Call.worker_id)
        .outerjoin(CallEnd, CallEnd.call_id == Call.id)
        .order_by(Call.created_at.desc())
        .limit(LIST_LENGTH)
    )
    if show != "all":
        query = query.where(Call.source == show)
    from_app = session.exec(select(Call.id).where(Call.source == "app")).first()
    page = {
        "calls": session.exec(query).all(),
        "chips": [("all", "All"), ("phone", "Phone"), *([("app", "App")] if from_app else []), ("browser", "Browser")],
        "show": show,
    }
    return templates.TemplateResponse(request, "calls.html", page)


ROLL_CALL = {"safe": "Roll-call: safe", "needs_help": "Roll-call: needs help", "": "Roll-call: answer not clear"}


def saved_records(session: Session, reader: Reader, call_id: str, language: str) -> list[tuple[str, str, Words | None]]:
    attendance = session.exec(select(Attendance).where(Attendance.call_id == call_id)).all()
    reports = session.exec(select(Report).where(Report.call_id == call_id, Report.status != "cancelled")).all()
    told = or_(DayTimes.came_call_id == call_id, DayTimes.left_call_id == call_id)
    times = session.exec(select(DayTimes).where(told)).all()
    rides = session.exec(select(Ride).where(Ride.call_id == call_id).order_by(Ride.id)).all()
    answers = session.exec(select(EmergencyCall).where(EmergencyCall.rang_back == call_id)).all()
    told_outside = session.exec(select(Visit).where(Visit.call_id == call_id).order_by(Visit.id)).all()
    return [
        *((ROLL_CALL[row.answer], "", reader.read(row.said, spoken=language)) for row in answers),
        *(("Attendance", records.describe(row).capitalize(), None) for row in attendance),
        *((LABELS["times"], records.describe(row), None) for row in times),
        *((LABELS["transport"], records.describe(ride), None) for ride in rides),
        *(
            (
                LABELS[report.topic],
                rules.describe_request(report) if report.topic in NEED_ANSWER else "",
                reader.read(report.summary, report.summary_en, language) if report.summary or report.summary_en else None,
            )
            for report in reports
        ),
        *((visits.ABOUT[visit.about], visit.name_en or visit.name, reader.read(visit.summary, visit.summary_en, visit.language)) for visit in told_outside),
    ]


@router.get("/{call_id:path}")
def one_call(request: Request, session: Db, call_id: str):
    call = session.get(Call, call_id)
    if call is None:
        raise HTTPException(404, "No such call")
    end = session.get(CallEnd, call.id)
    turns = session.exec(select(Turn).where(Turn.call_id == call.id, Turn.said != "").order_by(Turn.started_at))
    reader, lines = request.state.reader, end.transcript if end else []
    for turn in turns:
        lines = [*lines, {"who": "worker", "text": turn.said}, {"who": "line", "text": turn.reply}]
    page = {
        "call": call,
        "worker": session.get(Worker, call.worker_id) if call.worker_id else None,
        "end": end,
        "blocked": is_blocked(session, call.phone),
        "lines": [(line["who"], reader.read(line["text"], spoken=call.language)) for line in lines if line["text"]],
        "records": saved_records(session, reader, call.id, call.language),
    }
    return templates.TemplateResponse(request, "call.html", page)
