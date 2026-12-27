"""Answers what a worker asks about their own records. Everything told here comes from what is saved."""

from datetime import date, timedelta

from sqlmodel import select

from app import records, rules
from app.languages import say, say_date, with_day
from app.models import Attendance, DayTimes, Report, Review, Ride
from app.topics import NEED_ANSWER

RECENT = timedelta(days=30)
MOST_REPORTS, MOST_TODAY = 3, 6
# The manager answers these. The rest is a problem that someone settles.
FOR_AN_ANSWER = (*NEED_ANSWER, "wages")


def decision(language: str, report: Report, status: str = "") -> str:
    """The manager's answer to a request."""
    if report.topic == "advance":
        values = {"amount": rules.rupees(report.amount_paise)}
    elif report.topic == "material":
        item = report.spoken or rules.with_quantity(report.item, report.quantity)
        values = {"item": with_day(language, item, report.needed_on)}
    elif report.topic == "wish":
        return say(language, f"tools_{status or report.status}", item=report.spoken or rules.describe_request(report))
    else:
        values = {"start": say_date(language, report.leave_from), "end": say_date(language, report.leave_to)}
    return say(language, f"{report.topic}_{status or report.status}", **values)


def as_sentence(text: str) -> str:
    """What is recorded is told as part of a list, and here it begins a sentence."""
    return text[:1].upper() + text[1:]


def tell(talk, shape) -> str:
    if shape.what == "attendance":
        return about_attendance(talk, talk.day_of(shape.day))
    if shape.what in ("everything", "times", "transport"):
        return told_today(talk, shape.what)
    return about_reports(talk, shape.what)


def waiting_checks(talk) -> list[Review]:
    held = select(Review).where(Review.worker_id == talk.worker.id, Review.status == "waiting", Review.topic != "message")
    return talk.session.exec(held.order_by(Review.id.desc())).all()


def in_check(talk, reviews: list[Review]) -> str:
    return " ".join(
        as_sentence(talk.say("in_check", about=talk.phrase(review.draft) if review.topic == "cancel" else talk.aloud(as_record(review.draft))))
        for review in reviews
    )


def as_record(draft: dict) -> records.Record:
    """What a report that still waits for a check would be saved as."""
    topic, fields = draft["topic"], draft["fields"]
    if topic == "attendance":
        return Attendance(
            day=date.fromisoformat(fields["day"]),
            half_days=fields["half_days"],
            overtime_minutes=fields["overtime_minutes"],
        )
    if topic == "times":
        return DayTimes(came=fields["came"], left=fields["left"])
    if topic == "transport":
        return Ride(way=fields["way"], status=fields["status"], said_at=fields["said_at"])
    return Report(
        topic=topic,
        summary=fields.get("summary", ""),
        spoken=fields.get("spoken", ""),
        amount_paise=fields.get("amount_rupees", 0) * 100,
        leave_from=date.fromisoformat(fields["leave_from"]) if "leave_from" in fields else None,
        leave_to=date.fromisoformat(fields["leave_to"]) if "leave_to" in fields else None,
        needed_on=date.fromisoformat(fields["needed_on"]) if fields.get("needed_on") else None,
    )


def about_attendance(talk, day: date) -> str:
    saved = rules.find_attendance(talk.session, talk.worker.id, day)
    checks = [
        review
        for review in waiting_checks(talk)
        if review.topic == "attendance" and review.draft["fields"]["day"] == day.isoformat()
    ]
    waiting = in_check(talk, checks[:1])
    if saved:
        return f"{as_sentence(talk.aloud(saved))}. {talk.say('already_saved')} {waiting}".strip()
    return waiting or talk.say("not_recorded", day=say_date(talk.call.language, day))


def told_today(talk, what: str) -> str:
    told = [
        record
        for record in records.told_today(talk.session, talk.worker, talk.shift_day)
        if what in ("everything", records.topic_of(record))
    ]
    checks = [
        review
        for review in waiting_checks(talk)
        if what in ("everything", review.topic) and rules.site_day(review.created_at) >= talk.shift_day
    ]
    spoken = "; ".join(talk.aloud(record) for record in told[:MOST_TODAY])
    lines = [talk.say("records_today", list=spoken)] if told else []
    lines.append(in_check(talk, checks[:MOST_REPORTS]))
    return " ".join(filter(None, lines)) or talk.say("records_none")


def about_reports(talk, topic: str) -> str:
    newest = select(Report).where(
        Report.worker_id == talk.worker.id,
        Report.topic == topic,
        Report.status != "cancelled",
        Report.created_at > talk.now - RECENT,
    )
    reports = talk.session.exec(newest.order_by(Report.id.desc()).limit(MOST_REPORTS)).all()
    checks = [review for review in waiting_checks(talk) if review.topic == topic]
    lines = [in_check(talk, checks[:MOST_REPORTS]), *(status_of(talk, report) for report in reports)]
    return " ".join(filter(None, lines)) or talk.say("request_none")


def status_of(talk, report: Report) -> str:
    if report.status in ("approved", "refused"):
        return decision(talk.call.language, report)
    about = talk.aloud(report)
    if report.status == "closed":
        return talk.say("issue_closed", summary=about)
    about = as_sentence(about)
    if report.status == "noted":
        return f"{about}. {talk.say('already_saved')}"
    if report.status == "in_progress":
        return talk.say("issue_in_progress", about=about)
    return talk.say("request_open" if report.topic in FOR_AN_ANSWER else "issue_open", about=about)
