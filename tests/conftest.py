import re
import time
from contextlib import contextmanager
from datetime import datetime
from shutil import copy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import public_demo
from app.ask import LOOK_FIRST
from app.config import SITE_TIMEZONE, Settings
from app.db import make_engine
from app.deps import site_now
from app.main import create_app
from app.models import Call, Supervisor, Worker
from app.outbound import CallsNotSent
from app.parts import SORTED, PartsShape
from app.passwords import hash_password
from app.samples import BY_WORDS, WithSamples, plain
from app.sarvam import Heard, SarvamUnavailable, note_answer, time_left
from app.sites import work_in
from app.topics import TOPICS, IdentityShape, VisitShape

SECRET = "agent-test"
BEARER = {"Authorization": f"Bearer {SECRET}"}
SIGNING_SECRET = "whsec_test"
PASSWORD = "manager-password"
SUPERVISOR = "supervisor-password"
SUPERVISOR_HASH = hash_password(SUPERVISOR)
PIN = "246810"
FRIDAY = datetime(2026, 12, 25, 18, 0, tzinfo=SITE_TIMEZONE)


def without_chance(text) -> str:
    """The text without clock times, ids and the marks of files. They can hold any few digits by chance, like a PIN or an amount."""
    return re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|\b[0-9a-f]{32,}\b|\?v=\w+|(?<=:\d\d)\.\d{6}(?!\d)", "", str(text))


def as_shape(record, shape):
    """Tests write one item as it is, and a request for money without saying that it is one."""
    if "items" in shape.model_fields and "items" not in record:
        return {"items": [record]}
    if shape is VisitShape:
        return {"read_back": record["summary"]} | record
    if "wants_money_now" in shape.model_fields:
        return {"wants_money_now": True} | record
    return {key: value for key, value in record.items() if key != "wants_money_now"}


class FakeSarvam:
    """Plays back scripted answers, one script per recording."""

    ready = True

    def __init__(self):
        self.script = {}
        self.records = []
        self.calls = []
        self.fail_on = set()
        self.challan = None
        self.same = None
        self.samples = []
        self.cannot_copy = set()
        # What the managed agent looks up, what it answers one after the other, and what it was asked and told.
        self.looks, self.answers, self.asked, self.told, self.deleted = [], [], [], [], 0

    def _step(self, name):
        self.calls.append(name)
        if name in self.fail_on:
            raise SarvamUnavailable(name)

    def transcribe(self, audio, mime, language):
        self._step("transcribe")
        self.language_sent = language
        return Heard(self.script["said"], self.script.get("language", "hi-IN"))

    def dictate(self, audio, mime):
        self._step("dictate")
        return Heard(self.script["said"], self.script.get("language", "hi-IN"))

    def decide(self, state, questions):
        self._step("decide")
        answers = {}
        for key in questions:
            if key == "answer":
                options = dict.fromkeys(["yes", "no", "change", "unclear"], 0.0)
                answers[key] = options | self.script.get("answer", {"unclear": 1.0})
            elif key == "same":
                self.compared_with = questions[key]["criteria"]
                answers[key] = self.same or {"none": 1.0}
            elif questions[key]["type"] == "choice":
                answers[key] = dict.fromkeys(questions[key]["criteria"], 0.0) | self.script.get(key, {})
            else:
                answers[key] = self.script.get(key, 0.0)
        return answers

    def extract(self, instructions, said, shape, seconds=12):
        if shape is PartsShape:
            return self._split(said, shape)
        self._step("extract")
        self.said_to_extract = said
        if not self.records and shape in (IdentityShape, VisitShape):
            # Nothing in the words tells who they are.
            return shape(**{key: "" for key in shape.model_fields} | ({"about": "not_said", "rating": 0} if shape is VisitShape else {}))
        return shape(**as_shape(self.records.pop(0), shape))

    def _split(self, said, shape):
        """The parts of the script, or one part for the only topic. With more topics the split fails."""
        self._step("split")
        topics = [topic for topic in SORTED if self.script.get(topic, 0) >= 0.6] or ["not_clear"]
        parts = self.script.get("parts") or [(topic, said) for topic in topics]
        if "parts" not in self.script and len(topics) > 1:
            raise SarvamUnavailable("chat")
        return shape(things=len(parts), parts=[dict(zip(("topic", "words", "for_other"), (*part, False), strict=False)) for part in parts])

    def in_letters(self, typed):
        self._step("letters")
        return self.script.get("letters") or Heard(typed, "en-IN")

    def translate(self, text, source, target):
        self._step("translate")
        return f"[{target}] {text}"

    def retell(self, said, source, target):
        return self.translate(said, source, target)

    def read_challan(self, content, kind):
        self._step("read_challan")
        return "job-1"

    def read_paper(self, content, kind):
        self._step("read_paper")
        return "job-2"

    def challan_result(self, job_id):
        self._step("challan_result")
        return self.challan

    def speak(self, text, language, codec="wav"):
        self._step("speak")
        self.spoken = (text, language)
        return ["UklGRg=="]

    @contextmanager
    def agent(self, agent_id, use, afterwards=lambda task: task()):
        self._step("agent")
        try:
            self._use = use
            yield self
        finally:
            afterwards(self._delete)

    def _delete(self):
        self.deleted += 1

    def ask(self, words):
        self.asked.append(words)
        self.told += [self._use(name, given) for name, given in self.looks]
        self.looks = []
        # Asked to look first, it says the same again, unless the test has another answer.
        self.answer = self.answers.pop(0) if self.answers or words != LOOK_FIRST else self.answer
        return self.answer

    def speak_as(self, sample, text, language):
        self._step("speak_as")
        self.samples.append(sample)
        if language in self.cannot_copy:
            raise SarvamUnavailable("own voice")
        return b"ID3" + text.encode()


class TapSarvam(FakeSarvam):
    """Understands the ready sentences as the models do. The rest follows the script."""

    def __init__(self):
        super().__init__()
        self._known = WithSamples(None)
        self.wait = 0

    def decide(self, state, questions):
        saying = BY_WORDS.get(plain(state.get("worker_said", "")))
        if not saying:
            return super().decide(state, questions)
        self._answer("decide", "decisions")
        return self._known._decided(saying["finds"], questions)

    def extract(self, instructions, said, shape, seconds=12):
        filled = self._known._filled(said, shape)
        if filled is None:
            return super().extract(instructions, said, shape, seconds)
        self._answer("split" if shape is PartsShape else "extract", "chat")
        return filled

    def speak(self, *given):
        clips = super().speak(*given)
        note_answer("text to speech")
        return clips

    def _answer(self, step, name):
        self._step(step)
        time.sleep(self.wait)
        if (left := time_left()) is not None and left < 0:
            raise SarvamUnavailable(name)
        note_answer(name)


class FakeOutbound:
    def __init__(self):
        self.ready = True
        self.broken = False
        self.test_numbers = None
        self.at_once, self.a_minute, self.most_for_an_alert = 10, 40, 100
        self.calls_back, self.goes_round, self.asks_at, self.most_a_day = False, False, 16 * 60, 20
        self.calls = []

    def may_call(self, phone):
        return self.test_numbers is None or phone in self.test_numbers

    def call(self, phone, language, message, variables, proof=None, results="alert-call"):
        if self.broken:
            raise CallsNotSent
        self.calls.append({"phone": phone, "language": language, "message": message, "variables": variables, "proof": proof, "results": results})


@pytest.fixture
def phones():
    return FakeOutbound()


@pytest.fixture(scope="session", autouse=True)
def nothing_spoken_ahead():
    """A demo that runs beside a test would tap through the guided day in the middle of it. Its own tests start this by themselves."""

    async def nothing(_demo):
        pass

    with pytest.MonkeyPatch.context() as change:
        change.setattr(public_demo, "keep_the_news_ready", nothing)
        yield


@pytest.fixture(scope="session")
def empty_database(tmp_path_factory):
    file = tmp_path_factory.mktemp("empty") / "test.db"
    make_engine(f"sqlite:///{file}").dispose()
    return file


@pytest.fixture
def engine(tmp_path, empty_database):
    """A copy is faster than making every table again for each test."""
    copy(empty_database, tmp_path / "test.db")
    return make_engine(f"sqlite:///{tmp_path / 'test.db'}")


@pytest.fixture
def sarvam():
    return FakeSarvam()


async def no_watch(state):
    pass


@pytest.fixture
def visitor(engine, sarvam, phones, monkeypatch):
    monkeypatch.setattr("app.main.site_now", lambda: FRIDAY)
    # The tests look after the app themselves. In the background it could end a call in the middle of a test.
    monkeypatch.setattr("app.main.watch.keep_watch", no_watch)
    settings = Settings(
        _env_file=None,
        agent_secret=SECRET,
        webhook_signing_secret=SIGNING_SECRET,
        console_password=PASSWORD,
        guest_pin=PIN,
        manager_phone="+15550109999",
        morning_summary="off",
    )
    app = create_app(settings, engine=engine, sarvam=sarvam, outbound=phones)
    app.dependency_overrides[site_now] = lambda: FRIDAY
    with TestClient(app) as client:
        yield client


@pytest.fixture
def client(visitor):
    visitor.post("/login", data={"password": PASSWORD})
    return visitor


def sign_in_as(client, password):
    """A supervisor signs in with a name. The manager and a guest only have a password or a PIN."""
    name = ""
    if password == SUPERVISOR:
        name = "Kiran Rao"
        with Session(client.app.state.engine) as session:
            if session.exec(select(Supervisor).where(Supervisor.name == name)).first() is None:
                session.add(Supervisor(name=name, password_hash=SUPERVISOR_HASH))
                session.commit()
    client.post("/logout")
    return client.post("/login", data={"name": name, "password": password}, follow_redirects=False)


@pytest.fixture
def db(engine, client):
    with Session(engine) as session:
        work_in(session, 1)
        yield session


class Phone:
    def __init__(self, client, sarvam, caller):
        self.client, self.sarvam, self.caller = client, sarvam, caller
        self.ring()

    def ring(self):
        self.greeting = self.client.post("/voice/calls", data={"caller": self.caller}).text
        self.path = re.search(r"/voice/calls/[\w-]+/turns", self.greeting)[0]

    def send(self, turn_id=None):
        return self.client.post(
            self.path,
            data={"turn_id": turn_id or str(uuid4())},
            files={"audio": ("speech", b"sound", "audio/webm;codecs=opus")},
        )

    def speak(self, said, *records, topic=None, turn_id=None, **answers):
        """The agent hangs up after the last yes, so whoever speaks after that has rung again."""
        if self.state == "ended":
            self.ring()
        if topic:
            assert topic in TOPICS
            answers[topic] = 0.95
        self.sarvam.script = {"said": said, **answers}
        self.sarvam.records = list(records)
        response = self.send(turn_id)
        assert response.status_code == 200, response.text
        return response.text

    @property
    def state(self):
        with Session(self.client.app.state.engine) as session:
            call = session.get(Call, self.path.split("/")[3])
            return "danger" if call.danger else call.state

    def that_is_all(self, **more):
        return self.speak("बस, इतना ही", **more)

    def yes(self, *records, **more):
        """A yes to the question that is open. With none open the caller first says that this was all."""
        if self.state == "listening":
            self.that_is_all()
        return self.speak("हाँ", *records, **{"answer": {"yes": 0.97}} | more)

    def no(self):
        return self.speak("नहीं", answer={"no": 0.97})


def person(name="", site="", employee_id="", name_en=""):
    """What the model hears when a caller says who they are."""
    return {"name": name, "name_en": name_en, "site": site, "employee_id": employee_id}


@pytest.fixture
def call(client, sarvam, db):
    class Callers:
        def __call__(self, name="Ramesh Yadav"):
            if name == "unknown":
                return Phone(client, sarvam, "unknown")
            return self.by_id(db.exec(select(Worker).where(Worker.name == name)).one().id)

        def by_id(self, worker_id):
            return Phone(client, sarvam, str(worker_id))

    return Callers()


RAMESH = "+910000000001"


@pytest.fixture
def tool(client):
    def use(path, /, phone=RAMESH, interaction="20261225/abc-10:00:00", **fields):
        body = {"interaction_id": interaction, "phone": phone, **fields}
        response = client.post(f"/tools/{path}", json=body, headers=BEARER)
        assert response.status_code == 200, response.text
        return response.json()

    return use


OTHER_PHONE = "+15550107777"


@pytest.fixture
def stranger(call, client, sarvam, monkeypatch):
    """A call from a phone that belongs to nobody."""
    monkeypatch.setattr("app.voice.unused_phone", lambda _session: OTHER_PHONE)
    return call("unknown")


@pytest.fixture
def tell(tool, sarvam):
    def use(words, *records, topic=None, **script):
        more = {key: script.pop(key) for key in ("phone", "interaction") if key in script}
        if topic:
            script[topic] = 0.95
        sarvam.script, sarvam.records = script, list(records)
        return tool("request", words=words, **more)

    return use


@pytest.fixture
def yes(tool, sarvam):
    def use(draft="", *records, **more):
        """A yes to the question that is open. With none open the caller first says that this was all."""
        sarvam.script, sarvam.records = {}, list(records)
        asked = draft["draft_id"] if isinstance(draft, dict) else draft
        asked = asked or tool("request", finished=True, **more)["draft_id"]
        return tool("confirm", draft_id=asked, answer="yes", **more)

    return use
