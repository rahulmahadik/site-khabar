"""Places calls with a Sarvam voice agent, one at a time. Nothing is ever called unless it is switched on in .env."""

import logging
from urllib.parse import urlsplit

import httpx

from app.config import Settings
from app.phones import is_full, typed_phone

log = logging.getLogger(__name__)

BASE_URL = "https://apps.sarvam.ai/api/outbounds/v1"
# The plans of Sarvam allow at least this many new calls a minute for each call at once.
A_MINUTE_FOR_EACH = 4


# In the afternoon, in minutes after midnight.
USUAL_TIME = 16 * 60


def minutes_of(clock: str) -> int:
    """A time such as 16:00. Anything else is the usual time."""
    hour, _, minute = clock.strip().partition(":")
    is_time = hour.isdecimal() and minute.isdecimal() and len(minute) == 2 and int(hour) < 24 and int(minute) < 60
    return int(hour) * 60 + int(minute) if is_time else USUAL_TIME


class CallsNotSent(Exception):
    """Nobody's phone rang."""


class TooManyCalls(CallsNotSent):
    """The plan allows no more calls right now."""


class Outbound:
    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self._key = settings.sarvam_voice_agents_api_key.get_secret_value()
        org, workspace, app = settings.voice_agents_org_id, settings.voice_agents_workspace_id, settings.outbound_app_id
        version, connection, number = settings.outbound_app_version, settings.outbound_connection_id, settings.outbound_number
        address = urlsplit(settings.public_address)
        self.ready = (
            settings.outbound_calls == "on"
            and all((self._key, org, workspace, app, connection, number))
            and version.isdecimal()
            and address.scheme == "https"
            and bool(address.netloc)
        )
        self._url = f"{BASE_URL}/orgs/{org}/workspaces/{workspace}/outbounds"
        self._results_at = f"https://{address.netloc}/hooks"
        self._app = {
            "app_id": app,
            "app_version": int(version) if version.isdecimal() else 0,
            "connection_config": {"connection_id": connection, "agent_phone_number": number},
        }
        listed = [given.strip() for given in settings.outbound_test_numbers.split(",") if given.strip()]
        # A list with only mistyped numbers lets nobody through, instead of everybody.
        self.test_numbers = frozenset(typed_phone(given) for given in listed if is_full(given)) if listed else None
        self.at_once = max(1, settings.outbound_at_once)
        self.a_minute = self.at_once * A_MINUTE_FOR_EACH
        self.most_for_an_alert = max(0, settings.emergency_calls_limit)
        self.calls_back = self.ready and settings.call_backs == "on"
        self.goes_round = self.ready and settings.work_round == "on"
        self.asks_at = minutes_of(settings.work_round_at)
        self.most_a_day = max(0, settings.call_backs_a_day)
        self._client = client or httpx.Client(timeout=20)

    def may_call(self, phone: str) -> bool:
        return self.test_numbers is None or phone in self.test_numbers

    def call(self, phone: str, language: str, message: str, variables: dict, proof: dict | None = None, results: str = "alert-call") -> None:
        """`proof` comes back with the result of the call, so that nobody else can send one."""
        if not self.ready or not self.may_call(phone):
            raise CallsNotSent
        body = {
            "app_config": self._app
            | {
                "agent_variables": variables,
                "app_overrides": {"initial_language_name": language, "initial_bot_message": message},
            },
            "user_config": {"user_phone_number": phone},
        }
        if proof:
            body["webhook_config"] = {"url": f"{self._results_at}/{results}", "metadata": proof}
        try:
            response = self._client.post(self._url, json=body, headers={"X-API-Key": self._key})
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            log.warning("An outbound call could not be sent: %s", type(error).__name__)
            raise CallsNotSent from None
        except httpx.HTTPError as error:
            # The phone may be ringing, so this counts as a call.
            log.warning("No reply about an outbound call: %s", type(error).__name__)
            return
        if response.status_code == 429:
            raise TooManyCalls
        if response.is_client_error:
            log.warning("An outbound call was refused with status %s", response.status_code)
            raise CallsNotSent
        if response.is_error:
            log.warning("An outbound call has an unclear result, status %s", response.status_code)
