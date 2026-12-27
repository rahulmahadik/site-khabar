"""What an assistant may know about the site. Everything here only reads.

Names of workers and buyers, phone numbers, IDs, wages and sums of advances are left out before anything leaves this machine."""

import re
from collections import Counter
from datetime import datetime
from unicodedata import normalize

from sqlmodel import Session, select

from app import adverts, alarms, partners, rules, stock, suppliers
from app.attendance import on_leave
from app.languages import ENGLISH
from app.models import Alert, Attendance, Enquiry, PlanLine, Report, Supplier, SupplyAsk, Translation, Worker
from app.sales import STATUS, clock
from app.sales_talk import flat
from app.supplier_talk import STEPS, ask_text
from app.topics import LABELS, NEED_ANSWER

MOST = 30
# The vowel signs of Indian letters belong to a word, the full stop । does not.
LETTER = r"[\w\u0900-\u0963\u0966-\u0d7f]"
# Four digits or more can be an ID, a PIN or a sum, and seven or more a phone number.
ANY_NUMBER, PHONE_NUMBER = (re.compile(rf"[+₹]?\d(?:[ ,.\-]?\d){{{more},}}") for more in (3, 6))


def without_numbers(words: str, pattern: re.Pattern = ANY_NUMBER) -> str:
    return pattern.sub("(number left out)", words)


def leave_out(names: set[str], words: str) -> str:
    if not names:
        return words
    parts = "|".join(re.escape(normalize("NFC", name)) for name in names)
    return re.sub(rf"(?<!{LETTER})(?:{parts})(?!\w)", "(name left out)", normalize("NFC", words), flags=re.IGNORECASE)


def without_names(session: Session, words: str) -> str:
    """A name that is written as on the list. One that someone spells in another way cannot be found."""
    parts = {part for name in session.exec(select(Worker.name)) for part in name.split() if len(part) > 2}
    return leave_out(parts, words)


def cleaned(session: Session, question: str) -> str:
    """What the manager typed, before it goes to an assistant: without names of workers and buyers and without long numbers."""
    buyers = {part for name in session.exec(select(Enquiry.name)) for part in (name or "").split() if len(part) > 2}
    return without_numbers(leave_out(buyers, without_names(session, question)))


def said_in_english(session: Session, words: str) -> str:
    kept = session.get(Translation, (words, ENGLISH))
    return without_numbers(without_names(session, kept.text)) if kept else "Not translated yet, see the console"


def ago(moment: datetime, now: datetime) -> str:
    day, days = rules.site_day(moment), (rules.site_day(now) - rules.site_day(moment)).days
    return f"{day:%d %b}, " + ("today" if days < 1 else "yesterday" if days == 1 else f"{days} days ago")


def not_marked(session: Session, day) -> list[Worker]:
    given = select(Attendance.worker_id).where(Attendance.day == day)
    return list(session.exec(select(Worker).where(Worker.verified, Worker.left_on.is_(None), Worker.id.not_in(given)).order_by(Worker.name)).all())


def today_on_site(session: Session, now: datetime) -> dict:
    """How many people came to the site today and how many have no attendance yet, how far the plan is, and how much waits."""
    day = rules.site_day(now)
    marked = session.exec(select(Attendance.half_days).where(Attendance.day == day)).all()
    plan = session.exec(select(PlanLine.done_at).where(PlanLine.day == day)).all()
    none_yet, done = not_marked(session, day), sum(at is not None for at in plan)
    away = len(on_leave(session, day) & {worker.id for worker in none_yet})
    # Whole sentences, because a model mixes up numbers that stand next to each other.
    return {
        "day": f"{day:%d %b %Y}",
        "came_today": f"{len(marked)} people have attendance today: {marked.count(2)} full days and {marked.count(1)} half days.",
        "not_told_yet": f"{len(none_yet)} approved workers have no attendance yet today. "
        + (f"On approved leave today: {away} of them. The others may be on the site or not." if away else "They may be on the site or not."),
        "plan": f"Today's plan has {len(plan)} lines. Done: {done}. Not done yet: {len(plan) - done}." if plan else "There is no plan for today.",
        "waiting": f"{len(waiting(session))} requests wait for an answer. {len(dangers(session))} dangers are open.",
    }


def waiting(session: Session) -> list[Report]:
    return list(session.exec(select(Report).where(Report.status == "open", Report.topic.in_(NEED_ANSWER)).order_by(Report.id)).all())


def what_is_asked(session: Session, report: Report) -> str:
    """Leave and things are told. Money and wishes are only named."""
    if report.topic in ("leave", "material", "equipment", "gear"):
        return without_numbers(without_names(session, rules.describe_request(report)), PHONE_NUMBER)
    return "The console has the details"


def open_requests(session: Session, now: datetime) -> dict:
    """What workers asked for and nobody has answered yet, oldest first."""
    found = waiting(session)
    trades = dict(session.exec(select(Worker.id, Worker.trade)).all())
    return {
        "how_many": len(found),
        "by_kind": ", ".join(f"{many} {LABELS[topic]}" for topic, many in Counter(one.topic for one in found).items()),
        "requests": [
            {"kind": LABELS[one.topic], "what": what_is_asked(session, one), "from_a": trades.get(one.worker_id) or "worker", "asked": ago(one.created_at, now)}
            for one in found[:MOST]
        ],
    }


def dangers(session: Session) -> list[Alert]:
    return list(session.exec(select(Alert).where(Alert.state.in_((*alarms.OPEN, alarms.TO_CONFIRM)), Alert.handled_at.is_(None), Alert.same_as.is_(None)).order_by(Alert.id)).all())


def open_dangers(session: Session, now: datetime) -> dict:
    """Danger reports that nobody has marked as handled. This is no alarm: it is only as new as the question."""
    found = dangers(session)
    return {
        "how_many": len(found),
        "dangers": [
            {"what": said_in_english(session, one.said), "someone_hurt": one.hurt, "confirmed": one.state == alarms.LIVE, "told": ago(one.created_at, now)}
            for one in found[:MOST]
        ],
    }


def stock_and_suppliers(session: Session, _now: datetime) -> dict:
    """What is left in stock, what is low, and what suppliers offered for material that was asked for."""
    asks = session.exec(select(SupplyAsk).where(SupplyAsk.state.in_(("asking", "ordering", "ordered"))).order_by(SupplyAsk.id)).all()
    return {
        "stock": [{"name": without_numbers(one["item"].name, PHONE_NUMBER), "left": f"{one['left'] / 1000:g} {one['item'].unit}", "low": one["low"]} for one in stock.levels(session)[:MOST]],
        "asked_suppliers": [{"for": without_numbers(ask_text(ask), PHONE_NUMBER), "state": ask.state, "offers": offers(session, ask)} for ask in asks[:MOST]],
    }


def offers(session: Session, ask: SupplyAsk) -> list[dict]:
    found = []
    for call in suppliers.calls_of(session, ask):
        if call.kind == "ask":
            facts = {step: suppliers.shown(step, call.heard.get(step))[0] for step in STEPS}
            whole = suppliers.whole_sum(ask, call)
            found.append(
                {"supplier": without_numbers(session.get(Supplier, call.supplier_id).name, PHONE_NUMBER), "answer": suppliers.STATUS[call.status][0], "picked": call.id == ask.picked}
                | facts | ({"together": rules.money(whole)} if whole is not None else {})
            )
    return found


def sales_enquiries(session: Session, now: datetime) -> dict:
    """How many buyers enquired about a flat so far, which site visits are booked and when, and what partners and advertisements brought. No buyer is named."""
    every, today = session.exec(select(Enquiry).order_by(Enquiry.visit_on, Enquiry.visit_at)).all(), rules.site_day(now)
    booked = [one for one in every if one.status == "visit"]
    return {
        "since_the_beginning": {STATUS[status][0]: sum(one.status == status for one in every) for status in STATUS},
        "questions_to_answer": sum(len(one.questions) for one in every if one.status == "new"),
        "visits_booked_for_the_next_7_days": sum(0 <= (one.visit_on - today).days < 7 for one in booked),
        "booked_visits": [
            {"day": f"{one.visit_on:%d %b}", "time": clock(one.visit_at), "flat": flat(one.bedrooms) if one.bedrooms else "not said", "day_is_over": one.visit_on < today}
            for one in booked[:MOST]
        ],
        "partners": [{key: one[key] for key in ("buyers", "visits", "bookings")} | {"name": without_numbers(one["it"].name, PHONE_NUMBER)} for one in partners.all_partners(session)[:MOST]],
        "advertisements": [
            {"name": without_numbers(one["it"].name, PHONE_NUMBER), "enquiries": one["enquiries"], "visits": one["visits"], "cost_of_one_enquiry": rules.money(one["each"]) if one["each"] is not None else "none yet"}
            for one in adverts.all_campaigns(session)[:MOST]
        ],
    }


TOOLS = {tool.__name__: tool for tool in (today_on_site, open_requests, open_dangers, stock_and_suppliers, sales_enquiries)}
