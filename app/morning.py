"""The morning summary. Code gathers the facts, the model only words them."""

import asyncio
import json
import logging
import re
from base64 import b64decode, b64encode
from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlmodel import Session, func, select

from app import rules, sites
from app.attendance import on_leave
from app.auth import not_for_guests, signed_in, staff_only
from app.deps import Db, Now, Voice, site_now
from app.languages import HINDI, VOICES
from app.models import Attendance, DailyReport, MorningSummary, Report
from app.sarvam import Sarvam, SarvamUnavailable
from app.stock import levels
from app.templating import templates
from app.topics import NEED_ANSWER, WORDS, Shape

log = logging.getLogger(__name__)
router = APIRouter(prefix="/summary", dependencies=[Depends(signed_in), Depends(not_for_guests)])

READY_AT_HOUR = 6
MAX_TEXT = 900

SMALL_WORDS = frozenset("a an and are at has have in is of on the was were".split())

INSTRUCTIONS = (
    f"Write the morning summary for the company that owns a {WORDS['place']}, in simple English, "
    "in at most 110 words, as plain sentences that will be read aloud. summary_hi is the same in simple spoken Hindi, "
    "in Devanagari with the same digits. Start with anything urgent or "
    "dangerous. Then who came yesterday, what work was done, what is stuck, low stock, and issues "
    "still open with their age. Use only the facts given. Write every number as digits exactly as "
    "given and never add, count or work out a number yourself. Say each thing only once, even if two "
    "facts are about the same thing. Leave out anything that is empty."
)


class SummaryShape(Shape):
    summary: str
    summary_hi: str


def work_lines(record: dict) -> list[str]:
    lines = []
    for line in record["work"]:
        amount = f"{line['quantity']:.10g}"
        parts = [line["work_en"], line["place_en"]]
        if line["quantity"] and amount not in line["work_en"]:
            parts.append(f"{amount} {line['unit_en']}")
        lines.append(", ".join(part.strip(" .") for part in parts if part))
    return lines


def without_repeats(lines: list[str]) -> list[str]:
    """Lines with the same words count as one, whatever their order."""
    found = {}
    for line in lines:
        words = frozenset(re.findall(r"\w+", line.lower())) - SMALL_WORDS
        found.setdefault(words, line.strip(" ."))
    return list(found.values())


def mentions(line: str, material: str) -> bool:
    said = {word.rstrip("s") for word in re.findall(r"\w+", line.lower())}
    return any(word.rstrip("s") in said for word in re.findall(r"\w{4,}", material.lower()))


def say_once(urgent: list[str], stuck: list[str], low: list[dict]) -> tuple[list, list, list]:
    """Names each low material in one line only, and adds how much is left to that line."""
    urgent = without_repeats(urgent)
    stuck = [line for line in without_repeats(stuck) if line.lower() not in map(str.lower, urgent)]
    low_stock = []
    for level in low:
        item = level["item"]
        left = f"{level['left'] / 1000:.10g} {item.unit} of {item.name} left"
        about = [line for line in urgent + stuck if mentions(line, item.name)]
        if not about:
            low_stock.append(left)
            continue
        only_this = sum(mentions(about[0], other["item"].name) for other in low) == 1
        longer = f"{about[0]}, {left.replace(f' of {item.name}', '') if only_this else left}"
        urgent = [longer if line == about[0] else line for line in urgent]
        repeated = [line for line in about[1:] if not re.search(r",| and ", line)]
        stuck = [longer if line == about[0] else line for line in stuck if line not in repeated]
    return urgent, stuck, low_stock


def gather(session: Session, today: date) -> dict:
    """Everything the summary may mention, counted here."""
    yesterday = today - timedelta(days=1)
    came = session.exec(select(Attendance).where(Attendance.day == yesterday)).all()
    records = [
        report.record
        for report in session.exec(
            select(DailyReport).where(
                DailyReport.day == yesterday, DailyReport.saved_at.is_not(None)
            )
        )
    ]
    issues = session.exec(
        select(Report)
        .where(Report.topic.not_in(NEED_ANSWER),
            Report.status.in_(("open", "in_progress")),
            Report.same_as.is_(None),
        )
        .order_by(Report.danger.desc(), Report.created_at)
    ).all()
    progress = [
        report.summary_en or report.summary
        for report in session.exec(select(Report).where(Report.status == "noted").order_by(Report.id))
        if rules.site_day(report.created_at) == yesterday
    ]
    urgent = [record["urgent_en"] for record in records if record["urgent_en"]]
    stuck = [reason for record in records for reason in record["blocked_by_en"]]
    low = [level for level in levels(session) if level["low"]]
    urgent, stuck, low_stock = say_once(urgent, stuck, low)
    waiting = session.exec(
        select(func.count())
        .select_from(Report)
        .where(Report.topic.in_(NEED_ANSWER), Report.status == "open")
    ).one()
    return {
        "date": f"{yesterday:%d %B}",
        "workers_who_came": len(came),
        "workers_on_the_list": len(session.exec(rules.working()).all()),
        "half_days": sum(row.half_days == 1 for row in came),
        "overtime": rules.hours_text(sum(row.overtime_minutes for row in came)),
        "work_done": without_repeats([line for record in records for line in work_lines(record)] + progress),
        "urgent": urgent,
        "stuck": stuck,
        "low_stock": low_stock,
        "open_issues": len(issues),
        "oldest_and_dangerous_issues": [
            {
                "issue": issue.summary_en or issue.summary,
                "danger": issue.danger,
                "days_open": (today - rules.site_day(issue.created_at)).days,
            }
            for issue in issues[:5]
        ],
        "requests_waiting_for_an_answer": waiting,
        "on_leave_today": len(on_leave(session, today)),
    }


def plain_text(facts: dict) -> str:
    """Used when the model cannot be reached or says a number that is not in the facts."""
    came, total = facts["workers_who_came"], facts["workers_on_the_list"]
    sentences = [f"Urgent: {news}" for news in facts["urgent"]]
    sentences.append(f"On {facts['date']}, {came} of {total} workers came")
    sentences += facts["work_done"]
    sentences += [f"Stuck: {reason}" for reason in facts["stuck"]]
    sentences += [f"Low on stock: {item}" for item in facts["low_stock"]]
    sentences.append(f"Open issues: {facts['open_issues']}")
    sentences.append(f"Requests waiting: {facts['requests_waiting_for_an_answer']}")
    return ". ".join(sentence.strip(" .") for sentence in sentences)[:MAX_TEXT].rstrip() + "."


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))


def fits(text: str, given: str) -> bool:
    return bool(text) and len(text) <= MAX_TEXT and numbers(text) <= numbers(given)


def word(sarvam: Sarvam, facts: dict) -> tuple[str, str]:
    """In English and in Hindi. The Hindi is left out if it does not match the facts, and translated when it is needed."""
    worth_saying = {key: value for key, value in facts.items() if value or key == "workers_who_came"}
    given = json.dumps(worth_saying, ensure_ascii=False)
    try:
        shape = sarvam.extract(INSTRUCTIONS, given, SummaryShape, seconds=30)
    except SarvamUnavailable:
        return plain_text(facts), ""
    text, hindi = shape.summary.strip(), shape.summary_hi.strip()
    if not fits(text, given):
        log.warning("The morning summary did not match its facts, so the plain one is used")
        return plain_text(facts), ""
    return text, hindi if fits(hindi, given) and numbers(hindi) == numbers(text) else ""


def on_day(session: Session, day: date) -> MorningSummary | None:
    return session.exec(select(MorningSummary).where(MorningSummary.day == day)).first()


def write(session: Session, sarvam: Sarvam, today: date) -> MorningSummary:
    facts = gather(session, today)
    summary = on_day(session, today) or MorningSummary(day=today, facts=facts, text="")
    summary.facts, summary.spoken = facts, {}
    summary.text, summary.text_hi = word(sarvam, facts)
    session.add(summary)
    session.commit()
    return summary


def write_if_missing(engine, sarvam: Sarvam, now: datetime) -> None:
    if now.hour < READY_AT_HOUR:
        return
    with Session(engine) as session:
        site_ids = [site.id for site in sites.all_sites(session)]
    for site_id in site_ids:
        with Session(engine) as session:
            sites.work_in(session, site_id)
            if on_day(session, now.date()) is None:
                write(session, sarvam, now.date())


async def every_morning(engine, sarvam: Sarvam) -> None:
    while True:
        try:
            await asyncio.to_thread(write_if_missing, engine, sarvam, site_now())
        except Exception:
            log.exception("The morning summary could not be written")
        await asyncio.sleep(300)


@router.get("")
def summary_page(request: Request, session: Db, now: Now, day: date | None = None):
    day = day or now.date()
    days = session.exec(select(MorningSummary.day).order_by(MorningSummary.day.desc()).limit(14)).all()
    page = {
        "summary": on_day(session, day),
        "day": day,
        "days": days,
        "today": now.date(),
        "ready_at": READY_AT_HOUR,
    }
    return templates.TemplateResponse(request, "summary.html", page)


@router.post("", dependencies=[Depends(staff_only)])
def write_now(session: Db, sarvam: Voice, now: Now):
    write(session, sarvam, now.date())
    return RedirectResponse("/summary", 303)


def find(session: Db, day: date) -> MorningSummary:
    summary = on_day(session, day)
    if summary is None:
        raise HTTPException(404, "No summary for this day")
    return summary


@router.get("/{day}/audio.mp3")
def listen(
    session: Db,
    sarvam: Voice,
    summary: Annotated[MorningSummary, Depends(find)],
    language: str = "en-IN",
):
    """Spoken once for each language, then kept."""
    if language not in VOICES:
        raise HTTPException(404, "No such language")
    if language not in summary.spoken:
        text = summary.text_hi if language == HINDI and summary.text_hi else summary.text
        if language != "en-IN" and text == summary.text:
            text = sarvam.translate(text, "en-IN", language)
        sound = b"".join(b64decode(clip) for clip in sarvam.speak(text, language, codec="mp3"))
        summary.spoken = summary.spoken | {language: b64encode(sound).decode()}
        session.add(summary)
        session.commit()
    return Response(b64decode(summary.spoken[language]), media_type="audio/mpeg")
