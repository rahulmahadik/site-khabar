"""What the app on a worker's phone asks for. The manager adds the phone with a code that works once. After that the phone
proves itself with its own key, and it only ever sees the records of that one worker."""

import secrets
from contextlib import suppress
from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlmodel import Session, or_, select, update

from app import alarms, call_back, hours, pins, records, roll_call, rules, samples
from app.auth import digest
from app.callers import is_approved
from app.conversation import STALE_TURN, CallEnded, Conversation, TurnInProgress, start_call, take_turn
from app.danger_talk import DANGER_QUESTIONS, is_danger, keep_heard
from app.deps import Credentials, Db, Now, Voice, follow_up
from app.forms import read_parts
from app.front import first_speakers
from app.languages import NAMES, names_a_danger, say
from app.models import (
    Alert,
    AppPhone,
    Attendance,
    Call,
    DayTimes,
    EmergencyCall,
    Payment,
    Report,
    Review,
    Ride,
    Turn,
    Worker,
    utc_now,
)
from app.own_records import as_record
from app.sarvam import Heard, Sarvam, SarvamUnavailable, hear_parts
from app.sites import this_site, work_in
from app.topics import NEED_ANSWER, SITE_WORDS
from app.voice import like_a_phone, speak_on_the_line

router = APIRouter(prefix="/api", tags=["app"])

DAYS_BACK = 31
MOST_REQUESTS = 50
# What was said without internet is taken with the time it was said. Older than this, it has to be said again.
LONGEST_WAIT = 24 * 60 * 60


def this_phone(session: Db, now: Now, credentials: Credentials) -> AppPhone:
    token = credentials.credentials if credentials else ""
    phone = session.exec(select(AppPhone).where(AppPhone.token_hash == digest(token))).first() if token else None
    if phone is None or phone.off_at or not is_approved(session.get(Worker, phone.worker_id)):
        raise HTTPException(401, "This phone is not added, or it was switched off", {"WWW-Authenticate": "Bearer"})
    if phone.used_on != now.date():
        phone.used_on = now.date()
        session.add(phone)
        session.commit()
    return phone


def me(session: Db, phone: Annotated[AppPhone, Depends(this_phone)]) -> Worker:
    return session.get(Worker, phone.worker_id)


Me = Annotated[Worker, Depends(me)]


def in_my_site(session: Db, worker: Me) -> None:
    work_in(session, worker.site_id)


class AddPhone(BaseModel):
    code: str = Field(default="", max_length=100)
    phone: str = Field(default="", max_length=60)
    # Only in the demo, where nobody has to prove who they are.
    worker_id: int | None = None


class Pin(BaseModel):
    pin: str = Field(default="", max_length=10)


@router.get("/about")
def about(request: Request, session: Db, sarvam: Voice) -> dict:
    """Asked before anyone has signed in, so outside of the demo it tells nothing about the site."""
    demo = request.app.state.demo
    everyone = first_speakers(session) if demo else {}
    return {
        "app": "Site Khabar", "demo": demo, "hears": sarvam.ready,
        "workers": [{"id": one.id, "name": one.name, "language": code, "language_name": NAMES[code]} for code, one in everyone.items()],
    }


@router.post("/worker-session")
def add_phone(request: Request, session: Db, now: Now, given: AddPhone) -> dict:
    token = secrets.token_urlsafe(32)
    if request.app.state.demo and given.worker_id:
        worker = session.get(Worker, given.worker_id)
        if not is_approved(worker):
            raise HTTPException(404, "No such worker")
        session.add(AppPhone(worker_id=worker.id, token_hash=digest(token), name=given.phone, created_at=now))
    else:
        worker = use_code(session, given, token, now)
    session.commit()
    return {"token": token, "me": about_me(session, worker)}


def use_code(session: Session, given: AddPhone, token: str, now: datetime) -> Worker:
    """In one step, so two phones that scan the same code at the same moment do not both get in."""
    code = digest(given.code)
    open_code = (AppPhone.code_hash == code, AppPhone.token_hash.is_(None), AppPhone.code_until > now.timestamp())
    name = " ".join(given.phone.split())
    used = session.exec(update(AppPhone).where(*open_code).values(token_hash=digest(token), name=name, created_at=now))
    phone = session.exec(select(AppPhone).where(AppPhone.code_hash == code)).first() if used.rowcount else None
    worker = session.get(Worker, phone.worker_id) if phone else None
    if not is_approved(worker):
        session.rollback()
        raise HTTPException(401, "This code was used already or is too old. Ask for a new one")
    phone.code_hash = ""
    session.add(phone)
    records.write_down(session, worker, phone.added_by, f"A phone with the app was added for {worker.label}")
    return worker


@router.delete("/worker-session")
def leave(session: Db, now: Now, phone: Annotated[AppPhone, Depends(this_phone)]) -> dict:
    phone.off_at = now
    session.add(phone)
    session.commit()
    return {"ok": True}


def about_me(session: Session, worker: Worker) -> dict:
    return {
        "name": worker.name, "number": worker.number, "language": worker.language, "trade": worker.trade,
        "pay_needs_pin": pins.in_use(session, worker),
    }


@router.get("/me")
def who_am_i(session: Db, worker: Me) -> dict:
    return about_me(session, worker)


def question_of(call: Call) -> str:
    """What a yes or a no would answer now."""
    if call.danger:
        return "danger"
    if call.roll_call:
        return "safe"
    return "all" if call.state == "confirming" else ""


def is_asking(call: Call) -> bool:
    """The next words would be taken as the answer to something. A question about a detail and one of the manager count too."""
    return call.state != "ended" and bool(call.danger or call.roll_call or call.asked_by_manager or call.state != "listening")


def last_line(session: Session, call: Call) -> tuple[str, str]:
    """What the agent said last, and its number. The app sends the number with the next words, so it is known what the worker
    had heard when they said them."""
    turn = session.exec(select(Turn).where(Turn.call_id == call.id, Turn.done).order_by(Turn.started_at.desc())).first()
    return (turn.id, turn.reply) if turn else (call.id, call.last_line)


def came_too_early(session: Session, call: Call, turn_id: str, heard: str, is_press: bool) -> bool:
    """What was said before the agent's question is no answer to it. While other words are still being answered, nobody knows
    yet what the question will be."""
    others = (Turn.call_id == call.id, Turn.id != turn_id, Turn.done.is_(False), Turn.started_at > utc_now() - STALE_TURN)
    if session.exec(select(Turn.id).where(*others)).first():
        return True
    session.refresh(call)
    return heard != last_line(session, call)[0] and (is_press or is_asking(call))


def facts(record: records.Record) -> dict:
    """The numbers that the screen shows large."""
    if isinstance(record, Attendance):
        return {"half_days": record.half_days, "overtime_minutes": record.overtime_minutes}
    if isinstance(record, Report) and record.topic == "advance":
        return {"amount_paise": record.amount_paise}
    if isinstance(record, Report) and record.leave_from and record.leave_to:
        return {"leave_days": (record.leave_to - record.leave_from).days + 1}
    return {}


def noted_facts(note: dict) -> dict:
    return facts(as_record(note)) if note["topic"] in ("attendance", "advance", "leave") else {}


def standing(session: Session, call: Call, now: datetime, demo: bool = False) -> dict:
    """The call as the screen shows it, in the worker's own language."""
    talk = Conversation(session, None, call, Turn(id="", call_id=call.id), now, demo=demo)
    notes = [] if call.state == "ended" else [{"topic": note["topic"], "text": talk.phrase(note)} | noted_facts(note) for note in call.noted]
    return {
        "call_id": call.id, "line": last_line(session, call)[0], "language": call.language, "ended": call.state == "ended", "question": question_of(call),
        "hurt": bool(call.danger and call.danger["hurt"]), "noted": notes, "saved": saved_in(session, talk),
        # A danger that a person at the site still has to confirm.
        "to_confirm": records.waits_to_be_confirmed(session, call.id),
    }


def saved_in(session: Session, talk: Conversation) -> list[dict]:
    number = talk.call.id
    found = [
        *session.exec(select(Attendance).where(Attendance.call_id == number)),
        *session.exec(select(DayTimes).where(or_(DayTimes.came_call_id == number, DayTimes.left_call_id == number))),
        *session.exec(select(Ride).where(Ride.call_id == number).order_by(Ride.id)),
        *session.exec(select(Report).where(Report.call_id == number, Report.status != "cancelled").order_by(Report.id)),
    ]
    return [{"topic": records.topic_of(record), "text": talk.aloud(record)} | facts(record) for record in found]


@router.post("/calls", dependencies=[Depends(like_a_phone)])
def begin(session: Db, sarvam: Voice, now: Now, worker: Me) -> dict:
    call, greeting = start_call(session, worker.phone, now, worker=worker, source="app")
    clips = speak_on_the_line(session, sarvam, greeting, call.language)
    return standing(session, call, now) | {"said": "", "reply": greeting, "clips": clips}


@router.post("/calls/{call_id}/turns", dependencies=[Depends(like_a_phone), Depends(follow_up)])
def speak(
    request: Request, session: Db, sarvam: Voice, now: Now, worker: Me, call_id: UUID,
    turn_id: Annotated[UUID, Form()],
    answer: Annotated[Literal["yes", "no", ""], Form()] = "",
    to: Annotated[Literal["danger", "safe", "all", ""], Form()] = "",
    waited: Annotated[int, Form(ge=0)] = 0,
    heard: Annotated[UUID | None, Form()] = None,
    typed: Annotated[str, Form(alias="words", max_length=300)] = "",
    audio: Annotated[list[UploadFile], File()] = (),
) -> dict:
    """A recording, typed words, or a press on yes or no. Sent again with the same turn_id, it is not taken twice."""
    demo = request.app.state.demo
    call = session.get(Call, str(call_id))
    if call is None or call.source != "app" or call.worker_id != worker.id:
        raise HTTPException(404, "No such call")
    if waited > LONGEST_WAIT:
        raise HTTPException(410, "This was said too long ago. Say it again")
    said_at = now - timedelta(seconds=waited)
    words = SITE_WORDS[answer][call.language][0] if answer else " ".join(typed.split())
    recording = [] if words else read_parts(audio)
    before = session.get(Turn, str(turn_id))
    if not (before and before.done):
        if heard and came_too_early(session, call, str(turn_id), str(heard), bool(answer)):
            # The question is said once more, and the app keeps the words.
            danger = "" if answer else only_a_danger(session, sarvam, call, str(turn_id), recording, words, demo)
            _, question = last_line(session, call)
            reply = f"{danger} {question}".strip()
            clips = speak_on_the_line(session, sarvam, reply, call.language)
            return standing(session, call, now, demo) | {"late": True, "danger": bool(danger), "said": "", "reply": reply, "clips": clips}
        if answer and question_of(call) != to:
            # The press belonged to a question that is not open any more, and must not say yes to another one.
            raise HTTPException(409, "This question is not open any more")
        ask_about_it_now(session, call, str(turn_id))
    try:
        turn = take_turn(session, sarvam, call, str(turn_id), recording, said_at, words, demo)
    except TurnInProgress:
        raise HTTPException(425, "This recording is already being handled") from None
    except CallEnded:
        raise HTTPException(409, "This call has ended") from None
    # An answer that is asked for once more can be an older one, and must not stand beside a newer question.
    _, reply = last_line(session, call)
    return standing(session, call, now, demo) | {"said": turn.said, "reply": reply, "clips": speak_on_the_line(session, sarvam, reply, call.language)}


def only_a_danger(session: Session, sarvam: Sarvam, call: Call, turn_id: str, recording: list, words: str, demo: bool) -> str:
    """Everything else in late words can wait for the open question. A danger is on the console now, for a person to look at,
    and so is a call for help while an emergency alert is on. Gives back the advice that belongs to it."""
    heard = Heard(words, call.language) if words else hear_parts(lambda sound, mime: sarvam.transcribe(sound, mime, call.language), recording)
    said = (samples.without_a_real_number(heard, True) if demo else heard).text
    if not said:
        return ""
    if call.roll_call:
        # They never make anybody safe.
        heard_as, floor = roll_call.judge(sarvam, said)
        if heard_as == roll_call.NEEDS_HELP:
            roll_call.keep(session, session.get(EmergencyCall, call.roll_call), said, heard_as, floor, call.id)
            return say(call.language, "alert_needs_help")
    hurt = found = names_a_danger(said)
    if not found:
        with suppress(SarvamUnavailable):
            found = is_danger(sarvam.decide({"worker_said": said}, DANGER_QUESTIONS))
    if not found:
        return ""
    keep_heard(session, turn_id, call.id, call.phone, call.worker_id, said)
    return say(call.language, "hurt_to_check" if hurt else "danger_to_check")


def ask_about_it_now(session: Session, call: Call, turn_id: str) -> None:
    """The danger in these words went to the console while another question was open. Now the worker can be asked about it."""
    kept = select(Alert).where(Alert.turn_id == turn_id, Alert.state == alarms.UNCONFIRMED, Alert.handled_at.is_(None))
    if call.state != "ended" and (alert := session.exec(kept).first()):
        alert.state, alert.moved_at, alert.call_id = alarms.ASKING, utc_now(), call.id
        session.add(alert)


@router.get("/me/days", dependencies=[Depends(in_my_site)])
def my_days(session: Db, now: Now, worker: Me) -> dict:
    first = now.date() - timedelta(days=DAYS_BACK - 1)
    rows = session.exec(select(Attendance).where(Attendance.worker_id == worker.id, Attendance.day >= first))
    times = session.exec(select(DayTimes).where(DayTimes.worker_id == worker.id, DayTimes.day >= first))
    marked, told = {row.day: row for row in rows}, {row.day: row for row in times}
    days = [
        {
            "day": day, "half_days": marked[day].half_days if day in marked else 0,
            "overtime_minutes": marked[day].overtime_minutes if day in marked else 0,
            "came": told[day].came if day in told else None, "left": told[day].left if day in told else None,
        }
        for day in sorted(marked.keys() | told.keys(), reverse=True)
    ]
    return {"today": hours.shift_day(this_site(session), now), "first": first, "days": days}


@router.post("/me/pay", dependencies=[Depends(in_my_site)])
def my_pay(session: Db, now: Now, worker: Me, given: Pin) -> dict:
    """No sum before the PIN, if the worker has one. The tries count together with those on the phone line."""
    if pins.in_use(session, worker):
        if pins.is_locked(worker, now):
            raise HTTPException(423, "The PIN is locked for a while")
        if not given.pin:
            raise HTTPException(403, "The PIN is needed")
        if not pins.is_right(session, worker, given.pin, now):
            raise HTTPException(423 if pins.is_locked(worker, now) else 403, "The PIN is not right")
        session.commit()
    if not worker.daily_wage_paise:
        return {"known": False}
    wages = rules.work_out_wages(session, worker, now.date())
    pay_day = rules.next_pay_day(this_site(session).pay_day, now.date())
    return {"known": True, "month": now.date().replace(day=1), "today": now.date(), "pay_day": pay_day} | wages | this_month(session, worker, now)


def this_month(session: Session, worker: Worker, now: datetime) -> dict:
    """Each day that is marked, each day of approved leave, and the money already handed over."""
    first, today = now.date().replace(day=1), now.date()
    came = session.exec(
        select(Attendance).where(Attendance.worker_id == worker.id, Attendance.day >= first, Attendance.day <= today).order_by(Attendance.day)
    )
    away = session.exec(
        select(Report.leave_from, Report.leave_to).where(
            Report.worker_id == worker.id, Report.topic == "leave", Report.status == "approved", Report.leave_to >= first
        )
    )
    paid = session.exec(select(Payment).where(Payment.worker_id == worker.id, Payment.day >= first).order_by(Payment.day))
    return {
        "days": [{"day": row.day, "half_days": row.half_days, "overtime_minutes": row.overtime_minutes} for row in came],
        "leave": [{"from": start, "to": end} for start, end in away],
        "advances": [{"day": row.day, "amount_paise": row.amount_paise} for row in paid],
    }


@router.get("/me/requests", dependencies=[Depends(in_my_site)])
def my_requests(session: Db, now: Now, worker: Me) -> dict:
    """What they asked for and what became of it, in their language."""
    talk = Conversation(session, None, Call(phone=worker.phone, worker_id=worker.id, language=worker.language), Turn(id="", call_id=""), now)
    asked = select(Report).where(Report.worker_id == worker.id, Report.topic.in_(NEED_ANSWER)).order_by(Report.id.desc())
    held = select(Review).where(Review.worker_id == worker.id, Review.topic.in_(NEED_ANSWER), Review.status == "waiting")
    nothing = {"id": None, "seen": False, "reason": "", "question": ""}
    found = [
        {"at": review.created_at, "topic": review.topic, "status": "in_check", "text": talk.aloud(as_record(review.draft))}
        | facts(as_record(review.draft)) | nothing
        for review in session.exec(held)
    ]
    for report in session.exec(asked.limit(MOST_REQUESTS)):
        status = "paid" if report.paid_at else report.status
        about = {"id": report.id, "at": report.created_at, "topic": report.topic, "status": status, "text": talk.aloud(report)}
        seen = {"seen": bool(report.seen_at or report.decided_at)}
        found.append(about | seen | facts(report) | from_the_manager(session, report))
    return {"requests": sorted(found, key=lambda one: one["at"], reverse=True)}


@router.post("/me/requests/{report_id}/listen", dependencies=[Depends(in_my_site)])
def listen(session: Db, sarvam: Voice, worker: Me, report_id: int) -> dict:
    """The words of the manager, spoken in the worker's language."""
    report = session.get(Report, report_id)
    given = from_the_manager(session, report) if report and report.worker_id == worker.id else {}
    words = given.get("reason") or given.get("question")
    if not words:
        raise HTTPException(404, "There is nothing to hear")
    return {"clips": speak_on_the_line(session, sarvam, words, worker.language)}


def from_the_manager(session: Session, report: Report) -> dict:
    """The words of the manager in the worker's language. Looking at them here does not count as having been told."""
    given = call_back.newest(session, report)
    words = (given.spoken or given.words) if given and (report.paid_at or call_back.still_stands(session, given)) else ""
    is_question = bool(given and given.kind == call_back.QUESTION)
    return {"reason": "" if is_question else words, "question": words if is_question else ""}
