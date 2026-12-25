import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select, text

from app.db import make_engine
from app.deps import site_now
from app.models import (
    Attendance,
    Change,
    LoginFailure,
    LoginSession,
    Report,
    Review,
    Site,
    Supervisor,
    Worker,
)
from tests.conftest import FRIDAY, PASSWORD, PIN, sign_in_as
from tests.test_worker_line import FULL

PAGE = "/settings/supervisors"


def password_in(page: str) -> str:
    return re.search(r"select-all\">([a-z2-9]{4}(?:-[a-z2-9]{4}){2})<", page)[1]


@pytest.fixture
def give(client):
    """Adds a supervisor as the manager and returns the password from the page."""
    return lambda name="Meera Nair", site_id=0: password_in(client.post(PAGE, data={"name": name, "site_id": site_id}).text)


def sign_in(client, name, password):
    client.post("/logout")
    return client.post("/login", data={"name": name, "password": password}, follow_redirects=False).status_code


@pytest.fixture
def second_site(client, db):
    site = Site(name="Peepal Court")
    db.add(site)
    db.flush()
    worker = Worker(name="Asha", phone="+15550100001", site_id=site.id, number=1001, verified=True)
    db.add(worker)
    db.commit()
    return {"site": site.id, "worker": worker.id}


def test_a_supervisor_signs_in_by_name_and_is_named_in_changes(client, give):
    password = give()
    assert sign_in(client, "  meera   NAIR ", password) == 303
    assert "Meera Nair, supervisor" in client.get("/").text
    client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "0"})
    assert "Meera Nair, supervisor</span></td>" in client.get("/changes").text
    assert client.post("/requests/1", data={"decision": "approved"}).status_code == 403


def test_the_password_is_shown_once_and_only_a_hash_is_kept(client, give, engine):
    password = give()
    assert password not in client.get(PAGE).text + client.get("/changes").text
    with engine.connect() as connection:
        dump = "".join(connection.connection.driver_connection.iterdump())
    assert password not in dump and "Meera Nair" in dump
    assert password != give("Arun Das")


@pytest.mark.parametrize("name, right", [("Meera Nair", False), ("Nobody", True), ("Meera", True), ("", True)])
def test_a_wrong_name_or_password_gets_the_same_answer(client, give, name, right):
    password = give()
    client.post("/logout")
    page = client.post("/login", data={"name": name, "password": password if right else "wrong"})
    assert page.status_code == 401 and "That name, password or PIN is not right." in page.text
    assert f'value="{name}"' in page.text and password not in page.text


def test_the_shared_logins_work_without_a_name_only(client, give):
    give()
    for shared in (PASSWORD, PIN):
        assert sign_in(client, "", shared) == 303
        assert sign_in(client, "Meera Nair", shared) == 401


def test_wrong_tries_lock_one_name_and_not_the_others(client, give, db):
    password, other = give(), give("Arun Das")
    for _ in range(10):
        assert sign_in(client, "meera nair", "wrong") == 401
    assert sign_in(client, "Meera Nair", password) == 429
    assert sign_in(client, "Arun Das", other) == 303
    assert sign_in(client, "", PASSWORD) == 303
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(minutes=11)
    assert sign_in(client, "Meera Nair", password) == 303
    assert db.exec(select(LoginFailure)).all() == []


@pytest.mark.parametrize("button", ["off", "password"])
def test_turning_off_or_a_new_password_ends_their_sessions_only(client, give, db, button):
    old = give()
    manager = client.cookies["site_khabar_session"]
    client.cookies.clear()
    client.post("/login", data={"name": "Meera Nair", "password": old})
    theirs = client.cookies["site_khabar_session"]
    client.cookies.clear()
    client.cookies.set("site_khabar_session", manager)
    page = client.post(f"{PAGE}/1/{button}").text
    assert len(db.exec(select(LoginSession)).all()) == 1
    client.cookies.clear()
    client.cookies.set("site_khabar_session", theirs)
    assert client.get("/", follow_redirects=False).headers["location"] == "/login"
    assert sign_in(client, "Meera Nair", old) == 401
    if button == "password":
        assert sign_in(client, "Meera Nair", password_in(page)) == 303


def test_a_login_can_be_turned_on_again_with_a_new_password(client, give):
    old = give()
    assert "Turn on</button>" in client.post(f"{PAGE}/1/off").text
    new = password_in(client.post(f"{PAGE}/1/password").text)
    assert new != old and sign_in(client, "Meera Nair", new) == 303
    sign_in_as(client, PASSWORD)
    changes = client.get("/changes").text
    for line in ("Gave Meera Nair a supervisor login for every site", "Turned off the login of Meera Nair", "Gave Meera Nair a new password"):
        assert line in changes


def test_a_session_does_not_outlive_a_login_that_is_off(client, give, db):
    sign_in(client, "Meera Nair", give())
    person = db.exec(select(Supervisor)).one()
    person.active = False
    db.add(person)
    db.commit()
    assert client.get("/", follow_redirects=False).status_code == 303


def test_a_supervisor_can_be_kept_to_one_site(client, give, second_site):
    password = give(site_id=second_site["site"])
    sign_in(client, "Meera Nair", password)
    page = client.get("/workers").text
    assert "Asha" in page and "Ramesh" not in page and "Neem Tower" not in client.get("/settings").text
    assert client.post("/site", data={"site_id": 1}).status_code == 404
    assert client.get("/workers/1").status_code == 404
    assert client.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "0"}).status_code == 422


def test_a_new_limit_counts_at_once(client, give, second_site, engine):
    password = give()
    sign_in(client, "Meera Nair", password)
    assert "Neem Tower" in client.get("/settings").text
    with Session(engine) as session:
        person = session.exec(select(Supervisor)).one()
        person.site_id = second_site["site"]
        session.add(person)
        session.commit()
    assert "Neem Tower" not in client.get("/settings").text
    sign_in_as(client, PASSWORD)
    client.post(f"{PAGE}/1/site", data={"site_id": 1})
    client.post(f"{PAGE}/1/site", data={"site_id": 0})
    changes = client.get("/changes").text
    assert "Limited Meera Nair to Neem Tower" in changes and "Let Meera Nair open every site" in changes
    assert client.post(f"{PAGE}/1/site", data={"site_id": 99}).status_code == 422


def test_the_worker_line_keeps_to_the_site_too(client, give, second_site, db, call):
    begun = call("Ramesh Yadav")
    shares_a_phone = Worker(name="Dev", phone="+910000000001", site_id=second_site["site"], number=1002)
    db.add(shares_a_phone)
    db.flush()
    callers = ("1", str(shares_a_phone.id))
    db.commit()
    sign_in(client, "Meera Nair", give(site_id=second_site["site"]))
    assert client.post("/voice/calls", data={"caller": str(second_site["worker"])}).status_code == 200
    assert client.post("/voice/calls", data={"caller": "unknown"}).status_code == 200
    for caller in callers:
        assert client.post("/voice/calls", data={"caller": caller}).status_code == 404
    assert begun.send().status_code == 404


def test_only_the_manager_manages_logins(client, give):
    password = give()
    for sign in ({"password": PIN}, {"name": "Meera Nair", "password": password}):
        client.post("/logout")
        client.post("/login", data=sign)
        assert client.get(PAGE).status_code == 403
        for path in (PAGE, f"{PAGE}/1/password", f"{PAGE}/1/off", f"{PAGE}/1/site"):
            assert client.post(path, data={"name": "X"}).status_code == 403
        assert "Manage logins" not in client.get("/settings").text


@pytest.mark.parametrize("name, problem", [("", "Fill this in."), (" MEERA  nair", "already has a login"), ("x" * 61, "too long")])
def test_mistakes_are_explained(client, give, name, problem):
    give()
    page = client.post(PAGE, data={"name": name, "site_id": 0})
    assert page.status_code == 422 and problem in page.text
    assert client.post(PAGE, data={"name": "New", "site_id": 99}).status_code == 422
    assert client.post(f"{PAGE}/99/off").status_code == 404


def test_the_manager_can_have_a_name(client, db):
    client.post("/workers/1/payments", data={"amount": "5"})
    client.app.state.settings.manager_name = "Anita Rao"
    client.post("/workers/1/payments", data={"amount": "6"})
    assert [change.who for change in db.exec(select(Change).order_by(Change.id))] == ["Manager", "Anita Rao, manager"]


def test_an_older_database_gets_the_logins(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.db'}"
    with make_engine(url).begin() as connection:
        for line in (
            "DROP TABLE loginsession",
            "DROP TABLE supervisor",
            "DROP TABLE loginfailure",
            "CREATE TABLE loginsession (token_hash VARCHAR NOT NULL PRIMARY KEY, role VARCHAR NOT NULL, site_id INTEGER, expires_at FLOAT NOT NULL)",
            "CREATE TABLE loginfailure (id INTEGER NOT NULL PRIMARY KEY, at FLOAT NOT NULL)",
            "INSERT INTO loginsession VALUES ('x', 'supervisor', NULL, 9e9)",
            "INSERT INTO loginfailure VALUES (1, 5)",
        ):
            connection.execute(text(line))
    with Session(make_engine(url)) as session:
        assert session.get(LoginSession, "x").supervisor_id is None
        assert session.exec(select(LoginFailure)).one().name == ""
        assert session.exec(select(Supervisor)).all() == []


def test_every_decision_shows_the_name_of_the_person(client, give, db):
    db.add_all(
        [
            Report(draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000),
            Report(draft_id="b", topic="safety", worker_id=1, routed_to="manager", said="x", summary_en="Railing"),
            Review(draft_id="c", topic="safety", draft={"fields": {"summary_en": "Wire"}}, phone="1", source="phone"),
        ]
    )
    db.commit()
    client.app.state.settings.manager_name = "Anita Rao"
    client.post("/requests/1", data={"decision": "approved"})
    assert "Approved by Anita Rao, manager" in client.get("/requests?show=approved").text
    sign_in(client, "Meera Nair", give())
    client.post("/review/1", data={"decision": "refused"})
    assert "Refused by Meera Nair, supervisor" in client.get("/review?show=refused").text
    client.post("/issues/2", data={"status": "in_progress"})
    assert "Started by Meera Nair, supervisor" in client.get("/issues?show=in_progress").text
    client.post("/issues/2", data={"status": "closed"})
    assert "Closed by Meera Nair, supervisor" in client.get("/issues?show=closed").text
    client.post("/attendance/2", data={"half_days": "1", "overtime_minutes": "0"})
    assert "In the console, by Meera Nair, supervisor" in client.get("/attendance/2/edit").text


def test_decisions_from_before_names_stay_as_they_were(client, db):
    db.add(Report(draft_id="a", topic="material", worker_id=1, routed_to="manager", said="x", item="Sand", status="approved", decided_at=FRIDAY))
    db.add(Change(who="Supervisor", what="An old change"))
    db.commit()
    assert "Approved by" not in client.get("/requests?show=approved").text
    assert "Supervisor</span></td>" in client.get("/changes").text


def test_a_day_set_in_the_console_changes_only_after_a_check(client, call, db):
    client.post("/attendance/1", data={"half_days": "1", "overtime_minutes": "0"})
    assert db.exec(select(Attendance)).one().edited_by == "Manager"
    phone = call()
    phone.speak("आज पूरा दिन", FULL, topic="attendance")
    phone.yes()
    db.expire_all()
    row = db.exec(select(Attendance)).one()
    assert (row.half_days, row.edited_by) == (1, "Manager")
    [review] = db.exec(select(Review)).all()
    client.post(f"/review/{review.id}", data={"decision": "approved"})
    db.expire_all()
    row = db.exec(select(Attendance)).one()
    assert (row.half_days, row.edited_by) == (2, "")


def change(client, old, new, again=None):
    return client.post("/settings/password", data={"old": old, "new": new, "again": new if again is None else again})


def test_a_supervisor_changes_their_own_password(client, give, db):
    given, mine = give(), "my own long password"
    here = client
    sign_in(here, "Meera Nair", given)
    assert "Change password" in here.get("/settings").text
    elsewhere = TestClient(client.app)
    sign_in(elsewhere, "Meera Nair", given)
    assert change(here, given, mine).status_code == 200
    assert here.get("/settings/password").status_code == 200
    assert elsewhere.get("/", follow_redirects=False).headers["location"] == "/login"
    assert sign_in(elsewhere, "Meera Nair", given) == 401
    assert sign_in(elsewhere, "Meera Nair", mine) == 303
    change_noted = db.exec(select(Change).order_by(Change.id.desc())).first()
    assert (change_noted.who, change_noted.what) == ("Meera Nair, supervisor", "Changed their own password")


@pytest.mark.parametrize(
    ("old", "new", "again", "problem"),
    [
        ("wrong", "my own long password", None, "That is not your password now."),
        ("", "too short", None, "Use at least 12 characters."),
        ("", "my own long password", "another long password", "This is not the same"),
    ],
)
def test_a_password_that_cannot_be_used_is_explained(client, give, old, new, again, problem):
    given = give()
    sign_in(client, "Meera Nair", given)
    page = change(client, old or given, new, again)
    assert page.status_code == 422 and problem in page.text and new not in page.text
    assert sign_in(client, "Meera Nair", given) == 303


def test_the_password_now_cannot_be_guessed_there(client, give):
    given = give()
    sign_in(client, "Meera Nair", given)
    for _ in range(10):
        change(client, "wrong", "my own long password")
    assert change(client, given, "my own long password").status_code == 429


@pytest.mark.parametrize("password", [PASSWORD, PIN])
def test_the_manager_and_a_guest_have_no_password_here(client, password):
    sign_in_as(client, password)
    assert "Change password" not in client.get("/settings").text
    assert client.get("/settings/password").status_code == 403 == change(client, password, "x" * 12).status_code
