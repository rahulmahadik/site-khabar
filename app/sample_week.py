"""Fills an empty database with a sample week, to look around the console with.

Run it with: uv run python -m app.sample_week
"""

import sys
from datetime import date, datetime, time, timedelta

from sqlmodel import Session, select

from app import alarms, hours, morning, rules, sites
from app.config import SITE_TIMEZONE, Settings
from app.db import make_engine
from app.deps import site_now
from app.models import (
    Alert,
    Attendance,
    Call,
    Change,
    DailyReport,
    DayTimes,
    GearIssue,
    MorningSummary,
    Notice,
    NoticeHeard,
    Payment,
    Report,
    Review,
    Ride,
    Site,
    StockItem,
    StockUpdate,
    Supervisor,
    Translation,
    Turn,
    Visit,
    Worker,
)
from app.seed import seed

# One character for each worker and day: full, half, with two hours of overtime, or absent.
DAYS = ["ffoff-ff", "fofffhff", "ff-offff", "foffff-f", "ofhfffff", "ff"]
MARKS = {"f": (2, 0), "h": (1, 0), "o": (2, 120)}

# worker, days ago, when they came and left
TIMES = [(1, 1, "07:55", "17:05"), (2, 1, "08:25", "17:00"), (4, 1, "08:00", "16:30"), (1, 0, "07:58", ""), (2, 0, "08:35", "")]
# worker, days ago, status, the time they said
RIDES = [(1, 1, "picked_up", "07:20"), (4, 1, "missed", "07:20"), (2, 0, "picked_up", "08:10"), (6, 0, "late", "")]

STOCK = [("Cement", "bags", 20, 60, 45), ("Bricks", "pieces", 500, 4000, 1200), ("River sand", "tonnes", 1, 4, 1.5)]

# worker, days ago, topic, danger, item, count, English, what was said. A work update here is progress.
ISSUES = [
    (1, 2, "safety", True, "", 0, "The railing on the third floor is broken", "तीसरी मंज़िल की रेलिंग टूटी है"),
    (3, 2, "safety", True, "", 0, "The railing on the third floor is broken", "तीसरी मंज़िल की रेलिंग टूटी है"),
    (6, 1, "tools", False, "Helmet", 2, "Needs two helmets", "ଦୁଇଟି ହେଲମେଟ୍ ଦରକାର"),
    (8, 1, "work_update", False, "", 0, "The second floor water line is finished", "दुसऱ्या मजल्याची पाण्याची लाइन पूर्ण झाली"),
]


# what was said in Hindi, for which workers (none means everyone), what the others hear
NOTICES = [
    (
        "दूसरी मंज़िल की सीढ़ी ख़ाली रखें। वहाँ सामान ऊपर जा रहा है।",
        [],
        {
            "bn-IN": "দোতলার সিঁড়ি খালি রাখুন। ওখান দিয়ে মাল উপরে যাচ্ছে।",
            "mr-IN": "दुसऱ्या मजल्याचा जिना मोकळा ठेवा. तिथून सामान वर जात आहे.",
            "od-IN": "ଦ୍ୱିତୀୟ ମହଲାର ସିଡ଼ି ଖାଲି ରଖନ୍ତୁ। ସେଠାରେ ସାମାନ ଉପରକୁ ଯାଉଛି।",
        },
    ),
    (
        "छत की सेंटरिंग कल जाँची जाएगी। आज काम पूरा करें।",
        [4, 6],
        {
            "bn-IN": "ছাদের সেন্টারিং কাল দেখা হবে। আজ কাজ শেষ করুন।",
            "od-IN": "ଛାତର ସେଣ୍ଟରିଂ କାଲି ଯାଞ୍ଚ ହେବ। ଆଜି କାମ ଶେଷ କରନ୍ତୁ।",
        },
    ),
]
HEARD_BY = (6, 8)

# days ago, language, name, English name, about, rating, to follow up, what was said, English
VISITS = [
    (2, "bn-IN", "সুমিত্রা", "Sumitra", "feedback", 5, False, "কাজ খুব ভালো হয়েছে", "The work is very good"),
    (1, "ta-IN", "லட்சுமி", "Lakshmi", "complaint", None, True, "ராத்திரி முழுக்க மிஷின் சத்தம், தூங்க முடியல", "The machine is loud all night, I cannot sleep"),
    (0, "hi-IN", "राजू ट्रांसपोर्ट", "Raju Transport", "delivery", 3, False, "रेत का ट्रक उतारा, गेट पर एक घंटा रुकना पड़ा", "Unloaded a truck of sand, had to wait an hour at the gate"),
]

# What the words above are in Hindi, as the translation would have put it.
IN_HINDI = {
    "ଦୁଇଟି ହେଲମେଟ୍ ଦରକାର": "दो हेलमेट चाहिए",
    "दुसऱ्या मजल्याची पाण्याची लाइन पूर्ण झाली": "दूसरी मंज़िल की पानी की लाइन पूरी हो गई",
    "The second floor water line is finished": "दूसरी मंज़िल की पानी की लाइन पूरी हो गई",
    "ওষুধের জন্য": "दवा के लिए",
    "কাজ খুব ভালো হয়েছে": "काम बहुत अच्छा हुआ है",
    "ராத்திரி முழுக்க மிஷின் சத்தம், தூங்க முடியல": "रात भर मशीन की आवाज़, नींद नहीं आती",
    "The railing on the third floor is broken": "तीसरी मंज़िल की रेलिंग टूटी है",
    "Needs two helmets": "दो हेलमेट चाहिए",
    "Brick work": "ईंट का काम",
    "Third floor": "तीसरी मंज़िल",
    "bricks": "ईंटें",
    "Water line finished": "पानी की लाइन पूरी",
    "Second floor": "दूसरी मंज़िल",
    "Skilled": "कुशल",
    "Cement is running low": "सीमेंट कम है",
    "Cement is running low, 15 bags left": "सीमेंट कम है, 15 बोरी बची हैं",
    "Brick work, Third floor, 200 bricks": "ईंट का काम, तीसरी मंज़िल, 200 ईंटें",
    "Water line finished, Second floor": "पानी की लाइन पूरी, दूसरी मंज़िल",
    "Brick work, Third floor, 200 bricks. Water line finished, Second floor": "ईंट का काम, तीसरी मंज़िल, 200 ईंटें। पानी की लाइन पूरी, दूसरी मंज़िल",
}

# Said by a neighbour, so a person has to confirm it.
DANGER = ("गेट के बाहर बिजली का तार लटक रहा है", "An electric wire is hanging outside the gate")

MANAGER, SUPERVISOR = "Anita Rao", "Meera Nair"


def at(today: date, days_ago: int, hour: int) -> datetime:
    return datetime.combine(today - timedelta(days=days_ago), time(hour), SITE_TIMEZONE)


def add_attendance(session: Session, today: date, workers: dict[int, Worker]) -> None:
    for days_ago, marks in zip(range(len(DAYS) - 1, -1, -1), DAYS, strict=True):
        for worker_id, mark in enumerate(marks, 1):
            if mark == "-":
                continue
            half_days, overtime = MARKS[mark]
            session.add(
                Attendance(
                    worker_id=worker_id,
                    day=today - timedelta(days=days_ago),
                    half_days=half_days,
                    overtime_minutes=overtime,
                    earned_paise=rules.day_pay(workers[worker_id], half_days, overtime),
                    updated_at=at(today, days_ago, 9),
                )
            )


def add_times(session: Session, today: date) -> None:
    site = sites.this_site(session)
    site.starts_at, site.ends_at = 8 * 60, 17 * 60
    for worker_id, days_ago, *said in TIMES:
        came, left = (hours.from_console(time) for time in said)
        told = {"came_told_at": at(today, days_ago, 9), "left_told_at": at(today, days_ago, 18) if left else None}
        day = today - timedelta(days=days_ago)
        session.add(DayTimes(worker_id=worker_id, day=day, came=came, left=left, updated_at=told["came_told_at"], **told))
    for number, (worker_id, days_ago, status, said) in enumerate(RIDES):
        session.add(
            Ride(
                draft_id=f"ride-{number}",
                worker_id=worker_id,
                day=today - timedelta(days=days_ago),
                way="to_site",
                status=status,
                said_at=hours.from_console(said),
                created_at=at(today, days_ago, 8),
            )
        )


def add_translations(session: Session) -> None:
    session.add_all(Translation(said=said, language="hi-IN", text=text) for said, text in IN_HINDI.items())
    in_english = {said: english for *_, english, said in ISSUES}
    session.add_all(Translation(said=said, language="en-IN", text=english) for said, english in in_english.items())


def add_stock(session: Session, today: date) -> None:
    for name, unit, low_at, received, used in STOCK:
        item = StockItem(name=name, unit=unit, low_at=int(low_at * 1000))
        session.add(item)
        session.flush()
        for change, days_ago in [(received, 5), (-used, 1)]:
            moved = int(change * 1000)
            session.add(StockUpdate(item_id=item.id, change=moved, source="console", at=at(today, days_ago, 11)))


def add_issues(session: Session, today: date, workers: dict[int, Worker]) -> None:
    first = first_alert = None
    for worker_id, days_ago, topic, danger, item, count, english, said in ISSUES:
        call = Call(
            phone=workers[worker_id].phone,
            worker_id=worker_id,
            language=workers[worker_id].language,
            state="ended",
            created_at=at(today, days_ago, 10),
        )
        session.add(call)
        session.flush()
        session.add(Turn(id=call.id, call_id=call.id, said=said, done=True, started_at=at(today, days_ago, 10)))
        report = Report(
            draft_id=call.id,
            worker_id=worker_id,
            topic=topic,
            routed_to="manager" if danger else "supervisor",
            danger=danger,
            status="noted" if topic == "work_update" else "open",
            said=said,
            summary=said,
            summary_en=english,
            item=item,
            item_count=count,
            call_id=call.id,
            compared=True,
            same_as=first if topic == "safety" else None,
            created_at=at(today, days_ago, 10),
        )
        if danger:
            told = at(today, days_ago, 10)
            alert = Alert(
                turn_id=f"railing-{worker_id}", worker_id=worker_id, phone=workers[worker_id].phone, said=said,
                same_as=first_alert, compared=True, created_at=told, live_at=told,
            )
            session.add(alert)
            session.flush()
            first_alert = first_alert or alert.id
            report.draft_id = alarms.report_id_of(alert)
        session.add(report)
        session.flush()
        first = first or report.id


def add_requests(session: Session, today: date) -> None:
    advance = {"topic": "advance", "routed_to": "manager", "said": "घर भेजना है", "summary": "घर भेजना है", "compared": True}
    advance["created_at"] = at(today, 1, 13)
    session.add(Report(**advance, draft_id="week-1", worker_id=2, amount_paise=200_000, summary_en="I want to send it home"))
    session.add(
        Report(
            draft_id="week-2",
            worker_id=7,
            topic="leave",
            routed_to="manager",
            status="approved",
            said="गाँव जाना है",
            summary="गाँव जाना है",
            summary_en="Going to the village",
            leave_from=today + timedelta(days=1),
            leave_to=today + timedelta(days=3),
            created_at=at(today, 2, 12),
            decided_at=at(today, 1, 17),
            decided_by=f"{MANAGER}, manager",
            compared=True,
        )
    )


def add_gear(session: Session, today: date) -> None:
    for worker_id, item in [(1, "Helmet"), (1, "Safety shoes"), (2, "Helmet"), (3, "Helmet"), (4, "Safety shoes")]:
        session.add(GearIssue(worker_id=worker_id, item=item, given_on=today - timedelta(days=5)))


def add_reviews(session: Session, today: date, workers: dict[int, Worker]) -> None:
    yesterday = (today - timedelta(days=1)).isoformat()
    half_day = {"day": yesterday, "half_days": 1, "overtime_minutes": 0}
    for number, (topic, worker_id, reporter_id, phone, fields) in enumerate(
        [
            ("attendance", 7, 1, workers[1].phone, half_day),
            ("advance", 4, None, "+910000100042", {"amount_rupees": 1500, "summary": "ওষুধের জন্য", "summary_en": "For medicine"}),
            ("message", None, None, "+910000100077", {"summary": "पिछले हफ़्ते के पैसे नहीं मिले", "summary_en": "Has not been paid for last week"}),
        ]
    ):
        draft = {"id": f"check-{number}", "topic": topic, "said": [""], "danger": False, "fields": fields}
        session.add(
            Review(
                draft_id=draft["id"],
                topic=topic,
                draft=draft,
                worker_id=worker_id,
                reporter_id=reporter_id,
                phone=phone,
                source="browser",
                created_at=at(today, 1, 19),
            )
        )


def add_visits(session: Session, today: date) -> None:
    for number, (days_ago, language, name, name_en, about, rating, follow_up, said, english) in enumerate(VISITS):
        session.add(
            Visit(
                draft_id=f"visit-{number}", site_id=sites.this_site(session).id, name=name, name_en=name_en, about=about,
                rating=rating, follow_up=follow_up, said=said, summary=said, summary_en=english, language=language,
                phone=f"+91000010009{number}", created_at=at(today, days_ago, 8),
            )
        )


def add_newcomers(session: Session, today: date) -> None:
    """A danger from an unknown phone, and someone who registered by calling. Both wait for a person."""
    session.add(Alert(turn_id="sample-unknown", phone="+910000100055", said=DANGER[0], state="to_confirm", created_at=at(today, 0, 8)))
    session.add(Translation(said=DANGER[0], language="en-IN", text=DANGER[1]))
    session.add(Worker(name="Ratan Das", phone="+910000100056", language="bn-IN", site_id=sites.this_site(session).id, verified=False))


def add_notices(session: Session, today: date) -> None:
    for number, (text, worker_ids, texts) in enumerate(NOTICES):
        notice = Notice(
            draft_id=f"notice-{number}",
            text=text,
            language="hi-IN",
            texts={"hi-IN": text} | texts,
            worker_ids=worker_ids,
            last_day=today + timedelta(days=2),
            created_at=at(today, 2, 8),
        )
        session.add(notice)
        session.flush()
        for worker_id in HEARD_BY:
            if not worker_ids or worker_id in worker_ids:
                call = session.exec(select(Call).where(Call.worker_id == worker_id)).first()
                heard = {"notice_id": notice.id, "worker_id": worker_id, "call_id": call.id}
                session.add(NoticeHeard(**heard, at=call.created_at))


def add_logins(session: Session, today: date) -> None:
    """Without a password, so nobody can sign in as them until the manager gives them one."""
    here = session.info["site"]
    session.add(Supervisor(name=SUPERVISOR, password_hash="", site_id=here, created_at=at(today, 5, 9)))
    session.add(Supervisor(name="Arun Das", password_hash="", active=False, created_at=at(today, 5, 9)))


def add_changes(session: Session, today: date, workers: dict[int, Worker]) -> None:
    """What the people above did, as the console would have written it down."""
    yesterday = today - timedelta(days=1)
    corrected = rules.find_attendance(session, 3, yesterday)
    corrected.source, corrected.edited_by = "console", f"{SUPERVISOR}, supervisor"
    leave = session.exec(select(Report).where(Report.draft_id == "week-2")).one()
    manager, supervisor = f"{MANAGER}, manager", f"{SUPERVISOR}, supervisor"
    for who, days_ago, hour, what in [
        (manager, 5, 9, f"Gave {SUPERVISOR} a supervisor login for {sites.this_site(session).name}"),
        (manager, 3, 18, "Turned off the login of Arun Das"),
        (supervisor, 2, 8, f"Announced to everyone: {NOTICES[0][0]}"),
        (manager, 1, 17, f"Approved {workers[7].label}: {rules.describe_request(leave)}"),
        (supervisor, 1, 18, f"Saved the daily report for {yesterday:%d %b}"),
        (supervisor, 1, 19, f"Set {workers[3].label} on {yesterday:%d %b} to half day, overtime none"),
    ]:
        session.add(Change(who=who, what=what, at=at(today, days_ago, hour)))


def add_daily_report(session: Session, today: date) -> None:
    session.add(
        DailyReport(
            id="week",
            day=today - timedelta(days=1),
            said=["तीसरी मंज़िल पर 200 ईंटें लगीं। दूसरी मंज़िल पर पानी की लाइन पूरी हुई। 8 लोग आए। सीमेंट कम है।"],
            record={
                "summary": "तीसरी मंज़िल पर 200 ईंटें लगीं। दूसरी मंज़िल पर पानी की लाइन पूरी हुई। 8 लोग आए। सीमेंट कम है।",
                "summary_en": "200 bricks were laid on the third floor. The water line on the second floor is finished. 8 people came. Cement is running low.",
                "work": [
                    {"work_en": "Brick work", "place_en": "Third floor", "quantity": 200, "unit_en": "bricks"},
                    {"work_en": "Water line finished", "place_en": "Second floor", "quantity": 0, "unit_en": ""},
                ],
                "people": [{"trade_en": "Skilled", "count": 6}, {"trade_en": "Helper", "count": 2}],
                "blocked_by_en": ["Cement is running low"],
                "urgent_en": "",
            },
            saved_at=at(today, 1, 18),
        )
    )


def fill(session: Session, now: datetime) -> None:
    today = now.date()
    sites.work_in(session, session.exec(select(Site.id)).first())
    workers = {worker.id: worker for worker in session.exec(select(Worker))}
    add_attendance(session, today, workers)
    add_times(session, today)
    add_stock(session, today)
    add_issues(session, today, workers)
    add_requests(session, today)
    add_gear(session, today)
    add_reviews(session, today, workers)
    add_visits(session, today)
    add_newcomers(session, today)
    add_notices(session, today)
    add_translations(session)
    add_daily_report(session, today)
    add_logins(session, today)
    session.flush()
    add_changes(session, today, workers)
    session.add(Payment(worker_id=1, day=today - timedelta(days=2), amount_paise=150_000))
    session.flush()
    facts = morning.gather(session, today)
    # The app may have written one already, about an empty site.
    summary = morning.on_day(session, today) or MorningSummary(day=today, facts=facts, text="")
    summary.facts, summary.text, summary.text_hi, summary.spoken = facts, morning.plain_text(facts), "", {}
    session.add(summary)
    session.commit()


def main() -> None:
    now = site_now()
    with Session(make_engine(Settings().database_url)) as session:
        seed(session, now.date())
        if session.exec(select(Attendance.id)).first():
            sys.exit("There are records already, so nothing was added.")
        fill(session, now)
    print("Added a sample week.")


if __name__ == "__main__":
    main()
