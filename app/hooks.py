"""What Sarvam sends after a phone call has ended."""

import hashlib
import hmac
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app import alerting
from app.deps import Config, Db, Now, require_secret
from app.models import CallEnd
from app.tools import CallBody, find_call

router = APIRouter(prefix="/hooks", dependencies=[Depends(require_secret)])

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


class AttemptResult(BaseModel):
    attempt_id: str = Field(min_length=1)
    user_identifier: str
    connectivity_status: str | None = None


def is_signed(secret: str, timestamp: str, signature: str, raw_body: bytes, now: datetime) -> bool:
    if not timestamp.isdecimal() or abs(now.timestamp() - int(timestamp)) > MAX_AGE_SECONDS:
        return False
    signed = f"{timestamp}.".encode() + raw_body
    expected = "sha256=" + hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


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
    result: Annotated[CallResult, signed(CallResult, "webhook_signing_secret")],
    session: Db,
    now: Now,
) -> dict:
    """Closes the call. A delivery sent again changes nothing."""
    body = CallBody(interaction_id=result.interaction_id, phone=result.user_phone_number)
    call = find_call(session, body, now)
    if session.get(CallEnd, call.id) is None:
        session.merge(
            CallEnd(
                call_id=call.id,
                seconds=round(result.duration),
                ended_at=result.end_datetime or now,
                unconfirmed=call.draft["topic"] if call.draft else "",
                transcript=[
                    {
                        "who": "worker" if line.role == "user" else "line",
                        "text": line.indic_text or line.en_text,
                    }
                    for line in result.interaction_transcript or []
                ],
            )
        )
        # The draft stays, so the next call can offer it.
        call.state = "ended"
        session.add(call)
        session.commit()
    return {"ok": True}


@router.post("/emergency-call")
def emergency_call(
    result: Annotated[AttemptResult, signed(AttemptResult, "campaign_signing_secret")],
    session: Db,
) -> dict:
    """One try to reach one worker, whether or not it connected."""
    alerting.record_attempt(
        session, result.attempt_id, result.user_identifier, result.connectivity_status
    )
    return {"ok": True}
