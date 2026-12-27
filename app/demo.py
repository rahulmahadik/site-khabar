"""A demo with six sample weeks and no password. It has its own database, which is thrown away at the end.

Run it with: uv run python -m app.demo
"""

import secrets
import sys
import tempfile
from pathlib import Path

import uvicorn
from pydantic import SecretStr
from sqlmodel import Session

from app.config import Settings
from app.db import make_engine
from app.deps import site_now
from app.main import create_app
from app.sample_site import fill
from app.sample_week import MANAGER
from app.seed import seed

PORT = 8010


def blank_settings() -> Settings:
    """Nothing from .env or the environment, so no secret and no phone number can get in."""
    password = SecretStr(secrets.token_urlsafe(24))
    return Settings.model_construct(console_password=password, manager_name=MANAGER, morning_summary="off")


def fill_records(file: Path, **options):
    engine = make_engine(f"sqlite:///{file}", **options)
    with Session(engine) as session:
        seed(session, site_now().date())
        fill(session, site_now())
    return engine


def make_demo(folder: Path):
    """Never calls anyone and never opens the real records. Only the Sarvam key and the agent of Ask Site Khabar are taken from .env."""
    settings = blank_settings()
    given = Settings()
    settings.sarvam_api_key, settings.cowork_agent_id = given.sarvam_api_key, given.cowork_agent_id
    return create_app(settings, engine=fill_records(folder / "demo.db"), demo=True)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    with tempfile.TemporaryDirectory() as folder:
        demo = make_demo(Path(folder))
        print(f"Open http://localhost:{port} to try the demo. Stop it with Ctrl+C.")
        uvicorn.run(demo, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
