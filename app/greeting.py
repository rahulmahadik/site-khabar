"""How a call begins: who has this phone, the hello, and the news since the last call."""

from datetime import datetime
from textwrap import shorten

from sqlmodel import Session

from app import call_back, callers, identity, own_records, roll_call, rules
from app.from_outside import ask_who
from app.languages import DEFAULT, hello, say, supported
from app.models import Call, Emergency, Worker
from app.notices import news_for
from app.noting import end_quiet_calls


def decisions_text(session: Session, call: Call, now: datetime) -> str:
    """Answers and closed issues, spoken the next time the worker calls."""
    language, today = call.language, now.date()
    spoken = [line + " " for line in call_back.news(session, call, now)]
    for report in rules.new_decisions(session, call.worker_id, call.id):
        spoken.append(own_records.decision(language, report) + " ")
    for report in rules.newly_closed(session, call.worker_id, call.id, today):
        summary = shorten(report.summary, 120, placeholder="").strip(" .।,")
        spoken.append(say(language, "issue_closed", summary=summary) + " ")
    return "".join(spoken)


def ask_if_safe(session: Session, call: Call, worker: Worker | None) -> str:
    """While an emergency alert is on, this comes before anything else for a worker who has not answered it."""
    missed = roll_call.waiting_for(session, worker, call.phone)
    if missed is None:
        return ""
    call.roll_call = missed.id
    session.add(call)
    text = session.get(Emergency, missed.emergency_id).texts[missed.language].strip(" .।")
    return say(call.language, "alert_on_site", alert=text)


def greet(session: Session, call: Call, worker: Worker | None, now: datetime) -> str:
    """The hello and the welcome come once, before any news."""
    end_quiet_calls(session, now, call.phone, but=call.id)
    held = callers.held_back(session, call)
    if held:
        return say(call.language, held)
    if worker is None:
        outside = "" if identity.with_phone(session, call.phone) else f" {say(call.language, 'ask_visitor')}"
        # The greeting always starts with the ID, also if it is sent twice.
        call.told = [line for line in call.told if line not in ("ask_identity 0", "ask_id_shared 0")]
        return f"{hello(call.language, now)} {ask_who(session, call)}{outside}"
    if asked := ask_if_safe(session, call, worker):
        return asked
    today = now.date()
    own_phone = worker.phone == call.phone
    news = decisions_text(session, call, now) if own_phone else ""
    news += news_for(session, call, worker, today)
    # The manager's question is the last thing they hear, so that their next words are the answer to it.
    question = call_back.question_for(session, call, now) if own_phone else ""
    return f"{hello(call.language, now, worker.name)} {news}{question or say(call.language, 'ask_topic')}"


def open_call(session: Session, phone: str, language: str = DEFAULT, worker: Worker | None = None, **more) -> Call:
    """A phone with one owner names the caller. Any other phone has to be asked, unless it has proved whose it is."""
    owners = [worker] if worker else identity.with_phone(session, phone)
    worker = owners[0] if len(owners) == 1 else None
    return Call(
        phone=phone,
        worker_id=worker.id if worker else None,
        language=supported(owners[0].language if owners else language),
        state="listening" if worker else "identity",
        **more,
    )


def start_call(session: Session, phone: str, now: datetime, language: str = DEFAULT, **more) -> tuple[Call, str]:
    call = open_call(session, phone, language, created_at=now, **more)
    session.add(call)
    session.flush()
    worker = session.get(Worker, call.worker_id) if call.worker_id else None
    greeting = call.last_line = greet(session, call, worker, now)
    session.commit()
    return call, greeting
