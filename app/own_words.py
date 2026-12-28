"""What the phone agent passes on in the caller's own words. It is sorted like a turn on the browser line."""

import time
from datetime import datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlmodel import Session, select

from app.conversation import Conversation, TurnInProgress, after_a_failure, claim_turn, one_by_one
from app.models import Call, Turn, utc_now
from app.parts import words_of
from app.sarvam import Sarvam, SarvamUnavailable, time_left
from app.site_words import has_grown, plain_no, plain_yes

LOOK_AGAIN = 0.2
# While a sentence is still being said, its next version comes within seconds.
STILL_SPEAKING = timedelta(seconds=20)
# A single word is only the start of a sentence if the rest comes at once, before an answer to it can be heard.
IN_ONE_BREATH = timedelta(seconds=3)
# The list of all that is noted is read again after a change, and what was saved is saved.
READ_AGAIN = ("all_right", "still_right", "saved ")
STANDING = ("state", "draft", "waiting", "noted", "told", "danger", "roll_call", "asked_by_manager", "misses", "guest", "last_line")


def last_turn(session: Session, call: Call) -> Turn | None:
    turns = select(Turn).where(Turn.call_id == call.id, Turn.done)
    return session.exec(turns.order_by(Turn.started_at.desc())).first()


def is_answered(call: Call, last: Turn | None, words: str) -> bool:
    """The agent sends the same words again when an answer got lost. Nothing may have happened in between."""
    if last is None or not last.status or words_of(last.said) != words_of(words):
        return False
    if last.status == "ask" and utc_now() - last.started_at > STILL_SPEAKING:
        # They heard the question and have nothing else to say. The same question again would never end.
        return False
    if last.status != "confirm":
        # In the tour one offer comes after the other, so a second yes is the answer to the next one.
        offered = (call.guest or {}).get("tour") and (plain_yes(words) or plain_no(words))
        return not offered or utc_now() - last.started_at < IN_ONE_BREATH
    before = call.before or {}
    if before.get("turn") == last.id and (before["danger"] or before["state"] == "confirming") and before["noted"] == call.noted:
        # The question was open already and these words did not settle it, so the same "no" is a new answer.
        return False
    asked = call.danger["question"] if call.danger else (call.draft or {}).get("read_back")
    return bool(asked) and asked in last.reply


def has_just_saved(call: Call) -> bool:
    """What the last words saved stays saved. Words that follow at once are new ones."""
    return any(line.startswith("saved ") and line not in ((call.before or {}).get("told") or []) for line in call.told)


def as_it_stood(call: Call, last: Turn | None, words: str) -> dict:
    """How the call stood before this sentence began. If these words are only more of the last ones, that is before the
    last ones, so one sentence is never two reports."""
    before = call.before or {}
    goes_on = last is not None and before.get("turn") == last.id and utc_now() - last.started_at < STILL_SPEAKING and not has_just_saved(call)
    if goes_on and (has_grown(last.said, words) or is_the_rest_of(call, last, words)):
        stood = {key: before.get(key, "" if key == "last_line" else None) for key in STANDING}
        if utc_now() - last.started_at > IN_ONE_BREATH:
            # They have heard the answer, so no question of it comes again in the same words.
            asked = [line for line in call.told if line not in (stood["told"] or []) and not line.startswith(READ_AGAIN)]
            stood["told"] = [*(stood["told"] or []), *asked]
        return stood
    return {key: getattr(call, key) for key in STANDING}


def is_the_rest_of(call: Call, last: Turn, words: str) -> bool:
    """"No", and half a second later "No, that is all". What was saved, and an answer about a danger, stay as they are."""
    if utc_now() - last.started_at > IN_ONE_BREATH or last.status == "saved" or last.alerted:
        return False
    if any((standing or {}).get(key) for standing in (call.before, {key: getattr(call, key) for key in STANDING}) for key in ("danger", "roll_call")):
        return False
    start, whole = words_of(last.said), words_of(words)
    return 0 < len(start) < len(whole) and whole[: len(start)] == start


def hear(session: Session, sarvam: Sarvam, call: Call, words: str, now: datetime) -> Turn:
    last = last_turn(session, call)
    if is_answered(call, last, words):
        return last
    turn_id = str(uuid5(NAMESPACE_URL, repr((call.id, "words", words_of(words), last.id if last else ""))))
    try:
        finished = claim_turn(session, call, turn_id)
    except TurnInProgress:
        finished = wait_for(session, turn_id)
    if finished:
        session.refresh(call)
        return finished
    try:
        # Nothing may be half written while a model is thinking, or every other call has to wait.
        with one_by_one(session, call), session.no_autoflush:
            turn = session.get(Turn, turn_id)
            turn.said = words
            standing = as_it_stood(call, last_turn(session, call), words)
            call.sqlmodel_update(standing)
            call.before = standing | {"turn": turn_id}
            conversation = Conversation(session, sarvam, call, turn, now)
            turn.reply = call.last_line = conversation.hear_words()
            turn.status, turn.done, call.last_at = conversation.outcome, True, utc_now()
            session.add_all([call, turn])
            session.commit()
        return turn
    except Exception:
        saved = after_a_failure(session, call, turn_id, words, now)
        if saved is None:
            raise
        saved.status = "confirm" if call.danger else "done"
        session.commit()
        return saved


def wait_for(session: Session, turn_id: str) -> Turn:
    """The same words are being sorted already, so this waits for that answer."""
    while (time_left() or 0) > LOOK_AGAIN:
        time.sleep(LOOK_AGAIN)
        session.rollback()
        turn = session.get(Turn, turn_id)
        if turn is None or turn.done:
            break
    else:
        turn = None
    if turn is None:
        raise SarvamUnavailable("sorting")
    return turn
