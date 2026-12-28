from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import JSON, CheckConstraint, Column, Index, UniqueConstraint
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid4())


class Site(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    pay_day: int = 0
    worker_pins: bool = False
    # Minutes after midnight. An end that is not after the start is on the next day.
    starts_at: int | None = None
    ends_at: int | None = None
    break_minutes: int = 0
    # 0 keeps them for ever.
    keep_months: int = 0
    # How often a number that belongs to no approved worker may call or report in a day.
    unknown_calls: int = 10
    # The number people call. It is printed on the poster.
    line_number: str = ""
    # In the address of the feedback page. The page is closed while this is empty.
    feedback_code: str = ""
    # What the manager lets people from outside hear, by part.
    for_visitors: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False, server_default="{}"))


class Blocked(SQLModel, table=True):
    """A phone number the manager has blocked. It holds for every site, because they share one line."""

    id: int | None = Field(default=None, primary_key=True)
    phone: str = Field(unique=True)
    blocked_by: str
    created_at: datetime = Field(default_factory=utc_now)


class Worker(SQLModel, table=True):
    """The employee ID is unique on a site. A phone can belong to several workers."""

    __table_args__ = (Index("ix_worker_site_number", "site_id", "number", unique=True),)

    id: int | None = Field(default=None, primary_key=True)
    number: int | None = None
    name: str
    phone: str = Field(index=True)
    language: str = "hi-IN"
    trade: str = ""
    home_state: str = ""
    site_id: int | None = Field(default=None, foreign_key="site.id")
    stated_site: str = ""
    verified: bool = False
    agreed_to_calls: bool = False
    # They asked for no more calls. Safety alerts are something else. Only a person ends it, after asking them.
    no_calls: bool = False
    left_on: date | None = None
    daily_wage_paise: int = 0
    overtime_hour_paise: int = 0
    pin_hash: str = ""
    pin_failures: int = 0
    pin_locked_until: datetime | None = None

    @property
    def label(self) -> str:
        return f"{self.name}, ID {self.number}" if self.number else f"{self.name}, no ID yet"


class AppPhone(SQLModel, table=True):
    """A phone with the app on it. Of the code and of the key of the phone only a hash is kept."""

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    code_hash: str = Field(default="", index=True)
    code_until: float = 0
    # Empty until the code was used.
    token_hash: str | None = Field(default=None, unique=True)
    name: str = ""
    added_by: str = ""
    used_on: date | None = None
    off_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Visit(SQLModel, table=True):
    """What someone from outside told about a delivery or a visit. It changes no other record by itself."""

    id: int | None = Field(default=None, primary_key=True)
    draft_id: str = Field(unique=True)
    # Not known if there are several sites and they named none.
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    name: str
    name_en: str = ""
    about: str = "other"
    said: str
    summary: str
    summary_en: str = ""
    rating: int | None = None
    language: str = "hi-IN"
    phone: str = ""
    source: str = "phone"
    call_id: str | None = Field(default=None, foreign_key="call.id", index=True)
    status: str = "open"
    follow_up: bool = False
    # They want to be called back by a person. The agent never calls them.
    call_back: bool = False
    delivery_noted_at: datetime | None = None
    report_id: int | None = Field(default=None, foreign_key="report.id")
    decided_by: str = ""
    decided_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Attendance(SQLModel, table=True):
    __table_args__ = (
        UniqueConstraint("worker_id", "day"),
        CheckConstraint("half_days IN (1, 2)"),
        CheckConstraint("overtime_minutes >= 0"),
    )

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id")
    day: date
    half_days: int
    overtime_minutes: int = 0
    earned_paise: int = 0
    # The part of it that is overtime of a worker without a daily wage. While it is all of it, the day itself is still to
    # be priced. Not known for days saved before this was kept.
    overtime_alone_paise: int | None = None
    source: str = "browser"
    call_id: str | None = Field(default=None, index=True)
    reported_by: int | None = Field(default=None, foreign_key="worker.id")
    edited_by: str = ""
    updated_at: datetime = Field(default_factory=utc_now)


class DayTimes(SQLModel, table=True):
    """When a worker said they came and left. When they said it is kept apart from the time itself."""

    __table_args__ = (UniqueConstraint("worker_id", "day"),)

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id")
    day: date = Field(index=True)
    came: int | None = None
    left: int | None = None
    came_told_at: datetime | None = None
    left_told_at: datetime | None = None
    came_call_id: str | None = None
    left_call_id: str | None = None
    source: str = "browser"
    reported_by: int | None = Field(default=None, foreign_key="worker.id")
    edited_by: str = ""
    updated_at: datetime = Field(default_factory=utc_now)


class Ride(SQLModel, table=True):
    """One thing said about the vehicle to or from the site. The newest for each way counts."""

    id: int | None = Field(default=None, primary_key=True)
    draft_id: str = Field(unique=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    day: date = Field(index=True)
    way: str
    status: str
    said_at: int | None = None
    source: str = "browser"
    call_id: str | None = None
    reported_by: int | None = Field(default=None, foreign_key="worker.id")
    created_at: datetime = Field(default_factory=utc_now)


class Payment(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    day: date
    amount_paise: int


class Report(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    draft_id: str = Field(unique=True)
    # Nobody on the list, if someone from outside reported it. Then the site is kept here.
    worker_id: int | None = Field(default=None, foreign_key="worker.id", index=True)
    from_outside: str = ""
    site_id: int | None = Field(default=None, foreign_key="site.id")
    topic: str
    routed_to: str
    status: str = "open"
    danger: bool = False
    said: str
    summary: str = ""
    summary_en: str = ""
    item: str = ""
    item_count: int = 0
    quantity: str = ""
    # What was asked for in the worker's own words, for reading back. The item is in English.
    spoken: str = ""
    amount_paise: int | None = None
    leave_from: date | None = None
    leave_to: date | None = None
    # The day material is needed, if they named one.
    needed_on: date | None = None
    source: str = "browser"
    call_id: str | None = Field(default=None, index=True)
    reported_by: int | None = Field(default=None, foreign_key="worker.id")
    unproven_phone: str = ""
    decided_at: datetime | None = None
    decided_by: str = ""
    told_in_call: str = ""
    paid_at: datetime | None = None
    # When the manager first had it on a screen.
    seen_at: datetime | None = None
    compared: bool = False
    same_as: int | None = Field(default=None, foreign_key="report.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class Review(SQLModel, table=True):
    """Something said by a caller who could not be proven to be the worker it is about."""

    id: int | None = Field(default=None, primary_key=True)
    draft_id: str = Field(unique=True)
    topic: str
    draft: dict = Field(sa_column=Column(JSON, nullable=False))
    worker_id: int | None = Field(default=None, foreign_key="worker.id", index=True)
    reporter_id: int | None = Field(default=None, foreign_key="worker.id")
    phone: str = Field(index=True)
    source: str
    call_id: str | None = Field(default=None, index=True)
    status: str = "waiting"
    created_at: datetime = Field(default_factory=utc_now)
    decided_at: datetime | None = None
    decided_by: str = ""


class Alert(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    turn_id: str = Field(unique=True)
    call_id: str = ""
    worker_id: int | None = Field(default=None, foreign_key="worker.id")
    phone: str
    # The other worker, if the caller spoke for someone else.
    about_id: int | None = Field(default=None, foreign_key="worker.id")
    said: str
    # Its life is in alarms.py. A danger told by someone who is not an approved worker waits as "to_confirm".
    state: str = "live"
    # Someone is hurt or trapped, or there is a fire.
    hurt: bool = False
    # When its state last changed.
    moved_at: datetime | None = None
    # The first report of the same danger, by someone else.
    same_as: int | None = Field(default=None, foreign_key="alert.id")
    compared: bool = False
    # Who the caller said they are, on a phone that is not theirs.
    claimed_by: int | None = Field(default=None, foreign_key="worker.id")
    reason: str = ""
    decided_by: str = ""
    live_at: datetime | None = None
    routed_to: str = "manager"
    called_at: datetime | None = None
    handled_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Call(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    phone: str
    worker_id: int | None = Field(default=None, foreign_key="worker.id")
    language: str = "hi-IN"
    # What the phone agent last said the language is. Only a change means that the caller switched.
    agent_language: str = "hi-IN"
    switched_language: bool = False
    source: str = "browser"
    state: str = "listening"
    draft: dict | None = Field(default=None, sa_column=Column(JSON))
    waiting: list = Field(default_factory=list, sa_column=Column(JSON))
    # What the caller has told so far. One yes at the end saves all of it.
    noted: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # The lines that were used, so none is said twice in the same words.
    told: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # What the agent said last. A short answer such as "no" means nothing without it.
    last_line: str = ""
    # The danger that the caller is being asked about. Everything else waits behind it.
    danger: dict | None = Field(default=None, sa_column=Column(JSON))
    # The emergency call this caller missed. They are asked "are you safe?" before anything else.
    roll_call: str | None = None
    # The manager's question that was asked at the start. The next words are the answer to it.
    asked_by_manager: int | None = None
    last_at: datetime | None = None
    misses: int = 0
    # What someone who is not known yet has told: their name, their words, and whether they are a visitor or new.
    guest: dict | None = Field(default=None, sa_column=Column(JSON))
    silences: int = 0
    pin_was_right: bool = False
    # The next report is about this other worker, after the caller has said so.
    speaks_for: int | None = Field(default=None, foreign_key="worker.id")
    # How the call stood before its last sentence, in case more of that sentence still comes.
    before: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utc_now)


class CallEnd(SQLModel, table=True):
    call_id: str = Field(foreign_key="call.id", primary_key=True)
    seconds: int
    ended_at: datetime
    unconfirmed: str = ""
    transcript: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class Emergency(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    text: str
    texts: dict = Field(sa_column=Column(JSON))
    untranslated: list = Field(default_factory=list, sa_column=Column(JSON))
    state: str = "draft"
    # Empty for real calls, or "test" or "demo".
    mode: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    started_at: datetime | None = None
    ended_at: datetime | None = None


class EmergencyCall(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("emergency_id", "worker_id"),)

    id: str = Field(default_factory=new_id, primary_key=True)
    emergency_id: str = Field(foreign_key="emergency.id")
    worker_id: int = Field(foreign_key="worker.id")
    language: str
    status: str
    answer: str = ""
    # The worker's own words, and the floor if they named one.
    said: str = ""
    floor: str = ""
    # How often it was not clear whether they are safe.
    unclear: int = 0
    # The call in which they rang the number themselves and answered there.
    rang_back: str = ""
    # On the site when the alert was written, so called first.
    here: bool = False
    sends: int = 0
    sent_at: datetime | None = Field(default=None, index=True)
    # Only Sarvam gets this. It comes back with the result.
    proof: str = ""


class EmergencyAttempt(SQLModel, table=True):
    id: str = Field(primary_key=True)
    call_id: str = Field(foreign_key="emergencycall.id", index=True)


class Answer(SQLModel, table=True):
    """What the manager answered or asked about a request, and the call that tells the worker. Its rules are in call_back.py."""

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    # One of the two: a request that was saved, or something that still waits for a check.
    report_id: int | None = Field(default=None, foreign_key="report.id", index=True)
    review_id: int | None = Field(default=None, foreign_key="review.id", index=True)
    kind: str
    # In the manager's own words, and the same for the worker.
    words: str = ""
    language: str
    spoken: str = ""
    who: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    # Empty until somebody presses the button that calls.
    status: str = ""
    asked_by: str = ""
    asked_at: datetime | None = None
    not_before: datetime | None = None
    # One entry for each time the phone rang: when, and how it ended.
    tries: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    sent_at: datetime | None = Field(default=None, index=True)
    # A new one for every try. Only Sarvam gets it, and it comes back with the result.
    proof: str = ""
    # How far the talk is: who, pin, told or over.
    step: str = ""
    misses: int = 0
    said: str = ""
    # The call in which the worker heard it. Nothing is told twice.
    told_in_call: str = ""
    # "test" or "demo", or empty for a real call.
    mode: str = ""
    # Only in the demo, for the screen of the pretended phone.
    talk: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class PlanLine(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("worker_id", "day"),)

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id")
    day: date = Field(index=True)
    text: str
    spoken: str = ""
    done_at: datetime | None = None
    done_in_call: str | None = None


class TaskCall(SQLModel, table=True):
    """The calls about one task of the plan, two at most. Worker, day and text name the task, so a changed text is a new
    one. The rules are in task_call.py."""

    __table_args__ = (UniqueConstraint("worker_id", "day", "text"),)

    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    day: date = Field(index=True)
    text: str
    # What the worker hears.
    spoken: str = ""
    language: str
    # What the last call was for: tell, ask, or both in one.
    kind: str = "tell"
    # Empty until somebody presses the button, or the afternoon comes.
    status: str = ""
    asked_by: str = ""
    asked_at: datetime | None = None
    not_before: datetime | None = None
    # One entry for each time the phone rang: when, and how it ended.
    tries: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    sent_at: datetime | None = Field(default=None, index=True)
    # A new one for every try. Only Sarvam gets it, and it comes back with the result.
    proof: str = ""
    # How far the talk is: who, pin, told, asked, why, material or over.
    step: str = ""
    misses: int = 0
    # They have heard what the task is.
    told: bool = False
    # done, half, not_started, stuck or to_check. Only the worker's own words put something here.
    state: str = ""
    said: str = ""
    said_at: datetime | None = None
    # Material the agent has offered to ask for. Without a yes nothing is asked for.
    offer: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # The danger they are being asked about.
    danger: dict | None = Field(default=None, sa_column=Column(JSON))
    # "test" or "demo", or empty for a real call.
    mode: str = ""
    # Only in the demo, for the screen of the pretended phone.
    talk: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class DailyReport(SQLModel, table=True):
    id: str = Field(primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    day: date = Field(index=True)
    language: str = "hi-IN"
    said: list = Field(default_factory=list, sa_column=Column(JSON))
    turns: list = Field(default_factory=list, sa_column=Column(JSON))
    record: dict | None = Field(default=None, sa_column=Column(JSON))
    saved_at: datetime | None = None

    @property
    def people(self) -> int:
        return sum(line["count"] for line in self.record["people"])


class MorningSummary(SQLModel, table=True):
    site_id: int | None = Field(default=None, foreign_key="site.id", primary_key=True)
    day: date = Field(primary_key=True)
    facts: dict = Field(sa_column=Column(JSON))
    text: str
    text_hi: str = ""
    spoken: dict = Field(default_factory=dict, sa_column=Column(JSON))


class GearIssue(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", index=True)
    item: str
    count: int = 1
    status: str = "out"
    given_on: date
    closed_on: date | None = None


class Notice(SQLModel, table=True):
    """For the whole site when no workers are named."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    draft_id: str | None = Field(default=None, unique=True)
    text: str
    language: str = "en-IN"
    texts: dict = Field(sa_column=Column(JSON, nullable=False))
    untranslated: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    worker_ids: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    last_day: date
    created_at: datetime = Field(default_factory=utc_now)


class OwnVoice(SQLModel, table=True):
    """An announcement in someone's own voice. Deleted when it stops playing. The sample is never stored."""

    notice_id: int = Field(foreign_key="notice.id", primary_key=True)
    language: str = Field(primary_key=True)
    sound: bytes
    who: str
    agreed_at: datetime


class NoticeHeard(SQLModel, table=True):
    notice_id: int = Field(foreign_key="notice.id", primary_key=True)
    worker_id: int = Field(foreign_key="worker.id", primary_key=True)
    call_id: str
    at: datetime = Field(default_factory=utc_now)


class StockItem(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("site_id", "name"),)

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    name: str
    unit: str
    low_at: int = 0


class Challan(SQLModel, table=True):
    id: str = Field(primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    job_id: str
    state: str = "reading"
    read: dict | None = Field(default=None, sa_column=Column(JSON))
    supplier: str = ""
    number: str = ""
    day: date | None = None
    created_at: datetime = Field(default_factory=utc_now)


class Supplier(SQLModel, table=True):
    """A shop or dealer the manager has saved. Its rules are in suppliers.py."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    name: str
    phone: str
    language: str = "hi-IN"
    sells: str = ""
    agreed_to_calls: bool = False
    # They asked for no more calls. Only a new agreement ends that.
    no_calls: bool = False
    removed: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class SupplyAsk(SQLModel, table=True):
    """One question to up to three suppliers, for one request. It keeps what was asked, because the request can change."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    report_id: int = Field(foreign_key="report.id", index=True)
    item: str
    quantity: str = ""
    needed_on: date | None = None
    # asking, ordering, ordered, delivered or closed.
    state: str = "asking"
    asked_by: str
    # The supplier's answer the manager picked, and who picked it.
    picked: int | None = None
    picked_by: str = ""
    # The delivery that a person saved for it, and what was different.
    challan_id: str | None = Field(default=None, foreign_key="challan.id")
    differences: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utc_now)
    moved_at: datetime = Field(default_factory=utc_now)


class SupplierCall(SQLModel, table=True):
    """One call to a supplier: the question, or later the order."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    ask_id: int = Field(foreign_key="supplyask.id", index=True)
    supplier_id: int = Field(foreign_key="supplier.id")
    # ask or order.
    kind: str = "ask"
    language: str
    # What the agent calls the material, in the supplier's language.
    what: str
    status: str = "waiting"
    # How far the talk is: stock, price, day, charge, right or over.
    step: str = ""
    misses: int = 0
    # What they answered, by step: their words, and what was understood.
    heard: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    # They said yes to what was read back.
    confirmed: bool = False
    talk: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utc_now)


class SalesProject(SQLModel, table=True):
    """The facts sheet of a site whose flats are for sale. The agent tells buyers nothing else. Its rules are in sales.py."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", unique=True)
    name: str
    place: str
    # The price from, in paise, by the number of bedrooms. JSON keeps the numbers as text.
    flats: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    possession: date | None = None
    rera: str = ""


class Partner(SQLModel, table=True):
    """Someone outside who brings buyers and gets a part of the price for each flat that is booked."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    name: str
    phone: str
    language: str
    # Hundredths of a percent, so 1.5 percent is 150.
    commission: int
    # Kept, because the buyers and what is due stay.
    removed: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class Campaign(SQLModel, table=True):
    """One advertisement that was paid for. Its rules are in adverts.py."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    name: str
    company: str
    place: str
    language: str
    starts: date
    ends: date
    cost_paise: int
    # What a buyer says, so that the enquiry counts for this one.
    code: str


class Ad(SQLModel, table=True):
    """The text of an advertisement in one language. Without a name in approved_by it is a draft."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    language: str
    text: str
    english: str
    numbers_differ: bool = False
    approved_by: str = ""
    # Made when someone listens for the first time.
    sound: str = ""


class SalesTalk(SQLModel, table=True):
    """One talk with a buyer. How it goes is in sales_talk.py, and after a visit in sales_review.py."""

    id: str = Field(primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    language: str
    phone: str
    # enquiry, review or partner.
    kind: str = "enquiry"
    # The enquiry of the buyer who tells about the visit, or the partner who registers one. No foreign key, because an enquiry already points to its talk.
    about: int | None = Field(default=None, index=True)
    # browser or phone.
    line: str = "browser"
    # The question that is open, or over.
    step: str = ""
    misses: int = 0
    noted: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    talk: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # The last turn, so that one sent twice counts once.
    last_turn: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class Enquiry(SQLModel, table=True):
    """Someone who may buy a flat and said yes to being called."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    talk_id: str | None = Field(default=None, foreign_key="salestalk.id", unique=True)
    name: str = ""
    phone: str
    language: str
    # The number of bedrooms, or none if they did not say.
    bedrooms: int | None = None
    budget_paise: int | None = None
    area: str = ""
    # When they would like to come. The sales person confirms it.
    wants_on: date | None = None
    # In minutes after midnight.
    wants_at: int | None = None
    source: str = ""
    # What the agent could not answer, in their own words.
    questions: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    status: str = "new"
    # Booked by the sales person, in the time of the site.
    visit_on: date | None = None
    visit_at: int | None = None
    came: bool = False
    # Who registered this buyer first.
    partner_id: int | None = Field(default=None, foreign_key="partner.id", index=True)
    campaign_id: int | None = Field(default=None, foreign_key="campaign.id", index=True)
    # Written when the flat is booked, so a later change of the percentage changes nothing here.
    price_paise: int | None = None
    commission_paise: int | None = None
    commission_paid: bool = False
    created_at: datetime = Field(default_factory=utc_now)


class BuyerReview(SQLModel, table=True):
    """What a buyer said after the visit. The public page shows it only if they agreed and the manager approved it."""

    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    enquiry_id: int = Field(foreign_key="enquiry.id", index=True)
    # Only the first name, because that is what they agreed to.
    name: str = ""
    language: str
    said: str
    summary: str
    # happy, not_happy, mixed or not_said.
    feels: str = "not_said"
    fix: str = ""
    agreed: bool = False
    approved_by: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class Paper(SQLModel, table=True):
    """What stood on a paper of a buyer. There is no picture, and never a full Aadhaar number. Its rules are in papers.py."""

    id: str = Field(primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    enquiry_id: int = Field(foreign_key="enquiry.id", index=True)
    # pan, aadhaar or address.
    kind: str
    # Empty once it is read.
    job_id: str = ""
    # reading, check, kept or failed.
    state: str = "reading"
    read: dict | None = Field(default=None, sa_column=Column(JSON))
    # Who asked the buyer.
    agreed_with: str
    checked_by: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class StockUpdate(SQLModel, table=True):
    """Quantities are whole thousandths of the unit."""

    id: int | None = Field(default=None, primary_key=True)
    item_id: int = Field(foreign_key="stockitem.id", index=True)
    change: int
    source: str
    challan_id: str | None = Field(default=None, foreign_key="challan.id")
    at: datetime = Field(default_factory=utc_now)


class Change(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    site_id: int | None = Field(default=None, foreign_key="site.id", index=True)
    at: datetime = Field(default_factory=utc_now)
    who: str
    what: str


class Supervisor(SQLModel, table=True):
    """A login of their own. The site is a limit, and none means every site."""

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True)
    password_hash: str
    site_id: int | None = Field(default=None, foreign_key="site.id")
    active: bool = True
    created_at: datetime = Field(default_factory=utc_now)


class LoginSession(SQLModel, table=True):
    token_hash: str = Field(primary_key=True)
    role: str
    supervisor_id: int | None = Field(default=None, foreign_key="supervisor.id")
    site_id: int | None = Field(default=None, foreign_key="site.id")
    expires_at: float


class LoginFailure(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = ""
    at: float


class Turn(SQLModel, table=True):
    id: str = Field(primary_key=True)
    call_id: str = Field(foreign_key="call.id", index=True)
    said: str = ""
    reply: str = ""
    record: dict | None = Field(default=None, sa_column=Column(JSON))
    alerted: bool = False
    done: bool = False
    # What the phone agent was told to do next, so a repeated request gets the same answer.
    status: str = ""
    started_at: datetime = Field(default_factory=utc_now)


class Translation(SQLModel, table=True):
    """What someone said, in a language of the console. Kept so nothing is translated twice."""

    said: str = Field(primary_key=True)
    language: str = Field(primary_key=True)
    text: str


class Alive(SQLModel, table=True):
    """One row with the last time the app was known to be running."""

    id: int = Field(primary_key=True)
    at: datetime


class Outage(SQLModel, table=True):
    """A time when the app was off or its phone tools failed."""

    id: int | None = Field(default=None, primary_key=True)
    began_at: datetime
    ended_at: datetime
    looked_up: bool = False
