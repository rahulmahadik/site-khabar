import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app.config import Settings
from app.main import create_app
from app.models import Call
from app.rules import normal_phone

BEARER = {"Authorization": "Bearer agent-test"}
RAMESH = "+910000000001"


@pytest.fixture
def tool(client):
    def use(path, /, phone=RAMESH, interaction="20261225/abc-10:00:00", **fields):
        body = {"interaction_id": interaction, "phone": phone, **fields}
        response = client.post(f"/tools/{path}", json=body, headers=BEARER)
        assert response.status_code == 200, response.text
        return response.json()

    return use


def rows(db, table):
    db.expire_all()
    return db.exec(select(table)).all()


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic x"}])
def test_tools_need_the_secret(client, headers):
    body = {"interaction_id": "1", "phone": RAMESH}
    assert client.post("/tools/caller", json=body, headers=headers).status_code == 401


def test_tools_stay_closed_when_no_secret_is_set(engine, sarvam):
    app = create_app(Settings(_env_file=None), engine=engine, sarvam=sarvam)
    with TestClient(app) as client:
        body = {"interaction_id": "1"}
        response = client.post("/tools/caller", json=body, headers={"Authorization": "Bearer "})
    assert response.status_code == 503


@pytest.mark.parametrize("phone", [RAMESH, "910000000001", "0000000001", "+91 00000-00001"])
def test_known_caller_is_found_by_number(tool, phone):
    found = tool("caller", phone=phone)
    assert (found["known"], found["verified"], found["name"]) == (True, True, "Ramesh Yadav")
    assert (found["site"], found["language_name"]) == ("Neem Tower", "Hindi")
    assert found["attendance_today"] is False
    assert not any("0000000001" in str(value) for value in found.values())


def test_unknown_caller_keeps_the_agents_language(tool):
    assert tool("caller", phone="+910000099999", language_name="Odia")["language"] == "od-IN"
    other = tool("caller", phone="+910000099999", language_name="Tamil", interaction="2")
    assert (other["known"], other["language"]) == (False, "hi-IN")


def test_repeated_lookup_makes_one_call(tool, db):
    assert tool("caller") == tool("caller")
    assert len(rows(db, Call)) == 1


def test_hidden_numbers_do_not_share_a_caller(tool, db):
    assert not tool("caller", phone="", interaction="1")["known"]
    assert not tool("caller", phone="anonymous", interaction="2")["known"]
    assert len({call.phone for call in rows(db, Call)}) == 2


@pytest.mark.parametrize(
    ("given", "expected"),
    [("00000000001", "+910000000001"), ("+14155550100", "+14155550100"), ("123", ""), ("", "")],
)
def test_normal_phone(given, expected):
    assert normal_phone(given) == expected
