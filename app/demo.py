"""A demo with a made-up week and no password. It has its own database, which is thrown away at the end.

Run it with: uv run python -m app.demo
"""

import secrets
import sys
import tempfile
from pathlib import Path

import uvicorn
from sqlmodel import Session

from app.config import Settings
from app.db import make_engine
from app.deps import site_now
from app.main import create_app
from app.sample_week import MANAGER, fill
from app.seed import seed

PORT = 8010


def make_demo(folder: Path):
    """Never calls anyone and never opens the real records. Only the Sarvam key is taken from .env."""
    settings = Settings(
        _env_file=None,
        sarvam_api_key=Settings().sarvam_api_key,
        console_password=secrets.token_urlsafe(24),
        manager_name=MANAGER,
        agent_secret="",
        webhook_signing_secret="",
        outbound_calls="off",
        morning_summary="off",
    )
    engine = make_engine(f"sqlite:///{folder / 'demo.db'}")
    with Session(engine) as session:
        seed(session, site_now().date())
        fill(session, site_now())
    return create_app(settings, engine=engine, demo=True)


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PORT
    with tempfile.TemporaryDirectory() as folder:
        print(f"Open http://localhost:{port} and choose Open the demo. Stop it with Ctrl+C.")
        uvicorn.run(make_demo(Path(folder)), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
