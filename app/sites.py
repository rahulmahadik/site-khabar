"""Keeps sites apart. A session that belongs to a site only sees and saves records of that site.

Phone calls use a session without a site, because the worker decides which site it is.
"""

from sqlalchemy import event, or_
from sqlalchemy.orm import with_loader_criteria
from sqlmodel import Session, select

from app.models import (
    Alert,
    Attendance,
    Call,
    Challan,
    Change,
    DailyReport,
    Emergency,
    GearIssue,
    MorningSummary,
    Notice,
    Payment,
    PlanLine,
    Report,
    Review,
    Site,
    StockItem,
    Worker,
)

OF_A_SITE = (Challan, Change, DailyReport, Emergency, MorningSummary, Notice, StockItem)
OF_A_WORKER = (Attendance, GearIssue, Payment, PlanLine, Report)
# A caller nobody knows yet belongs to no site, so every site sees what they said.
OF_ANY_CALLER = (Alert, Call, Review)


def work_in(session: Session, site_id: int) -> None:
    session.info["site"] = site_id


def any_site(session: Session) -> None:
    session.info.pop("site", None)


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
    state.statement = state.statement.options(*(with_loader_criteria(kind, rule) for kind, rule in rules))


@event.listens_for(Session, "before_flush")
def save_in_this_site(session, _context, _objects) -> None:
    site_id = session.info.get("site")
    for record in session.new:
        if site_id is not None and isinstance(record, OF_A_SITE) and record.site_id is None:
            record.site_id = site_id
