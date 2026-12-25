"""The rules every way in shares. All arithmetic happens here."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import case
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, func, select, update

from app.config import SITE_TIMEZONE
from app.models import Alert, Attendance, Payment, PlanLine, Report, Review, Worker, utc_now
from app.topics import NEED_ANSWER, ROUTES, AttendanceShape, LeaveShape

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MAX_OVERTIME_MINUTES = 16 * 60
MAX_ADVANCE_RUPEES = 10_000_000
MAX_LEAVE_DAYS = 366
CLOSED_IS_NEWS = timedelta(days=7)
SOURCES = {
    "phone": "By phone",
    "browser": "By browser voice",
    "console": "In the console",
    "challan": "From a challan photo",
}


class Missing(Exception):
    """Carries the message key of the question to ask next."""

    def __init__(self, question: str):
        self.question = question


class NotAllowed(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def digits_in(text: str) -> str:
    """Digits of any script, such as १०१, come back as 0 to 9."""
    return "".join(str(int(character)) for character in text if character.isdecimal())


def normal_phone(phone: str) -> str:
    """Returns +countrycode and number, or nothing if it is not a phone number."""
    digits = digits_in(phone)
    if not phone.strip().startswith("+"):
        digits = digits.removeprefix("0") if len(digits) == 11 else digits
        digits = f"91{digits}" if len(digits) == 10 else digits
    return f"+{digits}" if 11 <= len(digits) <= 15 else ""


def mask_phone(phone: str) -> str:
    if not phone.startswith("+"):
        return "hidden"
    return "•••••• " + phone[-4:]


def resolve_day(word: str, day: int, month: int, today: date, after: date) -> date | None:
    """Turns a spoken day into the first matching date on or after `after`."""
    offsets = {"today": 0, "tomorrow": 1, "day_after_tomorrow": 2}
    if word in offsets:
        return today + timedelta(days=offsets[word])
    if word in WEEKDAYS:
        return after + timedelta(days=(WEEKDAYS.index(word) - after.weekday()) % 7)
    if word != "date" or not 1 <= day <= 31 or not 0 <= month <= 12:
        return None
    for step in range(13):
        index = after.month - 1 + step
        year, candidate_month = after.year + index // 12, index % 12 + 1
        if month not in (0, candidate_month) or day > monthrange(year, candidate_month)[1]:
            continue
        found = date(year, candidate_month, day)
        if found >= after:
            return found
    return None


def work_out_leave(shape: LeaveShape, today: date) -> tuple[date, date, int]:
    after = today + timedelta(days=1) if shape.first_day in WEEKDAYS else today
    start = resolve_day(shape.first_day, shape.first_date, shape.first_month, today, after)
    if start is None:
        raise Missing("ask_leave_start")
    if shape.number_of_days:
        length = shape.number_of_days
        if not 1 <= length <= MAX_LEAVE_DAYS:
            raise Missing("ask_leave_length")
        end = start + timedelta(days=length - 1)
    else:
        end = resolve_day(shape.last_day, shape.last_date, shape.last_month, today, start)
        if end is None or end < start:
            raise Missing("ask_leave_length")
        length = (end - start).days + 1
    return start, end, length


def find_attendance(session: Session, worker_id: int, day: date) -> Attendance | None:
    return session.exec(
        select(Attendance).where(Attendance.worker_id == worker_id, Attendance.day == day)
    ).first()


def work_out_attendance(shape: AttendanceShape, existing: Attendance | None) -> tuple[int, int]:
    if shape.day == "earlier_day":
        raise NotAllowed("too_old")
    if shape.part != "not_said":
        half_days = 2 if shape.part == "full" else 1
    elif existing:
        half_days = existing.half_days
    else:
        raise Missing("ask_part")
    minutes = existing.overtime_minutes if existing else 0
    if shape.overtime_said:
        minutes = shape.overtime_hours * 60 + shape.overtime_minutes
        if min(shape.overtime_hours, shape.overtime_minutes) < 0 or minutes > MAX_OVERTIME_MINUTES:
            raise Missing("bad_overtime")
    return half_days, minutes


def check_advance(rupees: int) -> int:
    if not 0 < rupees <= MAX_ADVANCE_RUPEES:
        raise Missing("ask_amount")
    return rupees


def day_pay(worker: Worker, half_days: int, overtime_minutes: int) -> int:
    """One day's pay at today's rates, rounded half up to a whole paisa."""
    pay = half_days * worker.daily_wage_paise * 30 + overtime_minutes * worker.overtime_hour_paise
    return (pay + 30) // 60


def work_out_wages(session: Session, worker: Worker, today: date) -> dict:
    """Days are for this month. The balance is everything earned so far less everything paid."""
    this_month = Attendance.day >= today.replace(day=1), Attendance.day <= today
    half_days, minutes, earned = session.exec(
        select(
            func.coalesce(func.sum(Attendance.half_days), 0),
            func.coalesce(func.sum(Attendance.overtime_minutes), 0),
            func.coalesce(func.sum(Attendance.earned_paise), 0),
        ).where(Attendance.worker_id == worker.id, *this_month)
    ).one()
    ever_earned = session.exec(
        select(func.coalesce(func.sum(Attendance.earned_paise), 0)).where(
            Attendance.worker_id == worker.id
        )
    ).one()
    ever_paid = session.exec(
        select(func.coalesce(func.sum(Payment.amount_paise), 0)).where(Payment.worker_id == worker.id)
    ).one()
    return {
        "half_days": half_days,
        "overtime_minutes": minutes,
        "earned_paise": earned,
        "balance_paise": ever_earned - ever_paid,
    }


def month_totals(session: Session, today: date) -> dict[int, tuple[int, int]]:
    """Half days this month and money still to pay, for every worker at once."""
    this_month = case((Attendance.day >= today.replace(day=1), Attendance.half_days), else_=0)
    earned = session.exec(
        select(Attendance.worker_id, func.sum(this_month), func.sum(Attendance.earned_paise)).group_by(
            Attendance.worker_id
        )
    )
    paid = dict(
        session.exec(
            select(Payment.worker_id, func.sum(Payment.amount_paise)).group_by(Payment.worker_id)
        ).all()
    )
    totals = {worker_id: (days, pay - paid.pop(worker_id, 0)) for worker_id, days, pay in earned}
    return totals | {worker_id: (0, -amount) for worker_id, amount in paid.items()}


def price_unpriced_days(session: Session, worker: Worker) -> None:
    """Fills in pay for days reported before the worker had a wage. Other days keep their old rate."""
    unpriced = select(Attendance).where(Attendance.worker_id == worker.id, Attendance.earned_paise == 0)
    for row in session.exec(unpriced):
        row.earned_paise = day_pay(worker, row.half_days, row.overtime_minutes)
        session.add(row)


def rupees(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    whole, rest = divmod(abs(paise), 100)
    return f"{sign}{whole}.{rest:02d}" if rest else f"{sign}{whole}"


def money(paise: int) -> str:
    """Rupees for the screen, grouped the Indian way: ₹1,16,000."""
    whole, dot, rest = rupees(abs(paise)).partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        head, group = head[:-2], head[-2:]
        groups.insert(0, group)
    return ("-" if paise < 0 else "") + "₹" + ",".join([*groups, tail]) + dot + rest


def working(*columns):
    """Workers who have not left the site."""
    return select(*(columns or (Worker,))).where(Worker.left_on.is_(None))


def site_day(moment: datetime) -> date:
    return moment.astimezone(SITE_TIMEZONE).date()


def day_text(half_days: int) -> str:
    return {2: "Full day", 1: "Half day"}[half_days]


def hours_text(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return " ".join([f"{hours} h"] * bool(hours) + [f"{rest} min"] * bool(rest)) or "None"


def next_pay_day(pay_day: int, today: date) -> date | None:
    """The next date with this number, or the last day of a shorter month."""
    if not pay_day:
        return None
    for month in (today, today.replace(day=28) + timedelta(days=7)):
        last = monthrange(month.year, month.month)[1]
        found = month.replace(day=min(pay_day, last))
        if found >= today:
            return found


def days_text(half_days: int) -> str:
    return f"{half_days // 2}.5" if half_days % 2 else str(half_days // 2)


def raise_alert(session: Session, turn_id: str, phone: str, worker_id: int | None, said: str):
    """Goes on the console before the worker confirms anything."""
    session.exec(
        insert(Alert)
        .values(
            turn_id=turn_id,
            phone=phone,
            worker_id=worker_id,
            said=said,
            routed_to="manager",
            created_at=utc_now(),
        )
        .on_conflict_do_nothing(index_elements=["turn_id"])
    )
    session.commit()


@dataclass
class Origin:
    """Where a report came from, and who gave it if that was not the worker."""

    source: str
    call_id: str | None
    phone: str
    reporter_id: int | None = None


def save_attendance(session: Session, worker: Worker, fields: dict, origin: Origin, now: datetime) -> None:
    values = {
        "half_days": fields["half_days"],
        "overtime_minutes": fields["overtime_minutes"],
        "earned_paise": day_pay(worker, fields["half_days"], fields["overtime_minutes"]),
        "source": origin.source,
        "call_id": origin.call_id,
        "reported_by": origin.reporter_id,
        "edited_by": "",
        "updated_at": now,
    }
    session.exec(
        insert(Attendance)
        .values(worker_id=worker.id, day=date.fromisoformat(fields["day"]), **values)
        .on_conflict_do_update(index_elements=["worker_id", "day"], set_=values)
    )


def save_record(session: Session, worker: Worker, draft: dict, origin: Origin, now: datetime) -> None:
    """Saves a confirmed draft once. From here on it counts."""
    topic, fields = draft["topic"], draft["fields"]
    if topic == "attendance":
        save_attendance(session, worker, fields, origin, now)
        return

    routed_to = "manager" if draft["danger"] else ROUTES[topic]
    only_progress = topic == "work_update" and not fields["blocked"]
    amount = fields.get("amount_rupees")
    leave_from, leave_to = fields.get("leave_from"), fields.get("leave_to")
    session.exec(
        insert(Report)
        .values(
            draft_id=draft["id"],
            worker_id=worker.id,
            topic=topic,
            routed_to=routed_to,
            status="noted" if only_progress else "open",
            danger=draft["danger"],
            said=" / ".join(draft["said"]),
            summary=fields.get("summary", ""),
            summary_en=fields.get("summary_en", ""),
            item=fields.get("item", ""),
            item_count=fields.get("item_count", 0),
            quantity=fields.get("quantity", ""),
            amount_paise=amount * 100 if amount else None,
            leave_from=date.fromisoformat(leave_from) if leave_from else None,
            leave_to=date.fromisoformat(leave_to) if leave_to else None,
            source=origin.source,
            call_id=origin.call_id,
            reported_by=origin.reporter_id,
            unproven_phone="" if origin.phone == worker.phone else origin.phone,
            told_in_call="",
            compared=False,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["draft_id"])
    )
    if fields.get("finished_plan_id"):
        session.exec(
            update(PlanLine)
            .where(PlanLine.id == fields["finished_plan_id"], PlanLine.done_at.is_(None))
            .values(done_at=now, done_in_call=origin.call_id)
        )


def hold_for_review(
    session: Session, worker: Worker | None, draft: dict, origin: Origin, now: datetime
) -> None:
    """Keeps a report apart from the records until a supervisor has checked it."""
    session.exec(
        insert(Review)
        .values(
            draft_id=draft["id"],
            topic=draft["topic"],
            draft=draft,
            worker_id=worker.id if worker else None,
            reporter_id=origin.reporter_id,
            phone=origin.phone,
            source=origin.source,
            call_id=origin.call_id,
            status="waiting",
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["draft_id"])
    )


def describe_request(report: Report) -> str:
    if report.topic == "advance":
        return f"{money(report.amount_paise)} advance"
    if report.topic == "leave":
        return f"Leave, {report.leave_from:%d %b} to {report.leave_to:%d %b}"
    return with_quantity(report.item, report.quantity)


def with_quantity(item: str, quantity: str) -> str:
    return f"{item}, {quantity}" if quantity else item


def new_decisions(session: Session, worker_id: int, call_id: str) -> list[Report]:
    """Answers this worker has not heard yet. The same call always gets the same list."""
    decided = session.exec(
        select(Report)
        .where(
            Report.worker_id == worker_id,
            Report.topic.in_(NEED_ANSWER),
            Report.status.in_(("approved", "refused")),
            Report.told_in_call.in_(("", call_id)),
        )
        .order_by(Report.id)
    ).all()
    for report in decided:
        report.told_in_call = call_id
        session.add(report)
    return decided


def newly_closed(session: Session, worker_id: int, call_id: str, today: date) -> list[Report]:
    """Issues this worker raised that were closed this week and that they have not heard about."""
    since = datetime.combine(today - CLOSED_IS_NEWS, time(), SITE_TIMEZONE)
    closed = session.exec(
        select(Report)
        .where(
            Report.worker_id == worker_id,
            Report.topic.not_in(NEED_ANSWER),
            Report.status == "closed",
            Report.summary != "",
            Report.decided_at > since,
            Report.told_in_call.in_(("", call_id)),
        )
        .order_by(Report.id)
    ).all()
    for report in closed:
        report.told_in_call = call_id
        session.add(report)
    # The same problem reported twice is told once.
    return list({report.same_as or report.id: report for report in closed}.values())
