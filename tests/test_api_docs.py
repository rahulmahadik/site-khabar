"""The API pages: every public endpoint is described, and nothing else is."""

import json
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from sqlmodel import SQLModel

from app import api_docs, hooks, manager_app, phone_app, tools
from app.agent_input import understand
from app.main import ROUTED
from tests.conftest import BEARER, SECRET

ELSEWHERE = ["/docs", "/redoc", "/swagger"]
READS = {one["path"]: one for one in api_docs.ENDPOINTS}


def test_every_endpoint_of_the_phone_line_is_described():
    machine = {route.path for part in (tools.router, hooks.router, hooks.results) for route in part.routes}
    assert set(READS) == machine | {"/health"}


def test_no_other_endpoint_answers_without_a_page():
    """A new endpoint that is not a page of the console has to be described too."""
    open_to_machines = {
        route.path for module in ROUTED for route in module.router.routes
        if isinstance(route, APIRoute) and route.path.startswith(("/tools", "/hooks", "/health", "/api/"))
    }
    # What only the app asks for is no offer to other programs.
    of_the_app = {route.path for part in (phone_app.router, manager_app.router, manager_app.opening) for route in part.routes}
    assert all(path.startswith("/api/") for path in of_the_app)
    assert open_to_machines - of_the_app <= set(READS)


@pytest.mark.parametrize("one", api_docs.ENDPOINTS, ids=lambda one: one["path"])
def test_every_endpoint_has_a_name_an_example_and_its_errors(one):
    assert one["name"] and one["does"].endswith(".") and one["gives"]
    assert all(field["means"] for field in one["fields"])
    if one["path"] != "/health":
        assert set(one["example"]) <= {field["name"] for field in one["fields"]} and "401" in one["errors"]


@pytest.mark.parametrize("path", [path for path in READS if path.startswith("/tools/")])
def test_every_example_of_a_tool_is_understood(client, path, sarvam):
    sarvam.script = {"attendance": 0.95}
    sarvam.records = [{"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}]
    given = READS[path]["example"]
    assert not tools_shape(path, given).unclear
    response = client.post(path, json=given, headers=BEARER)
    if path in ("/tools/alert-answer", "/tools/call-back-answer"):
        assert response.status_code == 404 and response.json()["detail"].startswith("No such")
        return
    assert response.status_code == 200
    assert set(response.json()) == set(READS[path]["gives"])
    if "status" in response.json():
        assert response.json()["status"] in api_docs.WORDS["statuses"]
    if path in ("/tools/identity", "/tools/message"):
        # The guide shows what the app really answers.
        gives = READS[path]["gives"]
        assert response.json()["status"] == gives["status"] and response.json()["say"].startswith(gives["say"])


def tools_shape(path, given):
    return understand(api_docs.shape_of(path), given)


@pytest.mark.parametrize("path", ["/hooks/call-end", "/hooks/alert-call"])
def test_every_example_of_a_result_is_understood(path):
    api_docs.shape_of(path).model_validate(READS[path]["example"])


def test_the_guide_says_the_same():
    assert api_docs.GUIDE.read_text("utf-8") == api_docs.guide(), "Run: uv run python -m app.api_docs"


def test_every_table_is_in_the_guide():
    guide = Path("docs/api-and-data.md").read_text("utf-8")
    assert [name for name in SQLModel.metadata.tables if f"`{name}`" not in guide] == []


def test_the_schema_has_no_console_page_and_no_secret(client):
    schema = client.get("/api-docs/openapi.json")
    assert set(schema.json()["paths"]) == set(READS)
    assert SECRET not in schema.text and "whsec" not in schema.text


@pytest.mark.parametrize("path", ["/api-docs", "/api-docs/openapi.json", *ELSEWHERE])
def test_the_api_pages_need_a_login(visitor, path):
    asked = visitor.get(path, follow_redirects=False)
    assert asked.status_code == 303 and asked.headers["location"] == "/login"


@pytest.mark.parametrize("path", ELSEWHERE)
def test_who_looks_for_the_api_elsewhere_is_led_to_our_page(client, path):
    asked = client.get(path)
    assert asked.url.path == "/api-docs" and "openapi.json" in asked.text and "swagger" not in asked.text.lower()


def test_the_built_in_pages_stay_off(client):
    assert client.get("/openapi.json").status_code == 404
    assert client.app.docs_url is None or client.app.openapi_url is None


def test_only_the_check_can_be_tried_and_only_in_the_demo(client):
    assert "Try it" not in client.get("/api-docs").text
    client.app.state.demo = True
    page = client.get("/api-docs").text
    assert page.count("Try it") == 1 and 'hx-get="/health"' in page


def test_examples_hold_no_real_number():
    phones = [given[key] for one in api_docs.ENDPOINTS for given in [one["example"] or {}] for key in ("phone", "user_phone_number") if key in given]
    assert phones and all(phone.startswith("+9100000000") for phone in phones), json.dumps(phones)
