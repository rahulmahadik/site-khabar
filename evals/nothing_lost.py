"""Whole short calls that ask one thing: does everything the caller said reach the manager? This spends credits.

uv run python -m evals.nothing_lost --at-most 4
uv run python -m evals.nothing_lost --at-most 4 --unknown
uv run python -m evals.nothing_lost --at-most 2 --cases evals/nothing_lost_new.toml
"""

import argparse
import json
import sys
import tempfile
import time
import tomllib
from collections import Counter
from datetime import timedelta
from pathlib import Path

from sqlmodel import Session, select

from app import own_words
from app.config import Settings
from app.conversation import start_call
from app.db import make_engine
from app.deps import site_now
from app.models import Alert, Attendance, DayTimes, Report, Review, Site, Turn, Visit, Worker, utc_now
from app.site_words import SITE_WORDS
from evals.ask import Meter, TooDear, Watched
from evals.talk import PHONE, set_the_scene

OTHER_PHONE = "+910000000002"
CASES = Path(__file__).parent / "nothing_lost.toml"
# A record of one of these for words that said nothing of the kind is wrong too.
EXACT = {"attendance", "times", "transport", "advance", "leave", "cancel", "correction"}
MOST_ANSWERS, TRIES = 5, 4


def what_the_manager_has(session: Session, call_id: str, now) -> list[tuple[str, str]]:
    """Every record of the call with all of its text."""
    found = [(report.topic, report.model_dump_json()) for report in session.exec(select(Report).where(Report.call_id == call_id))]
    found += [(review.topic, json.dumps(review.draft, ensure_ascii=False, default=str)) for review in session.exec(select(Review).where(Review.call_id == call_id))]
    found += [("message", visit.model_dump_json()) for visit in session.exec(select(Visit).where(Visit.call_id == call_id))]
    found += [("danger", alert.said) for alert in session.exec(select(Alert).where(Alert.call_id == call_id, Alert.state != "taken_back"))]
    found += [("attendance", "") for _ in session.exec(select(Attendance).where(Attendance.day == now.date()))]
    return found + [("times", "") for _ in session.exec(select(DayTimes))]


def has(records: list[tuple[str, str]], fact: list[str]) -> bool:
    places, forms = fact[0].split(), fact[1:]
    return any(
        (topic in places or ("manager" in places and topic not in EXACT and topic != "danger")) and (not forms or any(form.lower() in text.lower() for form in forms))
        for topic, text in records
    )


def noted(call) -> list[tuple[str, str]]:
    notes = [(note["topic"], json.dumps(note, ensure_ascii=False, default=str)) for note in call.noted]
    return notes + ([("danger", call.danger["said"])] if call.danger else [])


def play(case: dict, meter: Meter, key: str, unknown: bool = False) -> dict:
    now, language, after = site_now().replace(hour=21, minute=0), case["language"], case.get("after", "start")
    facts = case.get("facts", [])
    with tempfile.TemporaryDirectory() as folder, Session(make_engine(f"sqlite:///{folder}/call.db")) as session:
        session.add(Site(id=1, name="Neem Tower"))
        session.commit()
        worker = Worker(number=1001, name="Ramesh", phone=PHONE, language=language, site_id=1, verified=True, daily_wage_paise=70_000)
        session.add(worker)
        session.commit()
        session.add_all([Attendance(worker_id=worker.id, day=now.date() - timedelta(days=back), half_days=2) for back in (1, 2)])
        session.commit()
        call, _ = start_call(session, OTHER_PHONE if unknown else PHONE, now, language, source="phone")
        call.language = language
        set_the_scene(session, call, after, now)
        for turn in session.exec(select(Turn).where(Turn.call_id == call.id)):
            # The scene is set on the clock of the site, and turns run on the clock of the world.
            turn.started_at = utc_now() - timedelta(minutes=5)
        session.commit()
        sarvam, lines = Watched(key, meter), []

        def say(words: str):
            # Nobody answers in the same second.
            for turn in ([last] if (last := own_words.last_turn(session, call)) else []):
                turn.started_at -= timedelta(minutes=1)
            turn = own_words.hear(session, sarvam, call, words, now)
            lines.append((words, turn.status, turn.reply))
            return turn

        turn = say(case["said"])
        if unknown and not call.danger:
            # The agent asks who is calling, and the ID is all they say after it.
            turn = say("1001")
        first = {"status": turn.status, "notes": noted(call), "asks": bool(call.danger) or turn.status == "ask"}
        for _ in range(MOST_ANSWERS):
            if call.danger or (call.draft or {}).get("offered"):
                turn = say(SITE_WORDS["yes"][language][0] if facts else SITE_WORDS["no"][language][0])
            elif turn.status == "ask":
                turn = say(case["said"] if facts else SITE_WORDS["all"][language][0])
            else:
                break
        for _ in range(3):
            if call.state == "ended" or (not call.noted and call.state == "listening"):
                break
            turn = say(SITE_WORDS["yes" if call.state == "confirming" else "all"][language][0])
        return {"first": first, "lines": lines, "kept": what_the_manager_has(session, call.id, now), "left": len(call.noted)}


def what_is_wrong(case: dict, got: dict) -> str:
    """Nothing, if all of it reached the manager and nothing was made up."""
    facts, first, kept = case.get("facts", []), got["first"], got["kept"]
    given = {"attendance"} if case.get("after") == "day" else set()
    if given and not has(kept, ["attendance"]):
        return "took out what was noted before"
    if case.get("ask"):
        return "" if first["asks"] or first["notes"] else "passed over in silence"
    if not first["asks"] and not all(has(first["notes"] + kept, fact) for fact in facts):
        return "passed over in silence"
    if got["left"] or not all(has(kept, fact) for fact in facts):
        return "lost by the end"
    allowed = given | {place for fact in facts for place in fact[0].split()}
    made_up = sorted({topic for topic, _ in kept if topic not in allowed and (topic in EXACT or not facts)})
    return f"noted {made_up[0]}, which nobody said" if made_up else ""


def judged(case: dict, meter: Meter, key: str, unknown: bool = False) -> dict:
    """A request that is refused is asked again after a while, so only answers are judged."""
    for tries in range(1, TRIES + 1):
        try:
            got = play(case, meter, key, unknown)
            return {"case": case, "got": got, "wrong": what_is_wrong(case, got)}
        except TooDear as stopped:
            return {"case": case, "got": {}, "wrong": f"not run, {stopped}"}
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"[:200]
            time.sleep(4 * tries)
    return {"case": case, "got": {}, "wrong": f"failed, {problem}"}


def main() -> None:
    key, meter = Settings().sarvam_api_key.get_secret_value(), Meter(options.at_most)
    cases = tomllib.loads(Path(options.cases).read_text("utf-8"))["case"]
    if options.unknown:
        cases = [case for case in cases if case.get("after", "start") == "start"]
    results = [judged(case, meter, key, options.unknown) for case in cases if not options.words or options.words in case["said"]]
    right = [result for result in results if not result["wrong"]]
    print(f"{len(right)} of {len(results)} right, and in {sum(result['got']['first']['asks'] for result in right)} of them the agent asked first")
    print(dict(Counter(result["wrong"] for result in results if result["wrong"])))
    for result in results:
        if result["wrong"] or options.words:
            print(f"\n{result['wrong'] or 'right'}: {result['case']['english']}")
            for words, status, reply in result["got"].get("lines", []):
                print(f"  > {words}\n  < [{status}] {reply}")
            print("  kept:", [topic for topic, _ in result["got"].get("kept", [])])
    if options.keep:
        Path(options.keep).write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str), "utf-8")
    print("rupees", round(meter.spent, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--at-most", type=float, default=10)
    parser.add_argument("--cases", default=CASES)
    parser.add_argument("--words", default="", help="only the sentences that hold these words")
    parser.add_argument("--unknown", action="store_true", help="from a phone nobody knows, with the ID said only after it")
    parser.add_argument("--keep", default="")
    options = parser.parse_args()
    sys.exit(main())
