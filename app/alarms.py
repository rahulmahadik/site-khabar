"""The life of a danger report. An approved worker is asked once, at once, and only a clear yes or a person at the site
makes it the red alarm. Without an answer it is never dropped: it waits at the top for the manager."""

from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlmodel import Session, select

from app.callers import UNKNOWN
from app.models import Alert, Call, Report, Worker, utc_now
from app.parts import is_within
from app.repeats import same_problem
from app.sarvam import Sarvam

ASKING, LIVE, UNCONFIRMED, TAKEN_BACK, FALSE = "asking", "live", "unconfirmed", "taken_back", "false_alarm"
# From someone who is not an approved worker.
TO_CONFIRM = "to_confirm"
OPEN = (LIVE, UNCONFIRMED, ASKING)
# A worker who is still in the call answers within seconds.
ANSWER_WITHIN = timedelta(minutes=1)
# Two workers who tell of one danger do so within a short time.
SAME_WITHIN = timedelta(hours=3)
# So long the manager still sees a danger that the worker took back.
LOOK_WITHIN = timedelta(days=1)


def confirm(session: Session, alert: Alert, now: datetime, who: str = "") -> Report:
    """The yes of the worker, or of a person at the site. The alarm and the safety report start together."""
    alert.state, alert.live_at, alert.moved_at, alert.decided_by, alert.handled_at = LIVE, now, now, who, None
    session.add(alert)
    report = session.exec(select(Report).where(Report.draft_id == report_id_of(alert))).first() or as_issue(session, alert, now)
    session.add(report)
    return report


def take_back(session: Session, alert: Alert, now: datetime) -> None:
    alert.state, alert.moved_at, alert.handled_at = TAKEN_BACK, now, now
    session.add(alert)


def leave_open(session: Session, alert: Alert) -> None:
    if alert.state == ASKING:
        alert.state, alert.moved_at = UNCONFIRMED, utc_now()
        session.add(alert)


def leave_open_after(session: Session, call_id: str) -> None:
    """The call is over, and nobody can answer the question any more."""
    for alert in session.exec(select(Alert).where(Alert.call_id == call_id, Alert.state == ASKING)):
        leave_open(session, alert)


def leave_open_unanswered(session: Session, now: datetime) -> None:
    for alert in session.exec(select(Alert).where(Alert.state == ASKING, Alert.moved_at < now - ANSWER_WITHIN)):
        leave_open(session, alert)
    session.commit()


def was_false(session: Session, alert: Alert, now: datetime, who: str) -> None:
    """Closed as a false alarm. It stays in the log and is counted, and its safety report no longer stands as an issue."""
    alert.state, alert.moved_at, alert.handled_at, alert.decided_by = FALSE, now, now, who
    session.add(alert)
    for report in reports_of(session, [alert]):
        report.status, report.decided_at, report.decided_by = "cancelled", now, who
        session.add(report)


def reports_of(session: Session, alerts: list[Alert]) -> list[Report]:
    return session.exec(select(Report).where(Report.draft_id.in_([report_id_of(alert) for alert in alerts]))).all()


def report_id_of(alert: Alert) -> str:
    return str(uuid5(NAMESPACE_URL, f"danger {alert.id}"))


def as_issue(session: Session, alert: Alert, now: datetime, site_id: int | None = None) -> Report:
    told_by, call = alert.worker_id or alert.claimed_by, session.get(Call, alert.call_id)
    about = alert.about_id or told_by
    worker = session.get(Worker, told_by) if told_by else None
    from_own_phone = worker is not None and worker.phone == alert.phone
    return Report(
        draft_id=report_id_of(alert), topic="safety", routed_to=alert.routed_to, danger=True, said=alert.said, summary=alert.said,
        worker_id=about, reported_by=told_by if about != told_by else None, from_outside="" if told_by else UNKNOWN, site_id=site_id,
        call_id=call.id if call else None, source=call.source if call else "phone" if alert.phone else "page",
        unproven_phone="" if from_own_phone else alert.phone, decided_by=alert.decided_by, created_at=now,
    )


def join_same(engine, sarvam: Sarvam) -> None:
    """Runs after the answer has gone out. Each worker keeps their own report and their own answer, and the console shows
    them as one danger."""
    with Session(engine) as session:
        still_open = (Alert.state.in_(OPEN), Alert.handled_at.is_(None))
        for alert in session.exec(select(Alert).where(*still_open, Alert.compared.is_(False)).order_by(Alert.id)).all():
            since = alert.created_at - SAME_WITHIN
            others = (Alert.id < alert.id, Alert.same_as.is_(None), Alert.phone != alert.phone, Alert.created_at > since)
            site = site_of(session, alert)
            known = [other for other in session.exec(select(Alert).where(*still_open, *others)) if site_of(session, other) == site]
            found = same_problem(sarvam, alert.said, {str(other.id): other.said for other in known}) if known else None
            alert.same_as, alert.compared = int(found) if found else None, True
            session.add(alert)
            session.commit()


def site_of(session: Session, alert: Alert) -> int | None:
    told_by = alert.worker_id or alert.claimed_by
    worker = session.get(Worker, told_by) if told_by else None
    return worker.site_id if worker else None


def open_dangers(session: Session) -> list[list[Alert]]:
    """What the manager has to see. One list for each danger, with everyone who told of it, and the most certain first."""
    found = session.exec(select(Alert).where(Alert.state.in_(OPEN), Alert.handled_at.is_(None)).order_by(Alert.id.desc())).all()
    here, groups = {alert.id for alert in found}, {}
    for alert in found:
        first = alert.same_as if alert.same_as in here else alert.id
        groups.setdefault(first, []).append(alert)
    for group in groups.values():
        group.sort(key=lambda alert: OPEN.index(alert.state))
    # What nobody could confirm needs a person now. A red alarm has been heard already.
    order = (UNCONFIRMED, LIVE, ASKING)
    return sorted(groups.values(), key=lambda group: (order.index(group[0].state), not group[0].hurt))


def taken_back(session: Session, now: datetime) -> list[Alert]:
    """A wire is still open when a frightened worker says no. Nobody is alarmed, but the manager sees it until a person has
    decided, or for a day. If the worker told of the same danger again in the call, that one counts."""
    lately = (Alert.state == TAKEN_BACK, Alert.moved_at > now - LOOK_WITHIN)
    found = session.exec(select(Alert).where(*lately).order_by(Alert.id.desc())).all()
    calls = [alert.call_id for alert in found if alert.call_id]
    later = session.exec(select(Alert).where(Alert.call_id.in_(calls), Alert.state != TAKEN_BACK)).all()
    return [alert for alert in found if not any(other.call_id == alert.call_id and is_within(alert.said, other.said) for other in later)]


def counted(alerts: list[Alert]) -> dict[str, int]:
    """For the reports: how many turned out how. The same danger from two workers counts once."""
    ended = {"alarms": 0, "false": 0, "taken_back": 0, "unconfirmed": 0}
    for alert in alerts:
        if alert.same_as is None:
            ended["alarms"] += alert.live_at is not None
            ended["false"] += alert.state in (FALSE, "not_real")
            ended["taken_back"] += alert.state == TAKEN_BACK
            ended["unconfirmed"] += alert.state == UNCONFIRMED
    return ended


def repair_still_open(session: Session) -> set[int]:
    """The safety reports of dangers that a person has marked as handled, until somebody closes them. If one who told of
    the same danger is not handled yet, or somebody told of it again since, neither is the danger."""
    handled = {report_id_of(alert): alert.handled_at for alert in session.exec(select(Alert).where(Alert.state == LIVE, Alert.handled_at.is_not(None)))}
    still_open = session.exec(select(Report).where(Report.status.in_(("open", "in_progress")))).all()
    since = {report.id: handled[report.draft_id] for report in still_open if report.danger and report.draft_id in handled}
    again = [report for report in still_open if report.same_as in since and report.id not in since]
    return since.keys() - {report.same_as for report in again if report.danger or report.created_at > since[report.same_as]}


def group_of(session: Session, alert_id: int) -> list[Alert]:
    return next((group for group in open_dangers(session) if alert_id in [alert.id for alert in group]), [])
