from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session

from app import console, hooks, tools, voice
from app.config import Settings
from app.db import make_engine
from app.sarvam import Sarvam, SarvamUnavailable
from app.seed import seed

STATIC = Path(__file__).resolve().parent / "static"


def create_app(settings: Settings | None = None, engine=None, sarvam=None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.engine = engine or make_engine(settings.database_url)
        app.state.sarvam = sarvam or Sarvam(settings.sarvam_api_key.get_secret_value())
        with Session(app.state.engine) as session:
            seed(session)
        yield

    app = FastAPI(title="Site Khabar", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    for module in (console, voice, tools, hooks):
        app.include_router(module.router)

    @app.exception_handler(SarvamUnavailable)
    def sarvam_unavailable(_request: Request, _error: SarvamUnavailable):
        return PlainTextResponse("The voice service did not answer", status_code=503)

    return app


app = create_app()
