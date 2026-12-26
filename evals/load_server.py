"""The app for the load test: many workers, and a stand-in for Sarvam that waits as long as the real one does.

evals/load.py starts it in a process of its own.
"""

import faulthandler
import random
import re
import signal
import sys
import time

import uvicorn
from sqlmodel import Session, select

from app.config import Settings
from app.conversation import topic_questions
from app.db import make_engine
from app.main import create_app
from app.models import Site, Worker
from app.parts import PartsShape
from app.sarvam import Heard

SECRET, PASSWORD = "load-test", "load-test-password"
WORKERS = 5000
# Middle and slow seconds of the real ones, from docs/benchmarks.md.
WAITS = {"decide": (0.2, 0.4), "extract": (0.3, 0.5), "translate": (0.9, 1.0)}
FULL = {"day": "today", "part": "full", "overtime_said": True, "overtime_hours": 2, "overtime_minutes": 0}


def phone_of(worker: int) -> str:
    return f"+9100000{worker:05d}"


class StandIn:
    """Knows two sentences: a full day with overtime, and a number of helmets."""

    ready = True

    @staticmethod
    def wait(step: str) -> None:
        middle, slow = WAITS[step]
        # About one in twenty takes as long as the slow end or longer.
        time.sleep(middle * random.lognormvariate(0, 0.6 * (slow / middle - 1)))

    @staticmethod
    def topic(said: str) -> str:
        return "tools" if "हेलमेट" in said else "attendance"

    def decide(self, state, questions):
        self.wait("decide")
        found = self.topic(str(state))
        known = topic_questions()
        return {
            key: dict.fromkeys(asked["criteria"], 0.0) if asked["type"] == "choice" else 0.95 if key == found and key in known else 0.02
            for key, asked in questions.items()
        }

    def extract(self, instructions, said, shape, seconds=0):
        self.wait("extract")
        if shape is PartsShape:
            return shape(things=1, parts=[{"words": said, "topic": self.topic(said), "for_other": False}])
        if "overtime_hours" in shape.model_fields:
            return shape(**FULL)
        many = int(re.search(r"\d+", said)[0])
        item = {"item": "Helmet", "name_said": "हेलमेट", "count": many, "summary": said, "summary_en": f"Needs {many} helmets"}
        return shape(items=[item])

    def translate(self, text, source, target):
        self.wait("translate")
        return text

    def retell(self, said, source, target):
        return self.translate(said, source, target)

    def transcribe(self, audio, mime, language):
        return Heard("", language)

    def speak(self, text, language, codec="wav"):
        return []


def main() -> None:
    # kill -USR1 shows where every thread is.
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    file, port = sys.argv[1], int(sys.argv[2])
    engine = make_engine(f"sqlite:///{file}")
    with Session(engine) as session:
        if session.exec(select(Worker.id)).first() is None:
            session.add(Site(id=1, name="Neem Tower"))
            session.commit()
            for at in range(1, WORKERS + 1):
                worker = Worker(number=1000 + at, name=f"Worker {at}", phone=phone_of(at), language="hi-IN", site_id=1, verified=True)
                session.add(worker)
            session.commit()
    settings = Settings(_env_file=None, agent_secret=SECRET, console_password=PASSWORD, morning_summary="off")
    uvicorn.run(create_app(settings, engine=engine, sarvam=StandIn()), port=port, log_level="error", access_log=False)


if __name__ == "__main__":
    main()
