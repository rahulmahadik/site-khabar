"""The safety roll-call: one question to every worker, are you safe? Nobody counts as safe without a clear yes."""

import tomllib
from datetime import datetime
from pathlib import Path

from sqlmodel import Session, select

from app import parts
from app.danger_talk import HURT_QUESTION, SURE
from app.languages import names_a_danger
from app.models import Call, Emergency, EmergencyCall, Translation, Worker
from app.sarvam import Sarvam, SarvamUnavailable
from app.site_words import is_one_of, whole_answers

WORDS = tomllib.loads((Path(__file__).parent / "words" / "roll_call.toml").read_text("utf-8"))
# Someone who may need help is looked for. Someone who is only perhaps safe is asked again.
HELP_LIKELY = 0.5
MOST_WORDS = 1000
SAFE, NEEDS_HELP = "safe", "needs_help"
NUMBERS = ("Ground", "First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth", "Eleventh", "Twelfth")
FLOORS = ["Basement", *(f"{number} floor" for number in NUMBERS), "Roof"]
SAFE_QUESTION = {
    "type": "choice",
    "instructions": "There is an emergency at a building site. The phone line asked the worker: are you safe? What did the worker answer?",
    "criteria": {
        SAFE: "Says clearly that they are safe, all right, or outside, and does not tell of anybody who is hurt, trapped or missing",
        NEEDS_HELP: "Says no, asks for help, or tells that they or anybody else is hurt, trapped, missing or in danger, also when they "
        "say that they themselves are safe",
        "unclear": "Asks a question, does not know, says perhaps, only greets, makes a filler sound, or speaks about something else",
    },
}
FLOOR_QUESTION = {
    "type": "choice",
    "instructions": "On which floor of the building does the worker say that they, or the person who needs help, are now?",
    "criteria": {floor: f"They name this place: {floor.lower()}" for floor in FLOORS} | {"none": "They name no floor"},
}
QUESTIONS = {"safe": SAFE_QUESTION, "hurt": HURT_QUESTION, "floor": FLOOR_QUESTION}
PLAIN = {answer: whole_answers(WORDS[answer]) for answer in (NEEDS_HELP, SAFE)}
PLAY = {part["language"]: part for part in WORDS["play"]}


def plain_answer(said: str) -> str:
    """A short and clear answer counts even if no model can be reached."""
    return next((answer for answer, whole in PLAIN.items() if is_one_of(said, whole)), "")


def cries_for_help(said: str) -> bool:
    return names_a_danger(said) or any(word in said.lower() for word in WORDS["cries"]["words"])


def judge(sarvam: Sarvam, said: str) -> tuple[str, str]:
    """Safe, needs help, or nothing if it was not clear. The second is the floor, if they named one."""
    if plain := plain_answer(said):
        return plain, ""
    try:
        answers = sarvam.decide({"worker_said": said}, QUESTIONS)
    except SarvamUnavailable:
        return NEEDS_HELP if cries_for_help(said) else "", ""
    floor = max(answers["floor"], key=answers["floor"].get)
    floor = floor if floor in FLOORS and answers["floor"][floor] >= SURE else ""
    if max(answers["safe"][NEEDS_HELP], answers["hurt"]) >= HELP_LIKELY:
        return NEEDS_HELP, floor
    return SAFE if answers["safe"][SAFE] >= SURE else "", floor


def with_more(before: str, said: str) -> str:
    return before if parts.is_within(said, before) else f"{before} / {said}".removeprefix(" / ")[:MOST_WORDS]


def keep(session: Session, call: EmergencyCall, said: str, answer: str, floor: str = "", rang_back: str = "") -> None:
    """A call for help stays until the alert ends, even if "safe" comes later."""
    # Someone else may have written an answer while the model was thinking.
    session.refresh(call)
    call.said = with_more(call.said, said)
    call.floor = floor or call.floor
    call.rang_back = rang_back or call.rang_back
    if answer and call.answer != NEEDS_HELP:
        call.answer = answer
    if not answer:
        call.unclear += 1
    session.add(call)
    session.commit()


def hear(session: Session, sarvam: Sarvam, call: EmergencyCall, said: str, agent_heard: str = "", rang_back: str = "") -> str:
    """Keeps the answer and returns the sentence to say. The agent may call for help by itself, but its "safe" needs the words."""
    answer, floor = judge(sarvam, said)
    if agent_heard == NEEDS_HELP:
        answer = NEEDS_HELP
    keep(session, call, said, answer, floor, rang_back)
    if answer:
        return f"alert_{call.answer}"
    # Once more in the same call. After that a person has to look.
    return "alert_again" if call.unclear % 2 else "alert_unclear"


def after_a_call(engine, sarvam: Sarvam, call_id: str, said: str) -> None:
    """Words of a call that broke off before the agent passed them on. They can call for help, but never count as safe:
    a yes may have been said before the question was heard."""
    with Session(engine) as session:
        call = session.get(EmergencyCall, call_id)
        if call.answer == NEEDS_HELP or parts.is_within(said, call.said):
            return
        answer, floor = judge(sarvam, said)
        if answer == NEEDS_HELP:
            keep(session, call, said, answer, floor)
        elif not call.said:
            keep(session, call, said, call.answer)


def waiting_for(session: Session, worker: Worker | None, phone: str) -> EmergencyCall | None:
    """Whoever missed the call can ring the number and answer there, from their own phone."""
    if worker is None or worker.phone != phone:
        return None
    return session.exec(
        select(EmergencyCall)
        .join(Emergency, Emergency.id == EmergencyCall.emergency_id)
        .where(Emergency.state == "calling", EmergencyCall.worker_id == worker.id, EmergencyCall.answer == "")
        .order_by(Emergency.started_at.desc())
    ).first()


def someone_is_hurt(session: Session, line: Call, said: str) -> None:
    """Told after a yes, or in an ordinary call while the alert is on. It takes the "safe" back."""
    running = select(EmergencyCall).join(Emergency, Emergency.id == EmergencyCall.emergency_id).where(Emergency.state == "calling")
    for call in session.exec(running.where(EmergencyCall.worker_id == line.worker_id)).all():
        call.answer, call.rang_back = NEEDS_HELP, line.id
        call.said = with_more(call.said, said)
        session.add(call)


def one_for_each_language(workers) -> dict[str, Worker]:
    found = {}
    for worker in sorted(workers, key=lambda worker: worker.id):
        found.setdefault(worker.language, worker)
    return found


def at_second(part: dict, seconds: float) -> dict:
    """How a sample call stands so many seconds after the start."""
    now = {"status": "waiting", "sends": 0, "said": "", "answer": "", "floor": "", "unclear": 0}
    for number, (rings, over) in enumerate(part["calls"], 1):
        if seconds >= rings:
            now |= {"status": "calling", "sends": number}
        if seconds < over:
            break
        last = number == len(part["calls"])
        if last and "said" in part:
            before = f"{now['said']} / " if now["said"] else ""
            now |= {"status": "answered", "said": before + part["said"], "answer": part["answer"], "floor": part.get("floor", "")}
        elif "unclear" in part:
            now |= {"status": "answered", "said": part["unclear"], "unclear": 1}
        else:
            now |= {"status": "no_answer"}
    return now


def play(session: Session, emergency: Emergency, now: datetime) -> None:
    """The demo calls nobody. Its board fills by itself, and only a worker played by the visitor gets a real answer."""
    seconds = (now - emergency.started_at).total_seconds()
    made_up = select(EmergencyCall).where(EmergencyCall.emergency_id == emergency.id, EmergencyCall.rang_back == "")
    for call in session.exec(made_up).all():
        call.sqlmodel_update(at_second(PLAY[call.language], seconds))
        call.sent_at = emergency.started_at if call.sends else None
        for said, english, hindi in ready_words(PLAY[call.language], call.said):
            for language, text in (("en-IN", english), ("hi-IN", hindi)):
                session.merge(Translation(said=said, language=language, text=text))
        session.add(call)
    session.commit()


def ready_words(part: dict, said: str) -> list[tuple[str, str, str]]:
    if not said:
        return []
    first = [part.get(key, "") for key in ("unclear", "unclear_english", "unclear_hindi")]
    last = [part.get(key, "") for key in ("said", "english", "hindi")]
    if said == first[0]:
        return [tuple(first)]
    if said == last[0]:
        return [tuple(last)]
    return [tuple(f"{one} / {two}" for one, two in zip(first, last, strict=True))]
