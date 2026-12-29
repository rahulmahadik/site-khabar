"""The app on a phone: adding it, what a worker gets, what the manager gets, and who gets nothing."""

import re
from datetime import timedelta
from html import unescape
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
import segno
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import app_phones, app_words
from app.deps import site_now
from app.languages import LANGUAGES
from app.models import (
    Alert,
    Answer,
    AppPhone,
    Attendance,
    Call,
    Change,
    Emergency,
    EmergencyCall,
    LoginSession,
    Payment,
    Report,
    Review,
    Site,
    Turn,
    Worker,
)
from app.pins import set_pin
from app.topics import SITE_WORDS
from tests.conftest import FRIDAY, PASSWORD, PIN, SUPERVISOR, sign_in_as, without_chance
from tests.test_one_voice import AS_A_MAN
from tests.test_sites import MARK, other  # noqa: F401

FULL_DAY = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
YES = {"answer": {"yes": 0.97}}


@pytest.fixture
def scan(client, monkeypatch):
    """Presses Add phone and reads the link out of the picture."""
    drawn, real = [], segno.make
    monkeypatch.setattr("app.workers.segno.make", lambda link, **more: drawn.append(link) or real(link, **more))

    def press(worker_id=1):
        page = client.post(f"/workers/{worker_id}/phones")
        assert page.status_code == 200, page.text
        link = urlparse(drawn[-1])
        assert (link.scheme, link.netloc) == ("sitekhabar", "add")
        given = parse_qs(link.query)
        assert given["server"] == ["http://testserver"] and given["code"][0] not in unescape(page.text)
        return given["code"][0]

    return press


class App:
    def __init__(self, server, sarvam):
        self.http, self.sarvam = TestClient(server), sarvam

    def add(self, code, name="Pixel 8"):
        answer = self.http.post("/api/worker-session", json={"code": code, "phone": name})
        if answer.status_code == 200:
            self.http.headers["Authorization"] = f"Bearer {answer.json()['token']}"
        return answer

    def begin(self):
        answer = self.http.post("/api/calls")
        assert answer.status_code == 200, answer.text
        self.call = answer.json()["call_id"]
        return answer.json()

    def send(self, turn_id=None, **data):
        files = {} if data.get("answer") else {"audio": ("speech", b"sound", "audio/mp4")}
        return self.http.post(f"/api/calls/{self.call}/turns", data={"turn_id": turn_id or str(uuid4()), **data}, files=files)

    def say(self, said, *records, turn_id=None, waited=0, heard=None, **script):
        self.sarvam.script, self.sarvam.records = {"said": said, **script}, list(records)
        answer = self.send(turn_id, waited=waited, **({"heard": heard} if heard else {}))
        assert answer.status_code == 200, answer.text
        return answer.json()


@pytest.fixture
def app(client, sarvam):
    return App(client.app, sarvam)


@pytest.fixture
def ramesh(app, scan):
    assert app.add(scan()).status_code == 200
    return app


def test_a_code_adds_one_phone_and_only_once(client, app, scan, sarvam, db):
    code = scan()
    added = app.add(code)
    assert added.json()["me"] == {"name": "Ramesh Yadav", "number": 1001, "language": "hi-IN", "trade": added.json()["me"]["trade"], "pay_needs_pin": False}
    assert app.http.get("/api/me").json()["name"] == "Ramesh Yadav"
    again = App(client.app, sarvam)
    assert again.add(code).status_code == 401 and again.http.get("/api/me").status_code == 401
    [phone] = db.exec(select(AppPhone)).all()
    assert added.json()["token"] not in phone.model_dump_json() and code not in phone.model_dump_json()
    assert "A phone with the app was added for Ramesh Yadav, ID 1001" in [change.what for change in db.exec(select(Change))]
    assert "Pixel 8" in client.get("/workers/1").text


@pytest.mark.parametrize("code", ["", "wrong", " ", "' OR 1=1 --"])
def test_a_wrong_code_adds_nothing(app, scan, code):
    scan()
    assert app.add(code).status_code == 401


def test_a_used_phone_leaves_no_empty_code_behind(ramesh, client, sarvam, db):
    """The hash of a used code is emptied, and an empty code must not find it."""
    assert db.exec(select(AppPhone)).one().code_hash == ""
    assert App(client.app, sarvam).add("").status_code == 401


def test_a_code_ends_after_ten_minutes(client, app, scan):
    code = scan()
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + app_phones.CODE_LASTS
    assert app.add(code).status_code == 401


def test_a_new_code_ends_the_old_one(app, scan):
    old, new = scan(), scan()
    assert app.add(old).status_code == 401
    assert app.add(new).status_code == 200


def test_a_phone_that_is_switched_off_gets_nothing(client, ramesh, db):
    phone = db.exec(select(AppPhone)).one()
    assert client.post(f"/workers/2/phones/{phone.id}/off").status_code == 404
    assert ramesh.http.get("/api/me").status_code == 200
    page = client.post(f"/workers/1/phones/{phone.id}/off").text
    assert ">Off<" in page
    for method, path in (("GET", "/api/me"), ("GET", "/api/me/days"), ("POST", "/api/me/pay"), ("POST", "/api/calls")):
        assert ramesh.http.request(method, path, json={}).status_code == 401, path


def test_a_worker_can_take_the_phone_away_by_themselves(ramesh):
    assert ramesh.http.delete("/api/worker-session").status_code == 200
    assert ramesh.http.get("/api/me").status_code == 401


def test_whoever_left_the_site_has_no_phone_any_more(client, ramesh, db):
    client.post("/workers/1/left")
    assert ramesh.http.get("/api/me").status_code == 401
    client.post("/workers/1/left", data={"back": "true"})
    assert ramesh.http.get("/api/me").status_code == 401
    assert db.exec(select(AppPhone)).all() == []


def test_only_the_manager_adds_a_phone_and_only_for_an_approved_worker(client, db):
    db.add(Worker(id=90, name="New", phone="+15550100090", site_id=1))
    db.commit()
    assert client.post("/workers/90/phones").status_code == 409
    for password in (SUPERVISOR, PIN):
        sign_in_as(client, password)
        assert client.post("/workers/1/phones").status_code == 403
        assert "Add phone" not in client.get("/workers/1").text


def test_a_day_is_told_and_saved_with_a_press(ramesh, client, db):
    begun = ramesh.begin()
    assert "Ramesh Yadav" in begun["reply"] and begun["clips"] and begun["question"] == "" and not begun["ended"]
    noted = ramesh.say("आज पूरा दिन काम किया", FULL_DAY, attendance=0.95)
    assert [note["topic"] for note in noted["noted"]] == ["attendance"] and "पूरा दिन" in noted["noted"][0]["text"]
    assert db.exec(select(Attendance)).all() == []
    assert ramesh.say("बस, इतना ही")["question"] == "all"
    saved = ramesh.send(answer="yes", to="all").json()
    assert saved["ended"] and saved["saved"] and saved["noted"] == []
    [row] = db.exec(select(Attendance)).all()
    assert (row.worker_id, row.day, row.half_days, row.source) == (1, FRIDAY.date(), 2, "app")
    assert db.get(Call, ramesh.call).source == "app"
    assert "Ramesh Yadav" in client.get("/calls?show=app").text and "Ramesh Yadav" not in client.get("/calls?show=phone").text


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_buttons_answer_in_every_language(ramesh, db, language):
    db.get(Worker, 1).language = language
    db.commit()
    ramesh.begin()
    ramesh.say("x", FULL_DAY, attendance=0.95, language=language)
    assert ramesh.say(SITE_WORDS["all"][language][0], language=language)["question"] == "all"
    assert not ramesh.send(answer="no", to="all").json()["ended"]
    assert db.exec(select(Attendance)).all() == []
    ramesh.say(SITE_WORDS["all"][language][0], language=language)
    done = ramesh.send(answer="yes", to="all").json()
    assert done["ended"] and done["language"] == language
    assert len(db.exec(select(Attendance)).all()) == 1


def test_the_same_recording_sent_again_counts_once(ramesh, sarvam):
    ramesh.begin()
    turn = str(uuid4())
    first = ramesh.say("आज पूरा दिन काम किया", FULL_DAY, attendance=0.95, turn_id=turn)
    heard = sarvam.calls.count("transcribe")
    again = ramesh.send(turn).json()
    assert (again["reply"], again["noted"]) == (first["reply"], first["noted"]) and sarvam.calls.count("transcribe") == heard


def test_a_press_that_comes_late_never_answers_another_question(ramesh, db):
    ramesh.begin()
    ramesh.say("रेलिंग टूटी है", {"summary": "रेलिंग टूटी है", "summary_en": "The railing is broken"}, safety=0.95, danger=0.95)
    [alert] = db.exec(select(Alert)).all()
    assert alert.state == "asking"
    assert ramesh.send(answer="yes", to="all").status_code == 409
    db.refresh(alert)
    assert alert.state == "asking"
    turn = str(uuid4())
    sent = ramesh.send(turn, answer="yes", to="danger")
    assert sent.status_code == 200 and sent.json()["question"] != "danger"
    db.refresh(alert)
    assert alert.state == "live"
    assert ramesh.send(turn, answer="yes", to="danger").json()["reply"] == sent.json()["reply"]


def test_a_yes_from_before_the_question_saves_nothing(ramesh, db):
    """The words and the yes were both said offline, when the worker had heard only the greeting."""
    greeting = ramesh.begin()["line"]
    ramesh.say("आज पूरा दिन काम किया", FULL_DAY, attendance=0.95, heard=greeting)
    asked = ramesh.say("बस, इतना ही", heard=db.exec(select(Turn.id)).one())
    assert asked["question"] == "all"
    late = ramesh.say("हाँ", heard=greeting, **YES)
    assert late["late"] and late["question"] == "all" and (late["reply"], late["line"]) == (asked["reply"], asked["line"])
    pressed = ramesh.send(answer="yes", to="all", heard=greeting).json()
    assert pressed["late"] and pressed["question"] == "all" and db.exec(select(Attendance)).all() == []
    # The same yes counts once the question has been heard.
    assert ramesh.say("हाँ", heard=late["line"], **YES)["ended"]
    assert len(db.exec(select(Attendance)).all()) == 1


def test_late_words_do_not_answer_a_question_about_a_danger(ramesh, db):
    greeting = ramesh.begin()["line"]
    asked = ramesh.say("रेलिंग टूटी है", safety=0.95, danger=0.95, heard=greeting)
    turn = str(uuid4())
    for word in ("हाँ", "नहीं"):
        late = ramesh.say(word, turn_id=turn, heard=greeting)
        assert late["late"] and late["question"] == "danger" and late["reply"] == asked["reply"]
    [alert] = db.exec(select(Alert)).all()
    assert alert.state == "asking"
    ramesh.send(answer="yes", to="danger", heard=asked["line"])
    db.refresh(alert)
    assert alert.state == "live"
    # Nothing is asked any more, so what waited is taken now.
    assert "late" not in ramesh.say("कल छुट्टी चाहिए", turn_id=turn, heard=greeting)


def test_late_words_do_not_answer_a_question_about_a_detail_or_of_the_manager(client, ramesh, db):
    greeting = ramesh.begin()["line"]
    asked = ramesh.say("मुझे एडवांस चाहिए", {"amount_rupees": 0, "summary": "x", "summary_en": "x", "wants_money_now": True}, advance=0.95, heard=greeting)
    assert db.get(Call, ramesh.call).state == "clarifying" and asked["question"] == ""
    late = ramesh.say("5000", {"amount_rupees": 5000, "summary": "x", "summary_en": "x", "wants_money_now": True}, heard=greeting)
    assert late["late"] and late["reply"] == asked["reply"] and not late["noted"]

    db.add(Report(id=7, draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000))
    db.commit()
    manager(client).post("/api/requests/7", json={"decision": "question", "words": "For which day?"})
    begun = ramesh.begin()
    db.expire_all()
    assert db.get(Call, ramesh.call).asked_by_manager
    late = ramesh.say("हाँ", heard=greeting)
    assert late["late"] and late["reply"] == begun["reply"]
    db.expire_all()
    assert db.exec(select(Answer)).one().said == ""


def test_a_yes_from_before_the_roll_call_makes_nobody_safe(ramesh, db):
    """The yes belongs to the talk before. The new one begins with "are you safe?"."""
    before = ramesh.begin()["line"]
    alert = Emergency(site_id=1, text="Fire on floor 2", texts={"hi-IN": "दूसरी मंज़िल पर आग"}, state="calling", started_at=FRIDAY)
    db.add(alert)
    db.flush()
    db.add(EmergencyCall(emergency_id=alert.id, worker_id=1, language="hi-IN", status="no_answer"))
    db.commit()
    begun = ramesh.begin()
    assert begun["question"] == "safe"
    for late in (ramesh.say("हाँ", heard=before, **YES), ramesh.send(answer="yes", to="safe", heard=before).json()):
        assert late["late"] and late["question"] == "safe" and late["reply"] == begun["reply"]
    asked = db.exec(select(EmergencyCall)).one()
    db.refresh(asked)
    assert asked.answer != "safe"
    ramesh.send(answer="yes", to="safe", heard=begun["line"])
    db.refresh(asked)
    assert asked.answer == "safe"


def test_a_danger_that_waited_is_on_the_console_at_once(ramesh, sarvam, db):
    greeting = ramesh.begin()["line"]
    ramesh.say("आज पूरा दिन काम किया", FULL_DAY, attendance=0.95, heard=greeting)
    asked = ramesh.say("बस, इतना ही")
    turn = str(uuid4())
    for _ in range(2):
        late = ramesh.say("रेलिंग ढीली है", danger=0.95, turn_id=turn, heard=greeting)
        assert late["late"] and late["danger"] and late["question"] == "all" and "112" in late["reply"].replace(" ", "")
        assert late["reply"].endswith(asked["reply"])
    [alert] = db.exec(select(Alert)).all()
    assert (alert.said, alert.state, alert.worker_id) == ("रेलिंग ढीली है", "unconfirmed", 1)
    # A word that plain code knows is enough when the model cannot be reached.
    sarvam.fail_on = {"decide"}
    assert ramesh.say("एक आदमी गिर गया", heard=greeting)["danger"]
    assert db.exec(select(Alert).order_by(Alert.id.desc())).first().hurt
    assert not ramesh.say("सीमेंट चाहिए", heard=greeting)["danger"]


def test_a_danger_that_waited_is_asked_about_as_soon_as_it_can_be(ramesh, db):
    greeting = ramesh.begin()["line"]
    ramesh.say("आज पूरा दिन काम किया", FULL_DAY, attendance=0.95, heard=greeting)
    asked, turn = ramesh.say("बस, इतना ही"), str(uuid4())
    danger = {"safety": 0.95, "danger": 0.95, "turn_id": turn, "heard": greeting}
    ramesh.say("रेलिंग ढीली है", **danger)
    # The yes ended the call, so the app sends the danger again in a new one.
    assert ramesh.say("हाँ", heard=asked["line"], **YES)["ended"]
    assert ramesh.send(turn, heard=greeting).status_code == 409
    ramesh.begin()
    again = ramesh.say("रेलिंग ढीली है", **danger)
    assert again["question"] == "danger" and "रेलिंग ढीली है" in again["reply"]
    [alert] = db.exec(select(Alert)).all()
    assert (alert.state, alert.call_id) == ("asking", ramesh.call)
    assert "safety" in [one["topic"] for one in ramesh.send(answer="yes", to="danger", heard=again["line"]).json()["saved"]]
    db.refresh(alert)
    assert alert.state == "live"


def test_a_late_call_for_help_is_on_the_list_of_the_roll_call(ramesh, db):
    before = ramesh.begin()["line"]
    alert = Emergency(site_id=1, text="Fire on floor 2", texts={"hi-IN": "दूसरी मंज़िल पर आग"}, state="calling", started_at=FRIDAY)
    db.add(alert)
    db.flush()
    db.add(EmergencyCall(emergency_id=alert.id, worker_id=1, language="hi-IN", status="no_answer"))
    db.commit()
    begun, asked = ramesh.begin(), db.exec(select(EmergencyCall)).one()
    # Words from before the question never count as safe.
    ramesh.say("मैं सुरक्षित हूँ", safe={"safe": 0.97}, heard=before)
    db.refresh(asked)
    assert (asked.answer, asked.said, asked.unclear) == ("", "", 0)
    late = ramesh.say("मैं सीढ़ी के नीचे दबा हूँ", safe={"needs_help": 0.97}, floor={"Second floor": 0.95}, heard=before)
    assert late["late"] and late["danger"] and "112" in late["reply"].replace(" ", "") and late["reply"].endswith(begun["reply"])
    db.refresh(asked)
    assert (asked.answer, asked.said, asked.floor) == ("needs_help", "मैं सीढ़ी के नीचे दबा हूँ", "Second floor")


def test_new_words_wait_while_the_words_before_them_are_still_answered(ramesh, sarvam, db):
    """The phone lost the connection and the worker went on, while the site was still busy with "that is all"."""
    told = ramesh.say("आज पूरा दिन काम किया", FULL_DAY, attendance=0.95, heard=ramesh.begin()["line"])
    hear, meanwhile, turn = sarvam.transcribe, [], str(uuid4())
    advance = {"amount_rupees": 2000, "summary": "x", "summary_en": "x", "wants_money_now": True}

    def slowly(*given):
        sarvam.transcribe = hear
        meanwhile.append(ramesh.say("2000 एडवांस चाहिए", advance, advance=0.95, turn_id=turn, heard=told["line"]))
        meanwhile.append(ramesh.say("एक आदमी गिर गया", heard=told["line"]))
        sarvam.script = {"said": "बस, इतना ही"}
        return hear(*given)

    sarvam.transcribe = slowly
    asked = ramesh.say("बस, इतना ही", heard=told["line"])
    assert asked["question"] == "all" and [one["text"] for one in asked["noted"]][0] in asked["reply"]
    words, danger = meanwhile
    assert words["late"] and (words["reply"], words["line"], words["danger"]) == (told["reply"], told["line"], False)
    assert danger["late"] and danger["danger"] and db.exec(select(Alert)).one().state == "unconfirmed"
    # A yes to what the worker has heard is no yes to the question that came in between.
    late = ramesh.say("हाँ", heard=words["line"], **YES)
    assert late["late"] and late["reply"] == asked["reply"] and db.exec(select(Attendance)).all() == []


def test_an_older_answer_never_stands_beside_a_newer_question(ramesh, db):
    """The first answer got lost, and something else was said before the same words were sent again."""
    first, greeting = str(uuid4()), ramesh.begin()["line"]
    heard = ramesh.say("रेलिंग टूटी है", safety=0.95, danger=0.95, turn_id=first, heard=greeting)
    ramesh.send(answer="yes", to="danger", heard=heard["line"])
    asked = ramesh.say("बस, इतना ही")
    again = ramesh.send(first, heard=greeting).json()
    assert (again["reply"], again["line"], again["question"]) == (asked["reply"], asked["line"], asked["question"])


def test_a_no_takes_the_danger_back(ramesh, db):
    ramesh.begin()
    asked = ramesh.say("रेलिंग टूटी है", safety=0.95, danger=0.95)
    assert asked["question"] == "danger"
    ramesh.send(answer="no", to="danger")
    assert db.exec(select(Alert)).one().state == "taken_back"


def test_words_that_waited_for_the_internet_keep_their_day(ramesh, client, db):
    client.app.dependency_overrides[site_now] = lambda: FRIDAY + timedelta(hours=14)
    ramesh.begin()
    ramesh.say("आज पूरा दिन काम किया", FULL_DAY, attendance=0.95, waited=14 * 3600)
    ramesh.say("बस, इतना ही")
    ramesh.send(answer="yes", to="all")
    assert db.exec(select(Attendance)).one().day == FRIDAY.date()
    ramesh.begin()
    assert ramesh.send(waited=25 * 3600).status_code == 410


def test_a_phone_shared_by_two_still_knows_whose_app_it_is(client, scan, app, db):
    db.get(Worker, 2).phone = db.get(Worker, 1).phone
    db.commit()
    app.add(scan(2))
    assert db.get(Worker, 2).name in app.begin()["reply"]
    assert db.get(Call, app.call).worker_id == 2


def test_one_worker_never_reaches_the_call_of_another(client, ramesh, scan, sarvam, call):
    ramesh.begin()
    suresh = App(client.app, sarvam)
    suresh.add(scan(2))
    suresh.call = ramesh.call
    assert suresh.send().status_code == 404
    ramesh.call = call().path.split("/")[3]
    assert ramesh.send().status_code == 404


def test_nobody_goes_on_with_the_call_of_the_app_in_the_browser(ramesh, client, sarvam, db):
    ramesh.begin()
    ramesh.say("मुझे 5000 एडवांस चाहिए", {"amount_rupees": 5000, "summary": "x", "summary_en": "x", "wants_money_now": True}, advance=0.95)
    sign_in_as(client, SUPERVISOR)
    sarvam.script = {"said": "हाँ", **YES}
    for _ in range(2):
        sent = {"data": {"turn_id": str(uuid4())}, "files": {"audio": ("speech", b"sound", "audio/webm")}}
        assert client.post(f"/voice/calls/{ramesh.call}/turns", **sent).status_code == 404
    assert db.exec(select(Report)).all() == []


def test_pay_is_the_workers_own_and_waits_for_the_pin(ramesh, scan, client, sarvam, db):
    worker = db.get(Worker, 1)
    worker.daily_wage_paise = 80_000
    db.add_all([Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, earned_paise=80_000), Payment(worker_id=1, day=FRIDAY.date(), amount_paise=30_000)])
    db.add(Attendance(worker_id=2, day=FRIDAY.date(), half_days=2, earned_paise=99_900))
    db.commit()
    pay = ramesh.http.post("/api/me/pay", json={}).json()
    assert (pay["earned_paise"], pay["balance_paise"], pay["half_days"]) == (80_000, 50_000, 2)
    db.get(Site, 1).worker_pins = True
    set_pin(worker, "4729")
    db.commit()
    assert ramesh.http.get("/api/me").json()["pay_needs_pin"]
    for given, status in (("", 403), ("1111", 403), ("2222", 403)):
        assert ramesh.http.post("/api/me/pay", json={"pin": given}).status_code == status
    assert ramesh.http.post("/api/me/pay", json={"pin": "4729"}).json()["balance_paise"] == 50_000
    for status in (403, 403, 423):
        assert ramesh.http.post("/api/me/pay", json={"pin": "0000"}).status_code == status
    assert ramesh.http.post("/api/me/pay", json={"pin": "4729"}).status_code == 423


def test_the_voice_does_not_tell_the_pay_that_the_screen_locks(ramesh, db):
    db.get(Worker, 1).daily_wage_paise = 80_000
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=2, earned_paise=80_000))
    db.commit()
    ramesh.begin()
    asked = "मेरी मज़दूरी कितनी हुई?"
    numbers = {"pay": 0, "taken": 0, "cut": 0}
    assert "800" in ramesh.say(asked, numbers, numbers, wages=0.95)["reply"]
    db.get(Site, 1).worker_pins = True
    set_pin(db.get(Worker, 1), "4729")
    db.commit()
    ramesh.begin()
    told = ramesh.say(asked, numbers, numbers, wages=0.95)
    assert "800" not in told["reply"] and "मेरी मज़दूरी" in told["reply"] and told["noted"] == []


def test_days_and_requests_are_only_their_own(ramesh, db):
    today = FRIDAY.date()
    db.add_all([Attendance(worker_id=1, day=today, half_days=1, overtime_minutes=90), Attendance(worker_id=2, day=today, half_days=2)])
    for number, worker_id in (("a", 1), ("b", 2)):
        db.add(Report(draft_id=number, topic="advance", worker_id=worker_id, routed_to="manager", said="x", amount_paise=200_000 * worker_id, call_id=None))
    held = {"topic": "leave", "fields": {"leave_from": "2026-12-28", "leave_to": "2026-12-29"}}
    db.add(Review(draft_id="c", topic="leave", draft=held, phone="1", source="phone", worker_id=1))
    db.commit()
    days = ramesh.http.get("/api/me/days").json()
    assert [(day["day"], day["half_days"], day["overtime_minutes"]) for day in days["days"]] == [(today.isoformat(), 1, 90)]
    asked = ramesh.http.get("/api/me/requests").json()["requests"]
    assert {(one["topic"], one["status"]) for one in asked} == {("advance", "open"), ("leave", "in_check")}
    assert "4000" not in without_chance(asked)


def test_the_key_of_a_worker_opens_nothing_of_the_manager(ramesh):
    for path in ("/api/today", "/api/dangers", "/api/review", "/api/requests", "/api/attendance", "/api/session"):
        assert ramesh.http.get(path).status_code == 401, path
    for path in ("/", "/workers", "/wages"):
        assert ramesh.http.get(path, follow_redirects=False).headers["location"] == "/login"
    assert ramesh.http.post("/tools/caller", json={}).status_code == 401


def manager(client, password=PASSWORD, name=""):
    http = TestClient(client.app)
    answer = http.post("/api/session", json={"name": name, "password": password})
    assert answer.status_code == 200, answer.text
    http.headers["Authorization"] = f"Bearer {answer.json()['token']}"
    return http


def test_the_manager_signs_in_and_out(client, db):
    boss = manager(client)
    assert boss.get("/api/session").json()["role"] == "manager"
    assert boss.get("/", follow_redirects=False).status_code == 303, "the key of the app opens no page"
    before = len(db.exec(select(LoginSession)).all())
    assert boss.delete("/api/session").status_code == 200
    assert len(db.exec(select(LoginSession)).all()) == before - 1
    assert boss.get("/api/today").status_code == 401


def test_wrong_passwords_are_counted_with_those_of_the_browser(visitor):
    for number in range(10):
        if number % 2:
            visitor.post("/login", data={"password": "wrong"})
        else:
            assert visitor.post("/api/session", json={"password": "wrong"}).status_code == 401
    assert visitor.post("/api/session", json={"password": PASSWORD}).status_code == 429


def test_the_manager_settles_a_request_once(client, db):
    db.add(Report(id=7, draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000))
    db.commit()
    boss = manager(client)
    [asked] = boss.get("/api/requests").json()["requests"]
    assert "2,000" in asked["what"] and asked["worker"] == "Ramesh Yadav, ID 1001"
    assert boss.post("/api/requests/7", json={"decision": "paid"}).json() == {"ok": True, "changed": False}
    assert boss.post("/api/requests/7", json={"decision": "approved"}).json() == {"ok": True, "changed": True}
    assert boss.post("/api/requests/7", json={"decision": "refused"}).json() == {"ok": True, "changed": False}
    assert [boss.post("/api/requests/7", json={"decision": "paid"}).json()["changed"] for _ in range(2)] == [True, False]
    assert db.exec(select(Payment)).one().amount_paise == 200_000
    assert boss.get("/api/requests").json()["requests"] == []


def test_the_manager_sees_a_danger_and_settles_it(client, ramesh, db):
    ramesh.begin()
    ramesh.say("रेलिंग टूटी है", safety=0.95, danger=0.95)
    boss = manager(client)
    [danger] = boss.get("/api/dangers").json()["dangers"]
    assert danger["state"] == "asking" and danger["told_by"] == ["Ramesh Yadav, ID 1001"] and danger["words"]["text"]
    ramesh.send(answer="yes", to="danger")
    [danger] = boss.get("/api/dangers").json()["dangers"]
    assert danger["state"] == "live" and boss.get("/api/today").json()["dangers"] == 1
    assert boss.post(f"/api/dangers/{danger['id']}", json={"decision": "handled"}).json()["changed"]
    assert boss.get("/api/dangers").json() == {"dangers": [], "to_confirm": []}
    assert boss.post(f"/api/dangers/{danger['id']}", json={"decision": "handled"}).json() == {"ok": True, "changed": False}


def test_a_danger_from_a_stranger_needs_a_reason_to_be_closed(client, stranger):
    stranger.speak("रेलिंग टूटी है", safety=0.95, danger=0.95)
    boss = manager(client)
    [told] = boss.get("/api/dangers").json()["to_confirm"]
    path = f"/api/dangers/{told['id']}/unknown"
    assert boss.post(path, json={"decision": "not_real"}).status_code == 422
    assert boss.post(path, json={"decision": "real"}).json()["changed"]
    assert [one["state"] for one in boss.get("/api/dangers").json()["dangers"]] == ["live"]


def test_the_manager_checks_a_report(client, db):
    fields = {"day": "2026-12-25", "half_days": 2, "overtime_minutes": 0}
    draft = {"id": "d", "topic": "attendance", "fields": fields, "about": None, "said": ["x"], "danger": False}
    db.add(Review(id=5, draft_id="d", topic="attendance", draft=draft, phone="+15550107777", source="phone", worker_id=1))
    db.commit()
    boss = manager(client)
    [row] = boss.get("/api/review").json()["reports"]
    assert "Not from their phone" in row["flags"] and not row["needs_worker"]
    assert boss.post("/api/review/5", json={"decision": "approved"}).json()["changed"]
    assert db.exec(select(Attendance)).one().worker_id == 1


def test_attendance_is_marked_and_a_day_ahead_is_refused(client, db):
    boss = manager(client)
    day = FRIDAY.date().isoformat()
    assert boss.post("/api/attendance/1", json={"day": day, "half_days": 2, "overtime_minutes": 60}).status_code == 200
    [row] = [one for one in boss.get(f"/api/attendance?day={day}").json()["workers"] if one["id"] == 1]
    assert (row["kind"], row["half_days"], row["overtime_minutes"]) == ("full", 2, 60)
    assert boss.post("/api/attendance/1", json={"day": "2026-12-26", "half_days": 2}).status_code == 422
    assert boss.post("/api/attendance/1", json={"day": day, "half_days": 3}).status_code == 422


def test_a_guest_changes_nothing_and_sees_no_money(client, db):
    db.add(Report(id=7, draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000))
    db.commit()
    guest = manager(client, PIN)
    assert guest.get("/api/requests").json()["requests"] == []
    day = FRIDAY.date().isoformat()
    for path, body in (("requests/7", {"decision": "approved"}), ("attendance/1", {"day": day, "half_days": 2}), ("dangers/1", {"decision": "real"}), ("review/1", {"decision": "approved"})):
        assert guest.post(f"/api/{path}", json=body).status_code == 403, path


def test_nothing_of_another_site_comes_through(client, other, db):  # noqa: F811
    boss = manager(client)
    paths = ("today", "dangers", "review", "requests", "attendance")
    for path in paths:
        assert MARK not in boss.get(f"/api/{path}").text, path
    with Session(client.app.state.engine) as session:
        theirs = {kind: session.exec(select(kind.id).order_by(kind.id.desc())).first() for kind in (Alert, Review, Report)}
    for path, number, decision in (("dangers", theirs[Alert], "real"), ("review", theirs[Review], "refused"), ("requests", theirs[Report], "approved")):
        assert boss.post(f"/api/{path}/{number}", json={"decision": decision}).status_code == 404, path
    assert boss.post(f"/api/attendance/{other['worker']}", json={"day": "2026-12-25", "half_days": 0}).status_code == 422
    assert boss.post("/api/site", json={"site_id": other["site"]}).status_code == 200
    assert MARK in boss.get("/api/dangers").text and MARK in boss.get("/api/attendance").text


def test_nothing_of_the_site_is_told_before_a_sign_in(visitor):
    assert visitor.get("/api/about").json() == {"app": "Site Khabar", "demo": False, "hears": True, "workers": []}
    assert visitor.post("/api/worker-session", json={"worker_id": 1}).status_code == 401


def test_the_app_speaks_hindi_to_the_manager(client):
    boss = manager(client)
    boss.headers["Cookie"] = "site_khabar_language=hi"
    labels = [one["label"] for one in boss.get("/api/today").json()["numbers"]]
    assert all(re.search("[\u0900-\u097f]", label) for label in labels), labels


def test_the_words_of_the_app_are_there_in_every_language():
    assert app_words.OWN.keys() == LANGUAGES.keys()
    english = app_words.OWN["en-IN"]
    for code, words in app_words.OWN.items():
        assert words.keys() == english.keys() and all(words.values()), code
        if code != "en-IN":
            same = [key for key in words if words[key] == english[key]]
            assert same == [], (code, same)
    assert app_words.FILE.read_text("utf-8") == app_words.as_text(), "Run: uv run python -m app.app_words"


def test_the_voice_names_the_screen_as_the_app_does():
    for code, words in app_words.OWN.items():
        assert words["my_pay"] in LANGUAGES[code]["say"]["wages_in_app"], code


def test_a_worker_can_type_instead_of_speaking(ramesh, client, sarvam, db):
    ramesh.begin()
    sarvam.script, sarvam.records = {"attendance": 0.95}, [FULL_DAY]
    path = f"/api/calls/{ramesh.call}/turns"
    heard = ramesh.http.post(path, data={"turn_id": str(uuid4()), "words": "  आज पूरा   दिन काम किया "})
    assert heard.status_code == 200, heard.text
    assert heard.json()["said"] == "आज पूरा दिन काम किया" and heard.json()["noted"]
    assert "transcribe" not in sarvam.calls
    assert ramesh.http.post(path, data={"turn_id": str(uuid4()), "words": "x" * 301}).status_code == 422


def test_the_manager_sees_the_question_until_it_is_settled(client, db):
    db.add(Report(id=7, draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000))
    db.commit()
    boss = manager(client)

    def question():
        return boss.get("/api/requests").json()["requests"][0]["question"]

    assert question() == ""
    boss.post("/api/requests/7", json={"decision": "question", "words": "For which day?"})
    assert question() == "For which day?"
    boss.post("/api/requests/7", json={"decision": "approved"})
    assert question() == ""


def test_the_manager_sees_what_the_large_cards_need(client, db):
    db.add(Report(id=7, draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000, created_at=FRIDAY))
    db.add(Report(id=8, draft_id="b", topic="leave", worker_id=2, routed_to="manager", said="x", leave_from=FRIDAY.date(), leave_to=FRIDAY.date() + timedelta(days=2), created_at=FRIDAY))
    db.add(Attendance(worker_id=1, day=FRIDAY.date(), half_days=1))
    db.commit()
    boss = manager(client)
    leave, advance = boss.get("/api/requests").json()["requests"]
    assert (advance["amount_paise"], advance["worker_id"], advance["name"], advance["language"]) == (200_000, 1, "Ramesh Yadav", "hi-IN")
    assert leave["leave_days"] == 3
    today = boss.get("/api/today").json()
    assert today["here"] == [{"id": 1, "name": "Ramesh Yadav", "half_days": 1}] and today["roll_call_is_on"] is False
    numbers = {one["about"]: one["values"] for one in today["numbers"]}
    assert numbers.keys() == {"present", "issues", "requests", "overtime"} and numbers["requests"][-1] == 2


def test_the_worker_sees_that_the_manager_has_looked(client, ramesh, db):
    db.add(Report(id=7, draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000))
    db.commit()

    def mine():
        return ramesh.http.get("/api/me/requests").json()["requests"][0]

    assert (mine()["id"], mine()["seen"], mine()["amount_paise"]) == (7, False, 200_000)
    manager(client, PIN).get("/api/requests")
    assert not mine()["seen"], "a guest is not the manager"
    manager(client).get("/api/requests")
    assert mine()["seen"]


def test_the_answer_of_the_manager_can_be_heard_by_its_worker_only(client, ramesh, scan, sarvam, db):
    db.add(Report(id=7, draft_id="a", topic="advance", worker_id=1, routed_to="manager", said="x", amount_paise=200_000))
    db.commit()
    assert ramesh.http.post("/api/me/requests/7/listen").status_code == 404, "nothing was answered yet"
    boss = manager(client)
    assert boss.post("/api/requests/7", json={"decision": "refused", "words": "After pay day"}).json()["changed"]
    answer = boss.get("/api/requests/7").json()["answer"]
    assert (answer["kind"], answer["words"], answer["call_key"]) == ("refused", "After pay day", "")
    assert ramesh.http.get("/api/me/requests").json()["requests"][0]["reason"]
    assert ramesh.http.post("/api/me/requests/7/listen").json()["clips"]
    other_phone = App(client.app, sarvam)
    other_phone.add(scan(2))
    assert other_phone.http.post("/api/me/requests/7/listen").status_code == 404


def test_the_month_of_the_worker_has_days_leave_and_what_was_paid(ramesh, db):
    today = FRIDAY.date()
    db.get(Worker, 1).daily_wage_paise = 80_000
    db.add_all([
        Attendance(worker_id=1, day=today, half_days=1, overtime_minutes=90, earned_paise=40_000), Attendance(worker_id=2, day=today, half_days=2),
        Payment(worker_id=1, day=today, amount_paise=30_000), Payment(worker_id=2, day=today, amount_paise=99_900),
        Report(draft_id="a", topic="leave", worker_id=1, routed_to="manager", said="x", status="approved", leave_from=today, leave_to=today),
        Report(draft_id="b", topic="leave", worker_id=1, routed_to="manager", said="x", status="refused", leave_from=today, leave_to=today),
    ])
    db.commit()
    pay = ramesh.http.post("/api/me/pay", json={}).json()
    day = today.isoformat()
    assert pay["today"] == day
    assert pay["days"] == [{"day": day, "half_days": 1, "overtime_minutes": 90}]
    assert pay["leave"] == [{"from": day, "to": day}] and pay["advances"] == [{"day": day, "amount_paise": 30_000}]


def test_what_the_manager_says_comes_back_as_words_and_saves_nothing(client, ramesh, sarvam, db):
    sarvam.script = {"said": "  Come after   pay day " + "x" * 300}
    boss, sound = manager(client), {"audio": ("speech.m4a", b"sound", "audio/mp4")}
    before = len(db.exec(select(Change)).all())
    words = boss.post("/api/heard", files=sound).json()["words"]
    assert words.startswith("Come after pay day x") and len(words) == 200
    assert len(db.exec(select(Change)).all()) == before
    assert manager(client, PIN).post("/api/heard", files=sound).status_code == 403
    assert ramesh.http.post("/api/heard", files=sound).status_code == 401


def test_the_roll_call_is_shown_person_by_person_and_starts_nothing(client, ramesh, db):
    boss = manager(client)
    assert boss.get("/api/roll-call").json() == {"alert": None, "people": []}
    alert = Emergency(site_id=1, text="Fire on floor 2", texts={}, state="ended", started_at=FRIDAY)
    db.add(alert)
    db.flush()
    db.add_all([
        EmergencyCall(emergency_id=alert.id, worker_id=1, language="hi-IN", status="answered", answer="safe"),
        EmergencyCall(emergency_id=alert.id, worker_id=2, language="hi-IN", status="answered", answer="needs_help", said="मेरा पैर फँसा है", floor="2"),
        EmergencyCall(emergency_id=alert.id, worker_id=3, language="hi-IN", status="no_answer"),
    ])
    db.commit()
    found = boss.get("/api/roll-call").json()
    assert found["alert"]["text"] == "Fire on floor 2" and found["alert"]["on"] is False
    assert [(one["id"], one["status"], one["floor"]) for one in found["people"]] == [(2, "needs_help", "2"), (3, "no_answer", ""), (1, "safe", "")]
    assert boss.post("/api/roll-call").status_code == 405
    assert ramesh.http.get("/api/roll-call").status_code == 401


@pytest.mark.parametrize("code", AS_A_MAN)
def test_the_app_speaks_as_the_same_woman(code):
    assert [line for line in app_words.every_word()[code].values() if isinstance(line, str) and re.search(AS_A_MAN[code], line)] == []


@pytest.mark.parametrize("demo", [False, True])
def test_just_after_midnight_the_app_shows_the_day_that_the_voice_means(ramesh, client, demo):
    client.app.dependency_overrides[site_now], client.app.state.demo = lambda: FRIDAY.replace(hour=0, minute=20), demo
    ramesh.begin()
    leaving = {"day": "today", "came": "", "came_part": "not_said", "left": "now", "left_part": "not_said"}
    [day, times] = ramesh.say("आज पूरा दिन, अभी निकल रहा हूँ", FULL_DAY, leaving, attendance=0.95, times=0.95, left=0.95)["noted"]
    assert day["text"] == ("आज पूरा दिन" if demo else "24 दिसंबर: पूरा दिन") and "दिसंबर" not in times["text"]
