"""The manager's side of the app: today, dangers, what is to check, requests and attendance. Everything that changes a
record is done by the same function as on the page of the console."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, delete, select

from app import (
    alarms,
    answers,
    attendance,
    call_back,
    emergency,
    issues,
    requests,
    review,
    rules,
    to_confirm,
    trends,
)
from app.audit import Who
from app.auth import digest, manager_only, new_session, prove, show_site, signed_in, staff_only, token_of
from app.callers import is_approved
from app.deps import Config, Db, Now, Phones, Voice, follow_up
from app.forms import read_parts
from app.hindi import phrase
from app.languages import HINDI
from app.models import Alert, Attendance, Emergency, LoginSession, Report, Review, Worker
from app.phone_app import facts
from app.reading import Words, translate_afterwards
from app.sarvam import SarvamUnavailable, hear_parts
from app.topics import LABELS, NEED_ANSWER
from app.waiting import waiting


def translate_later(request: Request, background: BackgroundTasks) -> None:
    """Runs after the answer. The next look at the screen then has the words in the reader's language."""
    state, reader = request.app.state, request.state.reader
    background.add_task(translate_afterwards, state.engine, state.sarvam, state.tried, reader.missing, reader.language)


opening = APIRouter(prefix="/api", tags=["app"])
router = APIRouter(prefix="/api", tags=["app"], dependencies=[Depends(signed_in), Depends(translate_later)])
MOST_SHOWN = 100
ABOUT = {("/attendance", "users"): "present", ("/issues", "triangle-alert"): "issues", ("/requests", "inbox"): "requests", ("/attendance", "clock"): "overtime"}


class SignIn(BaseModel):
    name: str = Field(default="", max_length=200)
    password: str = Field(max_length=200)


class ChosenSite(BaseModel):
    site_id: int


class AboutDanger(BaseModel):
    decision: Literal["handled", "real", "false_alarm"]


class AboutUnknown(BaseModel):
    decision: Literal["real", "not_real"]
    reason: str = Field(default="", max_length=200)


class AboutReport(BaseModel):
    decision: Literal["approved", "refused"]
    # Only for words nobody could place: whose they are and what they are about.
    worker_id: int | None = None
    topic: Literal["safety", "tools", "work_update", "wages"] | None = None


class AboutRequest(BaseModel):
    decision: Literal["approved", "refused", "question", "paid"]
    # A reason, or the question itself.
    words: str = Field(default="", max_length=call_back.MOST_WORDS)
    # The mark of the request as it stood on the screen.
    shown: str = ""


class DayWorked(BaseModel):
    day: date
    half_days: Literal[0, 1, 2]
    overtime_minutes: int = Field(default=0, ge=0, le=rules.MAX_OVERTIME_MINUTES)


def shown(request: Request, text: str) -> str:
    """Words of the console, in the language of the reader."""
    return (phrase(text) or text) if request.state.reader.language == HINDI else text


def as_told(words: Words | None) -> dict | None:
    return {"text": words.first, "original": words.original} if words else None


def done(answer: RedirectResponse) -> dict:
    """The pages offer a way back only if something was changed. Otherwise somebody else was faster."""
    return {"ok": True, "changed": "set-cookie" in answer.headers}


@opening.post("/session")
def sign_in(session: Db, settings: Config, now: Now, given: SignIn) -> dict:
    role, person, problem, status = prove(session, settings, now, given.name, given.password)
    if problem:
        raise HTTPException(status, problem)
    return {"token": new_session(session, now, role, person), "role": role}


@router.delete("/session")
def sign_out(request: Request, session: Db) -> dict:
    session.exec(delete(LoginSession).where(LoginSession.token_hash == digest(token_of(request))))
    session.commit()
    return {"ok": True}


@router.get("/session")
def who_is_it(request: Request) -> dict:
    state = request.state
    return {
        "who": shown(request, state.who), "role": state.role, "site": {"id": state.site.id, "name": state.site.name},
        "sites": [{"id": site.id, "name": site.name} for site in state.sites],
    }


@router.post("/site")
def choose_site(request: Request, session: Db, given: ChosenSite) -> dict:
    if given.site_id not in [site.id for site in request.state.sites]:
        raise HTTPException(404, "No such site")
    show_site(request, session, given.site_id)
    session.commit()
    return {"ok": True}


@router.get("/today")
def today(request: Request, session: Db, now: Now) -> dict:
    here = sum(is_approved(worker) for worker in session.exec(select(Worker)))
    counts = waiting(session)
    return {
        "day": now.date(), "site": request.state.site.name, "workers": here,
        "here": [
            {"id": worker.id, "name": worker.name, "half_days": half_days}
            for worker, half_days in session.exec(
                select(Worker, Attendance.half_days).join(Attendance, Attendance.worker_id == Worker.id)
                .where(Attendance.day == now.date()).order_by(Worker.name)
            )
        ],
        "numbers": [
            {"label": shown(request, one["label"]), "value": shown(request, one["shown"]), "note": shown(request, one["note"]), "tone": one["tone"],
             "about": ABOUT[one["path"], one["icon"]], "values": one["values"]}
            for one in trends.metrics(session, now.date(), here)
        ],
        "to_check": counts["/review"], "requests": counts["/requests"],
        "dangers": len(alarms.open_dangers(session)),
        "roll_call_is_on": session.exec(select(Emergency.id).where(Emergency.state == "calling")).first() is not None,
    }


def told_by(session: Session, alert: Alert) -> Worker | None:
    number = alert.worker_id or alert.claimed_by
    return session.get(Worker, number) if number else None


@router.get("/dangers")
def dangers(request: Request, session: Db) -> dict:
    """The most urgent first. Those told by someone who is not an approved worker come apart, as on the console."""
    found = []
    for group in alarms.open_dangers(session):
        alert, teller = group[0], told_by(session, group[0])
        people = [told_by(session, one) for one in group]
        found.append({
            "id": alert.id, "state": alert.state, "hurt": alert.hurt, "at": alert.created_at, "moved_at": alert.moved_at or alert.created_at,
            "words": as_told(request.state.reader.read(alert.said, spoken=teller.language if teller else "")),
            "told_by": list(dict.fromkeys(shown(request, one.label if one else "Unknown caller") for one in people)),
            # Shown only while somebody has to ring and ask, as on the console.
            "phone": alert.phone if request.state.can_edit and alert.state != alarms.LIVE and alert.phone.startswith("+") else "",
        })
    unknown = [
        {
            "id": row["alert"].id, "at": row["alert"].created_at, "words": [as_told(words) for words in row["words"]], "more": row["more"],
            "told_by": shown(request, row["worker"].label if row["worker"] else "Unknown caller"),
        }
        for row in to_confirm.rows(request, session)
    ]
    return {"dangers": found, "to_confirm": unknown}


@router.post("/dangers/{alert_id}", dependencies=[Depends(staff_only), Depends(follow_up)])
def settle_danger(request: Request, session: Db, now: Now, who: Who, alert_id: int, given: AboutDanger) -> dict:
    return done(issues.decide_alert(request, session, now, who, alert_id, given.decision))


@router.post("/dangers/{alert_id}/unknown", dependencies=[Depends(staff_only), Depends(follow_up)])
def settle_unknown(request: Request, session: Db, now: Now, who: Who, alert_id: int, given: AboutUnknown) -> dict:
    return done(to_confirm.decide(request, session, now, who, alert_id, given.decision, given.reason))


@router.get("/review")
def to_check(request: Request, session: Db) -> dict:
    held = session.exec(select(Review).where(Review.status == "waiting").order_by(Review.id.desc()).limit(MOST_SHOWN)).all()
    rows = []
    for item in held:
        worker = session.get(Worker, item.worker_id) if item.worker_id else None
        teller = session.get(Worker, item.reporter_id) if item.reporter_id else None
        what = review.describe(item)
        rows.append({
            "id": item.id, "topic": item.topic, "title": shown(request, LABELS.get(item.topic, "Message")), "at": item.created_at,
            "what": "" if what in review.told(item) else shown(request, what), "words": as_told(review.words(request, item, worker)),
            "worker": shown(request, worker.label) if worker else "", "told_by": shown(request, teller.label) if teller else "",
            "flags": [shown(request, flag) for flag in review.flags_for(session, item, worker)],
            "needs_worker": worker is None, "needs_topic": item.topic == "message",
        })
    return {
        "reports": rows,
        "workers": [{"id": one.id, "label": shown(request, one.label)} for one in session.exec(rules.working().order_by(Worker.name))],
        "topics": [{"id": topic, "label": shown(request, LABELS[topic])} for topic in review.MESSAGE_TOPICS],
    }


@router.post("/review/{review_id}", dependencies=[Depends(staff_only), Depends(follow_up)])
def settle_report(request: Request, session: Db, now: Now, who: Who, review_id: int, given: AboutReport) -> dict:
    return done(review.decide(request, session, now, who, review_id, given.decision, given.worker_id, given.topic))


def open_question(session: Session, report: Report) -> str:
    given = call_back.newest(session, report) if report.status == "open" else None
    return given.words if given and given.kind == call_back.QUESTION else ""


@router.get("/requests")
def asked_for(request: Request, session: Db, now: Now) -> dict:
    """Those that wait for an answer, and approved advances that are not paid out yet."""
    is_open = Report.status == "open"
    to_pay = (Report.topic == "advance") & (Report.status == "approved") & Report.paid_at.is_(None)
    found = select(Report, Worker).join(Worker, Worker.id == Report.worker_id).where(Report.topic.in_(NEED_ANSWER), is_open | to_pay)
    pairs = session.exec(found.order_by(Report.id.desc()).limit(MOST_SHOWN)).all()
    if request.state.is_manager:
        requests.note_seen(session, now, [report for report, _ in pairs])
    return {
        "requests": [
            {
                "id": report.id, "topic": report.topic, "title": shown(request, LABELS[report.topic]), "status": report.status,
                "what": shown(request, rules.describe_request(report)), "worker": shown(request, worker.label), "at": report.created_at,
                "words": as_told(request.state.reader.report(report, worker)) if report.summary or report.summary_en else None,
                "worker_id": worker.id, "name": worker.name, "language": worker.language, "trade": worker.trade,
                "question": open_question(session, report), "shown": report.draft_id,
            } | facts(report)
            for report, worker in pairs
        ]
    }


def one_request(session: Session, report_id: int) -> Report:
    report = session.get(Report, report_id)
    if report is None or report.topic not in NEED_ANSWER:
        raise HTTPException(404, "No such request")
    return report


@router.post("/requests/{report_id}", dependencies=[Depends(manager_only)])
def settle_request(request: Request, session: Db, sarvam: Voice, now: Now, who: Who, report_id: int, given: AboutRequest) -> dict:
    """This calls nobody. Calling the worker is a step of its own."""
    if given.decision == "question" or given.words.strip():
        if given.decision == "paid":
            raise HTTPException(422, "A payment takes no words")
        record = answers.find(session, "report", report_id)
        return done(answers.give(request, session, sarvam, now, who, record, given.decision, given.words, given.shown))
    if given.decision != "paid":
        return done(requests.decide(request, session, now, who, report_id, given.decision, given.shown))
    report = session.get(Report, report_id)
    if report is None:
        raise HTTPException(404, "No such request")
    was_open = report.paid_at is None and report.status == "approved" and report.topic == "advance"
    requests.pay(session, now, who, report_id, given.shown)
    return {"ok": True, "changed": was_open}


@router.get("/requests/{report_id}", dependencies=[Depends(manager_only)])
def one_answer(request: Request, session: Db, outbound: Phones, now: Now, report_id: int) -> dict:
    """What the worker will hear, and how it stands with the call."""
    report = one_request(session, report_id)
    found = {"id": report.id, "status": "paid" if report.paid_at else report.status, "answer": None}
    if call_back.can_be_answered(session, report) is None:
        return found
    stands = answers.standing(request, session, outbound, now, report)
    given = stands["answer"]
    if given is None:
        return found
    demo = request.app.state.demo
    why_not = "This is the demo. Nobody is called." if demo and stands["can_call"] else stands["why_not"]
    return found | {"answer": {
        "kind": given.kind, "words": given.words, "will_hear": stands["line"], "can_call": stands["can_call"],
        "why_not": shown(request, why_not) if why_not else "", "pretended": demo,
        "call": shown(request, stands["status"][0]), "call_key": given.status, "tone": stands["status"][1], "tries": stands["tries"], "said": as_told(stands["words"]),
    }}


@router.post("/requests/{report_id}/call", dependencies=[Depends(manager_only)])
def call_the_worker(
    request: Request, session: Db, outbound: Phones, now: Now, who: Who, report_id: int, background: BackgroundTasks
) -> dict:
    """Only after a person pressed the button. The demo only pretends, and plays the call on the page `play`."""
    record = answers.find(session, "report", report_id)
    given = answers.ring(request, session, outbound, now, who, record, background)
    return {"ok": True, "play": f"/answers/{given.id}/play" if request.app.state.demo else ""}


@router.post("/heard", dependencies=[Depends(manager_only)])
def heard(sarvam: Voice, audio: Annotated[list[UploadFile], File()] = ()) -> dict:
    """The manager says the reason or the question. The words come back to be looked at, and nothing is saved here."""
    try:
        return {"words": " ".join(hear_parts(sarvam.dictate, read_parts(audio)).text.split())[: call_back.MOST_WORDS]}
    except SarvamUnavailable:
        raise HTTPException(503, "This could not be heard now. Type it instead") from None


@router.get("/roll-call")
def roll_call(request: Request, session: Db, outbound: Phones, now: Now) -> dict:
    """The newest call to everyone, person by person. It is started and stopped only on the console."""
    last = session.exec(select(Emergency).where(Emergency.started_at.is_not(None)).order_by(Emergency.started_at.desc())).first()
    if last is None:
        return {"alert": None, "people": []}
    rows = emergency.details(request, session, last, outbound, now)["rows"]
    return {
        "alert": {"text": last.text, "on": last.state == "calling", "at": last.started_at},
        "people": [
            {"id": row["worker"].id, "name": row["worker"].name, "status": row["key"], "said": row["call"].said if request.state.can_edit else "", "floor": row["call"].floor}
            for row in rows
        ],
    }


@router.get("/attendance")
def register(request: Request, session: Db, now: Now, day: attendance.Day) -> dict:
    people = attendance.week_register(session, [day], now.date())
    return {
        "day": day, "today": now.date(),
        "workers": [
            {
                "id": one["worker"].id, "name": one["worker"].name, "number": one["worker"].number, "trade": one["worker"].trade,
                "kind": one["cells"][0]["kind"], "half_days": one["half_days"], "overtime_minutes": one["overtime"],
            }
            for one in people
        ],
    }


@router.post("/attendance/{worker_id}", dependencies=[Depends(staff_only)])
def mark_day(session: Db, now: Now, who: Who, worker_id: int, given: DayWorked) -> dict:
    if given.day > now.date():
        raise HTTPException(422, "That day has not come yet")
    form = {"half_days": str(given.half_days), "overtime_minutes": given.overtime_minutes}
    attendance.mark(session, now, who, given.day, worker_id, form)
    return {"ok": True}
