import asyncio
import gc
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from threading import Event, Semaphore
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects.sqlite.base import SQLiteCompiler
from sqlalchemy.dialects.sqlite.pysqlite import SQLiteDialect_pysqlite
from sqlmodel import Session, func, select

from app import budget, public_demo, sales_talk, samples
from app.budget import ONE_TURN, Budget, LimitReached
from app.deps import site_now
from app.models import Attendance, Call, DailyReport, Enquiry, Report, Turn, Worker
from app.public_demo import COOKIE, PublicDemo
from app.reading import TRANSLATIONS_AT_ONCE
from app.sample_numbers import ONLY_SAMPLES, RealNumber
from app.samples import NEWS, SAYINGS, to_say
from app.sarvam import Heard
from tests.conftest import TapSarvam

HTMX = {"HX-Request": "true"}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def service():
    return TapSarvam()


@pytest.fixture
def site(tmp_path, service, clock, monkeypatch):
    for name in ("AGENT_SECRET", "GUEST_PIN", "MANAGER_PHONE", "SARVAM_VOICE_AGENTS_API_KEY"):
        monkeypatch.setenv(name, "a-real-secret-value")
    monkeypatch.setenv("OUTBOUND_CALLS", "on")
    (tmp_path / "copies").mkdir()
    return PublicDemo(tmp_path / "copies", tmp_path / "spent.json", service, clock)


def stranger(site, address="203.0.113.1"):
    client = TestClient(site, client=(address, 50000))
    assert client.get("/today").status_code == 200
    return client


def records(site, client):
    return Session(site.copies[client.cookies[COOKIE]].app.state.engine)


def call(client, caller="1"):
    page = client.post("/voice/calls", data={"caller": caller}, headers=HTMX)
    return re.search(r"/voice/calls/([\w-]+)/turns", page.text)[1], page.text


def tell(client, call_id, words="", audio=b""):
    files = {"audio": ("speech", audio, "audio/webm")}
    data = {"turn_id": str(uuid4()), "words": words}
    return client.post(f"/voice/calls/{call_id}/turns", data=data, files=files, headers=HTMX)


def spend_all(site, client, everyone=False):
    site.budget.used_up("", "")
    who, limit = ("everyone", budget.FOR_A_DAY) if everyone else (client.cookies[COOKIE], budget.FOR_A_VISITOR)
    site.budget._spent[who] = limit


def test_two_strangers_never_see_each_other(site):
    one, two = stranger(site), stranger(site)
    one.post("/stock/items", data={"name": "Pink paint", "unit": "tins", "low_at": "1"})
    assert "Pink paint" in one.get("/stock").text
    assert "Pink paint" not in two.get("/stock").text
    session = one.cookies["site_khabar_session"]
    two.cookies.set("site_khabar_session", session, domain="testserver.local")
    assert "Pink paint" not in two.get("/stock").text


def test_copies_share_what_is_prepared_but_not_their_records(site):
    clients = stranger(site), stranger(site)

    def add(client, name):
        for number in range(5):
            client.post("/stock/items", data={"name": f"{name} {number}", "unit": "tins", "low_at": "1"})
        return client.get("/stock").text

    with ThreadPoolExecutor(2) as pool:
        pink, green = pool.map(add, clients, ("Pink paint", "Green paint"))
    assert "Pink paint 4" in pink and "Green paint" not in pink
    assert "Green paint 4" in green and "Pink paint" not in green
    one, two = (site.copies[client.cookies[COOKIE]].app.state.engine for client in clients)
    assert one.dialect is two.dialect and one.url.database != two.url.database


def in_memory(kind):
    gc.collect()
    return sum(type(one) is kind for one in gc.get_objects())


def test_one_more_visitor_takes_little_memory_and_gives_it_back(site):
    def visit():
        client = stranger(site)
        client.post("/stock/items", data={"name": "Pink paint", "unit": "tins", "low_at": "1"})
        for path in ("/requests", "/workers", "/stock"):
            assert client.get(path).status_code == 200

    visit()
    prepared, dialects = in_memory(SQLiteCompiler), in_memory(SQLiteDialect_pysqlite)
    visit()
    visit()
    assert in_memory(SQLiteCompiler) < prepared * 1.1
    site.clean(idle=-1)
    assert in_memory(SQLiteDialect_pysqlite) <= dialects


def no_cookies(site, address="203.0.113.1"):
    """A simple page reader: it keeps no cookies and does not follow anything by itself."""
    def ask(path, method="GET", **more):
        client = TestClient(site, client=(address, 50000), follow_redirects=False)
        return client.request(method, path, **more)

    return ask


def test_a_reader_without_cookies_gets_every_page_at_once(site):
    ask = no_cookies(site)
    for path, title in (("/", "Site Khabar, the multilingual voice AI agent for construction companies"), ("/today", "Today, "), ("/try", "Speak or type as a worker"), ("/wages", "Wages")):
        page = ask(path)
        assert page.status_code == 200 and f"<title>{title}" in page.text, path
        assert 'type="password"' not in page.text and "/login" not in page.text
    assert ask("/", "HEAD").status_code == 200
    assert (ask("/login").status_code, ask("/login").headers["location"]) == (303, "/")


def test_only_a_choice_makes_a_copy(site):
    client = TestClient(site)
    client.cookies.set(COOKIE, "guessed", domain="testserver.local")
    assert "multilingual voice AI agent for construction companies" in client.get("/").text
    client.get("/wages")
    client.post("/language", data={"language": "hi"})
    assert not site.copies
    client.get("/today")
    assert len(site.copies) == 1 and COOKIE in client.cookies


def test_what_a_worker_tells_shows_on_the_managers_screen(site):
    client = TestClient(site)
    page = client.get("/try").text
    call_id = re.search(r"/voice/calls/([\w-]+)/turns", page)[1]
    said = SAYINGS["danger"]
    assert "being checked with the worker" in tell(client, call_id, said["words"]["hi-IN"]).text
    tell(client, call_id, SAYINGS["yes"]["words"]["hi-IN"])
    assert said["english"] in client.get("/today").text
    assert said["english"] not in no_cookies(site)("/today").text


def test_a_first_call_from_a_page_opened_directly_works(site):
    client = TestClient(site)
    client.get("/voice")
    call_id, _ = call(client)
    assert tell(client, call_id, SAYINGS["yes"]["words"]["hi-IN"]).status_code == 200


def test_a_copy_that_is_gone_leads_back_to_the_first_page(site):
    client = TestClient(site)
    path = f"/voice/calls/{uuid4()}/turns"
    client.cookies.set("site_khabar_language", "en", domain="testserver.local")
    assert client.post(path, headers=HTMX).headers["hx-redirect"] == "/"
    assert "multilingual voice AI agent for construction companies" in client.post(path).text
    client.cookies.set(COOKIE, "gone", domain="testserver.local")
    for path in ("/wages", "/workers/999", "/print/week"):
        assert "multilingual voice AI agent for construction companies" in client.get(path).text, path
        client.cookies.set(COOKIE, "gone", domain="testserver.local")
    assert client.get("/live", headers=HTMX).headers["hx-redirect"] == "/"
    page = client.get("/").text
    assert "No sign-up, no microphone, under a minute." in page and 'role="status"' not in page
    assert "Continue where you were" not in page and "Start fresh" not in page
    assert COOKIE not in client.cookies and not site.copies


@pytest.mark.parametrize("path", ["/work-round/day", "/today", "/khabar"])
def test_who_comes_back_later_gets_a_new_copy_without_a_word(site, path):
    client = TestClient(site)
    client.cookies.set(COOKIE, "gone", domain="testserver.local")
    opened = client.get(path)
    assert opened.status_code == 200 and "multilingual voice AI agent for construction companies" not in opened.text and not opened.history
    assert len(site.copies) == 1


def test_a_browser_without_cookies_is_told_why_it_is_on_the_first_page(site):
    ask = no_cookies(site)
    back = ask(f"/voice/calls/{uuid4()}/turns", "POST", headers=HTMX).headers["hx-redirect"]
    assert "allow cookies" in ask(back).text and "allow cookies" not in ask("/").text


def test_two_pages_opened_at_once_from_the_first_page_share_a_copy(site):
    one = TestClient(site)
    one.get("/")
    # The second page asks before the first one has brought its cookie.
    two = TestClient(site, cookies=one.cookies)
    call_id = re.search(r"/voice/calls/([\w-]+)/turns", one.get("/try").text)[1]
    two.get("/today")
    assert len(site.copies) == 1
    assert "being checked with the worker" in tell(two, call_id, SAYINGS["danger"]["words"]["hi-IN"]).text
    assert stranger(site).cookies[COOKIE] != two.cookies[COOKIE]


def test_the_managers_screen_opens_even_when_no_copy_is_left(site):
    site.new_copies.most = 0
    ask = no_cookies(site)
    assert ask("/today").status_code == 200 and ask("/").status_code == 200
    assert ask("/try").status_code == 503


def test_starting_fresh_gives_a_fresh_copy_but_no_new_tries(site):
    client = stranger(site)
    client.post("/stock/items", data={"name": "Pink paint", "unit": "tins", "low_at": "1"})
    spend_all(site, client)
    page = client.post("/logout").text
    assert "multilingual voice AI agent for construction companies" in page and "Continue where you were" not in page
    assert "Pink paint" not in client.get("/stock").text
    assert len(site.copies) == 1 and len(list(site.folder.glob("*.db"))) == 3
    assert "You have used your free tries" in client.get("/today").text


def test_the_main_address_is_always_the_start_page(site):
    client = stranger(site)
    client.post("/stock/items", data={"name": "Pink paint", "unit": "tins", "low_at": "1"})
    for path in ("/today", "/wages?month=2026-12", "/stock", "/try"):
        client.get(path)
        page = client.get("/").text
        assert "<title>Site Khabar, the multilingual voice AI agent for construction companies</title>" in page and "Start fresh" in page
        assert f'<a href="{path}" data-opening="Opening"' in page
    client.get("/wages/export.csv")
    client.get("/board", headers=HTMX)
    assert '<a href="/try" data-opening' in client.get("/").text
    assert "Pink paint" in client.get("/stock").text


def test_continuing_does_not_say_the_sentence_of_a_card_again(site):
    client = TestClient(site)
    for path, back in (("/try?say=danger", "/try"), ("/try?language=ta-IN", "/try?language=ta-IN")):
        client.get(path)
        assert f'<div class="back"><a href="{back}" data-opening' in client.get("/").text


def test_a_first_visit_has_nothing_to_continue(site):
    ask = no_cookies(site)
    ask("/wages")
    site.new_copies.most = 0
    ask("/today")
    for client in (TestClient(site), TestClient(site, cookies={COOKIE: "gone"})):
        page = client.get("/").text
        assert "Continue where you were" not in page and "Start fresh" not in page


def test_every_page_leads_to_the_start_page(site):
    client = stranger(site)
    for path in ("/today", "/stock", "/help", "/workers/1"):
        page = client.get(path).text
        assert page.count('<a href="/"') >= 4 and "Start page" in page and "Back to start" in page, path
        assert "Show the tour" in page and "Leave the demo" not in page


@pytest.mark.parametrize("first", ["/attendance", "/wages", "/issues", "/visitors", "/requests", "/today", "/try", "/sales", "/sales/talk"])
def test_the_first_press_works_whichever_page_came_first(site, first):
    client = TestClient(site)
    client.get(first)
    ask = re.search(r'href="(/suppliers/ask/\d+)"', client.get("/requests").text)[1]
    suppliers = re.findall(r'name="supplier" value="(\d+)"', client.get(ask).text)
    page = client.post(ask, data={"supplier": suppliers[:3]})
    assert page.url.path == ask and "?pick=" in page.text


def test_a_link_to_a_record_that_is_not_here_leads_to_the_start_page(site):
    client = stranger(site)
    assert "multilingual voice AI agent for construction companies" in client.get("/calls/of-another-copy").text
    assert "multilingual voice AI agent for construction companies" in client.post("/stock/items/999", data={"kind": "used", "quantity": "1"}).text
    assert "multilingual voice AI agent for construction companies" in client.get("/no-such-page", headers={"Accept": "text/html"}).text


def test_an_address_changed_by_hand_leads_to_the_start_page(site):
    client, huge = stranger(site), 10**20 - 1
    for path in (f"/workers/{huge}", f"/wages/{huge}", f"/suppliers/ask/{huge}", f"/print/incident/{huge}", "/attendance?day=0001-01-01", "/print/week?day=0001-01-01"):
        assert "multilingual voice AI agent for construction companies" in client.get(path, headers={"Accept": "text/html"}).text, path


def test_after_a_restart_an_open_page_leads_to_the_start_page(site, service, clock, tmp_path):
    client = stranger(site)
    (tmp_path / "again").mkdir()
    again = TestClient(PublicDemo(tmp_path / "again", tmp_path / "spent.json", service, clock), cookies=client.cookies)
    assert again.get("/live", headers=HTMX).headers["hx-redirect"] == "/"
    assert "multilingual voice AI agent for construction companies" in again.get("/wages").text and "<title>Today" in again.get("/today").text


def test_the_made_up_weeks_are_made_again_each_day(site, monkeypatch):
    early = stranger(site)
    tomorrow = public_demo.site_now() + timedelta(days=1)
    for module in ("public_demo", "demo"):
        monkeypatch.setattr(f"app.{module}.site_now", lambda: tomorrow)
    late = stranger(site)
    with records(site, early) as one, records(site, late) as other:
        last = [session.exec(select(func.max(Attendance.day))).one() for session in (one, other)]
    assert last[1] - last[0] == timedelta(days=1)


def test_quiet_copies_are_deleted_and_an_open_page_is_not_use(site, clock):
    client, busy = stranger(site), stranger(site)
    clock.now += public_demo.IDLE_SECONDS - 5
    client.get("/live")
    busy.get("/")
    clock.now += 10
    site.clean()
    assert list(site.copies) == [busy.cookies[COOKIE]]
    assert len(list(site.folder.glob("*.db"))) == 3
    assert "multilingual voice AI agent for construction companies" in client.get("/").text


def test_there_is_a_most_of_copies(site, clock, monkeypatch):
    monkeypatch.setattr(public_demo, "MAX_COPIES", 1)
    first = stranger(site)
    second = TestClient(site)
    assert second.get("/try").status_code == 503
    clock.now += public_demo.SPARE_AFTER + 1
    assert second.get("/try").status_code == 200
    assert first.cookies[COOKIE] not in site.copies


def test_one_address_cannot_take_everything(site, monkeypatch):
    site.new_copies.most, site.requests.most = 1, 6
    client = stranger(site)
    assert client.post("/logout").status_code == 503
    assert [client.get("/health").status_code for _ in range(8)][-1] == 429
    assert client.head("/today").status_code == 429
    assert stranger(site, "203.0.113.2").get("/").status_code == 200


def test_a_room_full_of_people_gets_in(site):
    people = [stranger(site) for _ in range(public_demo.FROM_ONE_ADDRESS)]
    assert len(site.copies) == len(people) > 30 and site.new_copies.most > 2 * len(people)
    assert public_demo.MAX_COPIES - public_demo.FROM_ONE_ADDRESS > public_demo.MAX_COPIES / 2
    # An open page asks for news every five seconds, and Today for its list too.
    assert site.requests.most > len(people) * 2 * 12


def test_a_network_with_all_its_places_gives_up_its_own_oldest_one(site, clock, monkeypatch):
    monkeypatch.setattr(public_demo, "FROM_ONE_ADDRESS", 2)
    other = stranger(site, "203.0.113.2")
    clock.now += 1
    first, second = stranger(site), stranger(site)
    late = TestClient(site, client=("203.0.113.1", 50000))
    assert late.get("/try").status_code == 503
    assert stranger(site, "203.0.113.3").cookies[COOKIE] in site.copies
    clock.now += public_demo.SPARE_FOR_THEIR_OWN + 1
    first.get("/today")
    assert late.get("/try").status_code == 200
    assert {one.cookies[COOKIE] for one in (other, first, late)} < set(site.copies) and second.cookies[COOKIE] not in site.copies
    assert first.post("/logout").status_code == 200


def test_when_every_place_is_taken_a_network_gives_up_one_of_its_own(site, clock, monkeypatch):
    monkeypatch.setattr(public_demo, "MAX_COPIES", 2)
    other, own = stranger(site, "203.0.113.2"), stranger(site)
    clock.now += public_demo.SPARE_FOR_THEIR_OWN + 1
    assert TestClient(site, client=("203.0.113.3", 50000)).get("/try").status_code == 503
    assert stranger(site).cookies[COOKIE] in site.copies
    assert other.cookies[COOKIE] in site.copies and own.cookies[COOKIE] not in site.copies


def test_who_starts_fresh_on_a_network_without_room_keeps_what_they_have(site, monkeypatch):
    monkeypatch.setattr(public_demo, "FROM_ONE_ADDRESS", 1)
    stranger(site)
    moved = stranger(site, "203.0.113.2")
    name = moved.cookies[COOKIE]
    theirs = site.copies[name]
    there = TestClient(site, client=("203.0.113.1", 50000), cookies={COOKIE: name})
    assert there.post("/logout").status_code == 503
    assert site.copies[name] is theirs and theirs.file.exists() and there.get("/today").status_code == 200
    assert moved.post("/logout").status_code == 200 and site.copies[name] is not theirs and not theirs.file.exists()


def test_who_is_reading_a_page_does_not_lose_their_copy_to_a_neighbour(site, clock, monkeypatch):
    monkeypatch.setattr(public_demo, "FROM_ONE_ADDRESS", 2)
    reads, left = stranger(site), stranger(site)
    clock.now += public_demo.SPARE_FOR_THEIR_OWN + 1
    reads.get("/live")
    new = stranger(site)
    assert reads.cookies[COOKIE] in site.copies and left.cookies[COOKIE] not in site.copies
    clock.now += public_demo.SPARE_FOR_THEIR_OWN + 1
    for one in (reads, new):
        one.get("/live")
    late = TestClient(site, client=("203.0.113.1", 50000))
    assert late.get("/try").status_code == 503
    clock.now += public_demo.SPARE_AFTER
    reads.get("/live")
    new.get("/today")
    assert late.get("/try").status_code == 200 and reads.cookies[COOKIE] not in site.copies


def test_a_link_can_be_checked_without_taking_a_place(site):
    site.new_copies.most = 0
    ask = no_cookies(site)
    for path in ("/", "/today", "/try"):
        assert ask(path, "HEAD").status_code == 200, path
    assert not site.copies and site.new_copies.seen.total() == 0


def test_pages_stay_quick_while_many_wait_for_sarvam(site, service):
    begun, answer = Semaphore(0), Event()

    def slowly(text, source, target):
        begun.release()
        answer.wait(60)
        return text

    service.translate = slowly
    many = public_demo.TALKS_AT_ONCE + 5
    with TestClient(site) as client, ThreadPoolExecutor(many + 1) as pool:
        client.get("/today")
        talks = [pool.submit(client.post, "/announcements/check", data={"text": "Come", "language": "en-IN"}) for _ in range(many)]
        try:
            assert all(begun.acquire(timeout=30) for _ in range(public_demo.TALKS_AT_ONCE))
            assert not begun.acquire(timeout=0.3)
            assert [pool.submit(client.get, path).result(timeout=30).status_code for path in ("/wages", "/try", "/stock")] == [200] * 3
        finally:
            answer.set()
        assert {talk.result(timeout=60).status_code for talk in talks} == {200}


def test_pages_stay_quick_while_their_words_wait_for_a_translation(site, service, monkeypatch):
    begun, answer = Semaphore(0), Event()

    def slowly(*_given):
        begun.release()
        answer.wait(60)
        return "The wall is wet"

    service.retell = slowly
    monkeypatch.setattr(public_demo, "THREADS", TRANSLATIONS_AT_ONCE)
    with TestClient(site) as client, ThreadPoolExecutor(2 * TRANSLATIONS_AT_ONCE) as pool:
        people = [TestClient(site) for _ in range(TRANSLATIONS_AT_ONCE)]
        for one in people:
            one.portal = client.portal
            one.get("/today")
            with records(site, one) as session:
                session.add(Report(draft_id="wet", topic="material", worker_id=1, routed_to="manager", said="दीवार गीली है", summary="दीवार गीली है"))
                session.commit()
        looks = [pool.submit(one.get, "/requests") for one in people]
        try:
            assert all(begun.acquire(timeout=30) for _ in people)
            assert pool.submit(client.get, "/wages").result(timeout=10).status_code == 200
        finally:
            answer.set()
        assert {look.result(timeout=60).status_code for look in looks} == {200}


def test_too_many_recordings_at_once_wait_and_are_not_refused(site):
    with TestClient(site) as client, ThreadPoolExecutor(1) as pool:
        client.get("/today")
        site.uploads = asyncio.Semaphore(0)
        waiting = pool.submit(client.post, "/announcements/check", data={"text": "Come", "language": "en-IN"})
        assert client.get("/wages").status_code == 200
        assert client.post("/stock/items", data={"name": "Pink paint", "unit": "tins", "low_at": "1"}).status_code == 200
        assert not waiting.done()
        client.portal.call(site.uploads.release)
        assert waiting.result(timeout=30).status_code == 200


def test_the_work_round_opens_while_every_talk_is_slow(site):
    with TestClient(site) as client, ThreadPoolExecutor(1) as pool:
        client.get("/today")
        site.talks = asyncio.Semaphore(0)
        page = pool.submit(client.get, "/work-round")
        try:
            assert page.result(timeout=20).status_code == 200
        finally:
            client.portal.call(site.talks.release)


def test_people_on_a_slow_line_do_not_keep_the_pages_from_others(site):
    scope = {
        "type": "http", "http_version": "1.1", "method": "GET", "scheme": "http", "path": "/static/app.css", "raw_path": b"/static/app.css",
        "root_path": "", "query_string": b"", "headers": [], "client": ("203.0.113.1", 50000), "server": ("127.0.0.1", 80),
    }
    seen = []

    async def receive():
        await asyncio.Event().wait()

    async def slow(_message):
        await asyncio.Event().wait()

    async def quick(message):
        seen.append(message.get("status"))

    async def many():
        late = [asyncio.create_task(site(dict(scope), receive, slow)) for _ in range(150)]
        await asyncio.sleep(0.5)
        await asyncio.wait_for(site(dict(scope), receive, quick), 10)
        for one in late:
            one.cancel()

    asyncio.run(many())
    assert seen[0] == 200


@pytest.mark.parametrize("allowed, highest, most", [(256, 1 << 40, 700), (1024, 1024, 382), (1 << 20, 1 << 20, 700)])
def test_fifty_browsers_at_once_are_not_refused(monkeypatch, tmp_path, allowed, highest, most):
    resource = pytest.importorskip("resource")
    started, files = {}, [allowed]
    monkeypatch.setattr(resource, "getrlimit", lambda _kind: (allowed, highest))
    monkeypatch.setattr(resource, "setrlimit", lambda _kind, now: files.append(now[0]))
    monkeypatch.setattr(public_demo.uvicorn, "run", lambda app, **options: started.update(options))
    monkeypatch.setattr(public_demo.sys, "argv", ["public_demo", str(tmp_path / "spent.json")])
    public_demo.main()
    # A browser opens up to six connections, and each can have a file open while the pages open records.
    assert 50 * 6 <= started["limit_concurrency"] == most
    assert files[-1] >= 2 * most + 2 * public_demo.THREADS


def test_who_finds_no_room_reads_why_and_for_how_long(site):
    site.new_copies.most = 1
    stranger(site)
    late = TestClient(site, client=("203.0.113.1", 50000))
    page = late.get("/try")
    assert page.status_code == 503 and "on your network" in page.text and "up to an hour" in page.text
    late.post("/language", data={"language": "hi"})
    assert "आपके नेटवर्क पर" in late.get("/try").text


def test_one_home_with_many_addresses_counts_as_one(site):
    def address(given):
        scope = {"type": "http", "headers": [], "client": (given, 1)}
        return site.address_of(public_demo.Request(scope))

    assert address("2001:db8:1:2::1") == address("2001:db8:1:2:ffff::9") != address("2001:db8:1:3::1")
    assert "203.0.113.1" not in address("203.0.113.1")


@pytest.mark.parametrize("path", ["/tools/caller", "/tools/report", "/hooks/call-ended", "/hooks/campaign", "/cowork/mcp", "/login"])
def test_agents_and_passwords_are_kept_out(site, path):
    client = stranger(site)
    assert client.post(path, json={}, headers={"Authorization": "Bearer a-real-secret-value"}).status_code == 404


def test_nothing_secret_is_in_the_copy_or_on_its_pages(site):
    client = stranger(site)
    state = site.copies[client.cookies[COOKIE]].app.state
    assert "a-real-secret-value" not in str(state.settings.model_dump(mode="python"))
    assert not state.settings.manager_phone and not state.settings.agent_secret.get_secret_value()
    assert not state.outbound.ready and not state.call_log.ready
    page = client.get("/settings").text
    assert "What is set up" not in page and "AGENT_SECRET" not in page


def test_uploads_are_small(site):
    client = stranger(site)
    call_id, _ = call(client)
    assert tell(client, call_id, audio=b"x" * (public_demo.MB + 1)).status_code == 413
    photo = {"photo": ("a.png", b"\x89PNG\r\n\x1a\n" + b"x" * 3 * public_demo.MB, "image/png")}
    assert client.post("/stock/challans", files=photo).status_code == 413
    pdf = {"photo": ("a.pdf", b"%PDF-1.7", "application/pdf")}
    assert "photos only" in client.post("/stock/challans", files=pdf).text
    assert client.post("/stock/items", data={"name": "x" * 200_000}).status_code == 413


def test_the_manager_can_speak_as_long_as_the_app_records(site, service):
    service.script = {"said": "Come on Monday"}
    sound = {"audio": ("speech.m4a", b"x" * 170_000, "audio/mp4")}
    assert stranger(site).post("/api/heard", files=sound).json() == {"words": "Come on Monday"}


def test_the_app_says_why_there_is_no_button_for_the_call(site):
    client = stranger(site)
    waiting = next(one["id"] for one in client.get("/api/requests").json()["requests"] if one["status"] == "open")
    client.post(f"/api/requests/{waiting}", json={"decision": "approved", "words": "Come on Monday"})
    answer = client.get(f"/api/requests/{waiting}").json()["answer"]
    assert answer["pretended"] and "Nobody is called" in answer["why_not"]


def test_a_full_copy_takes_no_more(site, monkeypatch):
    client = stranger(site)
    monkeypatch.setattr(public_demo, "MAX_RECORDS", 1)
    assert client.post("/stock/items", data={}).status_code == 413
    assert "multilingual voice AI agent for construction companies" in client.post("/logout").text


def test_search_engines_are_asked_not_to_list_it(site):
    client = TestClient(site)
    for path in ("/login", "/tools/caller", "/static/app.css", "/nowhere"):
        assert "noindex" in client.get(path).headers["x-robots-tag"], path


def test_a_file_whose_address_changes_with_it_is_kept_by_the_browser(site):
    client = TestClient(site)
    style = re.search(r"/static/start/start\.css\?v=\w+", client.get("/").text)[0]
    assert client.get(style).headers["cache-control"] == "public, max-age=86400"
    for path in ("/static/app.css", "/static/gone.css?v=1"):
        assert "cache-control" not in client.get(path).headers, path
    assert client.get("/today?v=1").headers["cache-control"] == "no-store"


def test_every_page_says_that_it_is_a_demo(site):
    client = stranger(site)
    for path in ("/today", "/voice", "/settings", "/help"):
        text = client.get(path).text
        assert text.count("Neem Tower is a made-up site.") == 1 and "cleared after two hours without use" in text


def test_the_visitor_cookie_is_private(site):
    client = TestClient(site, base_url="https://demo.test")
    cookie = client.post("/demo", follow_redirects=False).headers.get_list("set-cookie")
    ours = next(line for line in cookie if line.startswith(COOKIE))
    assert "HttpOnly" in ours and "SameSite=Lax" in ours and "Secure" in ours


@pytest.mark.parametrize("caller", ["1", "4", "6", "8"])
@pytest.mark.parametrize("key", NEWS)
def test_ready_sentences_work_from_start_to_finish_without_spending(site, service, caller, key):
    client = stranger(site)
    spend_all(site, client, everyone=True)
    with records(site, client) as session:
        language = session.get(Worker, int(caller)).language
        days = session.exec(select(Attendance)).all()
        before = len(session.exec(select(Report)).all()) + len(days)
        # The sample site has more of today's attendance in the evening.
        has_today = any(one.worker_id == int(caller) and one.day == site_now().date() for one in days)
    call_id, page = call(client, caller)
    words = SAYINGS[key]["words"][language]
    assert words in page
    page = tell(client, call_id, words).text
    assert words in page and "data-limit" not in page
    yes, done = (SAYINGS[key]["words"][language] for key in ("yes", "done"))
    if yes in page:
        # A danger is asked about at once.
        tell(client, call_id, yes)
    page = tell(client, call_id, done).text
    if yes in page:
        page = tell(client, call_id, yes).text
    assert "data-ended" in page and service.calls == []
    with records(site, client) as session:
        after = len(session.exec(select(Report)).all()) + len(session.exec(select(Attendance)).all())
    expected = {"wages": 0, "todays_work": 0, "help": 0, "both": 2}.get(key, 1)
    assert after == before + expected - (has_today and key in ("attendance", "both"))


def test_a_caller_from_another_phone_can_give_a_ready_id(site, service):
    client = stranger(site)
    call_id, page = call(client, "unknown")
    assert SAYINGS["identity"]["words"]["hi-IN"] in page
    page = tell(client, call_id, SAYINGS["identity"]["words"]["hi-IN"]).text
    assert "Kamla Sahu" in page


def test_own_words_stop_with_a_friendly_message_and_the_call_goes_on(site, service):
    client = stranger(site)
    call_id, _ = call(client)
    spend_all(site, client)
    service.calls.clear()
    for given in ({"audio": b"sound"}, {"words": "मुझे दस्ताने चाहिए"}):
        answer = tell(client, call_id, **given)
        assert answer.status_code == 200 and "You have used your free tries" in answer.text
        assert "This sentence was not taken." in answer.text and "Nothing was lost" not in answer.text
        assert answer.headers["hx-reswap"] == "beforeend"
    assert service.calls == []
    assert "data-limit" not in tell(client, call_id, SAYINGS["advance"]["words"]["hi-IN"]).text


def test_a_newcomer_is_not_told_that_they_used_the_tries_of_others(site):
    client = stranger(site)
    call_id, _ = call(client)
    site.budget.used_up("", "")
    site.budget._spent[site.address_of(public_demo.Request({"type": "http", "headers": [], "client": ("203.0.113.1", 1)}))] = budget.FOR_AN_ADDRESS
    for page in (client.get("/today").text, tell(client, call_id, "मुझे दस्ताने चाहिए").text):
        assert "The free tries for this network are used up for today." in page and "You have used" not in page


def test_typed_and_spoken_words_reach_sarvam_and_are_counted(site, service):
    client = stranger(site)
    call_id, _ = call(client)
    service.script = {"said": "दस्ताने चाहिए", "tools": 1.0}
    shape = {"item": "Gloves", "name_said": "दस्ताने", "count": 2, "summary": "दस्ताने चाहिए", "summary_en": "Gloves are needed"}
    service.records = [shape]
    assert "दस्ताने चाहिए" in tell(client, call_id, "दस्ताने चाहिए").text
    assert "transcribe" not in service.calls and "decide" in service.calls
    typed = site.budget._spent["everyone"]
    service.script = {"said": "हाँ", "answer": {"yes": 1.0}}
    tell(client, call_id, audio=b"sound")
    assert "transcribe" in service.calls and site.budget._spent["everyone"] > typed > 0


def test_a_real_number_is_refused_when_it_is_spoken_too(site, service):
    client, real = stranger(site), "98765" + "43210"
    call_id, _ = call(client)
    service.script = {"said": f"मेरा नंबर {real} है"}
    answer = tell(client, call_id, audio=b"sound")
    assert ONLY_SAMPLES in answer.text and real not in answer.text and "decide" not in service.calls
    draft = {"turn_id": str(uuid4())}
    answer = client.post("/reports/drafts", data=draft, files={"audio": ("speech", b"sound", "audio/webm")}, headers=HTMX)
    assert ONLY_SAMPLES in answer.text and real not in answer.text
    with records(site, client) as session:
        assert session.exec(select(Turn).where(Turn.call_id == call_id)).all() == [] and session.get(DailyReport, draft["turn_id"]) is None


@pytest.mark.parametrize("number", ["# 43210", "# - 43210", "#, 43210", "+91 (#) 43210", "नौ आठ सात छह पांच चार तीन दो एक शून्य"])
def test_words_beside_a_real_number_are_heard_without_it(number):
    number = number.replace("#", "98" + "765")
    said = f"A man is lying under the slab and does not move, call {number}"
    assert samples.without_a_real_number(Heard(said, "en-IN")).text == "A man is lying under the slab and does not move, call …"
    assert samples.without_a_real_number(Heard(f"Yes, call {number}", "en-IN"), in_danger=True).text == "Yes, call …"
    with pytest.raises(RealNumber):
        samples.without_a_real_number(Heard(f"My phone number is {number}", "en-IN"))


def test_the_app_refuses_a_spoken_real_number_too(site, service):
    phone = TestClient(site)
    began = phone.post("/api/worker-session", json={"worker_id": 1, "phone": "Pixel 8"}).json()
    phone.headers["Authorization"] = f"Bearer {began['token']}"
    path = f"/api/calls/{phone.post('/api/calls').json()['call_id']}/turns"
    service.script = {"said": "मेरा नंबर " + "98765" + "43210"}
    answer = phone.post(path, data={"turn_id": str(uuid4())}, files={"audio": ("speech", b"sound", "audio/mp4")})
    assert answer.status_code == 422 and answer.json() == {"detail": ONLY_SAMPLES}


def test_a_sample_number_can_be_spoken(site, service):
    client = stranger(site)
    call_id, _ = call(client)
    service.script = {"said": "मेरा नंबर 0000 200 081 है"}
    assert ONLY_SAMPLES not in tell(client, call_id, audio=b"sound").text


def test_a_danger_is_heard_without_the_number_in_its_words(site, service):
    client, real = stranger(site), "98765" + "43210"
    call_id, _ = call(client)
    service.script = {"said": f"गेट पर आग लगी है, {real[:5]} {real[5:]} पर फ़ोन करो", "danger": 0.95}
    answer = tell(client, call_id, audio=b"sound").text
    assert "being checked with the worker" in answer and "गेट पर आग लगी है, … पर फ़ोन करो" in answer and real[5:] not in answer
    with records(site, client) as session:
        assert real[5:] not in str(session.exec(select(Turn.said).where(Turn.call_id == call_id)).all())


def test_a_voice_heard_before_helps_out_when_bulbul_fails(site, service):
    call(stranger(site))
    service.fail_on = {"speak"}
    assert "data-clips='[&#34;" in call(stranger(site))[1] or "data-clips='[\"" in call(stranger(site))[1]


def test_the_daily_limit_survives_a_restart_and_ends_at_midnight(tmp_path):
    days = ["2026-12-25"]
    file = tmp_path / "spent.json"

    def today():
        return date.fromisoformat(days[-1])

    first = Budget(file, today)
    for number in range(20):
        first.pay(f"visitor {number}", f"address {number}", budget.FOR_A_DAY / 20)
    again = Budget(file, today)
    assert again.used_up("new", "new") == "everyone"
    with pytest.raises(LimitReached):
        again.pay("new", "new", 0.01)
    days.append("2026-12-26")
    assert again.used_up("new", "new") == ""


def test_a_damaged_count_means_that_today_is_used_up_and_tomorrow_works(tmp_path):
    days, file = [date(2026, 12, 25)], tmp_path / "spent.json"
    file.write_text("")
    kept = Budget(file, lambda: days[-1])
    assert kept.used_up("new", "new") == "everyone"
    days.append(date(2026, 12, 26))
    kept.pay("new", "new", ONE_TURN)
    assert file.read_text() == '{"2026-12-26": 0.7}' and Budget(file, lambda: days[-1]).used_up("new", "new") == ""


@pytest.mark.parametrize("trouble", ["damaged", "full"])
def test_ready_sentences_work_when_the_count_cannot_be_kept(site, service, tmp_path, monkeypatch, trouble):
    write = Path.write_text

    def no_room(file, *given, **more):
        if file.name == "spent.new":
            raise OSError("No space left on device")
        return write(file, *given, **more)

    if trouble == "damaged":
        (tmp_path / "spent.json").write_text("")
    monkeypatch.setattr(Path, "write_text", no_room)
    client = stranger(site)
    call_id, _ = call(client)
    words = SAYINGS["advance"]["words"]["hi-IN"]
    page = tell(client, call_id, words)
    assert page.status_code == 200 and words in page.text and "data-limit" not in page.text
    assert "data-limit" in tell(client, call_id, "मुझे दस्ताने चाहिए").text
    assert service.calls == []


@pytest.mark.parametrize("damage", ["", "[]", '{"2026-12-25": null}', '{"2026-12-25": NaN}', '{"2026-12-25": -5}'])
def test_a_damaged_count_is_put_right_so_a_restart_the_next_day_works(tmp_path, damage):
    file = tmp_path / "spent.json"
    file.write_text(damage)
    assert Budget(file, lambda: date(2026, 12, 25)).used_up("new", "new") == "everyone"
    assert Budget(file, lambda: date(2026, 12, 25)).used_up("new", "new") == "everyone"
    assert Budget(file, lambda: date(2026, 12, 26)).used_up("new", "new") == ""


def test_a_full_disk_is_not_called_the_visitors_own_doing(site, service, monkeypatch):
    write, is_full = Path.write_text, [True]

    def no_room(file, *given, **more):
        if file.name == "spent.new" and is_full:
            raise OSError("No space left on device")
        return write(file, *given, **more)

    monkeypatch.setattr(Path, "write_text", no_room)
    client = stranger(site)
    call_id, _ = call(client)
    page = tell(client, call_id, "मुझे दस्ताने चाहिए").text
    photo = client.post("/stock/challans", files={"photo": ("a.png", b"\x89PNG\r\n\x1a\n", "image/png")})
    for shown in (page, client.get("/today").text, photo.text):
        assert "The demo cannot take your own words right now" in shown and "free tries" not in shown.lower()
    assert photo.status_code == 429 and service.calls == []
    talk = client.get(client.post("/sales/talk", follow_redirects=False).headers["location"]).url.path
    page = client.post(f"{talk}/turns", data={"turn_id": str(uuid4()), "words": "2 BHK please"}, headers=HTMX).text
    assert "right now" in page and "today" not in page and "free tries" not in client.get(talk).text
    is_full.clear()
    assert "cannot take your own words" not in client.get("/today").text
    tell(client, call_id, "मुझे दस्ताने चाहिए")
    assert "decide" in service.calls


def test_new_visitors_from_one_address_share_a_limit(tmp_path):
    kept = Budget(tmp_path / "spent.json")
    for number in range(5):
        kept.pay(f"visitor {number}", "office", budget.FOR_AN_ADDRESS / 5)
    assert kept.used_up("another", "office") == "address" and kept.used_up("another", "home") == ""
    assert ONE_TURN < budget.FOR_A_VISITOR


def test_ready_report_announcement_and_challan(site, service):
    client = stranger(site)
    spend_all(site, client, everyone=True)
    page = client.get("/reports/new").text
    words = re.search(r'data-say="([^"]+)"', page)[1]
    draft = client.post("/reports/drafts", data={"turn_id": str(uuid4()), "words": words}, headers=HTMX).text
    assert "Brick work" in draft and "Save this report" in draft
    words = re.search(r'data-say="([^"]+)"', client.get("/announcements/new").text)[1]
    draft = client.post("/announcements/check", data={"words": words}, headers=HTMX).text
    assert "নিরাপত্তার" in draft and "Not translated" not in draft
    assert "Sample Traders" in client.post("/stock/challans", data={"made_up": "yes"}).text
    assert service.calls == []


def test_a_photo_over_the_limit_gets_the_friendly_page(site):
    client = stranger(site)
    spend_all(site, client)
    photo = {"photo": ("a.png", b"\x89PNG\r\n\x1a\n", "image/png")}
    answer = client.post("/stock/challans", files=photo)
    assert answer.status_code == 429 and "free tries are used up" in answer.text


def test_the_buyer_talk_opens_also_while_the_other_site_is_shown(site):
    client = stranger(site)
    client.post("/site", data={"site_id": "2"})
    assert client.post("/sales/talk").status_code == 200
    assert "Neem Tower" in client.get("/print/week").text


def test_the_buyer_talk_says_that_the_tries_are_used_up(site, service):
    client = stranger(site)
    path = client.get(client.post("/sales/talk", follow_redirects=False).headers["location"]).url.path
    spend_all(site, client)
    service.records = [{"bedrooms": 2}]
    page = client.post(f"{path}/turns", data={"turn_id": str(uuid4()), "words": "2 BHK please"}, headers=HTMX).text
    assert "data-limit" in page and "The agent cannot listen here any more today." in page and "ready sentence" not in page
    assert sales_talk.line("hi-IN", "not_clear") not in page


def test_everything_once_leaves_enough_to_read_a_document(site, service):
    """Every answer spoken, one thing at a time, and each reply heard."""
    client = stranger(site)

    def speak(path, *answers):
        for said, reads in answers:
            service.script["said"], service.records = said, [reads] if reads else []
            page = client.post(f"{path}/turns", data={"turn_id": str(uuid4())}, files={"audio": ("speech", b"x", "audio/webm")}, headers=HTMX)
            client.post(re.search(r'data-voice-at="([^"]+)"', page.text)[1])

    def begin(path):
        return client.get(client.post(path, follow_redirects=False).headers["location"]).url.path

    speak(f"/voice/calls/{call(client)[0]}", *[(SAYINGS[key]["words"]["hi-IN"], None) for key in ("advance", "yes", "tools", "yes", "danger", "yes")])
    speak(
        begin("/sales/talk"), ("What does a 2 BHK cost?", {"bedrooms": 2}), ("60 lakh", {"budget_rupees": 6000000}), ("Sample Road", {"area": "Sample Road"}),
        ("Sunday at four", {"day": "sunday", "hour": 4}), ("Asha", {"name": "Asha"}), ("From a friend", {"source": "friend"}), ("yes", None),
    )
    speak(begin("/sales/partners/1/talk"), ("Meena", {"buyer_name": "Meena"}), ("2 BHK", {"bedrooms": 2}), ("yes", None))
    with records(site, client) as copy:
        buyer = copy.exec(select(Enquiry.id).order_by(Enquiry.id.desc())).first()
    client.post(f"/sales/enquiries/{buyer}", data={"status": "visited"})
    speak(begin(f"/sales/enquiries/{buyer}/feedback"), ("Good", {"summary": "It was good", "feels": "happy"}), ("Nothing", {"summary": "It was good", "feels": "happy"}), ("yes", None), ("yes", None))
    service.records = [{"text": "Flats in Sample Nagar."}]
    client.post("/sales/adverts/1/texts", data={"languages": ["hi-IN", "en-IN", "mr-IN"]})
    client.post("/stock/challans", files={"photo": ("a.png", b"\x89PNG\r\n\x1a\n", "image/png")})
    spent = site.budget._spent[client.cookies[COOKIE]]
    answer = client.post(f"/sales/enquiries/{buyer}/documents", data={"kind": "pan", "agreed": "true"}, follow_redirects=False)
    assert answer.status_code == 303 and spent > 5
    assert budget.FOR_A_DAY == 100


def test_typing_is_only_for_the_demo(client, sarvam):
    call_id, page = call(client)
    assert "Or type here" not in page and "data-say=" not in page
    assert tell(client, call_id, "हाँ").status_code == 422
    assert client.post("/stock/challans", data={"made_up": "yes"}).status_code == 422


def test_what_fits_at_each_point_of_a_call():
    def ready(state, language, **more):
        return to_say(Call(phone="", state=state, language=language, **more))

    assert [label for label, _ in ready("confirming", "bn-IN")] == [label for label, _ in ready("listening", "bn-IN", danger={"id": "1"})]
    assert [label for label, _ in ready("confirming", "bn-IN")] == ["Yes", "No"]
    assert ready("ended", "hi-IN") == [] and ready("listening", "ta-IN") != ready("listening", "hi-IN")


def test_the_app_tries_the_demo_without_a_sign_in(site):
    phone = TestClient(site, client=("203.0.113.9", 50000), follow_redirects=False)
    told = phone.get("/api/about").json()
    assert told["demo"] and len(told["workers"]) > 5 and COOKIE not in phone.cookies
    began = phone.post("/api/worker-session", json={"worker_id": told["workers"][0]["id"], "phone": "Pixel 8"})
    assert began.status_code == 200 and COOKIE in phone.cookies
    phone.headers["Authorization"] = f"Bearer {began.json()['token']}"
    begun = phone.post("/api/calls").json()
    assert told["workers"][0]["name"] in begun["reply"]
    assert phone.get("/api/me/requests").status_code == 200
    assert phone.post("/api/calls/00000000-0000-4000-8000-000000000000/turns", data={"turn_id": str(uuid4())}).status_code == 404
    del phone.headers["Authorization"]
    assert phone.get("/api/today").json()["numbers"]
    assert phone.post("/api/session", json={"password": "x"}).status_code == 404
    site.copies.pop(phone.cookies[COOKIE]).remove()
    gone = phone.get("/api/me/days")
    assert (gone.status_code, gone.headers["content-type"]) == (410, "application/json")
    assert phone.post("/api/worker-session", json={"worker_id": told["workers"][0]["id"]}).status_code == 200


def test_no_phone_is_added_to_the_demo_with_a_code(site):
    client = stranger(site)
    assert "Add phone" not in client.get("/workers/1").text
    assert client.post("/workers/1/phones").status_code == 409


@pytest.mark.parametrize("path", ["/api-docs", "/docs", "/redoc", "/swagger"])
def test_anybody_can_read_the_api_page_and_it_shows_nothing_of_a_site(site, path):
    client = TestClient(site)
    page = client.get(path)
    assert page.url.path == "/api-docs" and "openapi.json" in page.text and not site.copies
    # The menu, the numbers beside it and the news come from the records.
    for records_of_a_site in ('aria-label="Main"', "data-count", 'hx-get="/live"'):
        assert records_of_a_site not in page.text
    # Also when their copy of the demo is gone.
    client.cookies.set(COOKIE, "gone")
    assert client.get(path).url.path == "/api-docs" and client.get("/api-docs/openapi.json").json()["openapi"]
