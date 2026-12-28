import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.auth import COOKIE
from app.config import Settings
from app.deps import site_now
from app.main import create_app
from app.models import LoginSession
from tests.conftest import FRIDAY, PASSWORD, PIN, SUPERVISOR, sign_in_as


def login(visitor, password):
    return visitor.post("/login", data={"password": password}, follow_redirects=False)


@pytest.mark.parametrize("path", ["/", "/board", "/voice"])
def test_pages_need_a_login(visitor, path):
    response = visitor.get(path, follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (303, "/login")


def test_calls_need_a_login(visitor):
    response = visitor.post("/voice/calls", data={"caller": "1"}, headers={"HX-Request": "true"})
    assert (response.status_code, response.headers["HX-Redirect"]) == (401, "/login")


@pytest.mark.parametrize("password", [PASSWORD, SUPERVISOR, PIN])
def test_password_and_pin_open_the_console(visitor, password):
    response = sign_in_as(visitor, password)
    cookie = response.headers["set-cookie"]
    assert response.status_code == 303
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Today on site" in visitor.get("/").text


def test_cookie_is_secure_over_https(engine, sarvam, visitor):
    with TestClient(visitor.app, base_url="https://testserver") as secure:
        assert "Secure" in login(secure, PASSWORD).headers["set-cookie"]


@pytest.mark.parametrize("password", ["", "wrong", PASSWORD + " "])
def test_wrong_password_is_refused(visitor, password):
    response = login(visitor, password)
    assert response.status_code == 401 and "is not right" in response.text
    assert COOKIE not in visitor.cookies


def test_too_many_wrong_tries_lock_the_login_for_a_while(visitor):
    for _ in range(10):
        login(visitor, "wrong")
    assert login(visitor, PASSWORD).status_code == 429
    visitor.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(minutes=11)
    assert login(visitor, PASSWORD).status_code == 303


def test_sessions_expire(client):
    assert client.get("/", follow_redirects=False).status_code == 200
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(hours=12)
    assert client.get("/", follow_redirects=False).status_code == 303


def test_signing_out_ends_the_session_on_the_server(client, db):
    token = client.cookies[COOKIE]
    client.post("/logout")
    client.cookies.set(COOKIE, token)
    assert client.get("/", follow_redirects=False).status_code == 303
    assert db.exec(select(LoginSession)).all() == []


def test_only_a_hash_of_the_session_is_stored(client, db):
    [saved] = db.exec(select(LoginSession)).all()
    assert client.cookies[COOKIE] not in saved.model_dump_json()


@pytest.mark.parametrize("settings", [{}, {"console_password": "short", "guest_pin": "123"}])
def test_short_or_empty_passwords_open_nothing(engine, sarvam, settings):
    app = create_app(Settings(_env_file=None, morning_summary="off", **settings), engine=engine, sarvam=sarvam)
    with TestClient(app) as visitor:
        assert "Set CONSOLE_PASSWORD" in visitor.get("/login").text
        for password in ["", *settings.values()]:
            assert login(visitor, password).status_code == 401


def test_missing_page_is_explained(client):
    page = client.get("/nothing", headers={"Accept": "text/html"})
    assert page.status_code == 404 and "Page not found" in page.text
    assert client.get("/nothing").json() == {"detail": "Not Found"}


@pytest.mark.parametrize(
    "path, advice",
    [
        ("/workers?show=gone", "Something in the link or the form is not right."),
        ("/workers/abc", "Something in the link or the form is not right."),
        ("/wages?month=x", "Write the month as year and month"),
    ],
)
def test_a_wrong_link_is_explained_in_words(client, path, advice):
    page = client.get(path, headers={"Accept": "text/html"})
    assert page.status_code == 422 and "That did not work" in page.text and advice in page.text
    assert "detail" in client.get(path).json()


def test_supervisor_runs_the_site_but_not_the_money(visitor):
    sign_in_as(visitor, SUPERVISOR)
    marked = visitor.post("/attendance/1", data={"half_days": "2", "overtime_minutes": "0"})
    assert marked.status_code == 200 and "Kiran Rao, supervisor" in visitor.get("/changes").text
    for path in ("/plan", "/stock", "/reports/new", "/emergency"):
        assert visitor.get(path).status_code == 200
    for path in ("/workers", "/workers/1/payments", "/settings", "/requests/1", "/requests/1/paid"):
        response = visitor.post(path, data={"decision": "approved"})
        assert response.status_code == 403, path
    assert "Approve</button>" not in visitor.get("/requests").text
    assert "Edit</a>" not in visitor.get("/workers/1").text


def test_pages_cannot_be_framed_or_cached(client):
    headers = client.get("/").headers
    assert headers["X-Frame-Options"] == "DENY" and headers["Cache-Control"] == "no-store"
    assert "Cache-Control" not in client.get("/static/app.css").headers


def every_route(routes):
    for route in routes:
        if hasattr(route, "methods") and hasattr(route, "path"):
            yield from ((method, route.path) for method in route.methods)
        else:
            inner = getattr(route, "original_router", None) or getattr(route, "app", None)
            yield from every_route(getattr(inner, "routes", []))


def test_every_route_is_closed_to_strangers(visitor):
    checked = 0
    for method, path in every_route(visitor.app.routes):
        if path in ("/login", "/logout", "/language", "/demo", "/health", "/feedback/{code}", "/reviews/{code}"):
            continue
        url = re.sub(r"{[^}]+}", "1", path)
        response = visitor.request(method, url, follow_redirects=False)
        checked += 1
        if path.startswith(("/tools", "/hooks")):
            # A result of our own call is checked by its proof, so an empty one is only misread.
            assert response.status_code == (422 if path in ("/hooks/alert-call", "/hooks/call-back") else 401), (method, path)
        elif path == "/cowork/mcp":
            assert response.status_code == 404, (method, path)
        elif path.startswith("/api/"):
            is_open = path in ("/api/about", "/api/worker-session", "/api/session") and method != "DELETE" and (method, path) != ("GET", "/api/session")
            assert response.status_code == (({"GET": 200}.get(method, 422)) if is_open else 401), (method, path)
        else:
            assert response.headers.get("location") == "/login", (method, path)
    assert checked > 50
    assert visitor.get("/openapi.json").status_code == 404


def test_the_guide_names_every_page_that_is_open():
    guide = (Path(__file__).parents[1] / "docs" / "privacy-and-security.md").read_text("utf-8")
    [told] = [line for line in guide.splitlines() if "Every page needs a sign in" in line]
    for page in ("Four things are open", "`/health`", "`/api/about`", "The feedback page", "The page of buyers' reviews"):
        assert page in told


def test_a_guest_cannot_speak_as_a_worker(client, call):
    phone = call()
    client.post("/login", data={"password": PIN})
    assert "Guests can only look" in client.get("/voice").text
    assert client.post("/voice/calls", data={"caller": "1"}).status_code == 403
    assert phone.send().status_code == 403


def test_pages_only_run_our_own_scripts(client):
    page = client.get("/attendance")
    assert "default-src 'self'" in page.headers["Content-Security-Policy"]
    assert "script-src" not in page.headers["Content-Security-Policy"]
    assert not re.search(r"<script>|\son[a-z]+=", page.text)


def test_the_error_page_works_even_after_a_failed_save(client, monkeypatch):
    def fail(session, *_more):
        session.commit()
        raise RuntimeError

    monkeypatch.setattr("app.settings_page.note", fail)
    quiet = TestClient(client.app, raise_server_exceptions=False, cookies=client.cookies)
    page = quiet.post("/settings", data={"name": "New", "pay_day": "7"}, headers={"accept": "text/html"})
    assert page.status_code == 500 and "Something went wrong" in page.text
