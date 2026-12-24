"""Places calls through a Sarvam Voice Agents campaign that is already set up."""

import logging

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

BASE_URL = "https://apps.sarvam.ai/api/scheduling/v1"
MAX_PEOPLE = 1000


class CallsNotSent(Exception):
    pass


class Outbound:
    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self._key = settings.sarvam_voice_agents_api_key.get_secret_value()
        ids = (
            settings.voice_agents_org_id,
            settings.voice_agents_workspace_id,
            settings.emergency_campaign_id,
        )
        self.ready = settings.outbound_calls == "on" and bool(self._key) and all(ids)
        org, workspace, campaign = ids
        self._url = f"{BASE_URL}/orgs/{org}/workspaces/{workspace}/campaigns/{campaign}/cohorts/stream"
        self._client = client or httpx.Client(timeout=20)

    def call(self, name: str, people: list[dict]) -> None:
        if not self.ready:
            raise CallsNotSent
        for start in range(0, len(people), MAX_PEOPLE):
            body = {"name": name, "users": people[start : start + MAX_PEOPLE]}
            try:
                response = self._client.post(self._url, json=body, headers={"X-API-Key": self._key})
                response.raise_for_status()
            except httpx.HTTPStatusError as error:
                log.warning("Outbound calls refused with status %s", error.response.status_code)
                raise CallsNotSent from None
            except httpx.HTTPError as error:
                log.warning("Outbound calls failed: %s", type(error).__name__)
                raise CallsNotSent from None
