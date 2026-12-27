from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    sarvam_api_key: SecretStr = SecretStr("")
    agent_secret: SecretStr = SecretStr("")
    webhook_signing_secret: SecretStr = SecretStr("")
    # The managed agent that answers under Ask Site Khabar. app/make_agent.py fills it in. Off while this is empty.
    cowork_agent_id: str = ""
    # Lets the manager's Cowork agent read the site. Off while this is empty or shorter than 32 letters.
    cowork_key: SecretStr = SecretStr("")
    console_password: SecretStr = SecretStr("")
    # Shown next to what the manager approves or changes.
    manager_name: str = ""
    guest_pin: SecretStr = SecretStr("")

    # Writes the morning summary by itself after six.
    morning_summary: str = "on"

    # Real calls go out only when this is "on" and everything below is set.
    outbound_calls: str = "off"
    sarvam_voice_agents_api_key: SecretStr = SecretStr("")
    voice_agents_org_id: str = ""
    voice_agents_workspace_id: str = ""
    outbound_app_id: str = ""
    outbound_app_version: str = ""
    outbound_connection_id: str = ""
    outbound_number: str = ""
    # Where Sarvam sends the result of a call.
    public_address: str = ""
    # While this has anything in it, no other number is ever called.
    outbound_test_numbers: str = ""
    # The smallest plan allows four calls at once, and one is left for people who call in.
    outbound_at_once: int = 3
    emergency_calls_limit: int = 100
    # Calling a worker back with the manager's answer. It needs "on" here as well, and has its own limit for each day.
    call_backs: str = "off"
    call_backs_a_day: int = 20
    # Telling workers their task by phone, and asking them in the afternoon how far it is. It shares the limit above.
    work_round: str = "off"
    work_round_at: str = "16:00"
    # Rung when a danger report comes in.
    manager_phone: str = ""
    manager_language: str = "hi-IN"

    # Asks Sarvam for the calls that came while this app was not answering. Off unless this is "on".
    fetch_missed_calls: str = "off"
    voice_agents_app_id: str = ""

    # The clock that days, times and greetings follow.
    site_timezone: str = "Asia/Kolkata"

    database_url: str = f"sqlite:///{ROOT / 'site_khabar.db'}"
    # A copy of the records is kept here for each of the last seven days. Off while this is empty.
    backup_folder: str = ""


SITE_TIMEZONE = ZoneInfo(Settings().site_timezone or "Asia/Kolkata")
