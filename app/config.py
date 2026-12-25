from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
SITE_TIMEZONE = ZoneInfo("Asia/Kolkata")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    sarvam_api_key: SecretStr = SecretStr("")
    agent_secret: SecretStr = SecretStr("")
    webhook_signing_secret: SecretStr = SecretStr("")
    console_password: SecretStr = SecretStr("")
    # Shown next to what the manager approves or changes.
    manager_name: str = ""
    supervisor_password: SecretStr = SecretStr("")
    guest_pin: SecretStr = SecretStr("")

    # Writes the morning summary by itself after six.
    morning_summary: str = "on"

    # Real calls go out only when this is "on" and every id below is set.
    outbound_calls: str = "off"
    sarvam_voice_agents_api_key: SecretStr = SecretStr("")
    voice_agents_org_id: str = ""
    voice_agents_workspace_id: str = ""
    emergency_campaign_id: str = ""
    campaign_signing_secret: SecretStr = SecretStr("")
    # Rung when a danger report comes in.
    manager_phone: str = ""
    manager_language: str = "hi-IN"

    database_url: str = f"sqlite:///{ROOT / 'site_khabar.db'}"
