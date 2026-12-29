"""A guest may look around, but never sees wages, payments, advances or what was said about them."""

import re

import pytest
from sqlmodel import Session, select

from app.models import (
    Attendance,
    Call,
    Change,
    MorningSummary,
    Payment,
    Report,
    Review,
    StockItem,
    Turn,
    Worker,
)
from app.templating import CLOSED_TO_GUESTS
from tests.conftest import FRIDAY, PIN, SUPERVISOR, sign_in_as, without_chance
from tests.test_auth import every_route

SECRET_WORDS = "Zebra"
TODAY = FRIDAY.date()


@pytest.fixture
def money(client, db):
    """Every kind of record that can hold money, each with a word to look for."""
    worker = db.get(Worker, 1)
    worker.daily_wage_paise, worker.overtime_hour_paise = 77_700, 7_700
    call = Call(id="c1", phone=worker.phone, worker_id=1)
    db.add_all([worker, call])
    db.flush()
    said = {"worker_id": 1, "routed_to": "manager", "said": SECRET_WORDS, "summary_en": SECRET_WORDS, "call_id": "c1"}
    fields = {"summary_en": SECRET_WORDS, "summary": SECRET_WORDS}
    held = {"phone": worker.phone, "status": "waiting", "source": "phone", "call_id": "c1", "created_at": FRIDAY}
    db.add_all(
        [
            Turn(id="t1", call_id="c1", said=SECRET_WORDS, reply=SECRET_WORDS, done=True),
            Attendance(worker_id=1, day=TODAY, half_days=2, earned_paise=77_700, call_id="c1", source="phone"),
            Payment(worker_id=1, day=TODAY, amount_paise=77_700),
            Report(draft_id="a", topic="advance", amount_paise=77_700, **said),
            Report(draft_id="b", topic="wages", **said),
            Report(draft_id="c", topic="safety", **(said | {"said": "Railing", "summary_en": "Loose railing"})),
            Review(draft_id="d", topic="wages", worker_id=1, draft={"fields": fields}, **held),
            Review(draft_id="e", topic="message", draft={"fields": fields}, **held),
            Review(draft_id="f", topic="advance", worker_id=1, draft={"fields": fields | {"amount_rupees": 777}}, **held),
            Change(who="Manager", what=f"Paid ₹777 {SECRET_WORDS}"),
            MorningSummary(day=TODAY, facts={}, text=SECRET_WORDS),
            StockItem(name="Cement", unit="bags", low_at=5),
        ]
    )
    db.commit()


def every_page(app) -> list[str]:
    """All pages of the console, each with something real in place of its number."""
    given = {"worker_id": "1", "report_id": "3", "call_id": "c1", "item_id": "1", "day": str(TODAY)}
    paths = []
    for method, path in every_route(app.routes):
        if method == "GET":
            paths.append(re.sub(r"{(\w+)(:path)?}", lambda name: given.get(name[1], "1"), path))
    more = ["/workers/1?kind=money", "/workers/1?kind=requests", "/requests?show=approved", "/issues?topic=wages"]
    more += [f"/attendance/export.csv?start={TODAY}&end={TODAY}", "/search?q=railing"]
    return paths + more


def sign_in(client, password):
    sign_in_as(client, password)


def leaks(text: str) -> bool:
    body = re.sub(r'value="[^"]*"|\?q=\w+', "", without_chance(text))
    return bool(re.search(rf"₹|777|{SECRET_WORDS}", body))


def test_a_clock_is_no_money():
    assert not leaks('<time datetime="2026-12-29T03:07:24.777504+00:00">Just now</time><img src="/static/a.svg?v=6b777e02ac">')
    assert all(map(leaks, ("₹1", "777", "77700 paise", '<b data-amount="777">', SECRET_WORDS)))


def test_no_page_shows_money_to_a_guest(client, money):
    pages = every_page(client.app)
    assert len(pages) > 40
    staff = [path for path in pages if leaks(client.get(path).text)]
    assert {"/", "/wages", "/wages/1", "/workers", "/workers/1", "/print/week", "/requests", "/review", "/calls/c1"} <= {*staff}
    sign_in(client, PIN)
    assert [path for path in pages if leaks(client.get(path).text)] == []


def test_search_finds_no_money_for_a_guest(client, money):
    assert "Nothing found" not in client.get(f"/search?q={SECRET_WORDS}").text
    sign_in(client, PIN)
    assert "Nothing found" in client.get(f"/search?q={SECRET_WORDS}").text


def test_a_guest_still_sees_the_site(client, money):
    sign_in(client, PIN)
    assert "Loose railing" in client.get("/issues").text and "Loose railing" in client.get("/").text
    assert "Ramesh Yadav" in client.get("/attendance").text
    page = client.get("/workers/1").text
    assert "Full day" in page and "Payslip" not in page and "Daily wage" not in page
    assert "/calls/" not in client.get("/").text + client.get("/issues").text + page


@pytest.mark.parametrize("path", [*sorted(CLOSED_TO_GUESTS), "/wages/1", "/wages/export.csv", "/calls/c1", "/summary/2026-12-25/audio.mp3"])
def test_money_pages_are_closed_to_guests_only(client, money, path):
    sign_in(client, SUPERVISOR)
    if "audio" not in path:
        assert client.get(path).status_code == 200
    sign_in(client, PIN)
    page = client.get(path, headers={"Accept": "text/html"})
    assert page.status_code == 403 and "not open to guests" in page.text
    assert f'href="{path}"' not in client.get("/").text


def test_hiding_does_not_touch_the_records(client, money, engine):
    sign_in(client, PIN)
    client.get("/")
    with Session(engine) as session:
        assert session.exec(select(Payment)).one().amount_paise == 77_700
