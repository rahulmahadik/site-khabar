"""What the phone agent passes on in the caller's own words. It is sorted like a turn on the browser line."""

import time
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from sqlmodel import Session, select

from app.conversation import Conversation, TurnInProgress, after_a_failure, claim_turn
from app.models import Call, Turn
from app.parts import words_of
from app.sarvam import Sarvam, SarvamUnavailable, time_left

LOOK_AGAIN = 0.2


def last_turn(session: Session, call: Call) -> Turn | None:
    turns = select(Turn).where(Turn.call_id == call.id, Turn.done)
    return session.exec(turns.order_by(Turn.started_at.desc())).first()


def is_answered(call: Call, last: Turn | None, words: str) -> bool:
    """The agent sends the same words again when an answer got lost. Nothing may have happened in between."""
    if last is None or not last.status or words_of(last.said) != words_of(words):
        return False
    return last.status != "confirm" or (call.state == "confirming" and call.draft["read_back"] in last.reply)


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
        with session.no_autoflush:
            turn = session.get(Turn, turn_id)
            turn.said = words
            conversation = Conversation(session, sarvam, call, turn, now)
            turn.reply = conversation.hear_words()
        turn.status, turn.done = conversation.outcome, True
        session.add_all([call, turn])
        session.commit()
        return turn
    except Exception:
        saved = after_a_failure(session, call, turn_id, words, now)
        if saved is None:
            raise
        saved.status = "done"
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
