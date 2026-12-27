"""Giving out work and asking how far it is. Every phone here is a sample, and nothing is ever called."""

import json
import re
from datetime import datetime, timedelta
from html import unescape
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import giving_work, round_words, task_call, work_round
from app.config import SITE_TIMEZONE, Settings
from app.demo import make_demo
from app.deps import site_now
from app.languages import LANGUAGES, say
from app.models import Alert, Answer, Change, Emergency, PlanLine, Report, Site, TaskCall, Worker
from app.old_records import remove_old
from app.outbound import Outbound
from app.pins import set_pin
from app.samples import SAYINGS
from app.watch import look
from tests.conftest import BEARER, FRIDAY, PASSWORD, PIN, SUPERVISOR, sign_in_as
from tests.test_hindi import left_in_english, words_of_people

ASHA = "+15550100000"
TASK, SPOKEN = "Plaster, third floor", "तीसरी मंज़िल पर प्लास्टर"
TODAY = FRIDAY.date()
YES, NO = SAYINGS["yes"]["words"]["hi-IN"], SAYINGS["no"]["words"]["hi-IN"]


def on_day(hour, minute=0, day=25):
    return datetime(2026, 12, day, hour, minute, tzinfo=SITE_TIMEZONE)


class Round:
    """The supervisor at the console, and Asha who has one task today."""

    def __init__(self, client, db, sarvam, phones, monkeypatch):
        self.client, self.db, self.sarvam, self.phones, self.monkeypatch = client, db, sarvam, phones, monkeypatch
        self.now = on_day(9)
        self.at(self.now)
        # The eight sample workers have tasks of their own, which would be asked about in the afternoon.
        for line in db.exec(select(PlanLine)).all():
            db.delete(line)
        db.commit()
        self.asha = self.adds()

    def adds(self, name="Asha", number=2001, phone=ASHA, language="hi-IN", text=TASK, spoken=SPOKEN, agreed=True):
        worker = Worker(name=name, number=number, language=language, phone=phone, trade="Mason", agreed_to_calls=agreed, verified=True, site_id=1)
        self.db.add(worker)
        self.db.flush()
        if text:
            self.db.add(PlanLine(worker_id=worker.id, day=TODAY, text=text, spoken=spoken))
        self.db.commit()
        return worker.id

    def at(self, then):
        self.now = then
        self.client.app.dependency_overrides[site_now] = lambda: then
        self.monkeypatch.setattr("app.watch.utc_now", lambda: then)

    def wait_until(self, then):
        self.at(then)
        look(self.client.app.state, 1)

    def wait(self, minutes):
        self.wait_until(self.now + timedelta(minutes=minutes))

    def line(self, worker=None):
        self.db.expire_all()
        return self.db.exec(select(PlanLine).where(PlanLine.worker_id == (worker or self.asha), PlanLine.day == TODAY)).first()

    def call(self, worker=None):
        self.db.expire_all()
        return self.db.exec(select(TaskCall).where(TaskCall.worker_id == (worker or self.asha)).order_by(TaskCall.id.desc())).first()

    def presses(self, worker=None):
        return self.client.post(f"/work-round/{self.line(worker).id}/call", follow_redirects=False).status_code

    def says(self, words, worker=None, **script):
        self.sarvam.script = script
        body = {"call_back_id": f"T{self.call(worker).id}", "language_name": "", "words": words}
        heard = self.client.post("/tools/call-back-answer", json=body, headers=BEARER)
        assert heard.status_code == 200, heard.text
        return heard.json()["status"], heard.json()["say"]

    def proves(self, worker=None, number="2001"):
        return self.says(number, worker)

    def ends(self, status="connected", worker=None, proof=None):
        given = {"call_back_id": f"T{self.call(worker).id}", "proof": proof or self.call(worker).proof}
        body = {"attempt_id": "a", "status": status, "webhook_config": {"url": "x", "metadata": given}}
        return self.client.post("/hooks/call-back", json=body).status_code

    def hears_the_task(self):
        """The first call, up to its end."""
        assert self.presses() == 303
        self.proves()
        self.says("धन्यवाद")
        self.ends()

    def is_asked(self):
        """The second call, up to the question."""
        self.hears_the_task()
        self.wait_until(on_day(16))
        return self.proves()

    @property
    def page(self):
        return unescape(self.client.get("/work-round").text)

    @property
    def rung(self):
        return [call["phone"] for call in self.phones.calls]

    def gives(self, words, *tasks, **more):
        """The supervisor speaks. Each task is a worker, the English of the name, an ID, and the work in both languages."""
        keys = ("worker", "worker_en", "employee_id", "task", "task_en")
        self.sarvam.records = [{"tasks": [dict(zip(keys, task, strict=True)) for task in tasks]}] if tasks else []
        self.sarvam.script = more.pop("script", {})
        reply = self.client.post("/work-round/turns", data={"turn_id": str(uuid4()), "words": words, **more})
        assert reply.status_code == 200, reply.text
        return unescape(reply.text)


def state(call):
    return call.state, call.status


def kept(page):
    """What the page holds until the yes."""
    found = re.search(r'name="pending" value="(\[.*?\])"', page)
    return {"pending": found[1] if found else "", "said": re.findall(r'name="said" value="([^"]*)"', page), "language": "hi-IN"}


def last(key, language="hi-IN", **values):
    """The end of a call always has a goodbye."""
    return f"{round_words.line(language, key, **values)} {round_words.line(language, 'bye')}"


def on_the_page(page, name="Asha"):
    """The row of one worker, as text."""
    row = next(row for row in re.findall(r"<tr>.*?</tr>", page, re.S) if f">{name}<" in row)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", row))


@pytest.fixture
def work(client, db, sarvam, phones, monkeypatch):
    phones.goes_round = True
    return Round(client, db, sarvam, phones, monkeypatch)


# The words


def test_every_language_has_every_sentence():
    keys = {language: set(words["say"]) for language, words in round_words.WORDS.items()}
    assert set(keys) == set(LANGUAGES)
    assert len({frozenset(one) for one in keys.values()}) == 1
    for language, words in round_words.WORDS.items():
        for key, text in words["say"].items():
            assert re.findall(r"{(\w+)}", text) == re.findall(r"{(\w+)}", round_words.WORDS["en-IN"]["say"][key]) or set(re.findall(r"{(\w+)}", text)) == set(
                re.findall(r"{(\w+)}", round_words.WORDS["en-IN"]["say"][key])
            ), (language, key)


@pytest.mark.parametrize("language", LANGUAGES)
def test_words_that_only_sound_like_done(language):
    """In every language a clear "done" passes the plain check, and every trap is stopped by it."""
    for answer in round_words.WORDS[language]["answers"]:
        if answer["is"] == "done":
            assert not round_words.sounds_unsure(answer["says"], language), answer["says"]
        if answer.get("trap"):
            assert round_words.sounds_unsure(answer["says"], language), answer["says"]


@pytest.mark.parametrize(("language", "said"), [("ta-IN", "இன்னும் முடியல."), ("ml-IN", "ഇതുവരെ തീർന്നിട്ടില്ല."), ("hi-IN", "Work almost finished है")])
def test_not_finished_yet(language, said):
    assert round_words.sounds_unsure(said, language)


# The list


def test_the_list_and_its_counts(work, db):
    states = {"Bina": "done", "Chetan": "half", "Deepa": "stuck", "Esha": "not_started", "Farid": "to_check"}
    for number, (name, told) in enumerate(states.items(), 2010):
        worker = work.adds(name, number, f"+1555010{number}")
        db.add(TaskCall(worker_id=worker, day=TODAY, text=TASK, language="hi-IN", kind="ask", state=told, said="आधा हुआ", said_at=FRIDAY, status="answered"))
        if told == "done":
            db.exec(select(PlanLine).where(PlanLine.worker_id == worker)).one().done_at = FRIDAY
    silent = work.adds("Gita", 2020, "+15550102020")
    twice = [{"at": FRIDAY.isoformat(), "result": "no_answer"}] * 2
    db.add(TaskCall(worker_id=silent, day=TODAY, text=TASK, language="hi-IN", tries=twice, status="no_answer"))
    db.commit()
    page = work.page
    counts = dict(re.findall(r"<dt[^>]*>([^<]+)</dt><dd[^>]*>(\d+)</dd>", page))
    assert counts == {"Done": "1", "Half done": "1", "Stuck": "1", "Not started": "1", "No answer": "1"}
    assert "2 tasks have no clear answer from the worker yet." in page
    names = re.findall(r'font-semibold hover:underline">(\w+)<', page)
    assert names == ["Deepa", "Farid", "Gita", "Esha", "Chetan", "Asha", "Bina"]
    assert "Not asked yet" in on_the_page(page) and "आधा हुआ" in on_the_page(page, "Deepa")


def test_the_tick_of_the_supervisor_is_not_done(work, client):
    client.post(f"/plan/{work.line().id}/done", data={"done": "true"})
    page = work.page
    assert "Ticked by the supervisor" in on_the_page(page)
    assert re.search(r">Done</dt><dd[^>]*>0<", page)


def test_done_on_their_own_call_counts_with_their_words(work, db):
    line = work.line()
    line.done_at, line.done_in_call = FRIDAY, "own-call"
    db.add(line)
    db.add(Report(draft_id="d", worker_id=work.asha, topic="work_update", routed_to="manager", said="प्लास्टर हो गया", summary="प्लास्टर हो गया", summary_en="Plaster is done",
                  status="noted", call_id="own-call"))
    db.commit()
    row = on_the_page(work.page)
    assert "Done" in row and "Plaster is done" in row and "Ticked" not in row


def test_a_changed_task_starts_again(work, client):
    work.is_asked()
    work.says("आधा हुआ है", state={"half": 0.9})
    assert "Half done" in on_the_page(work.page)
    client.post("/plan", data={f"work-{work.asha}": "Clean the roof"})
    assert "Not asked yet" in on_the_page(work.page)


def test_nobody_else_sees_the_round(work, client, db):
    other = Site(name="House Two")
    db.add(other)
    db.flush()
    worker = Worker(name="Peepal Asha", phone="+15550100001", site_id=other.id, number=2001, verified=True, language="hi-IN")
    db.add(worker)
    db.flush()
    line = PlanLine(worker_id=worker.id, day=TODAY, text="Peepal work")
    db.add(line)
    db.add(TaskCall(worker_id=worker.id, day=TODAY, text="Peepal work", language="hi-IN", said="Peepal", state="half"))
    db.commit()
    number = line.id
    assert "Peepal" not in work.page
    assert client.post(f"/work-round/{number}/call").status_code == 404
    sign_in_as(client, PIN)
    assert client.get("/work-round").status_code == 403
    assert sign_in_as(client, SUPERVISOR).status_code == 303
    assert client.get("/work-round").status_code == 200


# Giving work


RAMESH = ("रमेश", "Ramesh", "", "तीसरी मंज़िल पर प्लास्टर", "Plaster, third floor")
SUNITA = ("सुनीता", "Suneeta", "", "सीमेंट पहुँचाना", "Carry cement")
BOTH = "रमेश तीसरी मंज़िल पर प्लास्टर करेगा और सुनीता सीमेंट पहुँचाएगी"


def test_two_tasks_are_read_back_and_saved_after_a_yes(work, db, sarvam):
    page = work.gives(BOTH, RAMESH, SUNITA)
    assert "Ramesh Yadav: तीसरी मंज़िल पर प्लास्टर।" in page and "Sunita Devi: सीमेंट पहुँचाना।" in page
    assert round_words.line("hi-IN", "give_confirm") in page
    assert "speak" in sarvam.calls
    assert work.line(1) is None and work.line(2) is None
    page = work.gives(YES, **kept(page))
    assert round_words.line("hi-IN", "give_saved") in page
    assert (work.line(1).text, work.line(2).text) == ("Plaster, third floor", "Carry cement")
    assert work.line(1).spoken
    assert "2 lines" in db.exec(select(Change).order_by(Change.id.desc())).first().what
    # The list beside it is new as well.
    assert 'hx-swap-oob="true"' in page and "Carry cement" in on_the_page(page, "Sunita Devi")


def test_a_no_saves_nothing(work):
    page = work.gives("नहीं", **kept(work.gives(BOTH, RAMESH, SUNITA)))
    assert round_words.line("hi-IN", "give_nothing") in page
    assert work.line(1) is None
    assert kept(page)["pending"] == ""


def test_the_yes_with_a_tap(work, client):
    given = kept(work.gives(BOTH, RAMESH, SUNITA))
    assert client.post("/work-round", data={"pending": given["pending"]}, follow_redirects=False).status_code == 303
    assert work.line(2).text == "Carry cement"


def test_an_old_task_is_never_replaced_in_silence(work, client):
    client.post("/plan", data={"work-1": "Clean the stairs"})
    page = work.gives(BOTH, RAMESH, SUNITA)
    assert round_words.line("hi-IN", "give_replaces", task=work.line(1).spoken) in page and "Clean the stairs" in page
    # Somebody changes the plan before the yes.
    client.post("/plan", data={"work-1": "Lift bricks"})
    refused = client.post("/work-round", data={"pending": kept(page)["pending"]})
    assert refused.status_code == 409
    assert (work.line(1).text, work.line(2)) == ("Lift bricks", None)


def test_a_correction_is_read_with_the_words_before_it(work, sarvam):
    page = work.gives(BOTH, RAMESH, SUNITA)
    page = work.gives("नहीं, रमेश दूसरी मंज़िल पर", RAMESH[:3] + ("दूसरी मंज़िल पर प्लास्टर", "Plaster, second floor"), SUNITA, script={"answer": {"change": 0.9}}, **kept(page))
    assert sarvam.said_to_extract.startswith(BOTH) and "दूसरी मंज़िल पर" in sarvam.said_to_extract
    assert "दूसरी मंज़िल पर प्लास्टर" in page and work.line(1) is None


@pytest.mark.parametrize(
    ("said", "task", "question"),
    [
        ("तीसरी मंज़िल पर प्लास्टर करना है", ("", "", "", "तीसरी मंज़िल पर प्लास्टर", "Plaster, third floor"), ("give_nobody", "")),
        ("कमला पुट्टी लगाएगी", ("कमला", "Kamla", "", "पुट्टी लगाना", "Putty"), ("give_which", "कमला")),
        ("सुरेश पुट्टी लगाएगा", ("सुरेश", "Suresh", "", "पुट्टी लगाना", "Putty"), ("give_unknown", "सुरेश")),
        # The model made the name up.
        ("पुट्टी लगानी है", ("रमेश", "Ramesh", "", "पुट्टी लगाना", "Putty"), ("give_nobody", "")),
        # Nobody said twelve.
        ("रमेश पुट्टी लगाएगा", ("रमेश", "Ramesh", "", "12 दीवारों पर पुट्टी", "Putty on 12 walls"), ("give_number", "")),
        # The name and the ID are two people.
        ("रमेश आईडी 1002 पुट्टी लगाएगा", ("रमेश", "Ramesh", "1002", "पुट्टी लगाना", "Putty"), ("give_unknown", "रमेश")),
    ],
)
def test_what_is_not_clear_is_asked(work, said, task, question):
    key, name = question
    page = work.gives(said, task)
    assert round_words.line("hi-IN", key, name=name) in page
    assert kept(page)["pending"] == "" and work.line(1) is None


def test_the_id_tells_two_with_one_name_apart(work, db):
    kamla = db.exec(select(Worker).where(Worker.name == "Kamla Sahu").order_by(Worker.id.desc())).first()
    page = work.gives(f"कमला {kamla.number} पुट्टी लगाएगी", ("कमला", "Kamla", str(kamla.number), "पुट्टी लगाना", "Putty"))
    assert f"Kamla Sahu, {kamla.number}: पुट्टी लगाना।" in page
    assert json.loads(kept(page)["pending"])[0]["worker"] == kamla.id


def test_only_workers_who_are_here_get_work(work, db):
    ramesh = db.get(Worker, 1)
    ramesh.left_on = TODAY
    db.add(ramesh)
    db.commit()
    assert round_words.line("hi-IN", "give_unknown", name="रमेश") in work.gives("रमेश पुट्टी लगाएगा", ("रमेश", "Ramesh", "", "पुट्टी लगाना", "Putty"))


def test_giving_work_while_sarvam_is_away(work, sarvam, client):
    sarvam.fail_on = {"extract"}
    page = work.gives(BOTH, RAMESH)
    assert "type the work into the" in page and "/plan" in page and work.line(1) is None
    sarvam.fail_on = set()
    # The plan can still be typed, as always.
    client.post("/plan", data={"work-1": "Clean the stairs"})
    assert "Clean the stairs" in work.page


def test_what_the_form_must_not_do(work, client):
    asked = json.dumps([{"worker": 1, "said": "x", "english": "y" * 201, "old": ""}])
    assert client.post("/work-round", data={"pending": asked}).status_code == 422
    assert client.post("/work-round", data={"pending": json.dumps([{"worker": 999, "said": "x", "english": "y", "old": ""}])}).status_code == 409
    good = json.dumps([{"worker": 1, "said": "x", "english": "y", "old": ""}])
    assert client.post("/work-round", data={"pending": good, "day": "2026-12-24"}).status_code == 409
    sign_in_as(client, PIN)
    assert client.post("/work-round", data={"pending": good}).status_code == 403


# The two calls


def test_the_first_call_tells_and_the_second_asks(work, phones):
    assert work.presses() == 303
    sent = phones.calls[0]
    assert sent["phone"] == ASHA and sent["results"] == "call-back"
    assert sent["variables"]["call_back_id"] == f"T{work.call().id}"
    # Who is calling and for whom, and not a word about the task.
    assert SPOKEN not in sent["message"] and "Asha" in sent["message"]
    assert work.says("हाँ, कौन?")[0] == "ask"
    assert SPOKEN not in work.says("हाँ, कौन?")[1]


def test_the_whole_way(work):
    assert work.is_asked() == ("ask", round_words.line("hi-IN", "ask", task=SPOKEN))
    assert work.says("काम पूरा हो गया", state={"done": 0.95}) == ("done", last("done"))
    work.ends()
    assert state(work.call()) == ("done", "answered") and work.line().done_at
    row = on_the_page(work.page)
    assert "Done" in row and "काम पूरा हो गया" in row and "Heard the task" in row
    work.wait(120)
    assert work.rung == [ASHA, ASHA]


@pytest.mark.parametrize("first", ["no_answer", "busy", "failed", "connected"])
@pytest.mark.parametrize("second", ["no_answer", "busy", "failed", "connected"])
def test_never_a_third_call(work, first, second):
    work.presses()
    work.ends(first)
    work.wait_until(on_day(16))
    assert len(work.rung) == 2
    assert work.call().kind == "both"
    work.ends(second)
    for hour in (17, 18, 19, 20):
        work.wait_until(on_day(hour))
    assert work.presses() == 303
    assert len(work.rung) == 2 and len(work.call().tries) == 2
    assert "No answer" in on_the_page(work.page)


def test_the_second_call_tells_and_asks_if_the_first_was_not_heard(work):
    work.presses()
    work.ends("no_answer")
    work.wait(5)
    assert work.presses() == 303 and len(work.rung) == 1
    work.wait_until(on_day(16))
    assert work.proves() == ("ask", round_words.line("hi-IN", "tell_and_ask", task=SPOKEN))


def test_the_same_result_twice_changes_nothing(work, db):
    work.presses()
    proof = work.call().proof
    assert work.ends("no_answer") == 200
    before = work.call().model_dump()
    assert work.ends("connected", proof=proof) == 200
    assert work.call().model_dump() == before
    assert work.ends(proof="x" * 30) == 401


def test_somebody_else_picks_up(work):
    work.presses()
    status, line = work.says("वो यहाँ नहीं हैं", other_person=0.9)
    assert status == "done" and SPOKEN not in line
    work.ends()
    assert work.call().tries[0]["result"] == "other_person"


def test_a_pin_is_asked_for_and_a_wrong_one_hears_nothing(work, db, client):
    site = db.exec(select(Site)).first()
    site.worker_pins = True
    set_pin(db.get(Worker, work.asha), "4711")
    db.add(site)
    db.commit()
    work.presses()
    assert work.proves() == ("ask", say("hi-IN", "ask_pin"))
    assert SPOKEN not in work.says("1234")[1]
    assert SPOKEN in work.says("4711")[1]


def test_a_task_that_changes_while_the_phone_rings(work, client):
    work.presses()
    client.post("/plan", data={f"work-{work.asha}": "Clean the roof"})
    assert work.proves() == ("done", say("hi-IN", "no_work"))
    assert work.call().status == "changed"


def test_a_task_that_changes_while_a_call_waits(work, client, phones):
    work.at(on_day(5))
    client.post("/login", data={"password": PASSWORD})
    assert work.presses() == 303 and not phones.calls
    client.post("/plan", data={f"work-{work.asha}": "Clean the roof"})
    work.wait_until(on_day(9))
    assert not phones.calls


# What counts as an answer


@pytest.mark.parametrize(
    ("said", "script"),
    [
        ("हाँ", {"state": {"done": 0.99}}), ("हम्म", {}), ("", {}), ("थोड़ा बाकी है, हो गया समझो", {"state": {"done": 0.99}}),
        ("अभी नहीं हुआ", {"state": {"done": 0.99}}), ("हो जाएगा", {"state": {"done": 0.9}}), ("काम पूरा हो गया", {"state": {"done": 0.6}}),
    ],
)
def test_what_is_never_done(work, said, script):
    work.is_asked()
    for _ in range(2):
        status, _ = work.says(said, **script)
    assert status == "done"
    work.ends()
    assert work.line().done_at is None and work.call().state in ("", "to_check")
    row = on_the_page(work.page)
    assert ("To check" in row and said in row) or "No answer" in row


def test_sand_that_is_finished_is_not_the_work(work, sarvam):
    work.is_asked()
    sarvam.records = [{"items": []}]
    assert work.says("रेत पूरी हो गई", state={"done": 0.99}, material=0.9) == ("done", last("stuck"))
    assert work.line().done_at is None and work.call().state == "stuck"


def test_asked_once_more_in_other_words(work):
    work.is_asked()
    assert work.says("देखते हैं") == ("ask", round_words.line("hi-IN", "again"))
    assert work.says("आधा हुआ है", state={"half": 0.9}) == ("done", last("half"))
    assert work.call().state == "half" and "देखते हैं" in work.call().said


def test_silence_leaves_nothing(work):
    work.is_asked()
    assert work.says("")[0] == "ask"
    assert work.says("")[0] == "done"
    work.ends()
    assert (work.call().state, work.call().said) == ("", "")
    assert "No answer" in on_the_page(work.page)


def test_words_are_kept_if_they_hang_up_after_them(work):
    work.is_asked()
    work.says("देखते हैं")
    work.ends()
    assert (work.call().state, work.call().said) == ("to_check", "देखते हैं")


def test_a_no_to_the_first_question_is_asked_why(work):
    work.presses()
    status, line = work.proves()
    assert (status, line) == ("ask", f"{round_words.line('hi-IN', 'tell', task=SPOKEN)} {round_words.line('hi-IN', 'tell_question')}")
    assert work.says("नहीं") == ("ask", round_words.line("hi-IN", "why"))
    work.says("मिक्सर ख़राब है", why=0.9)
    work.ends()
    assert "Stuck" in on_the_page(work.page)
    # They are still asked in the afternoon.
    work.wait_until(on_day(16))
    assert work.proves() == ("ask", round_words.line("hi-IN", "ask", task=SPOKEN))


def test_stuck_is_asked_why(work):
    work.is_asked()
    assert work.says("काम अटका है", state={"stuck": 0.9}) == ("ask", round_words.line("hi-IN", "why"))
    assert work.says("मिक्सर ख़राब है", why=0.9) == ("done", last("stuck"))
    assert work.call().state == "stuck" and work.call().said == "काम अटका है / मिक्सर ख़राब है"


def test_without_a_model_only_known_words_count(work, sarvam):
    work.is_asked()
    sarvam.fail_on = {"decide"}
    done = round_words.ready("hi-IN", "done")["says"]
    assert work.says("काम ख़त्म")[0] == "ask"
    assert work.says(done) == ("done", last("done"))


def test_a_task_that_is_opened_again_is_to_check(work, client):
    work.is_asked()
    work.says("काम पूरा हो गया", state={"done": 0.95})
    work.ends()
    client.post(f"/plan/{work.line().id}/done", data={"done": "false"})
    assert "To check" in on_the_page(work.page)
    work.wait(60)
    assert len(work.rung) == 2


# Material and danger


CEMENT = {"material": "सीमेंट", "name_said": "सीमेंट", "quantity": 0, "unit": "", "unit_said": "", "summary": "सीमेंट ख़त्म", "summary_en": "Cement ran out"}


def requests_of(work):
    work.db.expire_all()
    return work.db.exec(select(Report).where(Report.worker_id == work.asha)).all()


def test_missing_material_is_asked_for_only_after_a_yes(work, sarvam):
    work.is_asked()
    sarvam.records = [{"items": [CEMENT]}]
    status, line = work.says("आधा हुआ, सीमेंट ख़त्म हो गया", state={"half": 0.9}, material=0.9)
    assert (status, line) == ("ask", round_words.line("hi-IN", "offer_material", what="सीमेंट"))
    assert requests_of(work) == []
    assert work.says(YES) == ("done", last("material_asked", what="सीमेंट"))
    (report,) = requests_of(work)
    assert (report.topic, report.status, report.source, report.routed_to) == ("material", "open", "phone", "manager")
    assert work.call().state == "half"


@pytest.mark.parametrize("answer", [NO, "", "पता नहीं"])
def test_without_a_yes_no_material_is_asked_for(work, sarvam, answer):
    work.is_asked()
    sarvam.records = [{"items": [CEMENT]}]
    work.says("सीमेंट ख़त्म हो गया", state={"stuck": 0.9}, material=0.9)
    assert work.says(answer) == ("done", last("material_not_asked"))
    assert requests_of(work) == [] and work.call().state == "stuck"


def test_a_danger_goes_first(work, db):
    work.is_asked()
    status, line = work.says("आधा हुआ है, और यहाँ तार खुला है", state={"half": 0.9}, danger=0.95)
    assert status == "ask" and "तार खुला है" in line
    alert = db.exec(select(Alert)).one()
    assert alert.worker_id == work.asha
    assert work.says(YES)[0] == "done"
    db.expire_all()
    assert db.exec(select(Alert)).one().state == "live"
    assert (work.call().state, work.line().done_at) == ("half", None)


def test_somebody_who_is_hurt_hears_112_first(work):
    work.is_asked()
    _, line = work.says("एक आदमी गिर गया, ख़ून निकल रहा है", danger=0.95, hurt=0.95)
    assert line.startswith(say("hi-IN", "call_112"))


def test_a_danger_nobody_answered_about_stays_open(work, db):
    work.is_asked()
    work.says("यहाँ तार खुला है", danger=0.95)
    work.ends()
    db.expire_all()
    assert db.exec(select(Alert)).one().state == "unconfirmed"


def test_a_danger_told_by_whoever_picks_up(work, db):
    work.presses()
    status, line = work.says("आग लग गई है")
    assert (status, line) == ("done", say("hi-IN", "danger_to_check"))
    assert db.exec(select(Alert)).one()


# No more calls


@pytest.mark.parametrize("language", LANGUAGES)
def test_do_not_call_me_in_every_language(work, sarvam, db, language):
    worker = db.get(Worker, work.asha)
    worker.language = language
    db.add(worker)
    db.commit()
    work.presses()
    # Also while Sarvam cannot be reached.
    sarvam.fail_on = {"decide"}
    words = round_words.ready(language, "no_calls")["says"]
    assert work.says(words) == ("done", last("no_calls", language))
    db.expire_all()
    assert db.get(Worker, work.asha).no_calls


@pytest.mark.parametrize("words", [
    "मुझे फोन मत करो", "मुझे फ़ोन मत करो।", "अब कॉल मत करना", "Please don't call me again", "Stop calling me!", "আমাকে আর ফোন করবেন না", "मला फोन करू नका",
    "મને ફોન ના કરતા", "ਮੈਨੂੰ ਫ਼ੋਨ ਨਾ ਕਰੋ", "எனக்கு போன் பண்ணாதீங்க", "నాకు ఫోన్ చేయవద్దు", "ನನಗೆ ಫೋನ್ ಮಾಡಬೇಡಿ", "എന്നെ വിളിക്കരുത്", "ମୋତେ ଫୋନ କରନ୍ତୁ ନାହିଁ",
])
def test_short_ways_to_say_do_not_call_me(work, sarvam, db, words):
    work.presses()
    work.proves()
    sarvam.fail_on = {"decide"}
    assert work.says(words) == ("done", last("no_calls"))
    db.expire_all()
    assert db.get(Worker, work.asha).no_calls


@pytest.mark.parametrize("words", ["सीमेंट वाले को फोन मत करो", "Do not call the supplier", "मुझे फोन करो", "फोन", "Call me again", "उसने मुझे फोन मत करो बोला", "", "मुझे"])
def test_other_words_about_calls_switch_nobody_off(words):
    assert not round_words.asks_for_no_calls(words)


def test_do_not_call_me_in_the_middle_ends_every_call(work, client, db):
    work.is_asked()
    assert work.says("मुझे फ़ोन मत करना", no_calls=0.95) == ("done", last("no_calls"))
    work.ends()
    report = Report(draft_id="r", worker_id=work.asha, topic="advance", routed_to="manager", said="x", amount_paise=200_000)
    db.add(report)
    db.commit()
    client.post(f"/answers/report/{report.id}", data={"decision": "approved"})
    assert client.post(f"/answers/report/{report.id}/call").status_code == 409
    assert "Wants no calls" in on_the_page(work.page)
    assert "Asked for no more calls" in client.get(f"/workers/{work.asha}").text
    # A new task does not ring them either.
    client.post("/plan", data={f"work-{work.asha}": "Clean the roof"})
    assert work.presses() == 409
    work.wait_until(on_day(17))
    assert len(work.rung) == 2
    # Only a person switches it back.
    client.post(f"/workers/{work.asha}/calls-again")
    work.wait_until(on_day(18))
    assert len(work.rung) == 3


def test_do_not_call_me_stops_what_waits(work, client, db):
    """They say it in a call back, and the call about the task is not made any more."""
    work.phones.calls_back = True
    report = Report(draft_id="r", worker_id=work.asha, topic="advance", routed_to="manager", said="x", amount_paise=200_000)
    db.add(report)
    db.commit()
    client.post(f"/answers/report/{report.id}", data={"decision": "approved"})
    client.post(f"/answers/report/{report.id}/call")
    work.presses()
    assert work.rung == [ASHA] and work.call().status == "waiting"
    answer = db.exec(select(Answer)).one()
    work.sarvam.script = {"no_calls": 0.95}
    heard = client.post("/tools/call-back-answer", json={"call_back_id": str(answer.id), "language_name": "", "words": "फिर कभी फ़ोन मत करना"}, headers=BEARER)
    assert heard.json()["status"] == "done"
    assert work.call().status == "no_calls"
    work.wait_until(on_day(17))
    assert work.rung == [ASHA]


def test_only_the_manager_switches_calls_on_again(work, client, db):
    worker = db.get(Worker, work.asha)
    worker.no_calls = True
    db.add(worker)
    db.commit()
    sign_in_as(client, SUPERVISOR)
    assert client.post(f"/workers/{work.asha}/calls-again").status_code == 403


# When the phone may ring


def test_nobody_is_called_unless_it_is_switched_on(work, phones):
    phones.goes_round = False
    assert work.presses() == 409
    work.wait_until(on_day(17))
    assert not phones.calls
    assert "switched off" in work.page and "Call now" not in work.page
    needs = {"outbound_calls": "on", "public_address": "https://site.example", "voice_agents_org_id": "o", "voice_agents_workspace_id": "w", "outbound_app_id": "a",
             "outbound_app_version": "1", "outbound_connection_id": "c", "outbound_number": "1", "sarvam_voice_agents_api_key": "k"}
    assert not Outbound(Settings(_env_file=None, **needs)).goes_round
    assert Outbound(Settings(_env_file=None, **needs, work_round="on")).goes_round
    assert not Outbound(Settings(_env_file=None, work_round="on")).goes_round


@pytest.mark.parametrize(("written", "minutes"), [("16:00", 960), ("15:30", 930), ("4pm", 960), ("25:00", 960), ("", 960)])
def test_the_time_in_the_settings(written, minutes):
    assert Outbound(Settings(_env_file=None, work_round_at=written)).asks_at == minutes


def test_the_afternoon_asks_everyone_one_after_the_other(work, phones):
    second = work.adds("Bina", 2002, "+15550100002")
    work.adds("Chetan", 2003, "+15550100003", agreed=False)
    work.wait_until(on_day(15, 59))
    assert not phones.calls
    work.wait_until(on_day(16))
    assert work.rung == [ASHA]
    work.wait(1)
    assert work.rung == [ASHA]
    work.ends("no_answer")
    work.wait(1)
    assert work.rung == [ASHA, "+15550100002"]
    assert work.call(second).kind == "both"
    work.ends("no_answer", second)
    # Ten minutes lie between two calls to one worker.
    work.wait(5)
    assert len(work.rung) == 2
    work.wait(10)
    assert work.rung[2:] == [ASHA]
    assert "has not agreed to calls" in on_the_page(work.page, "Chetan")


def test_nobody_else_is_called_while_they_talk(work):
    second = work.adds("Bina", 2002, "+15550100002")
    work.wait_until(on_day(16))
    work.proves()
    work.says("देखते हैं")
    # The next look comes in the middle of the talk.
    work.wait(2)
    assert work.rung == [ASHA] and "Asha" in work.page
    work.says("आधा हुआ है", state={"half": 0.9})
    work.wait(1)
    work.ends()
    work.wait(1)
    assert work.rung == [ASHA, "+15550100002"] and work.call(second).status == "calling"


def test_a_talk_whose_end_was_never_told(work):
    work.presses()
    work.proves()
    work.wait_until(on_day(16))
    assert work.call().tries[0]["result"] == "told" and len(work.rung) == 2


def test_words_after_the_goodbye(work, db):
    work.is_asked()
    work.says("काम पूरा हो गया", state={"done": 0.95})
    assert work.says("काम पूरा हो गया") == ("done", round_words.line("hi-IN", "bye"))
    assert work.says("यहाँ आग लग गई है") == ("done", say("hi-IN", "danger_to_check"))
    assert db.exec(select(Alert)).one().said == "यहाँ आग लग गई है"


def test_never_at_night(work, phones):
    phones.asks_at = 5 * 60
    work.wait_until(on_day(6, 59))
    assert not phones.calls
    work.wait_until(on_day(7))
    assert len(phones.calls) == 1
    work.ends("no_answer")
    work.wait_until(on_day(21))
    assert len(phones.calls) == 1


def test_an_emergency_goes_first(work, phones, db):
    db.add(Emergency(id="e", site_id=1, text="Fire", texts={}, state="calling", created_at=on_day(16)))
    db.commit()
    work.wait_until(on_day(16))
    assert ASHA not in work.rung


def test_the_limit_for_the_day_is_shared(work, phones):
    phones.most_a_day = 0
    work.wait_until(on_day(16))
    assert not phones.calls and "the limit for today is reached" in on_the_page(work.page)


def test_a_test_list_lets_nobody_else_through(work, phones):
    phones.test_numbers = frozenset(["+15550999999"])
    work.wait_until(on_day(16))
    assert not phones.calls and "not on the test list" in on_the_page(work.page)


def test_whoever_is_on_leave_is_not_asked(work, db, phones):
    db.add(Report(draft_id="l", worker_id=work.asha, topic="leave", routed_to="manager", said="x", status="approved", leave_from=TODAY, leave_to=TODAY))
    db.commit()
    work.wait_until(on_day(16))
    assert not phones.calls and "On leave" in on_the_page(work.page)


def test_a_call_that_cannot_be_sent_is_no_call(work, phones):
    phones.broken = True
    work.presses()
    assert work.call().tries == [] and "Call now" in work.page and "Call not sent" in on_the_page(work.page)
    phones.broken = False
    work.wait_until(on_day(16))
    assert len(work.call().tries) == 1


def test_a_result_that_never_came(work):
    work.presses()
    work.wait(60)
    assert work.call().tries[0]["result"] == "failed"


# The demo


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "")
    app = make_demo(tmp_path)
    with TestClient(app) as visitor:
        visitor.get("/today")
        yield visitor


EXAMPLE = giving_work.EXAMPLES


def playing(demo, name, act="", words=""):
    """The visitor plays a worker, up to the page after it."""
    row = next(row for row in re.findall(r"<tr>.*?</tr>", demo.get("/work-round").text, re.S) if f">{name}<" in row)
    path = re.search(r'action="(/work-round/\d+)/call"', row)[1]
    assert demo.post(f"{path}/call").status_code == 200
    return path


def plays(demo, path, words="", act="say"):
    return unescape(demo.post(f"{path}/play", data={"act": act, "words": words}).text)


@pytest.mark.parametrize("code", ["hi-IN", "en-IN"])
def test_the_ready_sentence_gives_work_without_a_key(demo, code):
    first = unescape(demo.post("/work-round/turns", data={"turn_id": str(uuid4()), "words": EXAMPLE[code]}).text)
    assert round_words.line(code, "give_confirm") in first
    assert "Bikash Mondal" in first and "In place of:" in first
    last = demo.post("/work-round/turns", data={"turn_id": str(uuid4()), "words": "yes", "pending": kept(first)["pending"], "language": code}).text
    # The worker hears it in Bengali, also without a key.
    assert "Tie the steel for the stairs সিঁড়ির রড বাঁধা" in on_the_page(unescape(last), "Bikash Mondal")


def test_a_visitor_plays_both_calls(demo):
    demo.post("/work-round/turns", data={"turn_id": str(uuid4()), "words": EXAMPLE["en-IN"]})
    path = playing(demo, "Kamla Sahu")
    page = plays(demo, path, act="pick_up")
    ready = re.findall(r'name="words" value="([^"]+)"', page)
    assert SPOKEN not in page
    page = plays(demo, path, ready[0])
    assert "पुट्टी" in page
    plays(demo, path, "धन्यवाद")
    assert demo.post(f"{path}/call").status_code == 200
    page = plays(demo, path, act="pick_up")
    page = plays(demo, path, ready[0])
    assert round_words.line("hi-IN", "ask", task="पहली मंज़िल की दीवार पर पुट्टी लगाना") in page
    half = round_words.ready("hi-IN", "half")["says"]
    assert half in page
    assert round_words.line("hi-IN", "offer_material", what="सीमेंट") in plays(demo, path, half)
    assert round_words.line("hi-IN", "material_asked", what="सीमेंट") in plays(demo, path, YES)
    assert "Half done" in demo.get("/work-round").text


def test_the_demo_never_reaches_a_phone(demo, engine):
    playing(demo, "Kamla Sahu")
    state = demo.app.state
    assert not state.outbound.ready and not state.outbound.goes_round
    task_call.place_calls(state.engine, state.outbound, on_day(17))
    with Session(state.engine) as session:
        assert session.exec(select(TaskCall).where(TaskCall.mode != "demo", TaskCall.status == "calling")).first() is None


def test_a_played_call_is_only_in_the_demo(work, client):
    work.presses()
    assert client.get(f"/work-round/{work.line().id}/play").status_code == 404
    assert client.post(f"/work-round/{work.line().id}/play", data={"act": "pick_up"}).status_code == 404


def test_a_real_call_is_never_played(work, client, monkeypatch):
    work.presses()
    monkeypatch.setattr(client.app.state, "demo", True)
    assert client.post(f"/work-round/{work.line().id}/play", data={"act": "pick_up"}).status_code == 404


def test_words_of_a_worker_stay_on_the_site(work, engine):
    work.is_asked()
    work.says("आधा हुआ है", state={"half": 0.9})
    elsewhere = work.db.exec(select(Site)).first().id + 1
    for sees, found in (({}, 1), ({"site": 1}, 1), ({"site": elsewhere}, 0), ({"site": 1, "no_money": True}, 0)):
        with Session(engine) as session:
            session.info.update(sees)
            assert len(session.exec(select(TaskCall)).all()) == found, sees


# What is kept


def test_whoever_is_removed_leaves_no_words(work, client, db):
    work.is_asked()
    work.says("आधा हुआ है", state={"half": 0.9})
    work.ends()
    client.post(f"/workers/{work.asha}/left")
    client.post(f"/workers/{work.asha}/erase")
    assert work.call().said == ""


def test_old_calls_go_with_the_old_plans(work, db):
    site = db.exec(select(Site)).first()
    site.keep_months = 6
    db.add(site)
    db.add(TaskCall(worker_id=work.asha, day=TODAY - timedelta(days=200), text=TASK, language="hi-IN", said="पुरानी बात"))
    db.add(TaskCall(worker_id=work.asha, day=TODAY, text=TASK, language="hi-IN"))
    db.commit()
    remove_old(db.get_bind(), FRIDAY)
    db.expire_all()
    assert [call.day for call in db.exec(select(TaskCall))] == [TODAY]


def test_every_step_is_in_the_change_log(work, db):
    work.is_asked()
    work.says("काम पूरा हो गया", state={"done": 0.95})
    written = [change.what for change in db.exec(select(Change).order_by(Change.id))]
    who = "Asha, ID 2001"
    assert written[-4:] == [f"Asked the voice agent to call {who} about their work", *[f"Called {who} about their work"] * 2, f"{who} said that their work is done"]


# In Hindi


def test_everything_is_in_hindi(work, client, db, phones, sarvam):
    client.post("/language", data={"language": "hi"})
    pages = [work.page, work.gives(BOTH, RAMESH, SUNITA)]
    pages.append(work.gives(YES, **kept(pages[-1])))
    sarvam.fail_on = {"extract"}
    pages.append(work.gives(BOTH, RAMESH))
    sarvam.fail_on = set()
    for number, name in enumerate(work_round.STATES):
        worker = work.adds(f"Person {name}", 3000 + number, f"+1555019{number:04d}")
        db.add(TaskCall(worker_id=worker, day=TODAY, text=TASK, language="hi-IN", state=name if name in ("done", "half", "stuck", "not_started", "to_check") else ""))
    db.commit()
    for result in task_call.STATUS:
        call = db.exec(select(TaskCall).order_by(TaskCall.id)).first()
        call.tries, call.status = [{"at": FRIDAY.isoformat(), "result": result}], result
        db.add(call)
        db.commit()
        pages.append(work.page)
    phones.test_numbers = frozenset()
    pages.append(work.page)
    phones.test_numbers, phones.goes_round = None, False
    pages.append(work.page)
    phones.goes_round, phones.most_a_day = True, 0
    pages.append(work.page)
    known = words_of_people(db)
    for page in pages:
        assert left_in_english(page.replace("&#39;", "'"), known) == []


def test_the_played_call_is_in_hindi(demo):
    demo.post("/language", data={"language": "hi"})
    page = demo.get("/work-round").text
    path = re.search(r'action="(/work-round/\d+)/call"', page)[1]
    pages = [page, demo.post(f"{path}/call").text, plays(demo, path, act="no_answer"), demo.post(f"{path}/call").text, plays(demo, path, act="pick_up")]
    with Session(demo.app.state.engine) as session:
        known = words_of_people(session)
    ready = re.findall(r'name="words" value="([^"]+)"', pages[-1])
    pages += [plays(demo, path, ready[0]), plays(demo, path, "हम्म")]
    for page in pages:
        assert left_in_english(page, known) == []
