"""Joins reports of the same problem, so three calls about one railing are one issue."""

from datetime import datetime, timedelta

from sqlmodel import Session, func, select

from app.models import Report, Worker
from app.sarvam import Sarvam, SarvamUnavailable

LOOK_BACK = timedelta(days=14)
MAX_COMPARED = 20
SAME = 0.8
JOINED_TOPICS = ("safety", "tools", "work_update")


def text_of(report: Report) -> str:
    return report.summary_en or report.summary


def join_repeats(engine, sarvam: Sarvam, now: datetime) -> None:
    """Looks once at every new report. If the model cannot be reached it stays a separate issue."""
    with Session(engine) as session:
        new = session.exec(select(Report).where(Report.compared.is_(False), Report.status == "open").order_by(Report.id)).all()
        for report in new:
            report.compared = True
            session.add(report)
            session.commit()
            first = first_report(session, sarvam, report, now) if report.topic in JOINED_TOPICS else None
            if first:
                report.same_as = first.id
                first.danger = first.danger or report.danger
                session.add_all([report, first])
                session.commit()


def site_of(session: Session, report: Report) -> int | None:
    return session.get(Worker, report.worker_id).site_id if report.worker_id else report.site_id


def first_report(session: Session, sarvam: Sarvam, report: Report, now: datetime) -> Report | None:
    known = session.exec(
        select(Report)
        .outerjoin(Worker, Worker.id == Report.worker_id)
        .where(
            func.coalesce(Worker.site_id, Report.site_id) == site_of(session, report),
            Report.id < report.id,
            Report.topic == report.topic,
            Report.status.in_(("open", "in_progress")),
            Report.same_as.is_(None),
            Report.created_at > now - LOOK_BACK,
        )
        .order_by(Report.id.desc())
        .limit(MAX_COMPARED)
    ).all()
    if not known:
        return None
    same = same_problem(sarvam, text_of(report), {str(other.id): text_of(other) for other in known})
    return next((other for other in known if str(other.id) == same), None)


def same_problem(sarvam: Sarvam, new: str, known: dict[str, str]) -> str | None:
    """The key of the earlier report about the same problem. If the model cannot be reached, it counts as a new one."""
    question = {
        "type": "choice",
        "instructions": "Which earlier report is about the very same problem at the same place?",
        "criteria": known | {"none": "None of them. It is a different problem, a different place, or not clear"},
    }
    try:
        answer = sarvam.decide({"new_report": new}, {"same": question})["same"]
    except SarvamUnavailable:
        return None
    best = max(answer, key=answer.get)
    return best if best in known and answer[best] >= SAME else None
