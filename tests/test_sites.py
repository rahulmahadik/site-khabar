from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app.db import make_engine
from app.models import (
    Alert,
    Attendance,
    Call,
    Change,
    DailyReport,
    GearIssue,
    MorningSummary,
    Notice,
    Payment,
    PlanLine,
    Report,
    Review,
    Site,
    StockItem,
    StockUpdate,
    TaskCall,
    Turn,
    Worker,
)
from app.morning import write_if_missing
from app.repeats import join_repeats
from app.sites import work_in
from tests.conftest import FRIDAY, PIN, SUPERVISOR, sign_in_as

TODAY = FRIDAY.date()
MARK = "Peepal"
PAGES = [
    "/", "/board", "/summary", "/attendance", "/review", "/review?show=approved", "/plan", "/work-round", "/khabar", "/requests",
    "/requests?show=approved", "/workers", "/wages", "/issues", "/issues?status=closed", "/reports", "/stock",
    "/gear", "/announcements", "/sales", "/voice", "/calls", "/changes", "/print/week", "/search?q=peepal", "/emergency", "/help",
    "/issues/export.csv", "/reports/export.csv", "/gear/export.csv", "/attendance/export.csv?start=2026-12-01&end=2026-12-31", "/wages/export.csv",
]


@pytest.fixture
def other(engine, client):
    """A second site where every record carries the same word."""
    with Session(engine) as session:
        site = Site(name="House Two")
        session.add(site)
        session.flush()
        work_in(session, site.id)
        worker = Worker(name=f"{MARK} Asha", phone="+15550100001", site_id=site.id, number=1001, verified=True)
        call = Call(phone=worker.phone)
        session.add_all([worker, call])
        session.flush()
        call.worker_id = worker.id
        of = {"worker_id": worker.id}
        report = of | {"routed_to": "manager", "said": MARK, "summary_en": MARK, "call_id": call.id}
        item = StockItem(name=f"{MARK} cement", unit="bags", low_at=5)
        record = {"work": [], "people": [], "blocked_by_en": [MARK], "urgent_en": MARK}
        session.add_all([
            item,
            Turn(id="t", call_id=call.id, said=MARK, done=True),
            Alert(turn_id="t", phone=worker.phone, said=MARK, **of),
            Attendance(day=TODAY, half_days=2, earned_paise=98_765_00, **of),
            Payment(day=TODAY, amount_paise=87_654_00, **of),
            PlanLine(day=TODAY, text=MARK, **of),
            TaskCall(day=TODAY, text=MARK, said=MARK, language="hi-IN", **of),
            GearIssue(item=f"{MARK} helmet", given_on=TODAY, **of),
            Report(draft_id="a", topic="safety", danger=True, **report),
            Report(draft_id="b", topic="material", item=MARK, **report),
            Report(draft_id="c", topic="work_update", status="noted", **report),
            Review(draft_id="d", topic="message", draft={"fields": {"summary_en": MARK}}, phone="1", source="phone", **of),
            DailyReport(id="r", day=TODAY, record=record | {"summary_en": MARK, "summary": MARK}, saved_at=FRIDAY),
            Notice(text=MARK, texts={}, last_day=TODAY),
            Change(who="Manager", what=MARK),
            MorningSummary(day=TODAY, facts={}, text=MARK),
        ])
        session.flush()
        session.add(StockUpdate(item_id=item.id, change=1000, source="console"))
        session.commit()
        return {"site": site.id, "worker": worker.id, "call": call.id}


def test_nothing_of_another_site_is_shown(client, other):
    for page in PAGES:
        response = client.get(page)
        assert response.status_code == 200, page
        shown = response.text.replace('value="peepal"', "")
        assert MARK not in shown and "98,765" not in shown and "87,654" not in shown, page


def test_records_of_another_site_cannot_be_opened_or_changed(client, other):
    worker = other["worker"]
    for path in [f"/workers/{worker}", f"/wages/{worker}", f"/calls/{other['call']}", "/print/incident/1"]:
        assert client.get(path).status_code == 404, path
    assert client.post(f"/workers/{worker}/payments", data={"amount": "5"}).status_code == 404
    assert client.post("/announcements/1/stop").status_code == 404
    assert client.post("/stock/items/1", data={"kind": "used", "quantity": "1"}).status_code == 404


def test_the_other_site_shows_its_own_records(client, other):
    page = client.post("/site", data={"site_id": other["site"]}).text
    assert "House Two" in page and MARK in page and "Ramesh" not in page
    assert MARK in client.get("/stock").text and "₹98,765" in client.get("/wages").text


def test_both_sites_can_keep_the_same_material(client, other):
    cement = {"name": "Sand", "unit": "bags", "low_at": "1"}
    assert client.post("/stock/items", data=cement).status_code == 200
    client.post("/site", data={"site_id": other["site"]})
    assert client.post("/stock/items", data=cement).status_code == 200
    assert client.post("/stock/items", data=cement).status_code == 422


def test_adding_a_site_opens_it(client):
    page = client.post("/settings/sites", data={"new_name": "Banyan Court"}).text
    assert 'value="Banyan Court"' in page and "Added the site Banyan Court" in client.get("/changes").text
    assert "Ramesh" not in client.get("/workers").text
    wages = {"daily_wage": "500", "overtime_hour": "80"}
    client.post("/workers", data={"name": "Meena", "phone": "+15550100009", "language": "hi-IN", "verified": "true"} | wages)
    assert "ID 1001" in client.get("/workers").text
    assert client.post("/settings/sites", data={"new_name": "banyan court"}).status_code == 422


def test_who_may_add_and_change_the_site(visitor, engine):
    for password in (SUPERVISOR, PIN):
        sign_in_as(visitor, password)
        assert visitor.post("/settings/sites", data={"new_name": "X"}).status_code == 403
        assert visitor.post("/site", data={"site_id": 1}).status_code == 200
        assert visitor.post("/site", data={"site_id": 99}).status_code == 404


def test_news_is_told_only_on_its_own_site(client, call, other):
    assert MARK not in call("Ramesh Yadav").greeting
    client.post("/site", data={"site_id": other["site"]})
    assert MARK in call.by_id(other["worker"]).greeting


def test_every_site_gets_its_own_summary(engine, other, sarvam):
    sarvam.fail_on.add("extract")
    write_if_missing(engine, sarvam, FRIDAY + timedelta(days=1))
    with Session(engine) as session:
        assert len(session.exec(select(MorningSummary).where(MorningSummary.day > TODAY)).all()) == 2


def test_the_same_problem_on_two_sites_stays_two_issues(engine, db, other, sarvam):
    db.add(Report(draft_id="z", worker_id=1, topic="safety", routed_to="manager", said="x", summary_en=MARK))
    db.commit()
    sarvam.same = {"1": 0.99, "none": 0.0}
    join_repeats(engine, sarvam, FRIDAY)
    assert "same" not in sarvam.calls and db.exec(select(Report)).one().same_as is None


def test_an_older_database_keeps_its_records(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    engine = make_engine(url)
    with Session(engine) as session:
        session.add(Site(name="First"))
        session.commit()
    with engine.begin() as connection:
        for line in (
            "DROP TABLE morningsummary",
            "CREATE TABLE morningsummary (day DATE NOT NULL PRIMARY KEY, facts JSON NOT NULL, text VARCHAR NOT NULL, spoken JSON)",
            "INSERT INTO morningsummary VALUES ('2026-12-01', '{}', 'Kept', '{}')",
            "DROP TABLE stockitem",
            "CREATE TABLE stockitem (id INTEGER NOT NULL PRIMARY KEY, name VARCHAR NOT NULL, unit VARCHAR NOT NULL, low_at INTEGER NOT NULL, UNIQUE (name))",
            "INSERT INTO stockitem VALUES (1, 'Cement', 'bags', 0)",
            "INSERT INTO stockupdate (item_id, change, source, at) VALUES (1, 5000, 'console', '2026-12-01 00:00:00')",
        ):
            connection.execute(text(line))
    engine.dispose()
    for _ in range(2):
        engine = make_engine(url)
    with Session(engine) as session:
        work_in(session, 1)
        assert session.exec(select(MorningSummary)).one().text == "Kept"
        item = session.exec(select(StockItem)).one()
        assert (item.name, item.site_id, session.exec(select(StockUpdate)).one().item_id) == ("Cement", 1, item.id)
        session.add_all([Site(name="Second"), StockItem(name="Cement", unit="bags", site_id=2)])
        session.commit()
        assert session.exec(text("PRAGMA foreign_key_check")).all() == []
