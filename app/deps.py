from datetime import datetime
from hmac import compare_digest
from typing import Annotated

from fastapi import BackgroundTasks, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app.alarms import join_same
from app.config import SITE_TIMEZONE, Settings
from app.danger import call_manager, put_in_english
from app.outbound import Outbound
from app.repeats import join_repeats
from app.sarvam import Sarvam


def get_session(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


def get_sarvam(request: Request) -> Sarvam:
    return request.app.state.sarvam


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_outbound(request: Request) -> Outbound:
    return request.app.state.outbound


def site_now() -> datetime:
    return datetime.now(SITE_TIMEZONE)


Db = Annotated[Session, Depends(get_session)]
Voice = Annotated[Sarvam, Depends(get_sarvam)]
Config = Annotated[Settings, Depends(get_settings)]
Phones = Annotated[Outbound, Depends(get_outbound)]
Now = Annotated[datetime, Depends(site_now)]
Credentials = Annotated[
    HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
]


def require_secret(settings: Config, credentials: Credentials) -> None:
    secret = settings.agent_secret.get_secret_value()
    if not secret:
        raise HTTPException(503, "AGENT_SECRET is not set")
    given = credentials.credentials if credentials else ""
    if not compare_digest(given.encode(), secret.encode()):
        raise HTTPException(401, "Wrong or missing secret", {"WWW-Authenticate": "Bearer"})


def follow_up(request: Request, background: BackgroundTasks, now: Now) -> None:
    """Rings the manager and joins repeats after the reply, so the worker never waits for it."""
    state, request.state.afterwards = request.app.state, background
    background.add_task(call_manager, state.engine, state.sarvam, state.outbound, state.settings, now)
    background.add_task(put_in_english, state.engine, state.sarvam, state.tried)
    background.add_task(join_same, state.engine, state.sarvam)
    background.add_task(join_repeats, state.engine, state.sarvam, now)
