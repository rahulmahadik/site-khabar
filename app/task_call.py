"""The calls about a task of the plan: the first tells it, the second asks how far it is. Two for one task, never more.

Who picks up is checked as in call_back.py, and every other rule of a call is taken from there too. What the worker answers
is kept in their own words. A task is done only if they said so themselves.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, or_, select, update

from app import alarms, alerting, call_back, records, rules
from app.amounts import amounts, has_a_half
from app.attendance import on_leave
from app.call_back import BY_AGENT, CALL_AGAIN_AFTER, LIKELY, MOST_TRIES, SURE
from app.config import SITE_TIMEZONE
from app.danger_talk import ANSWER_QUESTION as YES_OR_NO
from app.danger_talk import DANGER_QUESTION, HURT_QUESTION, NOW_QUESTION, DangerTalk, is_danger, sounds_hurt
from app.languages import ENGLISH, names_a_danger, say
from app.languages import NAMES as NAMES_OF_LANGUAGES
from app.missing import ANY, NAMES, as_said, has_come, is_for_others, missing_in, needs_more, says_go_ahead, says_no_calls, thing
from app.models import Answer, PlanLine, Report, TaskCall, Turn, Worker
from app.outbound import Outbound
from app.report_lines import letters
from app.round_words import as_words, is_no_calls, known, line, sounds_unsure
from app.samples import SAYINGS
from app.sarvam import Sarvam, SarvamUnavailable
from app.site_words import item_named, only_a_filler, plain_no, plain_words, plain_yes
from app.topics import SHAPES, Material, instructions

TELL, ASK, BOTH = "tell", "ask", "both"
DONE, HALF, NOT_STARTED, STUCK, TO_CHECK = "done", "half", "not_started", "stuck", "to_check"
# The ID of such a call begins with this letter, so the phone agent needs no second variable.
LETTER = "T"
# Whoever has just heard the task gets some time for it.
ASK_AFTER = timedelta(hours=1)
# After that the result of a call is lost, and the line is free for the next one.
LONGEST_TALK = timedelta(minutes=10)
# From here on the model leaves it open whether something is missing.
PERHAPS = 0.35
# The ready answers that hold nothing to note, as a whole or only one half of them.
POLITE = {as_words(part) for key in ("thanks", "yes", "no") for words in SAYINGS[key]["words"].values() for part in (words, *words.split(","))} | {"thanks"}
READY_YES = {as_words(words) for words in SAYINGS["yes"]["words"].values()}
STATUS = call_back.STATUS | {
    "told": ("Heard the task", "good"), "hung_up": ("Hung up", "bad"), "changed": ("The task changed during the call", "off"),
}

STATE_QUESTION = {
    "type": "choice",
    "instructions": "A worker on a building site was asked how far their own task of today is. What do they say about it?",
    "criteria": {
        DONE: "Says clearly that their own task is completely finished",
        HALF: "Says that a part is done, that it is nearly done, or that it is still going on",
        NOT_STARTED: "Says that they have not begun it, or will only do it later",
        STUCK: "Says that they cannot go on, because something is missing, broken or in the way",
        "unclear": "Only says yes or no, asks something, promises that it will be done, speaks of the work of somebody else, or "
        "says something that does not tell how far the task is",
    },
}
MATERIAL_QUESTION = {
    "type": "noul",
    "instructions": "Does the worker say that something for their own work is missing, used up or needed? It can be material such as cement, "
    "pipes, tiles or paint, or a tool. Also yes if it has not come yet, did not arrive, is not here or is still on the way. No if it is "
    "there, if only a person has not come, or if it is for the work of somebody else.",
}
HAS_NOT_COME = (
    "They were asked how far their work is. Whatever they say has not come, is not here, is on the way or has run out is material they ask for. "
    "Leave out what has come and what is there."
)
# A request that was approved in these days may still be on its way.
STILL_COMING = timedelta(days=3)
WHY_QUESTION = {"type": "noul", "instructions": "Does the worker say what it is that stops or slows the work?"}
QUESTIONS = {
    "state": STATE_QUESTION, "material": MATERIAL_QUESTION, "why": WHY_QUESTION, "no_calls": call_back.NO_MORE_CALLS,
    "again": call_back.AGAIN, "danger": DANGER_QUESTION, "now": NOW_QUESTION, "hurt": HURT_QUESTION,
}


@dataclass
class Heard:
    """What the words of a worker mean."""

    state: str = ""
    danger: bool = False
    hurt: bool = False
    no_calls: bool = False
    again: bool = False
    material: bool = False
    # What plain code found missing: its name in English and the word that was said.
    missing: tuple[str, str] = ("", "")
    # They have said what stops the work.
    why: bool = False
    # Something was said that a person should look at, because neither a model nor plain code could tell what it means.
    unclear: bool = False


def understand(sarvam: Sarvam, said: str, language: str) -> Heard:
    """A danger that plain code knows counts whatever the model says. Without a model only words that somebody wrote down count."""
    one, has_danger_words, missing = known(said), names_a_danger(said), missing_in(said)
    if one and one["is"] == DONE and "?" in said:
        # "Is it done?" has the words of a finished task and is a question.
        one = None
    if one and one["is"] in (DONE, HALF, NOT_STARTED, STUCK):
        # Somebody wrote down what these very words mean, such as the ready answers of the demo. A model could only get it wrong.
        return stored(one, said, has_danger_words, missing)
    try:
        answers = sarvam.decide({"worker_said": said}, QUESTIONS)
    except SarvamUnavailable:
        return stored(one, said, has_danger_words, missing)
    state = next((state for state, chance in answers["state"].items() if chance >= SURE and state != "unclear"), "")
    # "The sand is finished" is not the work.
    # If no material is named, such as with a broken mixer, the model has to be sure. Plain code counts only where the model is not sure.
    goes_on = answers["state"][DONE] + answers["state"][HALF] >= LIKELY
    is_likely = answers["material"] >= (LIKELY if material_word(said)[0] else SURE) and not is_for_others(said)
    is_material = is_likely or (bool(missing[0]) and answers["material"] >= PERHAPS and not goes_on)
    # Words that only sound like it are no finished task.
    unclear = state == DONE and bool(sounds_unsure(said, language) or is_material or (one and one["is"] != DONE))
    if unclear:
        state = ""
    if missing[0] and is_material and state in ("", NOT_STARTED):
        # Put off until tomorrow because something has not come. A part can be done all the same.
        is_half = answers["state"][HALF] >= max(LIKELY, *answers["state"].values())
        state = HALF if is_half else STUCK
    return Heard(
        state, has_danger_words or is_danger(answers), sounds_hurt(answers, said) or has_danger_words,
        answers["no_calls"] >= SURE or is_no_calls(said), answers["again"] >= SURE, is_material, missing, is_material or answers["why"] >= LIKELY, unclear,
    )


def stored(one: dict | None, said: str, has_danger_words: bool, missing: tuple[str, str]) -> Heard:
    kind = one["is"] if one else ""
    state = {"danger": STUCK, "material": STUCK}.get(kind, kind if kind in (DONE, HALF, NOT_STARTED, STUCK) else "")
    if missing[0] and state in ("", NOT_STARTED):
        state = STUCK
    has_item = bool(missing[0]) or (kind in (HALF, STUCK, "material") and bool(material_word(said)[0]))
    return Heard(state, has_danger_words or kind == "danger", has_danger_words, says_no_calls(said), False, has_item, missing, kind != "" or has_item, one is None and not has_item)


def material_word(said: str) -> tuple[str, str]:
    """The first material in these words that has not come, by its English name and as it was said."""
    for word in plain_words(said):
        if (item := item_named(word) or thing(letters(word))) and not has_come(word, said):
            return item, word
    return "", ""


# Which task it is about


def calls_on(session: Session, day: date) -> dict[tuple[int, str], TaskCall]:
    return {(call.worker_id, call.text): call for call in session.exec(select(TaskCall).where(TaskCall.day == day))}


def call_about(session: Session, task: PlanLine) -> TaskCall | None:
    same = (TaskCall.worker_id == task.worker_id, TaskCall.day == task.day, TaskCall.text == task.text)
    return session.exec(select(TaskCall).where(*same)).first()


def task_of(session: Session, call: TaskCall) -> PlanLine | None:
    """The line of the plan, as long as it still says the same."""
    same = (PlanLine.worker_id == call.worker_id, PlanLine.day == call.day, PlanLine.text == call.text)
    return session.exec(select(PlanLine).where(*same)).first()


def name_of(call: TaskCall) -> str:
    return f"{LETTER}{call.id}"


def by_name(session: Session, name: str) -> Answer | TaskCall | None:
    """The call the phone agent asks about: a number is a manager's answer, a letter in front makes it a task."""
    kind, number = (TaskCall, name.removeprefix(LETTER)) if name.startswith(LETTER) else (Answer, name)
    return session.get(kind, int(number)) if number.isdecimal() and len(number) < 10 else None


def is_on_the_line(call: TaskCall) -> bool:
    """The phone rings or they still talk. How the call ended is not known yet."""
    return bool(call.tries) and not call.tries[-1]["result"]


def has_spoken(call: TaskCall) -> bool:
    """In the last call, not only in the one before it."""
    return bool(call.said_at and call.sent_at and call.said_at >= call.sent_at)


def was_asked(call: TaskCall) -> bool:
    return call.kind != TELL and call.state != "" and has_spoken(call)


def may_ring(task: PlanLine, call: TaskCall | None) -> bool:
    """Two calls at most. None once the task is done, or once they were asked and have answered."""
    if task.done_at:
        return False
    return call is None or (len(call.tries) < MOST_TRIES and call.status != "waiting" and not is_on_the_line(call) and not was_asked(call))


def rests(call: TaskCall | None, now: datetime) -> bool:
    """Some time lies between two calls to one worker."""
    return bool(call and call.not_before and call.not_before > now)


# Ringing


def press(session: Session, task: PlanLine, now: datetime, who: str, mode: str) -> TaskCall | None:
    """A person asks for the call. Only the first tap counts, and the time between two calls stays."""
    call, worker = call_about(session, task), session.get(Worker, task.worker_id)
    if not may_ring(task, call):
        return call
    if call is None:
        call = TaskCall(worker_id=worker.id, day=task.day, text=task.text, language=worker.language)
        session.add(call)
        try:
            session.commit()
        except IntegrityError:
            # Two taps at the same moment.
            session.rollback()
            return call_about(session, task)
    # If nobody's phone rang, there is nothing to wait for.
    rest = None if call.status == "not_sent" else call.not_before
    # The phone may have rung since this was read.
    unchanged = (TaskCall.id == call.id, TaskCall.status == call.status, TaskCall.sent_at.is_not_distinct_from(call.sent_at))
    pressed = session.exec(update(TaskCall).where(*unchanged).values(status="waiting", asked_by=who, asked_at=now, mode=mode, not_before=rest))
    if pressed.rowcount:
        records.write_down(session, worker, who, f"Asked the {'demo ' if mode == 'demo' else ''}voice agent to call {worker.label} about their work")
    session.commit()
    session.refresh(call)
    return call


def is_late(now: datetime, asks_at: int) -> bool:
    here = now.astimezone(SITE_TIMEZONE)
    return here.hour * 60 + here.minute >= asks_at


def prepare(session: Session, call: TaskCall, late: bool) -> None:
    """What this call is for, and the task as it is written now."""
    task, worker = task_of(session, call), session.get(Worker, call.worker_id)
    call.kind = ASK if call.told else BOTH if call.tries or late else TELL
    call.spoken, call.language = task.spoken or task.text, worker.language
    session.add(call)


def place_calls(engine, outbound: Outbound, now: datetime) -> None:
    """One call at a time, after the emergencies and the calls back. In the afternoon everyone with an open task is asked."""
    with alerting.one_at_a_time, Session(engine) as session:
        # Also when the round was switched off since, because the phone line stays busy until then.
        settle_lost(session, now)
        if not outbound.goes_round or call_back.is_night(now) or call_back.is_line_busy(session, outbound, now) or call_back.tries_today(session, now) >= outbound.most_a_day:
            return
        late = is_late(now, outbound.asks_at)
        for task, call in queue(session, now, late):
            worker = session.get(Worker, task.worker_id)
            if call_back.why_not(session, worker, outbound):
                continue
            mode = "test" if outbound.test_numbers is not None else ""
            call = call or TaskCall(worker_id=worker.id, day=task.day, text=task.text, language=worker.language, mode=mode)
            kind = call.kind
            prepare(session, call, late)
            session.flush()
            call_back.ring_up(session, call, name_of(call), outbound, now)
            if call.status == "calling":
                records.write_down(session, worker, BY_AGENT, f"Called {worker.label} about their work")
                session.commit()
            if call.status == "not_sent":
                call.not_before, call.kind = now + CALL_AGAIN_AFTER, kind
                session.commit()
            # The next one gets their turn at the next look, so that an emergency never waits for a phone line that is down.
            return


def settle_lost(session: Session, now: datetime) -> None:
    """Calls whose result never came."""
    may_be_open = or_(TaskCall.step.not_in(("", "over")), TaskCall.day >= rules.site_day(now) - timedelta(days=1))
    old = select(TaskCall).where(TaskCall.sent_at < now - LONGEST_TALK, may_be_open, TaskCall.mode != "demo")
    for call in session.exec(old).all():
        if is_on_the_line(call):
            record_result(session, call, None, now)


def queue(session: Session, now: datetime, late: bool) -> list[tuple[PlanLine, TaskCall | None]]:
    """Only tasks of today. First those a person asked for, and from the afternoon on everyone who is still open."""
    today = rules.site_day(now)
    calls, away = calls_on(session, today), on_leave(session, today)
    pressed, open_ones = [], []
    for task in session.exec(select(PlanLine).where(PlanLine.day == today, PlanLine.done_at.is_(None)).order_by(PlanLine.id)).all():
        call = calls.get((task.worker_id, task.text))
        if call and call.mode == "demo":
            continue
        if rests(call, now):
            continue
        if call and call.status == "waiting" and len(call.tries) < MOST_TRIES:
            pressed.append((task, call))
        elif late and task.worker_id not in away and may_ring(task, call):
            open_ones.append((task, call))
    return sorted(pressed, key=lambda one: one[1].asked_at or now) + open_ones


def record_result(session: Session, call: TaskCall, result: str | None, now: datetime) -> None:
    """How a call ended. The same result sent again changes nothing."""
    if not call_back.end_try(call, result):
        return
    if call.danger:
        # Nobody can answer the question any more, so a person has to look.
        alarms.leave_open(session, session.get(alarms.Alert, call.danger["alert"]))
        call.danger = None
    if call.kind != TELL and call.said and not call.state:
        call.state = TO_CHECK
    call.not_before = call.sent_at + (ASK_AFTER if call.told else CALL_AGAIN_AFTER)
    session.add(call)
    session.commit()


# The talk


def hear(session: Session, sarvam: Sarvam, call: TaskCall, said: str, now: datetime) -> tuple[str, str]:
    """What to say next, and whether to listen again ("ask") or to end the call ("done")."""
    worker, said = session.get(Worker, call.worker_id), " ".join(said.split())[: call_back.LONGEST_ANSWER]
    if call.step in ("", "over"):
        if names_a_danger(said):
            call_back.keep_heard(session, turn_id(call, said), "", worker.phone, worker.id, call_back.without_pin(worker, said))
            return "done", say(call.language, "danger_to_check")
        if says_no_calls(said) and call_back.wants_no_calls(sarvam, said):
            return "done", call_back.end_all_calls(session, call, worker)
        return "done", line(call.language, "bye") if call.told else say(call.language, "back_other", name=worker.name)
    if call.danger:
        reply = AlertTalk(session, sarvam, call, worker, said, now).hear_danger_answer()
        if not plain_yes(said) and not plain_no(said) and call_back.wants_no_calls(sarvam, said):
            call_back.no_more_calls(session, worker)
        if worker.no_calls and not call.danger:
            reply = f"{reply} {line(call.language, 'no_calls')}"
        session.add(call)
        session.commit()
        return "ask" if call.danger else "done", reply
    if call.step in call_back.PROVING:
        if names_a_danger(said):
            # Whoever picked up, a danger is never lost. A person at the site looks at it.
            call_back.keep_heard(session, turn_id(call, said), "", worker.phone, worker.id, call_back.without_pin(worker, said))
            return "done", say(call.language, "danger_to_check")
        if reply := call_back.hear_first(session, sarvam, call, worker, said):
            return "done", reply
        return call_back.check_person(session, sarvam, call, worker, said, now) or tell(session, call)
    if said and call_back.is_the_proof(worker, said):
        # It was sent once more, because the line that came back got lost.
        return "ask", the_task(call)
    said = call_back.without_pin(worker, said)
    # A bare yes or no tells nothing about the work, and needs no model.
    before, heard = (call.step, call.danger, call.state), Heard() if tells_nothing(said) else understand(sarvam, said, call.language)
    session.commit()
    session.refresh(call)
    if (call.step, call.danger, call.state) != before:
        # Something else was said while the model was thinking, such as a danger. These words come after it.
        keep(call, said, "", now)
        session.add(call)
        session.commit()
        return hear(session, sarvam, call, said, now)
    if heard.danger:
        return danger(session, sarvam, call, worker, said, heard, now)
    if heard.no_calls:
        if state := heard.state or (STUCK if heard.why or heard.material else TO_CHECK if heard.unclear else ""):
            # How far the work is can stand in the same sentence. Nobody asks them again.
            keep(call, said, state, now)
            mark_done(session, call, worker, now)
        return "done", call_back.end_all_calls(session, call, worker)
    step = {"told": after_the_task, "asked": hear_state, "why": hear_why, "material": hear_material}[call.step]
    return step(session, sarvam, call, worker, said, heard, now)


def tells_nothing(said: str) -> bool:
    return not said or only_a_filler(said) or plain_yes(said) or plain_no(said) or as_words(said) in POLITE


def turn_id(call: TaskCall, said: str) -> str:
    """The same for the same words of one call. The number of a deleted call can come back, the moment it was asked for cannot."""
    return str(uuid5(NAMESPACE_URL, f"task call {call.id} {call.asked_at} {len(call.tries)} {said}"))


def the_task(call: TaskCall) -> str:
    key = {TELL: "tell", ASK: "ask", BOTH: "tell_and_ask"}[call.kind]
    text = line(call.language, key, task=call.spoken.strip(" .।"))
    return f"{text} {line(call.language, 'tell_question')}" if call.kind == TELL else text


def tell(session: Session, call: TaskCall) -> tuple[str, str]:
    """Only after the person was checked, and only the task as it stands now."""
    task = task_of(session, call)
    if task is None or task.done_at:
        call_back.finish(session, call, "changed")
        return "done", say(call.language, "goodbye", who="") if task else say(call.language, "no_work")
    call.told, call.misses = True, 0
    call_back.finish(session, call, "told", "told" if call.kind == TELL else "asked")
    return "ask", the_task(call)


def once_more(session: Session, call: TaskCall, text: str) -> tuple[str, str]:
    call.misses = 1
    session.add(call)
    session.commit()
    return "ask", text


def over(session: Session, call: TaskCall, text: str) -> tuple[str, str]:
    call.step = "over"
    session.add(call)
    session.commit()
    return "done", text


def after_the_task(session, sarvam, call, worker, said, heard, now) -> tuple[str, str]:
    """In the first call something may be in the way, or it is done already. Everything else is kept, and asked about later."""
    if (heard.again or not said) and not call.misses:
        return once_more(session, call, the_task(call))
    if plain_no(said):
        return ask_why(session, call)
    if heard.state == DONE and not known(said):
        # They were asked if they have everything. "All of it is there" can sound like finished work, so this is asked once.
        keep(call, said, TO_CHECK, now)
        call.step = "asked"
        return once_more(session, call, line(call.language, "again"))
    if heard.state in (DONE, STUCK) or heard.material:
        return settle(session, sarvam, call, worker, said, heard, now)
    if not tells_nothing(said) and not heard.again:
        keep(call, said, heard.state or (TO_CHECK if heard.why or heard.unclear else ""), now)
    return over(session, call, line(call.language, "tell_bye"))


def last_words(call: TaskCall, key: str, **values) -> str:
    return f"{line(call.language, key, **values)} {line(call.language, 'bye')}"


def hear_state(session, sarvam, call, worker, said, heard, now) -> tuple[str, str]:
    if heard.state or heard.material:
        return settle(session, sarvam, call, worker, said, heard, now)
    if said and not only_a_filler(said) and not heard.again:
        keep(call, said, "", now)
    if not call.misses:
        return once_more(session, call, the_task(call) if heard.again or not said else line(call.language, "again"))
    if not has_spoken(call):
        # From silence nothing is noted, and what they said in the first call stays.
        return over(session, call, say(call.language, "goodbye", who=""))
    keep(call, "", TO_CHECK, now)
    return over(session, call, last_words(call, TO_CHECK))


def keep(call: TaskCall, said: str, state: str, now: datetime) -> None:
    if said and said not in call.said:
        call.said = f"{call.said} / {said}".removeprefix(" / ")[: call_back.LONGEST_ANSWER]
    if state:
        call.state, call.status = state, "answered"
    if state or call.state != DONE:
        call.said_at = now


def mark_done(session: Session, call: TaskCall, worker: Worker, now: datetime) -> None:
    """The line of the plan gets the same moment as their words, which tells it from a tick by the supervisor."""
    if call.state != DONE:
        return
    same = (PlanLine.worker_id == call.worker_id, PlanLine.day == call.day, PlanLine.text == call.text)
    if session.exec(update(PlanLine).where(*same, PlanLine.done_in_call.is_(None)).values(done_at=now)).rowcount:
        records.write_down(session, worker, BY_AGENT, f"{worker.label} said that their work is done")


def settle(session, sarvam, call, worker, said, heard, now) -> tuple[str, str]:
    """The state in their own words. Missing material is offered as a request, and what stops the work is asked for once."""
    if task_of(session, call) is None:
        # The plan was changed during the talk, so these words are about nothing that is on the list.
        keep(call, said, TO_CHECK, now)
        call_back.finish(session, call, "changed")
        return "done", say(call.language, "goodbye", who="")
    keep(call, said, heard.state or STUCK, now)
    if call.state == DONE:
        mark_done(session, call, worker, now)
        return over(session, call, last_words(call, DONE))
    offer, waiting, approved = material_in(session, sarvam, call, worker, said, heard, now) if heard.material else ([], [], [])
    known_already = (("material_waiting", waiting), ("material_approved", approved))
    already = "".join(f"{line(call.language, key, what=', '.join(names))} " for key, names in known_already if names)
    if offer:
        call.offer, call.step = offer, "material"
        session.add(call)
        session.commit()
        is_unnamed = [fields["item"] for fields in offer] == [ANY]
        return "ask", already + (line(call.language, "offer_missing") if is_unnamed else line(call.language, "offer_material", what=what(call)))
    if already:
        return over(session, call, already + line(call.language, "bye"))
    if call.state == STUCK and not heard.why and not heard.material:
        return ask_why(session, call)
    return over(session, call, last_words(call, call.state))


def ask_why(session: Session, call: TaskCall) -> tuple[str, str]:
    call.step, call.misses = "why", 0
    return once_more(session, call, line(call.language, "why"))


def hear_why(session, sarvam, call, worker, said, heard, now) -> tuple[str, str]:
    """Whatever they say is the reason. Without one the first words stand alone."""
    if not said or only_a_filler(said):
        return over(session, call, say(call.language, "goodbye", who=""))
    # What is stuck cannot be done in the next sentence. That is for a person to look at.
    state = TO_CHECK if heard.state == DONE else STUCK
    heard.state, heard.why = state, True
    return settle(session, sarvam, call, worker, said, heard, now)


# Missing material


def material_in(session, sarvam, call, worker, said, heard, now) -> tuple[list[dict], list[str], list[str]]:
    """What a request for it would hold, worked out like any other request. Nothing is asked for twice, so then come the names of
    what waits for an answer already, and of what was approved and has only not come yet."""
    # If the model names nothing, it is what plain code heard, and else just material.
    item, word = heard.missing if heard.missing[0] else material_word(said)
    if item in ("", ANY):
        item, word = ANY, NAMES[call.language]
    plain = Material(material=item, name_said=word, quantity=0, unit="", unit_said="", summary=said, summary_en="")
    talk = call_back.talk_for(session, call, now)
    talk.sarvam, talk.call.draft = sarvam, {"said": [said]}
    one = known(said)
    is_written = one is not None and one["is"] in (HALF, STUCK) and item != ANY
    try:
        # What these very words lack is known, so no model is asked.
        items = [] if is_written else sarvam.extract(f"{instructions('material', talk.language_name())} {HAS_NOT_COME}", said, SHAPES["material"]).items
    except SarvamUnavailable:
        items = []
    # A model can name something that nobody said, the helper who has not come, or what is there.
    named = [(item, as_said(item.material.strip(), item.name_said, said)) for item in items if item.material.strip()]
    items = [item.model_copy(update={"name_said": name}) for item, name in named if name and thing(letters(name)) != ANY and not has_come(name, said)] or [plain]
    theirs = select(Report.item).where(Report.worker_id == worker.id, Report.topic == "material")
    asked = session.exec(theirs.where(Report.status == "open")).all()
    # Where the manager has asked something back, it is not the yes of the manager that is missing.
    asked_back = select(Answer.report_id).where(Answer.report_id.is_not(None), Answer.kind == call_back.QUESTION, Answer.status != "answered")
    needs_a_yes = session.exec(theirs.where(Report.status == "open", Report.id.not_in(asked_back))).all()
    on_its_way = [] if needs_more(said) else session.exec(theirs.where(Report.status == "approved", Report.decided_at > now - STILL_COMING)).all()
    found, waiting, approved = {}, {}, {}
    for item in items:
        fields = talk.material(item)["fields"]
        if item.name_said.isascii() and call.language != ENGLISH:
            # Without the whole sentence as its name.
            fields["spoken"] = rules.with_quantity(item.name_said, fields["quantity"])
        # Without an amount, because the request can be for another one than they say now.
        name = fields["item"] if call.language == ENGLISH else item.name_said
        if any(is_same(fields["item"], one) for one in asked):
            if any(is_same(fields["item"], one) for one in needs_a_yes):
                waiting[fields["item"]] = name
        elif fields["item"] != ANY and any(is_same(fields["item"], one) for one in on_its_way):
            approved[fields["item"]] = name
        else:
            found[fields["item"]] = fields
    return [*found.values()], [*waiting.values()], [*approved.values()]


def is_same(item: str, other: str) -> bool:
    """The pipe and pipes are one thing to wait for. Floor tiles are not the tiles for the wall."""
    one, two = ([word.removesuffix("s") for word in plain_words(name)] for name in (item, other))
    return one == two


def what(call: TaskCall) -> str:
    return ", ".join(fields["spoken"] for fields in call.offer)


def hear_material(session, sarvam, call, worker, said, heard, now) -> tuple[str, str]:
    """Only a clear yes makes a request. It then goes the normal way. What else they say is never lost."""
    is_yes, more = says_yes(sarvam, said), "" if tells_nothing(said) else said
    if more:
        keep(call, more, "", now)
    if not is_yes:
        call.offer = []
        return over(session, call, last_words(call, "material_not_asked"))
    if more:
        call.offer = with_the_amount(sarvam, call, more)
    text = last_words(call, "material_asked", what=what(call))
    origin = records.Origin("phone", None, worker.phone)
    in_english = call_back.for_the_worker(sarvam, more, call.language, ENGLISH) or more
    for number, fields in enumerate(call.offer):
        if more:
            # Such as "yes, fifty bags". The manager also reads it in their words.
            fields = fields | {"summary": f"{fields['summary']} / {more}", "summary_en": f"{fields['summary_en']} / {in_english}".removeprefix(" / ")}
        draft_id = turn_id(call, str(number))
        records.save_record(session, worker, {"id": draft_id, "topic": "material", "said": [fields["summary"]], "danger": False, "fields": fields}, origin, now)
    call.offer = []
    return over(session, call, text)


def with_the_amount(sarvam: Sarvam, call: TaskCall, said: str) -> list[dict]:
    """In "yes, fifty bags" the amount belongs to the one thing that was offered. It counts only if plain code hears one number,
    the model names the same one, and its unit was said. A time or two numbers stay in their words alone."""
    heard = amounts(said)
    if len(call.offer) != 1 or call.offer[0]["quantity"] or len(heard) != 1 or has_a_half(said) or any(plain_no(word) for word in plain_words(said)):
        return call.offer
    (fields,) = call.offer
    try:
        items = sarvam.extract(instructions("material", NAMES_OF_LANGUAGES[call.language]), f"{fields['spoken']}: {said}", SHAPES["material"]).items
    except SarvamUnavailable:
        return call.offer
    if len(items) != 1 or items[0].quantity not in heard:
        return call.offer
    number, unit, own = f"{items[0].quantity:.10g}", items[0].unit.strip()[:20], items[0].unit_said.strip()
    if not unit or not own or not set(plain_words(own)) <= set(plain_words(said)):
        return call.offer
    amount = f"{number} {unit}"
    spoken = rules.with_quantity(fields["spoken"], f"{number} {own}")
    return [fields | {"quantity": amount, "spoken": spoken, "summary_en": f"{rules.with_quantity(fields['item'], amount)} needed"}]


def says_yes(sarvam: Sarvam, said: str) -> bool:
    if plain_yes(said) or plain_no(said) or not said:
        return plain_yes(said)
    if as_words(said) in READY_YES:
        return True
    question = YES_OR_NO | {"instructions": "The phone line asked the worker if it shall ask the manager for material. What did the worker answer?"}
    try:
        return sarvam.decide({"worker_said": said}, {"answer": question})["answer"]["yes"] >= SURE
    except SarvamUnavailable:
        return says_go_ahead(said)


# A danger


class AlertTalk(DangerTalk):
    """The same question about a danger as in every call, with the same answers."""

    source = "phone"

    def __init__(self, session: Session, sarvam: Sarvam, call: TaskCall, worker: Worker, said: str, now: datetime):
        self.session, self.sarvam, self.call, self.worker, self.now = session, sarvam, call, worker, now
        self.turn = Turn(id=turn_id(call, said), call_id="", said=said)
        self.beside = None

    def say(self, key: str, **values) -> str:
        return say(self.call.language, key, **values)

    def go_on_after_danger(self) -> str:
        """Someone in danger is not asked about their work any more."""
        self.call.step = "over"
        self.session.add(self.call)
        self.session.commit()
        return ""


def danger(session, sarvam, call, worker, said, heard, now) -> tuple[str, str]:
    """First the danger. How far the work is comes from the same words, and is never done."""
    keep(call, said, heard.state if heard.state in (HALF, NOT_STARTED, STUCK) else STUCK, now)
    if heard.no_calls:
        # Kept now, and said when the danger is settled.
        call_back.no_more_calls(session, worker)
    alert = records.raise_alert(session, turn_id(call, said), "", worker.phone, worker.id, said, hurt=heard.hurt)
    talk = AlertTalk(session, sarvam, call, worker, said, now)
    talk.ask_about(alert)
    reply = talk.ask_about_danger()
    session.add(call)
    session.commit()
    return "ask", reply
