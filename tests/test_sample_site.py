import re
from datetime import datetime, timedelta
from html import unescape

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, func, select

from app import alarms, morning, rules, sites, wages
from app.config import SITE_TIMEZONE
from app.db import make_engine
from app.demo import make_demo
from app.languages import NAMES
from app.models import (
    Alert,
    Attendance,
    Call,
    Change,
    DailyReport,
    DayTimes,
    Emergency,
    MorningSummary,
    Notice,
    Payment,
    Report,
    Ride,
    Turn,
    Visit,
    Worker,
)
from app.report_lines import true_to
from app.sample_site import DAYS, fill
from app.samples import SAYINGS
from app.seed import seed

# What a page says when it has nothing to show. The search window on every page starts empty.
EMPTY = re.compile("data-empty(?!.{0,900}What are you looking for)|No changes yet|No alert has been sent|Nothing yet", re.DOTALL)
FOLLOWED = re.compile(r'href="(/[^"#]*)')
# These change something, send a file or leave the pages.
LEFT_ALONE = ("/static", "/logout", "/blocked/new", "/new", "/edit", "/voice", "/audio.mp3", "/login", "/search", "/try")


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "")
    with TestClient(make_demo(tmp_path)) as client:
        client.get("/today")
        yield client


def shape(path: str) -> str:
    """Pages that differ only in a number, a day or an id are of one kind, but every filter counts by itself."""
    path = re.sub(r"\d{4}-\d\d(-\d\d)?", "DAY", path)
    return re.sub(r"(?<=/)(\d+|(?=[\w-]*\d)[\w-]{12,})(?=$|[/?])", "ID", path)


def test_no_page_and_no_filter_of_the_demo_is_empty(demo):
    waiting, seen, pages = ["/today"], {}, 0
    while waiting:
        path = waiting.pop()
        kind = shape(path)
        # Three of each kind, so a payslip or a call is also looked at for other people.
        if seen.setdefault(kind, 0) == 3 or any(part in path for part in LEFT_ALONE):
            continue
        seen[kind] += 1
        answer = demo.get(path)
        assert answer.status_code == 200, path
        if "json" in answer.headers["content-type"]:
            continue
        if "text/html" not in answer.headers["content-type"]:
            assert len(answer.text.splitlines()) > 1, path
            continue
        pages += 1
        assert not EMPTY.search(answer.text), path
        waiting += sorted({unescape(link) for link in FOLLOWED.findall(answer.text)} - {path})
    topics = [f"/issues?topic={topic}&show={show}" for topic in ("all", "safety", "tools", "work_update", "wages") for show in ("open", "in_progress", "closed")]
    for path in topics:
        assert not EMPTY.search(demo.get(path).text), path
    wanted = {
        "/attendance?day=DAY&show=not_marked", "/requests?show=refused", "/review?show=approved", "/workers?show=left", "/gear?show=lost", "/visitors?show=follow_up",
        "/calls?show=browser", "/plan?day=DAY", "/summary?day=DAY", "/wages/ID?month=DAY", "/workers/ID?kind=money", "/emergency/ID", "/print/incident/ID", "/changes",
        "/stock/challans/waiting", "/print/week?day=DAY",
    }
    assert wanted <= seen.keys()
    assert pages > 60


def test_the_second_site_has_its_own_people_and_records(demo):
    assert "Banyan Court" in demo.get("/settings").text
    demo.post("/site", data={"site_id": 2})
    for path, words in (("/workers", "Biju Thomas"), ("/attendance", "Salma Khatun"), ("/wages", "Mahesh Kumar"), ("/plan", "Brick work, ground floor"),
                        ("/stock", "Bricks"), ("/gear", "Helmet"), ("/summary", "of 3 workers came"), ("/today", "Banyan Court")):
        page = demo.get(path).text
        assert words in page and "Ramesh Yadav" not in page, path


def test_a_visitor_can_speak_as_a_worker_of_each_language(demo):
    for language, name in (("", "Ramesh Yadav"), ("ta-IN", "Murugan Selvam"), ("gu-IN", "Jignesh Vaghela"), ("ml-IN", "Suresh Nair"), ("en-IN", "Daniel Lyngdoh"), ("xx", "Ramesh Yadav")):
        page = demo.get("/try", params={"language": language}).text
        assert f"You are {name}, a worker" in page
        words = SAYINGS["half_day"]["words"][language if language in NAMES else "hi-IN"]
        call_id = re.search(r'name="call_id" value="([\w-]+)"', page)[1]
        demo.post("/try", data={"call_id": call_id, "words": words})
        answer = demo.post("/try", data={"call_id": call_id, "words": SAYINGS["done"]["words"][language if language in NAMES else "hi-IN"]})
        assert answer.status_code == 200 and words in answer.text


@pytest.mark.parametrize("language", NAMES)
def test_a_danger_in_every_language_is_on_the_first_screen_of_the_manager(demo, language):
    page = unescape(demo.get("/try", params={"language": language}).text)
    assert f'<option value="{language}" selected>' in page
    call_id = re.search(r'name="call_id" value="([\w-]+)"', page)[1]
    words, yes = (SAYINGS[key]["words"][language] for key in ("danger", "yes"))
    assert f'data-say="{words}"' in page
    for said in (words, yes):
        demo.post("/try", data={"call_id": call_id, "words": said})
    assert words in unescape(demo.get("/today").text)


def test_a_material_that_is_used_up_says_so(demo):
    page = demo.get("/stock").text
    assert page.index("Binding wire") < page.index("Used up") < page.index("Cement")


@pytest.fixture(scope="module", params=["2026-12-26 02:30", "2026-12-26 18:40", "2026-12-30 11:00", "2026-12-07 09:00", "2027-01-04 20:00", "2027-03-01 00:05"])
def weeks(request, tmp_path_factory):
    """The same site made at different times of the day, on a pay day and over a new year."""
    now = datetime.fromisoformat(request.param).replace(tzinfo=SITE_TIMEZONE)
    engine = make_engine(f"sqlite:///{tmp_path_factory.mktemp('weeks') / 'site.db'}")
    with Session(engine) as session:
        seed(session, now.date())
        fill(session, now)
        sites.work_in(session, 1)
        yield session, now
    engine.dispose()


def test_six_weeks_end_today(weeks):
    session, now = weeks
    first, last = session.exec(select(func.min(Attendance.day), func.max(Attendance.day))).one()
    assert last == now.date()
    assert timedelta(days=DAYS - 3) <= last - first < timedelta(days=DAYS)


def test_nothing_happened_later_than_now(weeks):
    session, now = weeks
    for column in (Attendance.updated_at, Report.created_at, Report.decided_at, Report.paid_at, Call.created_at, Change.at, DailyReport.saved_at, Emergency.ended_at, Notice.created_at, Turn.started_at,
                   Alert.created_at, DayTimes.updated_at, Ride.created_at, Visit.created_at):
        assert session.exec(select(func.max(column))).one() <= now, column


def test_the_wages_add_up_on_every_page(weeks):
    session, now = weeks
    this_month = now.date().replace(day=1)
    last_month = (this_month - timedelta(days=1)).replace(day=1)
    totals = rules.month_totals(session, now.date())
    before = {line["worker"].id: line for line in wages.wage_lines(session, last_month)}
    for line in wages.wage_lines(session, this_month):
        worker = line["worker"]
        assert line["opening"] == before[worker.id]["closing"]
        assert line["closing"] == rules.work_out_wages(session, worker, now.date())["balance_paise"] == totals.get(worker.id, (0, 0))[1]
        assert line["closing"] >= 0, worker.name
    left = session.exec(select(Worker).where(Worker.left_on.is_not(None))).one()
    assert totals[left.id][1] == 0
    paid = session.exec(select(func.count()).select_from(Report).where(Report.paid_at.is_not(None))).one()
    assert paid == 2 <= session.exec(select(func.count()).select_from(Payment)).one()


def test_each_day_is_paid_at_the_wage_of_that_day(weeks):
    session, _ = weeks
    ganesh = session.exec(select(Worker).where(Worker.name == "Ganesh Pawar")).one()
    full = select(Attendance.earned_paise).where(Attendance.worker_id == ganesh.id, Attendance.half_days == 2, Attendance.overtime_minutes == 0)
    assert list(session.exec(full.order_by(Attendance.day).distinct())) == [85_000, 90_000]


def test_nobody_is_at_work_on_a_day_of_leave(weeks):
    session, _ = weeks
    for leave in session.exec(select(Report).where(Report.topic == "leave", Report.status == "approved")):
        there = Attendance.worker_id == leave.worker_id, Attendance.day >= leave.leave_from, Attendance.day <= leave.leave_to
        assert not session.exec(select(Attendance).where(*there)).all()


def test_the_daily_reports_and_the_summaries_count_the_same_people(weeks):
    session, now = weeks
    came = dict(session.exec(select(Attendance.day, func.count()).group_by(Attendance.day)).all())
    reports = session.exec(select(DailyReport)).all()
    assert len(reports) == 11
    for report in reports:
        assert report.people == came[report.day]
    summaries = session.exec(select(MorningSummary)).all()
    assert len(summaries) == 14
    for summary in summaries:
        day = summary.day - timedelta(days=1)
        assert summary.facts["workers_who_came"] == came.get(day, 0)
        assert morning.numbers(summary.text) == morning.numbers(summary.text_hi)


def test_a_daily_report_holds_only_what_was_said(weeks):
    session, _ = weeks
    for report in session.exec(select(DailyReport)):
        said, record = " ".join(report.said), report.record
        assert record["summary"] == said
        for line in (*morning.work_lines(record), *record["blocked_by_en"], record["urgent_en"], record["summary_en"]):
            assert true_to(line, said), (line, said)


def test_the_first_page_stays_calm(weeks):
    session, _ = weeks
    count = dict(session.exec(select(Report.status, func.count()).where(Report.same_as.is_(None)).group_by(Report.status)).all())
    assert count["open"] <= 8
    assert len(alarms.open_dangers(session)) == 1


def test_the_calls_are_real_ones(weeks):
    session, _ = weeks
    calls = session.exec(select(Call).where(Call.source == "phone")).all()
    assert len({call.language for call in calls}) >= 6
    for call in calls:
        turns = session.exec(select(Turn).where(Turn.call_id == call.id).order_by(Turn.started_at)).all()
        assert call.state == "ended" and all(turn.reply for turn in turns)
    told = session.exec(select(func.count()).select_from(Attendance).where(Attendance.call_id.is_not(None))).one()
    assert told == len(calls)


def test_the_change_log_is_in_the_order_of_time(weeks):
    session, _ = weeks
    times = session.exec(select(Change.at).order_by(Change.id)).all()
    assert times == sorted(times) and len(times) > 40


@pytest.mark.parametrize("day", [27, 28, 29, 30, 31])
def test_someone_told_the_times_on_every_day_people_came(engine, day):
    now = datetime(2026, 12, day, 12, tzinfo=SITE_TIMEZONE)
    with Session(engine) as session:
        seed(session, now.date())
        fill(session, now)
        came, told = (set(session.exec(select(table.day).where(table.day > now.date() - timedelta(days=8)))) for table in (Attendance, DayTimes))
    assert came <= told


@pytest.mark.parametrize("now", ["2026-12-29", "2026-12-31", "2027-01-06", "2027-01-07", "2027-03-02"])
def test_who_worked_was_paid_before_whatever_the_day_is(engine, now):
    now = datetime.fromisoformat(f"{now}T12:00").replace(tzinfo=SITE_TIMEZONE)
    with Session(engine) as session:
        seed(session, now.date())
        fill(session, now)
        worked, paid = (set(session.exec(select(table.worker_id))) for table in (Attendance, Payment))
        assert len(worked) > 10 and worked <= paid


@pytest.mark.parametrize("day", [27, 29])
def test_who_told_of_the_railing_was_at_work_that_day(engine, day):
    now = datetime(2026, 12, day, 12, tzinfo=SITE_TIMEZONE)
    with Session(engine) as session:
        seed(session, now.date())
        fill(session, now)
        [told] = alarms.open_dangers(session)
        assert len(told) == 2 and all(rules.find_attendance(session, alert.worker_id, rules.site_day(alert.created_at)) for alert in told)
