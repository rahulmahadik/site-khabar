import json
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlmodel import select

from app import cowork
from app.languages import ENGLISH
from app.models import Alert, Change, Enquiry, Partner, Report, StockItem, Supplier, SupplierCall, SupplyAsk, Translation, Worker
from tests.conftest import FRIDAY, SECRET

KEY = "cowork-key-for-the-tests-" + "x" * 20
PATH = "/cowork/mcp"


def message(method="tools/list", number=1, **params):
    return {"jsonrpc": "2.0", "id": number, "method": method, "params": params}


@pytest.fixture
def ask(client):
    client.app.state.settings.cowork_key = SecretStr(KEY)

    def send(content=None, key=KEY, **more):
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        return client.post(PATH, json=message() if content is None else content, headers=headers, **more)

    return send


@pytest.fixture
def told(ask):
    def use(tool):
        result = ask(message("tools/call", name=tool, arguments={})).json()["result"]
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
        return next(iter(result["structuredContent"]["sites"].values()))

    return use


def ramesh(db):
    return db.exec(select(Worker).where(Worker.name == "Ramesh Yadav")).one()


def report(worker, **fields):
    return Report(draft_id=str(fields), worker_id=worker.id, routed_to="manager", said="x", created_at=FRIDAY, **fields)


# Who may ask


@pytest.mark.parametrize("own", ["", "short-key", "x" * 31])
def test_without_a_long_key_it_is_off(ask, client, own):
    client.app.state.settings.cowork_key = SecretStr(own)
    assert ask(key=own or "anything").status_code == 404


def test_the_key_of_the_phone_line_does_not_open_it(ask, client):
    long_secret = SECRET * 5
    client.app.state.settings.agent_secret = SecretStr(long_secret)
    client.app.state.settings.cowork_key = SecretStr(long_secret)
    assert ask(key=long_secret).status_code == 404


@pytest.mark.parametrize("key", ["", "wrong", KEY + "x", KEY[:-1], SECRET])
def test_no_key_or_a_wrong_one(ask, db, key):
    answer = ask(message("tools/call", name="today_on_site"), key=key)
    assert (answer.status_code, answer.headers["www-authenticate"]) == (401, "Bearer")
    assert not db.exec(select(Change).where(Change.who == cowork.WHO)).all()


def test_a_manager_who_is_signed_in_still_needs_the_key(ask):
    assert ask(key="").status_code == 401


def test_too_many_wrong_keys(ask):
    assert [ask(key="wrong").status_code for _ in range(11)] == [401] * 10 + [429]
    assert ask().status_code == 200


def test_too_many_questions(ask):
    answers = [ask(message("ping")) for _ in range(31)]
    assert [one.status_code for one in answers] == [200] * 30 + [429]
    assert answers[-1].headers["retry-after"] == "60"


# The protocol


def test_it_says_hello(ask):
    result = ask(message("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={})).json()["result"]
    assert (result["protocolVersion"], result["serverInfo"]["name"]) == ("2025-06-18", "site-khabar")
    assert ask(message("initialize", protocolVersion="1999-01-01")).json()["result"]["protocolVersion"] == cowork.VERSIONS[0]


def test_a_notice_gets_no_answer(ask):
    answer = ask({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert (answer.status_code, answer.content) == (202, b"")


def test_every_tool_only_reads(ask):
    tools = ask().json()["result"]["tools"]
    assert [tool["name"] for tool in tools] == ["today_on_site", "open_requests", "open_dangers", "stock_and_suppliers", "sales_enquiries"]
    assert all(tool["annotations"]["readOnlyHint"] and tool["description"] for tool in tools)


@pytest.mark.parametrize(
    ("sent", "status", "code"),
    [
        ([message()], 400, -32600), ("hello", 400, -32600), ({"id": 1, "method": "ping"}, 400, -32600),
        (message("resources/list"), 200, -32601), (message("tools/call", name="pay_wages"), 200, -32602), (message("tools/call", name=["x"]), 200, -32602),
    ],
)
def test_what_it_does_not_know(ask, sent, status, code):
    answer = ask(sent)
    assert (answer.status_code, answer.json()["error"]["code"]) == (status, code)


def test_it_is_not_json(client, ask):
    answer = client.post(PATH, content=b"{", headers={"Authorization": f"Bearer {KEY}"})
    assert answer.status_code == 400


def test_only_a_post(client, ask):
    for method in ("GET", "DELETE"):
        assert client.request(method, PATH, headers={"Authorization": f"Bearer {KEY}"}).status_code == 405


# What it tells


def test_today(told):
    today = told("today_on_site")
    assert today["day"] == "25 Dec 2026"
    assert today["came_today"].startswith("0 people have attendance today")
    assert int(today["not_told_yet"].split()[0]) > 0 and "0 dangers are open" in today["waiting"] and today["plan"].startswith("Today's plan has 8 lines. Done: 0.")


def test_requests_have_no_sum_and_no_name(told, db):
    worker = ramesh(db)
    db.add(report(worker, topic="material", item="Cement for Ramesh", quantity="20 bags"))
    db.add(report(worker, topic="advance", amount_paise=250_000))
    db.add(report(worker, topic="material", item="Sand", quantity="1 truck", status="approved"))
    db.commit()
    found = told("open_requests")
    assert (found["how_many"], found["by_kind"]) == (2, "1 Material, 1 Advance")
    first, second = found["requests"]
    assert "20 bags" in first["what"] and "(name left out)" in first["what"] and first["from_a"] == worker.trade
    assert (second["kind"], second["what"]) == ("Advance", "The console has the details")
    assert "2,500" not in str(found) and "Ramesh" not in str(found)


def test_dangers_are_in_english_and_without_private_words(told, db):
    worker = ramesh(db)
    said, words = "रमेश गिर गया", "Ramesh fell, his ID is 4821, call +91 00000 00001"
    db.add(Alert(turn_id="a", worker_id=worker.id, phone=worker.phone, said=said, hurt=True, created_at=FRIDAY - timedelta(days=1)))
    db.add(Alert(turn_id="b", worker_id=worker.id, phone=worker.phone, said="आग", created_at=FRIDAY))
    db.add(Alert(turn_id="c", worker_id=worker.id, phone=worker.phone, said="पुराना", created_at=FRIDAY, handled_at=FRIDAY))
    db.add(Translation(said=said, language=ENGLISH, text=words))
    db.commit()
    found = told("open_dangers")
    assert found["how_many"] == 2
    fell, fire = found["dangers"]
    assert fell["someone_hurt"] and fell["told"].endswith("yesterday") and fell["what"].startswith("(name left out) fell")
    assert fire["what"].startswith("Not translated yet")
    for private in ("Ramesh", "4821", "00001", worker.phone, said):
        assert private not in str(found)


def test_stock_and_offers(told, db):
    db.add(StockItem(site_id=1, name="Binding wire", unit="kg", low_at=5000))
    asked = report(ramesh(db), topic="material", item="Cement", quantity="20 bags")
    shop = Supplier(site_id=1, name="Sample Traders", phone="+910000000099")
    db.add(asked)
    db.add(shop)
    db.flush()
    ask = SupplyAsk(site_id=1, report_id=asked.id, item="Cement", quantity="20 bags", asked_by="Manager")
    db.add(ask)
    db.flush()
    heard = {"stock": {"is": "yes"}, "price": {"paise": 40_000, "for": "one"}, "charge": {"paise": 50_000}}
    db.add(SupplierCall(site_id=1, ask_id=ask.id, supplier_id=shop.id, language="hi-IN", what="सीमेंट", status="answered", heard=heard, talk=[{"said": "secret words"}]))
    db.commit()
    found = told("stock_and_suppliers")
    assert any(one["name"] == "Binding wire" and one["low"] for one in found["stock"])
    offer = found["asked_suppliers"][0]["offers"][0]
    assert (offer["supplier"], offer["answer"], offer["together"]) == ("Sample Traders", "Answered", "₹8,500")
    assert shop.phone not in str(found) and "secret words" not in str(found)


def test_sales_without_the_buyers(told, db):
    db.add(Partner(site_id=1, name="Example Homes", phone="+910000100110", language="hi-IN", commission=200))
    db.flush()
    given = {"site_id": 1, "phone": "+910000100297", "language": "hi-IN", "name": "Meena Rao", "partner_id": 1, "area": "Secret Lane", "bedrooms": 2}
    db.add(Enquiry(**given, status="visit", visit_on=FRIDAY.date(), visit_at=690, questions=["secret words"]))
    db.commit()
    found = told("sales_enquiries")
    assert found["since_the_beginning"]["Site visit booked"] == found["visits_booked_for_the_next_7_days"] == 1 and found["partners"][0] | {"visits": 0} == {"buyers": 1, "visits": 0, "bookings": 0, "name": "Example Homes"}
    assert found["booked_visits"][0] == {"day": "25 Dec", "time": "11:30", "flat": "2 BHK", "day_is_over": False}
    for private in ("Meena", "0000100", "Secret", "secret"):
        assert private not in str(found)


def test_no_name_phone_or_wage_of_anyone(ask, db):
    workers = db.exec(select(Worker)).all()
    for tool in cowork.TOOLS:
        words = ask(message("tools/call", name=tool)).text
        for worker in workers:
            assert worker.name not in words and worker.phone not in words
        assert "wage" not in words.lower()


def test_each_question_leaves_a_line(told, client, db):
    told("today_on_site")
    told("open_dangers")
    assert [one.what for one in db.exec(select(Change).where(Change.who == cowork.WHO))] == ["Looked at: today on site", "Looked at: open dangers"]
    assert "Looked at: open dangers" in client.get("/changes").text


def test_the_files_name_the_same_tools_and_path():
    folder = Path(__file__).resolve().parent.parent / "docs" / "cowork"
    connector = json.loads((folder / "connector.json").read_text("utf-8"))
    assert connector["tools"] == list(cowork.TOOLS) and connector["url"].endswith(PATH)
    assert (folder / "instructions.md").read_text("utf-8").startswith("You are Site Khabar Helper")


def test_a_question_about_overtime_leads_to_attendance():
    told = (Path(__file__).resolve().parent.parent / "docs/cowork/instructions.md").read_text("utf-8")
    assert [line.rpartition(": ")[2] for line in told.splitlines() if "overtime" in line] == ["/attendance"]
