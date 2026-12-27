"""Removes old records for good, after the time the manager chose for the site. Off unless they choose one."""

from datetime import datetime, timedelta

from sqlmodel import Session, delete, or_, select, update

from app import sites
from app.models import (
    Alert,
    Answer,
    BuyerReview,
    Call,
    CallEnd,
    DailyReport,
    Emergency,
    EmergencyAttempt,
    EmergencyCall,
    Enquiry,
    MorningSummary,
    Notice,
    NoticeHeard,
    OwnVoice,
    Paper,
    PlanLine,
    Report,
    Review,
    Ride,
    SalesTalk,
    Site,
    SupplierCall,
    SupplyAsk,
    TaskCall,
    Turn,
    Visit,
)
from app.reading import forget

CHOICES = [
    ("0", "Kept until someone removes them"),
    ("3", "Removed after 3 months"),
    ("6", "Removed after 6 months"),
    ("12", "Removed after 1 year"),
    ("24", "Removed after 2 years"),
]
DAYS_IN_A_MONTH = 31
# Everything else about a report is finished.
UNFINISHED = ("open", "in_progress")


def remove_old(engine, now: datetime) -> None:
    with Session(engine) as session:
        kept_for = {site.id: site.keep_months for site in session.exec(select(Site)).all()}
    for site_id, months in kept_for.items():
        if months:
            with Session(engine) as session:
                sites.work_in(session, site_id)
                # A caller nobody could name belongs to no site, so the site that keeps things longest decides.
                everyone_agrees = all(kept_for.values()) and months == max(kept_for.values())
                remove_from_site(session, now - timedelta(days=months * DAYS_IN_A_MONTH), everyone_agrees)


def remove_from_site(session: Session, before: datetime, with_unknown: bool) -> None:
    def ids(table, *rules) -> list:
        return list(session.exec(select(table.id).where(*rules)))

    def known(table):
        return or_(table.worker_id.is_not(None), with_unknown)

    def drop(table, column, values: list) -> None:
        session.exec(delete(table).where(column.in_(values)))

    day = before.date()
    calls = ids(Call, Call.created_at < before, known(Call))
    reports = finished_reports(session, before)
    alerts = ids(Alert, Alert.created_at < before, Alert.handled_at.is_not(None), known(Alert))
    visits = ids(Visit, Visit.created_at < before, Visit.status == "closed", or_(Visit.site_id.is_not(None), with_unknown))
    calls = [call_id for call_id in calls if call_id not in set(open_visits(session))]
    reviews = ids(Review, Review.created_at < before, Review.status != "waiting", known(Review))
    forget(session, words_of(session, calls, reports, alerts, visits) | words_of_answers(session, reports, reviews) | words_of_suppliers(session, reports))

    drop(Visit, Visit.id, visits)
    drop(Turn, Turn.call_id, calls)
    drop(CallEnd, CallEnd.call_id, calls)
    drop(Call, Call.id, calls)
    drop(Answer, Answer.report_id, reports)
    drop(Answer, Answer.review_id, reviews)
    asks = ids(SupplyAsk, SupplyAsk.report_id.in_(reports))
    drop(SupplierCall, SupplierCall.ask_id, asks)
    drop(SupplyAsk, SupplyAsk.id, asks)
    # An entry that was opened again and a danger told later can still name what goes now.
    session.exec(update(Visit).where(Visit.report_id.in_(reports)).values(report_id=None))
    # Whoever told the same can be on another site by now.
    here = sites.this_site(session).id
    sites.any_site(session)
    for table, gone in ((Alert, alerts), (Report, reports)):
        session.exec(update(table).where(table.same_as.in_(gone)).values(same_as=None))
    sites.work_in(session, here)
    drop(Report, Report.id, reports)
    drop(Alert, Alert.id, alerts)
    drop(Review, Review.id, reviews)
    forget(session, set(session.exec(select(TaskCall.said).where(TaskCall.day < day))))
    for table in (DailyReport, Ride, PlanLine, TaskCall):
        drop(table, table.id, ids(table, table.day < day))
    asked = ids(Enquiry, Enquiry.created_at < before, Enquiry.status == "closed")
    talks = list(session.exec(select(Enquiry.talk_id).where(Enquiry.id.in_(asked), Enquiry.talk_id.is_not(None))))
    forget(session, {one for questions in session.exec(select(Enquiry.questions).where(Enquiry.id.in_(asked))) for one in questions})
    forget(session, {text for pair in session.exec(select(BuyerReview.summary, BuyerReview.fix).where(BuyerReview.enquiry_id.in_(asked))) for text in pair})
    drop(Paper, Paper.enquiry_id, asked)
    drop(BuyerReview, BuyerReview.enquiry_id, asked)
    drop(SalesTalk, SalesTalk.id, ids(SalesTalk, SalesTalk.kind == "review", SalesTalk.about.in_(asked)))
    drop(Enquiry, Enquiry.id, asked)
    drop(SalesTalk, SalesTalk.id, talks)
    old_days = list(session.exec(select(MorningSummary.day).where(MorningSummary.day < day)))
    session.exec(
        delete(MorningSummary).where(MorningSummary.day.in_(old_days), MorningSummary.site_id == session.info["site"])
    )
    notices = ids(Notice, Notice.last_day < day)
    drop(NoticeHeard, NoticeHeard.notice_id, notices)
    drop(OwnVoice, OwnVoice.notice_id, notices)
    drop(Notice, Notice.id, notices)
    emergencies = ids(Emergency, Emergency.created_at < before)
    rung = ids(EmergencyCall, EmergencyCall.emergency_id.in_(emergencies))
    drop(EmergencyAttempt, EmergencyAttempt.call_id, rung)
    drop(EmergencyCall, EmergencyCall.id, rung)
    drop(Emergency, Emergency.id, emergencies)
    session.commit()


def finished_reports(session: Session, before: datetime) -> list[int]:
    """An advance that is approved and not yet paid stays, and so does the first report of a problem still open."""
    unpaid = (Report.topic == "advance") & (Report.status == "approved") & Report.paid_at.is_(None)
    old = select(Report.id).where(Report.created_at < before, Report.status.not_in(UNFINISHED), ~unpaid)
    found = set(session.exec(old))
    joined = dict(session.exec(select(Report.id, Report.same_as).where(Report.same_as.is_not(None))).all())
    return [report_id for report_id in found if all(later in found for later, first in joined.items() if first == report_id)]


def open_visits(session: Session):
    """The calls of visitors who still wait for something."""
    return session.exec(select(Visit.call_id).where(Visit.status == "open", Visit.call_id.is_not(None)))


def words_of(session: Session, calls: list, reports: list, alerts: list, visits: list) -> set[str]:
    turns = session.exec(select(Turn.said, Turn.reply).where(Turn.call_id.in_(calls))).all()
    told = session.exec(select(Report.summary, Report.summary_en).where(Report.id.in_(reports))).all()
    told += session.exec(select(Visit.said, Visit.summary).where(Visit.id.in_(visits))).all()
    told += session.exec(select(Visit.summary_en, Visit.name).where(Visit.id.in_(visits))).all()
    transcripts = session.exec(select(CallEnd.transcript).where(CallEnd.call_id.in_(calls))).all()
    warnings = session.exec(select(Alert.said).where(Alert.id.in_(alerts))).all()
    lines = {line["text"] for transcript in transcripts for line in transcript}
    return {text for pair in (*turns, *told) for text in pair} | lines | set(warnings)


def words_of_answers(session: Session, reports: list, reviews: list) -> set[str]:
    about = or_(Answer.report_id.in_(reports), Answer.review_id.in_(reviews))
    return {text for pair in session.exec(select(Answer.said, Answer.words).where(about)) for text in pair}


def words_of_suppliers(session: Session, reports: list) -> set[str]:
    asks = select(SupplyAsk.id).where(SupplyAsk.report_id.in_(reports))
    found = session.exec(select(SupplierCall.heard).where(SupplierCall.ask_id.in_(asks))).all()
    return {given["said"] for heard in found for given in heard.values()}
