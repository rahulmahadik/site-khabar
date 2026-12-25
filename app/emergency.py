from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import Session, func, select

from app import alerting
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now, Phones, Voice
from app.languages import VOICES
from app.models import Emergency, EmergencyAttempt, EmergencyCall
from app.templating import templates

router = APIRouter(prefix="/emergency", dependencies=[Depends(signed_in)])

# Most urgent first. The second word picks the colour.
STATUS = {
    "needs_help": ("Needs help", "bad"),
    "not_sent": ("Call not sent", "bad"),
    "failed": ("Call failed", "bad"),
    "no_answer": ("No answer", "bad"),
    "busy": ("Busy", "bad"),
    "no_result": ("No result yet", "bad"),
    "answered": ("Answered, not confirmed", "wait"),
    "sending": ("Sending", "wait"),
    "calling": ("Calling", "wait"),
    "waiting": ("Will be called", "wait"),
    "no_consent": ("Not called, has not agreed to calls", "off"),
    "sample": ("Not called, sample number", "off"),
    "safe": ("Safe", "good"),
}


def find(session: Db, emergency_id: str) -> Emergency:
    emergency = session.get(Emergency, emergency_id)
    if emergency is None:
        raise HTTPException(404, "No such alert")
    return emergency


Found = Annotated[Emergency, Depends(find)]


def shown_status(call: EmergencyCall, now: datetime) -> str:
    if call.answer:
        return call.answer
    if call.status in ("sending", "calling") and call.sent_at < now - alerting.NO_RESULT_AFTER:
        return "no_result"
    return call.status


def details(session: Session, emergency: Emergency, ready: bool, now: datetime) -> dict:
    calls = alerting.calls_of(session, emergency)
    tries = dict(
        session.exec(
            select(EmergencyAttempt.call_id, func.count()).group_by(EmergencyAttempt.call_id)
        ).all()
    )
    rows = [
        {"worker": worker, "key": shown_status(call, now), "tries": tries.get(call.id, 0)}
        for call, worker in calls
    ]
    rows.sort(key=lambda row: list(STATUS).index(row["key"]))
    return {
        "emergency": emergency,
        "rows": rows,
        "status": STATUS,
        "count": alerting.summary(calls),
        "left": alerting.how_many_left(session, emergency, now),
        "ready": ready,
    }


@router.get("")
def emergency_page(request: Request, session: Db, outbound: Phones, now: Now):
    emergency = alerting.latest(session)
    if emergency:
        page = details(session, emergency, outbound.ready, now)
    else:
        past = session.exec(
            select(Emergency)
            .where(Emergency.state == "ended")
            .order_by(Emergency.created_at.desc())
            .limit(5)
        ).all()
        page = {"past": past, "ready": outbound.ready}
    return templates.TemplateResponse(request, "emergency.html", page)


@router.get("/{emergency_id}")
def one_emergency(
    request: Request, session: Db, outbound: Phones, now: Now, emergency: Found
):
    """The whole page, or just the changing part when the page asks for an update."""
    template = "_emergency.html" if "HX-Request" in request.headers else "emergency.html"
    page = details(session, emergency, outbound.ready, now)
    return templates.TemplateResponse(request, template, page)


def back_to(emergency: Emergency) -> RedirectResponse:
    return RedirectResponse(f"/emergency/{emergency.id}", 303)


@router.post("", dependencies=[Depends(staff_only)])
def write(
    session: Db,
    sarvam: Voice,
    text: Annotated[str, Form(min_length=1, max_length=300)],
    language: Annotated[str, Form()],
):
    if language not in VOICES:
        raise HTTPException(422, "Choose a language from the list")
    emergency = alerting.latest(session) or alerting.write_draft(session, sarvam, text, language)
    return back_to(emergency)


@router.post("/{emergency_id}/call", dependencies=[Depends(staff_only)])
def call(session: Db, outbound: Phones, now: Now, who: Who, emergency: Found):
    if not outbound.ready:
        raise HTTPException(409, "Calling is not set up")
    alerting.start(session, outbound, emergency, now, who)
    return back_to(emergency)


@router.post("/{emergency_id}/again", dependencies=[Depends(staff_only)])
def call_again(session: Db, outbound: Phones, now: Now, who: Who, emergency: Found):
    if emergency.state == "calling":
        note(session, who, f"Called again for the emergency alert: {emergency.text}")
        alerting.call_everyone_left(session, outbound, emergency, now)
    return back_to(emergency)


@router.post("/{emergency_id}/end", dependencies=[Depends(staff_only)])
def end(session: Db, now: Now, who: Who, emergency: Found):
    alerting.close(session, emergency, now, who)
    return RedirectResponse("/emergency", 303)
