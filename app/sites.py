"""Keeps sites apart. A session that belongs to a site only sees and saves records of that site.

Phone calls use a session without a site, because the worker decides which site it is.
"""

from sqlalchemy import and_, event, false, func, or_
from sqlalchemy.orm import with_loader_criteria
from sqlmodel import Session, select

from app.models import (
    Ad,
    Alert,
    Answer,
    Attendance,
    BuyerReview,
    Call,
    Campaign,
    Challan,
    Change,
    DailyReport,
    DayTimes,
    Emergency,
    Enquiry,
    GearIssue,
    MorningSummary,
    Notice,
    Paper,
    Partner,
    Payment,
    PlanLine,
    Report,
    Review,
    Ride,
    SalesProject,
    SalesTalk,
    Site,
    StockItem,
    Supplier,
    SupplierCall,
    SupplyAsk,
    TaskCall,
    Visit,
    Worker,
)
from app.topics import PRIVATE

OF_A_SITE = (Challan, Change, DailyReport, Emergency, MorningSummary, Notice, StockItem, Supplier, SupplierCall, SupplyAsk, SalesProject, SalesTalk, Enquiry, BuyerReview, Partner, Paper, Campaign, Ad)
OF_A_WORKER = (Answer, Attendance, DayTimes, GearIssue, Payment, PlanLine, Ride, TaskCall)
# A caller nobody knows yet belongs to no site, so every site sees what they said.
OF_ANY_CALLER = (Call, Review)


def work_in(session: Session, site_id: int) -> None:
    session.info["site"] = site_id


def hide_money(session: Session) -> None:
    """For guests. Records about money are left out of everything this session reads."""
    session.info["no_money"] = True


def any_site(session: Session, kept_to: int | None = None) -> None:
    """For a call. A supervisor who is kept to one site finds nobody of another one by their ID."""
    session.info.pop("site", None)
    session.info["kept_to"] = kept_to


def this_site(session: Session) -> Site:
    return session.get(Site, session.info["site"])


def all_sites(session: Session) -> list:
    """Ids and names only, so a page can still show them after the session has closed."""
    return session.exec(select(Site.id, Site.name).order_by(Site.id)).all()


@event.listens_for(Session, "do_orm_execute")
def only_this_site(state) -> None:
    site_id = state.session.info.get("site")
    if site_id is None:
        return
    worker = Worker.__table__.c
    here = select(worker.id).where(or_(worker.site_id == site_id, worker.site_id.is_(None)))
    rules = [(Worker, or_(Worker.site_id == site_id, Worker.site_id.is_(None)))]
    rules += [(kind, kind.site_id == site_id) for kind in OF_A_SITE]
    rules += [(kind, kind.worker_id.in_(here)) for kind in OF_A_WORKER]
    rules += [(kind, or_(kind.worker_id.is_(None), kind.worker_id.in_(here))) for kind in OF_ANY_CALLER]
    rules.append((Visit, or_(Visit.site_id.is_(None), Visit.site_id == site_id)))
    from_outside = and_(Report.worker_id.is_(None), Report.site_id == site_id)
    rules.append((Report, or_(Report.worker_id.in_(here), from_outside)))
    # Who someone says they are is enough to show a danger on the right site.
    told_by = func.coalesce(Alert.worker_id, Alert.claimed_by)
    rules.append((Alert, or_(told_by.is_(None), told_by.in_(here))))
    if state.session.info.get("no_money"):
        # What was said or written freely can name an amount, so it is left out whole.
        rules += [(kind, false()) for kind in (Payment, Answer, TaskCall, Call, Change, MorningSummary, SupplierCall, SalesTalk, Enquiry, BuyerReview, Partner, Paper, Campaign, Ad)]
        rules += [(Report, Report.topic.not_in(PRIVATE)), (Review, Review.topic.not_in((*PRIVATE, "message", "cancel")))]
    state.statement = state.statement.options(*(with_loader_criteria(kind, rule) for kind, rule in rules))


@event.listens_for(Session, "before_flush")
def save_in_this_site(session, _context, _objects) -> None:
    site_id = session.info.get("site")
    for record in session.new:
        if site_id is not None and isinstance(record, OF_A_SITE) and record.site_id is None:
            record.site_id = site_id
