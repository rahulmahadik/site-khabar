"""What Sarvam sends after a phone call has ended."""

import hashlib
import hmac
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app.deps import Config, Db, Now, require_secret
from app.models import CallEnd
from app.tools import CallBody, find_call

router = APIRouter(prefix="/hooks", dependencies=[Depends(require_secret)])

MAX_AGE_SECONDS = 5 * 60


class CallResult(BaseModel):
    interaction_id: str = Field(min_length=1, max_length=200)
    user_phone_number: str
    duration: float = Field(default=0, ge=0)
    end_datetime: AwareDatetime | None = None


def is_signed(secret: str, timestamp: str, signature: str, raw_body: bytes, now: datetime) -> bool:
    if not timestamp.isdecimal() or abs(now.timestamp() - int(timestamp)) > MAX_AGE_SECONDS:
        return False
    signed = f"{timestamp}.".encode() + raw_body
    expected = "sha256=" + hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


async def signed_result(request: Request, settings: Config, now: Now) -> CallResult:
    secret = settings.webhook_signing_secret.get_secret_value()
    if not secret:
        raise HTTPException(503, "WEBHOOK_SIGNING_SECRET is not set")
    timestamp = request.headers.get("Sarvam-Timestamp", "")
    signature = request.headers.get("Sarvam-Signature", "")
    raw_body = await request.body()
    if not is_signed(secret, timestamp, signature, raw_body, now):
        raise HTTPException(401, "Wrong or old signature")
    try:
        return CallResult.model_validate_json(raw_body)
    except ValidationError:
        raise HTTPException(422, "Not a call result") from None


@router.post("/call-end")
def call_end(result: Annotated[CallResult, Depends(signed_result)], session: Db, now: Now) -> dict:
    """Closes the call. A delivery sent again changes nothing."""
    body = CallBody(interaction_id=result.interaction_id, phone=result.user_phone_number)
    call = find_call(session, body)
    if session.get(CallEnd, call.id) is None:
        session.merge(
            CallEnd(
                call_id=call.id,
                seconds=round(result.duration),
                ended_at=result.end_datetime or now,
                unconfirmed=call.draft["topic"] if call.draft else "",
            )
        )
        call.state, call.draft = "ended", None
        session.add(call)
        session.commit()
    return {"ok": True}
