from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import StringConstraints
from sqlmodel import Session, select

from app import alerting, roll_call
from app.audit import Who, note
from app.auth import signed_in, staff_only
from app.deps import Db, Now, Phones, Voice
from app.languages import VOICES
from app.models import Emergency, EmergencyCall
from app.outbound import Outbound
from app.templating import templates

router = APIRouter(prefix="/emergency", dependencies=[Depends(signed_in)])

# Most urgent first. The second word picks the colour.
STATUS = {
    "needs_help": ("Needs help", "bad"),
    "unclear": ("Answer not clear", "bad"),
    "not_sent": ("Call not sent", "bad"),
    "failed": ("Call failed", "bad"),
    "no_answer": ("No answer", "bad"),
    "busy": ("Busy", "bad"),
    "over_limit": ("Not called, the limit is reached", "bad"),
    "no_result": ("No result yet", "bad"),
    "answered": ("Answered, not confirmed", "wait"),
    "sending": ("Sending", "wait"),
    "calling": ("Calling", "wait"),
    "waiting": ("Will be called", "wait"),
    "no_consent": ("Not called, has not agreed to calls", "off"),
    "sample": ("Not called, sample number", "off"),
    "not_on_test_list": ("Not called, this is a test. Would be called in real use", "off"),
    "stopped": ("Not called, the alert was stopped", "off"),
    "safe": ("Safe", "good"),
}


def find(session: Db, emergency_id: str) -> Emergency:
    emergency = session.get(Emergency, emergency_id)
    if emergency is None:
        raise HTTPException(404, "No such alert")
    return emergency


Found = Annotated[Emergency, Depends(find)]


def shown_status(call: EmergencyCall, emergency: Emergency, full: bool, now: datetime) -> str:
    if call.answer:
        return call.answer
    if call.status == "waiting" and emergency.state in ("ended", "cancelled"):
        return "stopped"
    if call.status == "waiting" and full:
        return "over_limit"
    if call.status in ("sending", "calling") and call.sent_at < now - alerting.NO_RESULT_AFTER:
        return "unclear" if call.unclear else "no_result"
    return "unclear" if call.unclear and call.status not in ("sending", "calling") else call.status


def details(request: Request, session: Session, emergency: Emergency, outbound: Outbound, now: datetime) -> dict:
    if emergency.mode == "demo" and emergency.state == "calling":
        roll_call.play(session, emergency, now)
    calls = alerting.calls_of(session, emergency)
    full = emergency.state == "calling" and emergency.mode != "demo" and alerting.placed(session, emergency) >= outbound.most_for_an_alert
    rows = [
        {"worker": worker, "call": call, "key": shown_status(call, emergency, full, now), "tries": call.sends, "here": call.here}
        for call, worker in calls
    ]
    rows.sort(key=lambda row: list(STATUS).index(row["key"]))
    return {
        "emergency": emergency,
        "rows": rows,
        "status": STATUS,
        "count": alerting.summary(calls),
        "to_call": sum(call.status == "waiting" for call, _ in calls),
        "not_sent": sum(call.status == "not_sent" for call, _ in calls),
        "limit": outbound.most_for_an_alert if full else 0,
    } | how_it_calls(request, outbound)


def how_it_calls(request: Request, outbound: Outbound) -> dict:
    demo = request.app.state.demo
    listed = None if demo else outbound.test_numbers
    return {"demo": demo, "ready": demo or outbound.ready, "test_numbers": None if listed is None else len(listed)}


@router.get("")
def emergency_page(request: Request, session: Db, outbound: Phones, now: Now):
    emergency = alerting.latest(session)
    if emergency:
        page = details(request, session, emergency, outbound, now)
    else:
        past = session.exec(
            select(Emergency)
            .where(Emergency.state == "ended")
            .order_by(Emergency.created_at.desc())
            .limit(5)
        ).all()
        page = {"past": past} | how_it_calls(request, outbound)
    return templates.TemplateResponse(request, "emergency.html", page)


@router.get("/{emergency_id}")
def one_emergency(
    request: Request, session: Db, outbound: Phones, now: Now, emergency: Found
):
    """The whole page, or just the changing part when the page asks for an update."""
    template = "_emergency.html" if "HX-Request" in request.headers else "emergency.html"
    page = details(request, session, emergency, outbound, now)
    return templates.TemplateResponse(request, template, page)


def back_to(emergency: Emergency) -> RedirectResponse:
    return RedirectResponse(f"/emergency/{emergency.id}", 303)


@router.post("", dependencies=[Depends(staff_only)])
def write(
    request: Request,
    session: Db,
    sarvam: Voice,
    outbound: Phones,
    now: Now,
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300), Form()],
    language: Annotated[str, Form()],
):
    if language not in VOICES:
        raise HTTPException(422, "Choose a language from the list")
    emergency = alerting.latest(session)
    if emergency is None:
        emergency = alerting.write_draft(session, sarvam, outbound, text, language, now, request.app.state.demo)
    return back_to(emergency)


@router.post("/{emergency_id}/call", dependencies=[Depends(staff_only)])
def call(request: Request, session: Db, outbound: Phones, now: Now, who: Who, emergency: Found, background: BackgroundTasks):
    demo = request.app.state.demo
    if not outbound.ready and not demo:
        raise HTTPException(409, "Calling is not set up")
    mode = "demo" if demo else "test" if outbound.test_numbers is not None else ""
    if alerting.start(session, emergency, now, who, mode) and not demo:
        background.add_task(alerting.place_calls, request.app.state.engine, outbound, now)
    return back_to(emergency)


@router.post("/{emergency_id}/again", dependencies=[Depends(staff_only)])
def call_again(request: Request, session: Db, outbound: Phones, now: Now, who: Who, emergency: Found, background: BackgroundTasks):
    """For calls that could not be sent. Everyone who does not answer is called once more without this."""
    if emergency.state == "calling" and alerting.send_again(session, emergency):
        note(session, who, f"Called again for the emergency alert: {emergency.text}")
        session.commit()
        background.add_task(alerting.place_calls, request.app.state.engine, outbound, now)
    return back_to(emergency)


@router.post("/{emergency_id}/end", dependencies=[Depends(staff_only)])
def end(session: Db, now: Now, who: Who, emergency: Found):
    if emergency.mode == "demo" and emergency.state == "calling":
        roll_call.play(session, emergency, now)
    alerting.close(session, emergency, now, who)
    return RedirectResponse("/emergency", 303)
