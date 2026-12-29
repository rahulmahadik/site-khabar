"""Asks Sarvam for calls that this app could not hear about. Off unless it is switched on in .env."""

import logging
from datetime import datetime, timedelta

import httpx
from pydantic import ValidationError
from sqlmodel import Session, select

from app.config import Settings
from app.health import Health
from app.hooks import CallResult, finish
from app.models import Outage
from app.tools import LONGEST_CALL

log = logging.getLogger(__name__)

BASE_URL = "https://apps.sarvam.ai/api/analytics/v1"
PAGE = 100
# A call can still be going on when the app is back.
SETTLED_AFTER = LONGEST_CALL + timedelta(minutes=5)


class CallLog:
    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        ids = (settings.voice_agents_org_id, settings.voice_agents_workspace_id, settings.voice_agents_app_id)
        self._key = settings.sarvam_voice_agents_api_key.get_secret_value()
        self.ready = settings.fetch_missed_calls == "on" and bool(self._key) and all(ids)
        self._url = f"{BASE_URL}/{'/'.join(ids)}/interactions"
        self._client = client or httpx.Client(timeout=10)

    def calls_between(self, began: datetime, ended: datetime) -> list[CallResult]:
        """Finished incoming calls with their words."""
        found, seen, total = [], 0, 1
        while seen < total:
            asked = {
                "start_datetime": began.isoformat(), "end_datetime": ended.isoformat(),
                "include_transcript": "true", "limit": PAGE, "offset": seen,
            }
            response = self._client.get(self._url, params=asked, headers={"X-API-Key": self._key})
            response.raise_for_status()
            page = response.json()
            items, total = page["items"], page["total"]
            if not items:
                break
            seen += len(items)
            found += [as_result(item) for item in items if item["channel_direction"] == "inbound" and item["end_datetime"]]
        return found


def as_result(item: dict) -> CallResult:
    own, english = item.get("original_transcript") or [], item.get("translate_transcript") or []
    # Both have the same turns. If they ever do not, the English is left out and never put beside other words.
    translated = [line["text"] for line in english] if len(own) == len(english) else [""] * len(own)
    ended = item["end_datetime"]
    return CallResult(
        interaction_id=item["interaction_id"],
        user_phone_number=item["user_contact"],
        duration=item["duration_in_seconds"] or 0,
        end_datetime=ended if datetime.fromisoformat(ended).tzinfo else f"{ended}Z",
        interaction_transcript=[
            {"role": line["role"], "indic_text": line["text"], "en_text": text}
            for line, text in zip(own, translated, strict=True)
        ],
    )


def fetch_missed(engine, call_log: CallLog, health: Health, now: datetime) -> None:
    """Fetches the calls of each time the app was out, and looks again until every call from then must be over."""
    if not call_log.ready:
        return
    with Session(engine) as session:
        for outage in session.exec(select(Outage).where(Outage.looked_up.is_(False))).all():
            try:
                calls = call_log.calls_between(outage.began_at - LONGEST_CALL, min(now, outage.ended_at))
            except (httpx.HTTPError, ValidationError, KeyError, TypeError, ValueError) as error:
                log.warning("The call log could not be read: %s", type(error).__name__)
                return
            for result in calls:
                finish(session, result, health, now)
            outage.looked_up = now > outage.ended_at + SETTLED_AFTER
            session.add(outage)
            session.commit()
