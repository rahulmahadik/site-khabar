"""Keeps an eye on the app itself: whether it runs, and what happened while it did not."""

import asyncio
import logging
import shutil

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlmodel import Session

from app import call_back, noting, task_call
from app.alarms import leave_open_unanswered
from app.alerting import place_calls
from app.call_log import fetch_missed
from app.daily_copy import keep_copy
from app.danger import call_manager
from app.missed import ALIVE_EVERY, note_alive
from app.models import utc_now
from app.old_records import remove_old
from app.own_voice import delete_finished
from app.rules import site_day

log = logging.getLogger(__name__)
router = APIRouter()

LOOK_EVERY = 10
TIDY_EVERY = 720
ENOUGH_ROOM = 50 * 1024 * 1024


@router.get("/health")
def health(request: Request):
    """For a program that watches the app. It says nothing about the site, so it needs no sign in."""
    state = request.app.state
    try:
        with state.engine.connect() as connection:
            # Takes the lock that a report needs, and writes nothing.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            connection.rollback()
        room = shutil.disk_usage(state.engine.url.database).free >= ENOUGH_ROOM
    except Exception:
        log.exception("The database cannot be written")
        room = False
    sarvam = "off" if not state.sarvam.ready else "failing" if state.health.trouble() == "sarvam" else "ok"
    answer = {"records": "ok" if room else "failing", "sarvam": sarvam}
    return JSONResponse(answer, 200 if room else 503)


def look(state, rounds: int) -> None:
    now = utc_now()
    with Session(state.engine) as session:
        note_alive(session, state.health, now)
        delete_finished(session, site_day(now))
        leave_open_unanswered(session, now)
        noting.end_quiet_calls(session, now)
    place_calls(state.engine, state.outbound, now)
    call_back.place_calls(state.engine, state.outbound, now)
    task_call.place_calls(state.engine, state.outbound, now)
    if rounds % LOOK_EVERY == 0:
        call_manager(state.engine, state.sarvam, state.outbound, state.settings, now)
        fetch_missed(state.engine, state.call_log, state.health, now)
    if rounds % TIDY_EVERY == 0:
        remove_old(state.engine, now)
        keep_copy(state.engine, state.settings.backup_folder, site_day(now))


async def keep_watch(state) -> None:
    rounds = 0
    while True:
        try:
            await asyncio.to_thread(look, state, rounds)
        except Exception:
            log.exception("The app could not note that it is running")
        rounds += 1
        await asyncio.sleep(ALIVE_EVERY.total_seconds())
