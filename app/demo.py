"""A demo with six sample weeks and no password. It has its own database, which is thrown away at the end.

Run it with: uv run python -m app.demo
"""

import secrets
import socket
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


def is_taken(port: int) -> bool:
    """Asks at localhost as a browser does, so a program that listens on every address is found too."""
    try:
        socket.create_connection(("localhost", port), timeout=1).close()
    except OSError:
        return False
    return True


def main() -> None:
    given = sys.argv[1] if len(sys.argv) > 1 else str(PORT)
    if not given.isdecimal() or not 0 < int(given) < 65536:
        sys.exit("Give a port as a number, such as 8011: uv run python -m app.demo 8011")
    port = int(given)
    if is_taken(port):
        free = next(other for other in range(port + 1, port + 100) if not is_taken(other))
        sys.exit(f"Port {port} is taken by another program. Start the demo with another one: uv run python -m app.demo {free}")
    with tempfile.TemporaryDirectory() as folder:
        demo = make_demo(Path(folder))
        print(f"Open http://localhost:{port} to try the demo. Stop it with Ctrl+C.")
        uvicorn.run(demo, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
