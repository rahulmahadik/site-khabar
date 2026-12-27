"""The morning summary. Code gathers the facts and words them, so nothing in it is made up."""

import asyncio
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
from app.topics import NEED_ANSWER

log = logging.getLogger(__name__)
router = APIRouter(prefix="/summary", dependencies=[Depends(signed_in), Depends(not_for_guests)])

READY_AT_HOUR = 6
MAX_TEXT = 900

SMALL_WORDS = frozenset("a an and are at has have in is of on the was were".split())
# A line of these words and a material says only that the material is low.
ONLY_LOW = SMALL_WORDS | set("no not low short run ran running out finished gone over left needed need stock enough more very been there soon today now almost since noon morning yesterday".split())

ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()


def work_lines(record: dict) -> list[str]:
    lines = []
    for line in record["work"]:
        amount = f"{line['quantity']:.10g}"
        parts = [line["work_en"], line["place_en"]]
        if line["quantity"] and amount not in numbers(line["work_en"]):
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


def only_says_low(line: str, material: str) -> bool:
    return all(word in ONLY_LOW or mentions(word, material) for word in re.findall(r"\w+", line.lower()))


def say_once(urgent: list[str], stuck: list[str], low: list[dict]) -> tuple[list, list, list]:
    """Names each low material in one line only, and adds how much is left to that line."""
    urgent = without_repeats(urgent)
    stuck = [line for line in without_repeats(stuck) if line.lower() not in map(str.lower, urgent)]
    low_stock = []
    for level in low:
        item = level["item"]
        left = f"{level['left'] / 1000:.10g} {item.unit} of {item.name} left"
        about = [line for line in urgent + stuck if mentions(line, item.name)]
        about.sort(key=lambda line: line not in urgent and not only_says_low(line, item.name))
        if not about:
            low_stock.append(left)
            continue
        only_this = sum(mentions(about[0], other["item"].name) for other in low) == 1
        longer = f"{about[0]}, {left.replace(f' of {item.name}', '') if only_this else left}"
        urgent = [longer if line == about[0] else line for line in urgent]
        repeated = [line for line in about[1:] if only_says_low(line, item.name)]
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
    urgent = [line for record in records for line in record["urgent_en"].splitlines()]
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
        # Someone who left since then was still on the list yesterday.
        "workers_on_the_list": len({worker.id for worker in session.exec(rules.working())} | {row.worker_id for row in came}),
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


def for_days(days: int) -> str:
    return "new" if days < 1 else "open for 1 day" if days == 1 else f"open for {days} days"


def plain_text(facts: dict) -> str:
    """Only what is in the facts, the urgent and dangerous first."""
    came, total = facts["workers_who_came"], facts["workers_on_the_list"]
    sentences = [f"Urgent: {news}" for news in facts["urgent"]]
    sentences += [f"Danger, {for_days(one['days_open'])}: {one['issue']}" for one in facts["oldest_and_dangerous_issues"] if one["danger"]]
    sentences.append(f"On {facts['date']}, {came} of {total} workers came")
    sentences += facts["work_done"]
    sentences += [f"Stuck: {reason}" for reason in facts["stuck"]]
    sentences += [f"Low on stock: {item}" for item in facts["low_stock"]]
    sentences.append(f"Open issues: {facts['open_issues']}")
    sentences.append(f"Requests waiting: {facts['requests_waiting_for_an_answer']}")
    text = ""
    for sentence in sentences:
        longer = f"{text} {sentence.strip(' .')}.".strip()
        if len(longer) <= MAX_TEXT:
            text = longer
    return text


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))


def in_hindi(sarvam: Sarvam, text: str) -> str:
    """Left out when a number got lost on the way. It is translated again when someone needs it."""
    try:
        hindi = sarvam.translate(text, "en-IN", HINDI).strip()
    except SarvamUnavailable:
        return ""
    if numbers(hindi) == numbers(text):
        return hindi
    log.warning("The Hindi summary has other numbers than the English one, so it is not used")
    return ""


def on_day(session: Session, day: date) -> MorningSummary | None:
    return session.exec(select(MorningSummary).where(MorningSummary.day == day)).first()


def write(session: Session, sarvam: Sarvam, today: date) -> MorningSummary:
    facts = gather(session, today)
    summary = on_day(session, today) or MorningSummary(day=today, facts=facts, text="")
    summary.facts, summary.spoken = facts, {}
    summary.text = plain_text(facts)
    summary.text_hi = in_hindi(sarvam, summary.text)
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
            # "Third floor" can become "3rd floor".
            in_words = {str(number) for number, word in enumerate(ORDINALS, 1) if word in summary.text.lower()}
            if numbers(text) - numbers(summary.text) - in_words:
                raise SarvamUnavailable("The translation has numbers that the summary does not have")
        sound = b"".join(b64decode(clip) for clip in sarvam.speak(text, language, codec="mp3"))
        summary.spoken = summary.spoken | {language: b64encode(sound).decode()}
        session.add(summary)
        session.commit()
    return Response(b64decode(summary.spoken[language]), media_type="audio/mpeg")
