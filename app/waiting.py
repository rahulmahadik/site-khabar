"""How much is waiting for someone, for the numbers in the menu."""

from sqlmodel import Session, func, select

from app.callers import to_confirm
from app.models import Enquiry, Report, Review, Visit, Worker
from app.topics import ISSUES, NEED_ANSWER


def waiting(session: Session) -> dict[str, int]:
    """By page. An issue that several people reported counts once."""
    is_open = select(func.count()).select_from(Report).where(Report.status == "open")
    held = session.exec(select(func.count()).select_from(Review).where(Review.status == "waiting")).one()
    new = select(func.count()).select_from(Worker).where(Worker.verified.is_(False), Worker.left_on.is_(None))
    return {
        "/review": held + len(to_confirm(session)),
        "/workers": session.exec(new).one(),
        "/visitors": session.exec(select(func.count()).select_from(Visit).where(Visit.status == "open")).one(),
        "/requests": session.exec(is_open.where(Report.topic.in_(NEED_ANSWER))).one(),
        "/sales": session.exec(select(func.count()).select_from(Enquiry).where(Enquiry.status == "new")).one(),
        "/issues": session.exec(is_open.where(Report.topic.in_(ISSUES), Report.same_as.is_(None))).one(),
    }


def to_call_back(session: Session) -> int:
    """People from outside who asked for a call from the manager."""
    return session.exec(select(func.count()).select_from(Visit).where(Visit.status == "open", Visit.call_back)).one()


def menu_counts(request) -> dict[str, int]:
    """With its own session, because an error page is drawn after the first one has closed."""
    with Session(request.app.state.engine, info=dict(request.state.limits)) as session:
        return waiting(session)
