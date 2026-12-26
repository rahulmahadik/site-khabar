"""What Sarvam sends after a phone call has ended."""

import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from sqlmodel import Session

from app import alerting, call_back, identity, missed, noting, pins, roll_call
from app.callers import held_back
from app.deps import Config, Db, Now, require_secret
from app.health import Health
from app.models import Answer, Call, CallEnd, EmergencyCall, Worker
from app.passwords import is_password
from app.spoken_numbers import digit_runs
from app.tools import CallBody, any_call

router = APIRouter(prefix="/hooks", dependencies=[Depends(require_secret)])
results = APIRouter(prefix="/hooks")

MAX_AGE_SECONDS = 5 * 60


class SpokenLine(BaseModel):
    role: str
    en_text: str = ""
    indic_text: str | None = None


class CallResult(BaseModel):
    interaction_id: str = Field(min_length=1, max_length=200)
    user_phone_number: str
    duration: float = Field(default=0, ge=0)
    end_datetime: AwareDatetime | None = None
    interaction_transcript: list[SpokenLine] | None = None


class Proof(BaseModel):
    emergency_call_id: str
    proof: str = Field(min_length=20)


class SentBack(BaseModel):
    metadata: Proof


class AlertCallResult(BaseModel):
    attempt_id: str = Field(min_length=1, max_length=200)
    status: str | None = None
    webhook_config: SentBack
    # Read with care, so that a line in another shape never costs the result of the call.
    interaction_transcript: Any = None

    @property
    def words(self) -> str:
        lines = [line for line in self.interaction_transcript or [] if isinstance(line, dict) and line.get("role") == "user"]
        return " ".join(str(line.get("indic_text") or line.get("en_text") or "").strip() for line in lines).strip()[:roll_call.MOST_WORDS]


def spoke_for(session: Session, call: Call, lines: list[SpokenLine]) -> list[Worker]:
    """Whose PIN may have been said: the known worker, or anyone whose ID was said if nobody was made out."""
    if call.worker_id:
        found = [session.get(Worker, call.worker_id)]
    else:
        said = {run for line in lines if line.role == "user" for run in digit_runs(f"{line.indic_text} . {line.en_text}")}
        found = [worker for run in said for worker in identity.with_number(session, run)]
    return [worker for worker in found if worker.pin_hash and worker.phone != call.phone]


def without_pin(line: SpokenLine, workers: list[Worker]) -> str:
    """The transcript of a call from another phone can hold the worker's PIN, which is never kept."""
    text = line.indic_text or line.en_text
    if line.role != "user" or not workers:
        return text
    heard = {run for said in (text, line.en_text) for run in digit_runs(said) if len(run) == pins.LENGTH}
    hidden = any(is_password(run, worker.pin_hash) for run in heard for worker in workers)
    return "•" * pins.LENGTH if hidden else text


def is_signed(secret: str, timestamp: str, signature: str, raw_body: bytes, now: datetime) -> bool:
    if not timestamp.isdecimal() or abs(now.timestamp() - int(timestamp)) > MAX_AGE_SECONDS:
        return False
    signed = f"{timestamp}.".encode() + raw_body
    expected = "sha256=" + hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), f"sha256={signature.removeprefix('sha256=')}".encode())


def signed(shape: type[BaseModel], setting: str):
    """Reads a result only if it was signed with the secret kept in `setting`."""

    async def read(request: Request, settings: Config, now: Now):
        secret = getattr(settings, setting).get_secret_value()
        if not secret:
            raise HTTPException(503, f"{setting.upper()} is not set")
        timestamp = request.headers.get("Sarvam-Timestamp", "")
        signature = request.headers.get("Sarvam-Signature", "")
        raw_body = await request.body()
        if not is_signed(secret, timestamp, signature, raw_body, now):
            raise HTTPException(401, "Wrong or old signature")
        try:
            return shape.model_validate_json(raw_body)
        except ValidationError:
            raise HTTPException(422, "Not a call result") from None

    return Depends(read)


@router.post("/call-end")
def call_end(
    request: Request,
    result: Annotated[CallResult, signed(CallResult, "webhook_signing_secret")],
    session: Db,
    now: Now,
) -> dict:
    finish(session, result, request.app.state.health, now)
    return {"ok": True}


def finish(session: Session, result: CallResult, health: Health, now: datetime) -> None:
    """Closes the call. A result sent again changes nothing."""
    ended = result.end_datetime or now
    began = ended - timedelta(seconds=result.duration)
    unheard = session.get(Call, result.interaction_id) is None or missed.was_out(session, health, began, ended)
    body = CallBody(interaction_id=result.interaction_id, phone=result.user_phone_number)
    call = any_call(session, body, now)
    held = held_back(session, call)
    if session.get(CallEnd, call.id) is None:
        lines = result.interaction_transcript or []
        workers = spoke_for(session, call, lines)
        if unheard:
            theirs = [line for line in lines if line.role == "user"]
            words = " ".join(filter(None, (without_pin(line, workers).strip() for line in theirs)))
            hidden = "•" in words
            english = "" if hidden else " ".join(line.en_text.strip() for line in theirs).strip()
            missed.keep_words(session, call.id, call.phone, words, english, began, only_danger=bool(held))
        session.merge(
            CallEnd(
                call_id=call.id,
                seconds=round(result.duration),
                ended_at=ended,
                unconfirmed=", ".join(dict.fromkeys(item["topic"] for item in noting.left_open(call))),
                transcript=[
                    {
                        "who": "worker" if line.role == "user" else "line",
                        "text": without_pin(line, workers),
                    }
                    for line in lines
                    # What a blocked caller said is not kept.
                    if held != "blocked"
                ],
            )
        )
        # What had no last yes goes to a person, and so does a danger that nobody answered about.
        noting.end_call(session, call, now)
        session.commit()


@results.post("/alert-call")
def alert_call(result: AlertCallResult, request: Request, session: Db, now: Now, background: BackgroundTasks) -> dict:
    """One try to reach one worker, whether or not it connected. Sarvam does not sign these, so the proof is checked."""
    given = result.webhook_config.metadata
    call = session.get(EmergencyCall, given.emergency_call_id)
    if call is None or not hmac.compare_digest(given.proof.encode(), call.proof.encode()):
        raise HTTPException(401, "Not a result of our call")
    alerting.record_attempt(session, result.attempt_id, call, result.status)
    state = request.app.state
    if result.words:
        background.add_task(roll_call.after_a_call, state.engine, state.sarvam, call.id, result.words)
    background.add_task(alerting.place_calls, state.engine, state.outbound, now)
    return {"ok": True}


class CallBackProof(BaseModel):
    call_back_id: int
    proof: str = Field(min_length=20)


class SentBackWithAnswer(BaseModel):
    metadata: CallBackProof


class CallBackResult(BaseModel):
    attempt_id: str = Field(min_length=1, max_length=200)
    status: str | None = None
    webhook_config: SentBackWithAnswer


@results.post("/call-back")
def call_back_result(result: CallBackResult, request: Request, session: Db, now: Now, background: BackgroundTasks) -> dict:
    """How one call back ended. Its transcript is not read, because it can hold a PIN."""
    given = result.webhook_config.metadata
    answer = session.get(Answer, given.call_back_id)
    if answer is None or not hmac.compare_digest(given.proof.encode(), answer.proof.encode()):
        raise HTTPException(401, "Not a result of our call")
    call_back.record_result(session, answer, result.status, now)
    background.add_task(call_back.place_calls, request.app.state.engine, request.app.state.outbound, now)
    return {"ok": True}
