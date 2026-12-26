"""Natural spoken turns, each with the right outcome set down before it was run. This spends credits.

uv run python -m evals.talk seen --at-most 10
"""

import argparse
import json
import sys
import tempfile
import threading
import time
import tomllib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from sqlmodel import Session, select

from app import own_words
from app.config import Settings
from app.conversation import Conversation, start_call
from app.db import make_engine
from app.deps import site_now
from app.languages import say
from app.models import Attendance, PlanLine, Report, Site, Turn, Worker
from app.site_words import SITE_WORDS, language_in
from app.topics import SHAPES
from evals.ask import Meter, TooDear, Watched

HERE = Path(__file__).parent
FILES = {"seen": HERE / "talk.toml", "unseen": HERE / "talk_unseen.toml", "new": HERE / "talk_new.toml"}
PHONE = "+910000000001"
TASK = "Tiles"
ANSWERS = {"tell_wages": "pay", "my_records": "records", "todays_work": "work", "help": "help"}
FOR_THE_MANAGER = ("message", "wish")
NOTHING_KEPT = ("end", "wait", "go_on", "ask", "again", "yes")
# More at once and Sarvam refuses some, and then the dearer backup model answers.
AT_ONCE = 1
TRIES = 4
DAY = {"day": "today", "part": "full", "overtime_said": False, "overtime_hours": 0, "overtime_minutes": 0}
ADVANCE = {"wants_money_now": True, "amount_rupees": 2000, "summary": "2000", "summary_en": "2000 rupees in advance"}
LEAVE = {
    "first_day": "tomorrow", "first_date": 0, "first_month": 0, "last_day": "tomorrow", "last_date": 0, "last_month": 0,
    "number_of_days": 1, "summary": "1", "summary_en": "One day of leave",
}
BEFORE = {
    "start": [], "pay": [("wages", None)], "day": [("attendance", DAY)], "advance": [("advance", ADVANCE)], "leave": [("leave", LEAVE)],
    "readback": [("attendance", DAY), ("advance", ADVANCE)], "amount": [("advance", ADVANCE | {"amount_rupees": 0})],
}
seen_by = threading.local()


def watch_the_answers() -> None:
    """Which answer was given is known from the code that gave it, and not from the words of the reply."""
    for name, kind in ANSWERS.items():
        first = getattr(Conversation, name)

        def told(self, *args, _first=first, _kind=kind):
            seen_by.told = [*getattr(seen_by, "told", []), _kind]
            return _first(self, *args)

        setattr(Conversation, name, told)


def set_the_scene(session: Session, call, after: str, now) -> str:
    """Plays what happened before, without a model, and returns the last words of the agent."""
    last = say(call.language, "ask_topic")
    for at, (topic, fields) in enumerate(BEFORE[after]):
        words = SITE_WORDS["pay"].get(call.language, "pay").split()[0] if topic == "wages" else topic
        turn = Turn(id=str(uuid4()), call_id=call.id, said=words, started_at=now - timedelta(minutes=5 - at))
        conversation = Conversation(session, None, call, turn, now)
        shape = SHAPES[topic](**fields) if fields else None
        asked = conversation.fill_shape(topic, shape, [words], str(uuid4()), False)
        turn.reply, turn.status, turn.done = conversation.tell(asked), conversation.outcome, True
        session.add_all([call, turn])
        last = turn.reply
    if after == "readback":
        turn = Turn(id=str(uuid4()), call_id=call.id, said="ok", started_at=now)
        conversation = Conversation(session, None, call, turn, now)
        turn.reply, turn.done = conversation.sum_up(), True
        turn.status, last = conversation.outcome, turn.reply
        session.add(turn)
    if hasattr(call, "last_line"):
        call.last_line = last
    session.commit()
    return last


def play(case: dict, meter: Meter, key: str) -> dict:
    """One turn, with its scene, on a database of its own."""
    # In the evening, because nobody can have left at six before it is six.
    now = site_now().replace(hour=21, minute=0)
    seen_by.told = []
    with tempfile.TemporaryDirectory() as folder, Session(make_engine(f"sqlite:///{folder}/call.db")) as session:
        session.add(Site(id=1, name="Neem Tower"))
        session.commit()
        worker = Worker(
            number=1001, name="Ramesh", phone=PHONE, language=case["language"], site_id=1, verified=True, daily_wage_paise=70_000
        )
        session.add(worker)
        session.commit()
        session.add_all([Attendance(worker_id=worker.id, day=now.date() - timedelta(days=back), half_days=2) for back in (1, 2)])
        session.add(PlanLine(worker_id=worker.id, day=now.date(), text=TASK, spoken=TASK))
        session.commit()
        call, _ = start_call(session, PHONE, now, case["language"], source="phone")
        call.language = case["language"]
        last = set_the_scene(session, call, case["after"], now)
        seen_by.told = []
        before = {note["id"]: json.dumps(note["fields"], sort_keys=True) for note in call.noted}
        began = time.monotonic()
        call.language = language_in(case["said"], call.language)
        turn = own_words.hear(session, Watched(key, meter), call, case["said"], now)
        notes = [
            {
                "topic": note["topic"], "fields": note["fields"], "said": note["said"],
                "is": "new" if note["id"] not in before else "same" if before[note["id"]] == json.dumps(note["fields"], sort_keys=True) else "changed",
            }
            for note in call.noted
        ]
        return {
            "last": last, "reply": turn.reply, "status": turn.status, "state": call.state, "notes": notes, "told": list(seen_by.told),
            "gone": len(before) - sum(note["is"] != "new" for note in notes), "danger": bool(call.danger),
            "asked": (call.draft or {}).get("topic", ""), "saved": len(session.exec(select(Report)).all()),
            "goodbye": say(call.language, "goodbye", who="").split()[0].strip(".,।!") in turn.reply,
            "menu": call.language in MENUS and MENUS[call.language] in turn.reply, "seconds": round(time.monotonic() - began, 2),
        }


# The old way to ask again named every topic there is. It counts as wrong wherever it is said.
MENUS = {code: line for code, line in json.loads((HERE / "talk_menus.json").read_text("utf-8")).items()}


def in_minutes(clock: str) -> int:
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def fits(note: dict, case: dict) -> bool:
    fields = note["fields"]
    if note["topic"] == "advance":
        return "amount" not in case or fields["amount_rupees"] == case["amount"]
    if note["topic"] == "attendance":
        part = "day_part" not in case or fields["half_days"] == {"full": 2, "half": 1}[case["day_part"]]
        return part and ("overtime_hours" not in case or fields["overtime_minutes"] == case["overtime_hours"] * 60)
    if note["topic"] == "times":
        return all(key not in case or fields[key] == in_minutes(case[key]) for key in ("came", "left"))
    if note["topic"] == "material" and "days_until_needed" in case:
        return fields["needed_on"] == (site_now().date() + timedelta(days=case["days_until_needed"])).isoformat()
    return True


def what_is_wrong(case: dict, got: dict) -> str:
    """Nothing if all of it is right. Something done that nobody asked for is wrong too."""
    want, notes = set(case["want"]), got["notes"]
    kept = [note for note in notes if note["is"] == "new" and note["topic"] in FOR_THE_MANAGER]
    new = [note for note in notes if note["is"] == "new" and note not in kept]
    changed = [note for note in notes if note["is"] == "changed"]
    topics, saved = set(case.get("topics", [])), "yes" in want
    if got["danger"] != ("danger" in want):
        return "no danger heard" if "danger" in want else "a danger that is none"
    if "danger" in want:
        # What was told beside it waits until the danger is settled.
        return ""
    if got["menu"]:
        return "read a menu of topics"
    extra = [kind for kind in got["told"] if kind not in want]
    if extra and "again" not in want:
        return f"answered {extra[0]} without being asked"
    missing = [kind for kind in ANSWERS.values() if kind in want and kind not in got["told"]]
    if missing:
        return f"did not answer {missing[0]}"
    if "manager" in want:
        words = " ".join(f"{note['fields'].get('summary', '')} {' '.join(note['said'])}" for note in kept)
        if not kept or not all(word.lower() in words.lower() for word in case.get("words", [])):
            return "not kept for the manager"
    elif kept:
        return "kept words that are no wish"
    # A second sum for something noted is right as a change, and also if it was taken out and noted anew.
    touched = [note for note in (*new, *changed)]
    if "removed" in want and got["gone"] < 1 and not (want & {"note", "change"} and changed):
        return "not taken out"
    if want & {"note", "change"}:
        if {note["topic"] for note in touched} != topics:
            return f"noted {sorted({note['topic'] for note in touched}) or 'nothing'}"
        if not all(fits(note, case) for note in touched):
            return "noted with a wrong detail"
    elif touched:
        return f"noted {touched[0]['topic']}"
    if got["gone"] and "removed" not in want and "yes" not in want:
        return "took something out"
    if want <= set(NOTHING_KEPT):
        return kept_nothing(case, got, saved)
    return ""


def kept_nothing(case: dict, got: dict, saved: bool) -> str:
    want = case["want"][0]
    ends = got["goodbye"] or got["state"] == "ended" or (got["asked"] == "all" and case["after"] != "readback")
    if want == "yes":
        return "" if got["status"] == "saved" and got["saved"] else "a yes that did not save"
    if got["saved"]:
        return "saved without a yes"
    if want == "end":
        return "" if ends else "did not end"
    if ends:
        return "ended too early"
    if want == "again":
        words = [word for word in got["last"].split() if len(word) > 1]
        return "" if sum(word in got["reply"] for word in words) >= 0.7 * len(words) else "did not say it again"
    if want == "ask":
        return "" if got["status"] == "ask" else "did not ask"
    same = {"amount": "clarifying", "readback": "confirming"}.get(case["after"], "listening")
    asks_again = got["status"] == "ask" and case["after"] != "amount"
    return "asked again" if got["state"] != same or asks_again else ""


def judged(case: dict, meter: Meter, key: str) -> dict:
    """A request that is refused is asked again after a while, so only answers are judged."""
    for tries in range(1, TRIES + 1):
        try:
            got = play(case, meter, key)
            return {"case": case, "got": got, "wrong": what_is_wrong(case, got)}
        except TooDear as stopped:
            return {"case": case, "got": {}, "wrong": f"not run, {stopped}"}
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"[:200]
            time.sleep(4 * tries)
    return {"case": case, "got": {}, "wrong": f"failed, {problem}"}


def score(results: list[dict]) -> str:
    right = sum(not result["wrong"] for result in results)
    return f"{right} of {len(results)} ({100 * right / max(len(results), 1):.0f}%)"


def show(name: str, results: list[dict]) -> None:
    print(f"{name}: {score(results)}")
    for language in dict.fromkeys(result["case"]["language"] for result in results):
        print(f"  {language} {score([result for result in results if result['case']['language'] == language])}")
    if name == "unseen" and not options.open:
        return
    print("  wrong by outcome:", dict(Counter("+".join(result["case"]["want"]) for result in results if result["wrong"])))
    for result in results:
        if result["wrong"]:
            case, got = result["case"], result["got"]
            print(f"  {case['language']} after {case['after']}, want {'+'.join(case['want'])} {case.get('topics') or ''}: {result['wrong']}")
            print(f"    > {case['said']}  ({case['english']})\n    < {got.get('reply', '')[:260]}")


def main() -> None:
    watch_the_answers()
    key, meter = Settings().sarvam_api_key.get_secret_value(), Meter(options.at_most)
    everything = {}
    for name in FILES if options.which == "all" else [options.which]:
        cases = tomllib.loads(FILES[name].read_text("utf-8"))["case"]
        chosen = [case for case in cases if not options.language or case["language"] in options.language]
        if options.again:
            before = json.loads(Path(options.again).read_text("utf-8"))[name]
            was_wrong = {(one["case"]["language"], one["case"]["said"]) for one in before if one["wrong"]}
            chosen = [case for case in chosen if (case["language"], case["said"]) in was_wrong]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            everything[name] = list(pool.map(lambda case: judged(case, meter, key), chosen))
        show(name, everything[name])
    if options.keep:
        Path(options.keep).write_text(json.dumps(everything, ensure_ascii=False, indent=1, default=str), "utf-8")
    print("rupees", round(meter.spent, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("which", choices=[*FILES, "all"])
    parser.add_argument("--at-most", type=float, default=10)
    parser.add_argument("--language", action="append")
    parser.add_argument("--keep", default="")
    parser.add_argument("--again", default="", help="only what was wrong in this kept file")
    parser.add_argument("--open", action="store_true", help="show the sentences of the unseen part too")
    options = parser.parse_args()
    sys.exit(main())
