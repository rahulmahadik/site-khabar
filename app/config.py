from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent
SITE_TIMEZONE = ZoneInfo("Asia/Kolkata")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    sarvam_api_key: SecretStr = SecretStr("")
    agent_secret: SecretStr = SecretStr("")
    webhook_signing_secret: SecretStr = SecretStr("")
    console_password: SecretStr = SecretStr("")
    guest_pin: SecretStr = SecretStr("")
    database_url: str = f"sqlite:///{ROOT / 'site_khabar.db'}"
