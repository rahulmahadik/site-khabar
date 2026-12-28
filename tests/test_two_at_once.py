"""Two people, or two tabs of one person, act at the same moment. What the second one does is run while a model is still
thinking for the first one."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic

import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import select

from app import stock
from app.models import (
    Answer,
    Attendance,
    GearIssue,
    Payment,
    PlanLine,
    Report,
    Review,
    SupplierCall,
    SupplyAsk,
    Translation,
    Visit,
    Worker,
)
from tests.conftest import FRIDAY
from tests.test_corrections import save
from tests.test_stock import CEMENT, LINES, challan, left  # noqa: F401
from tests.test_suppliers import FULL as OFFER
from tests.test_suppliers import add, ask, demo, need, order_call, play, three  # noqa: F401
from tests.test_worker_line import ADVANCE
from tests.test_workers import NEW, find

MORE = {**ADVANCE, "amount_rupees": 20000}
NOT_OPEN = "The worker has just changed this request"


def rows(db, table):
    db.expire_all()
    return db.exec(select(table).order_by(table.id)).all()


def shown(page: str) -> str:
    return re.search(r'name="shown" value="([^"]+)"', page)[1]


@pytest.fixture
def meanwhile(monkeypatch, sarvam):
    def set_up(step, action):
        real, done = getattr(sarvam, step), []

        def slow(*given, **more):
            if not done:
                done.append(True)
                action()
            return real(*given, **more)

        monkeypatch.setattr(sarvam, step, slow)
        return done

    return set_up


def test_a_yes_counts_only_for_the_sum_that_was_on_the_screen(client, call, db):
    save(call(), ADVANCE, "advance")
    page = client.get("/requests").text
    save(call(), MORE, "advance")
    refused = client.post("/requests/1", data={"decision": "approved", "shown": shown(page)}, headers={"accept": "text/html"})
    assert refused.status_code == 409 and NOT_OPEN in refused.text
    assert client.post("/answers/report/1", data={"decision": "approved", "shown": shown(page)}).status_code == 409
    assert client.post("/api/requests/1", json={"decision": "approved", "shown": shown(page)}).status_code == 409
    assert rows(db, Report)[0].status == "open"
    client.post("/requests/1", data={"decision": "approved", "shown": shown(client.get("/requests").text)})
    assert (rows(db, Report)[0].status, rows(db, Report)[0].amount_paise) == ("approved", 2_000_000)


def test_new_words_during_the_translation_of_an_answer_are_not_approved(client, call, db, meanwhile):
    save(call(), ADVANCE, "advance")

    def change():
        report = db.get(Report, 1)
        report.amount_paise, report.draft_id = 2_000_000, "changed"
        db.add(report)
        db.commit()

    done = meanwhile("translate", change)
    answer = client.post("/answers/report/1", data={"decision": "approved", "words": "Come at five", "shown": shown(client.get("/answers/report/1").text)})
    assert done and answer.status_code == 409 and rows(db, Report)[0].status == "open" and rows(db, Answer) == []


def test_only_the_sum_that_was_shown_is_paid(client, call, db):
    save(call(), ADVANCE, "advance")
    client.post("/requests/1", data={"decision": "approved"})
    page = client.get("/requests?show=approved").text
    save(call(), MORE, "advance")
    client.post(f"/review/{rows(db, Review)[0].id}", data={"decision": "approved"})
    assert client.post("/requests/1/paid", data={"shown": shown(page)}).status_code == 409 and rows(db, Payment) == []
    client.post("/requests/1/paid", data={"shown": shown(client.get("/requests?show=approved").text)})
    assert [payment.amount_paise for payment in rows(db, Payment)] == [2_000_000]


def test_a_delivery_open_in_two_tabs_is_added_once(client, db, challan, meanwhile):  # noqa: F811
    client.post("/stock/items", data=CEMENT)
    path = challan()

    def other_tab():
        client.get(path)
        client.post(path, data=LINES)

    done = meanwhile("challan_result", other_tab)
    client.get(path)
    client.post(path, data=LINES)
    assert done and left(db, "Cement") == 50_000


def test_two_people_cannot_take_more_than_there_is(client, db, monkeypatch):
    client.post("/stock/items", data=CEMENT)
    client.post("/stock/items/1", data={"kind": "received", "quantity": "10"})
    both, real = Barrier(2), stock.check

    def together(*given):
        both.wait(2)
        return real(*given)

    monkeypatch.setattr(stock, "check", together)
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(lambda _: client.post("/stock/items/1", data={"kind": "used", "quantity": "10"}, follow_redirects=False).status_code, range(2)))
    assert codes == [303, 422] and left(db, "Cement") == 0


@pytest.mark.parametrize("how", ["refused", "changed"])
def test_a_request_that_was_settled_during_the_order_call_is_not_ordered(demo, need, play, order_call, db, how):  # noqa: F811
    order = order_call()
    if how == "refused":
        demo.post(f"/requests/{need.id}", data={"decision": "refused"})
    else:
        report = db.get(Report, need.id)
        report.quantity, report.item_count = "5 bags", 5
        db.add(report)
        db.commit()
    play("हाँ", call_id=order)
    [report], [asked] = rows(db, Report), rows(db, SupplyAsk)
    assert (asked.state, report.status) == ("closed", "refused" if how == "refused" else "open")
    assert not any("order" in answer.words for answer in rows(db, Answer))
    assert demo.get(f"/suppliers/ask/{need.id}").status_code == 200


def test_a_double_press_asks_the_suppliers_once(demo, need, three, db, meanwhile):  # noqa: F811
    form = {"supplier": [one.id for one in three]}
    done = meanwhile("translate", lambda: demo.post(f"/suppliers/ask/{need.id}", data=form))
    demo.post(f"/suppliers/ask/{need.id}", data=form)
    assert done and len(rows(db, SupplyAsk)) == 1


def test_a_yes_with_an_order_behind_it_is_not_taken_back(demo, need, play, order_call, db):  # noqa: F811
    play("है, पूरे का 20000, कल, गाड़ी फ्री", **OFFER)
    call = play("हाँ")
    demo.post(f"/requests/{need.id}", data={"decision": "approved"})
    demo.post(f"/suppliers/asks/{call.ask_id}/order", data={"call_id": call.id})
    order = rows(db, SupplierCall)[-1]
    play(act="pick_up", call_id=order.id)
    assert play("हाँ", call_id=order.id).status == "ordered"
    assert demo.post("/undo").status_code == 409
    assert rows(db, Report)[0].status == "approved" and len(rows(db, Answer)) == 1


def test_the_first_daily_wage_also_prices_a_day_with_overtime(client, db):
    client.post("/workers", data=NEW | {"daily_wage": "0", "overtime_hour": "100"})
    asha = find(db, "Asha")
    client.post(f"/attendance/{asha.id}", data={"half_days": "2", "overtime_minutes": "60"})
    for wage, earned in (("700", 80_000), ("900", 80_000)):
        client.post(f"/workers/{asha.id}", data=NEW | {"phone": "", "daily_wage": wage, "overtime_hour": "100"})
        assert [row.earned_paise for row in rows(db, Attendance) if row.worker_id == asha.id] == [earned]


def planned(db, day="2026-12-28"):
    return {line.worker_id: line for line in rows(db, PlanLine) if str(line.day) == day}


def test_two_people_save_the_plan_at_once(client, db, meanwhile):
    done = meanwhile("translate", lambda: client.post("/plan?day=2026-12-28", data={"work-1": "Paint", "work-3": "Dig"}))
    answer = client.post("/plan?day=2026-12-28", data={"work-1": "Plaster", "work-2": "Carry bricks"}, follow_redirects=False)
    assert done and answer.status_code == 303
    assert {who: line.text for who, line in planned(db).items()} == {1: "Plaster", 2: "Carry bricks", 3: "Dig"}


def test_a_new_task_is_not_done_because_the_old_one_was(client, db, meanwhile):
    client.post("/plan?day=2026-12-28", data={"work-1": "Plaster"})
    line = planned(db)[1]
    done = meanwhile("translate", lambda: client.post(f"/plan/{line.id}/done", data={"done": "true"}))
    client.post("/plan?day=2026-12-28", data={"work-1": "Paint"})
    assert done and (planned(db)[1].text, planned(db)[1].done_at) == ("Paint", None)


def test_a_double_yes_to_the_tasks_saves_them_once(client, db, meanwhile):
    form = {"day": "2026-12-28", "pending": json.dumps([{"worker": 1, "said": "प्लास्टर", "english": "Plaster", "old": ""}])}
    done = meanwhile("translate", lambda: client.post("/work-round", data=form))
    answer = client.post("/work-round", data=form, follow_redirects=False)
    assert done and answer.status_code == 303 and planned(db)[1].text == "Plaster"


def test_a_task_that_somebody_else_has_changed_is_not_overwritten(client, db, meanwhile):
    form = {"day": "2026-12-28", "pending": json.dumps([{"worker": 1, "said": "प्लास्टर", "english": "Plaster", "old": ""}])}
    done = meanwhile("translate", lambda: client.post("/plan?day=2026-12-28", data={"work-1": "Paint"}))
    assert client.post("/work-round", data=form).status_code == 409
    assert done and planned(db)[1].text == "Paint"


def test_one_request_for_a_helmet_gives_one_helmet(client, db):
    db.add(Report(draft_id="r", worker_id=1, topic="tools", item="Helmet", item_count=1, routed_to="manager", said="x", compared=True, created_at=FRIDAY))
    db.commit()
    before = len(rows(db, GearIssue))
    form = {"worker_id": "1", "item": "Helmet", "count": "1", "report_id": "1"}
    assert [client.post("/gear", data=form, follow_redirects=False).status_code for _ in range(2)] == [303, 409]
    assert len(rows(db, GearIssue)) - before == 1


def earned(db, who):
    return [row.earned_paise for row in rows(db, Attendance) if row.worker_id == who]


@pytest.mark.parametrize("rate", ["120", "0"])
def test_priced_overtime_stays(client, db, rate):
    client.post("/workers", data=NEW | {"daily_wage": "0", "overtime_hour": "100"})
    asha = find(db, "Asha")
    client.post(f"/attendance/{asha.id}", data={"half_days": "2", "overtime_minutes": "60"})
    assert earned(db, asha.id) == [10_000]
    client.post(f"/workers/{asha.id}", data=NEW | {"phone": "", "daily_wage": "0", "overtime_hour": rate})
    assert earned(db, asha.id) == [10_000]


def test_first_daily_wage_counts_also_after_a_new_overtime_rate(client, db):
    client.post("/workers", data=NEW | {"daily_wage": "0", "overtime_hour": "100"})
    asha = find(db, "Asha")
    client.post(f"/attendance/{asha.id}", data={"half_days": "2", "overtime_minutes": "60"})
    for wage, rate, paise in (("0", "120", 10_000), ("700", "120", 80_000), ("900", "150", 80_000), ("0", "150", 80_000), ("800", "150", 80_000)):
        client.post(f"/workers/{asha.id}", data=NEW | {"phone": "", "daily_wage": wage, "overtime_hour": rate})
        assert earned(db, asha.id) == [paise], (wage, rate)


@pytest.mark.parametrize(("paise", "alone", "then"), [(10_000, None, 80_000), (80_000, 10_000, 80_000)])
def test_day_of_an_older_version_is_priced_once(client, db, paise, alone, then):
    """It did not write down what was overtime alone, and it may have priced the day meanwhile."""
    client.post("/workers", data=NEW | {"daily_wage": "0", "overtime_hour": "100"})
    asha = find(db, "Asha")
    client.post(f"/attendance/{asha.id}", data={"half_days": "2", "overtime_minutes": "60"})
    [day] = [row for row in rows(db, Attendance) if row.worker_id == asha.id]
    day.earned_paise, day.overtime_alone_paise = paise, alone
    db.commit()
    for rate in ("110", "120"):
        client.post(f"/workers/{asha.id}", data=NEW | {"phone": "", "daily_wage": "0", "overtime_hour": rate})
        assert earned(db, asha.id) == [paise]
    for _ in range(2):
        client.post(f"/workers/{asha.id}", data=NEW | {"phone": "", "daily_wage": "700", "overtime_hour": "120"})
        assert earned(db, asha.id) == [then]


def test_overtime_part_stays_when_first_wage_comes_with_a_new_rate(client, db):
    client.post("/workers", data=NEW | {"daily_wage": "0", "overtime_hour": "100"})
    asha = find(db, "Asha")
    client.post(f"/attendance/{asha.id}", data={"half_days": "2", "overtime_minutes": "60"})
    client.post(f"/workers/{asha.id}", data=NEW | {"phone": "", "daily_wage": "700", "overtime_hour": "200"})
    assert earned(db, asha.id) == [80_000]


@pytest.mark.parametrize("where", ["/stock/items/1", "/stock/items"])
def test_lock_is_free_while_the_page_with_a_problem_is_translated(client, db, sarvam, monkeypatch, where):
    client.post("/stock/items", data=CEMENT)
    db.add(Visit(draft_id="v", site_id=1, name="Raju", name_en="Raju", about="delivery", said="ட்ரக் வந்தது", summary="ட்ரக் வந்தது", summary_en="", language="ta-IN", delivery_noted_at=FRIDAY, created_at=FRIDAY))
    db.commit()
    seen = []

    def slow(*given):
        start = monotonic()
        try:
            db.add(Worker(name="Other", phone="+910000000777", site_id=1))
            db.commit()
            seen.append("written")
        except OperationalError as error:
            db.rollback()
            seen.append(f"{error.orig} after {monotonic() - start:.1f}s")
        return "The truck came"

    monkeypatch.setattr(sarvam, "retell", slow)
    form = {"kind": "used", "quantity": "5"} if where.endswith("1") else CEMENT
    try:
        code = client.post(where, data=form).status_code
    except OperationalError as error:
        code = f"raised {error.orig}"
    kept = [one.text for one in db.exec(select(Translation).where(Translation.said == "ட்ரக் வந்தது"))]
    assert (code, seen, kept) == (422, ["written"], ["The truck came"])


def test_undo_of_a_refusal_after_an_order(demo, need, play, order_call, db):  # noqa: F811
    order = order_call()
    assert play("हाँ", call_id=order).status == "ordered"
    assert rows(db, Report)[0].status == "approved"
    demo.post(f"/answers/report/{need.id}", data={"decision": "refused", "words": ""})
    assert rows(db, Report)[0].status == "refused"
    answer = demo.post("/undo")
    assert (answer.status_code, rows(db, Report)[0].status) == (200, "approved")


def test_supplier_hears_what_is_asked(demo, need, three, db, meanwhile):  # noqa: F811
    def change():
        report = db.get(Report, need.id)
        report.quantity, report.spoken, report.draft_id = "90 bags", "सीमेंट, 90 बोरी", "new"
        db.add(report)
        db.commit()

    done = meanwhile("translate", change)
    demo.post(f"/suppliers/ask/{need.id}", data={"supplier": [one.id for one in three]})
    if not rows(db, SupplyAsk):
        return
    [asked] = rows(db, SupplyAsk)
    told = [call.what for call in rows(db, SupplierCall)]
    assert done and all(asked.quantity.split()[0] in one for one in told), (asked.quantity, told)
