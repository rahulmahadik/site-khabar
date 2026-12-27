"""The demo for strangers. Every visitor gets a private copy of the sample site, which is thrown away later.

Run it with: uv run python -m app.public_demo
It has no phone line, no passwords and no way to call out. See docs/setup.md.
"""

import asyncio
import copy
import hashlib
import os
import secrets
import sqlite3
import sys
import tempfile
from contextlib import closing, suppress
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from pathlib import Path
from time import monotonic

import uvicorn
from fastapi import FastAPI
from sqlalchemy.pool import NullPool
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders, State
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse

from app import ask
from app.budget import Budget, Metered, Replies
from app.call_log import CallLog
from app.config import Settings
from app.db import make_engine
from app.demo import blank_settings, fill_records
from app.deps import site_now
from app.health import Health
from app.limits import Counts
from app.main import create_app
from app.outbound import Outbound
from app.samples import WithSamples
from app.sarvam import Sarvam
from app.templating import templates

PORT = 8030
COOKIE = "site_khabar_visitor"
KB, MB = 1024, 1024 * 1024
MAX_COPIES = 150
IDLE_SECONDS = 2 * 60 * 60
# A copy left alone this long may make room for someone new.
SPARE_AFTER = 10 * 60
CLEAN_EVERY = 60
# The sample weeks end today, so they are made again before they look old.
NEW_WEEKS_EVERY = 60 * 60
COOKIE_SECONDS = 24 * 60 * 60
COPIES_AN_HOUR, REQUESTS_A_MINUTE = 30, 600
MAX_RECORDS = 10 * MB
SLOWEST_UPLOAD = 30
# Choosing one of these gives a visitor their own copy. The others change no records.
STARTS, AT_THE_DOOR = ("/today", "/try"), ("/language", "/logout", "/feedback/demo", "/reviews/demo")
# The app can ask for a new copy with these, also while it still has the name of an old one.
APP_BEGINS = ("/api/about", "/api/worker-session")
BUSY = "The demo is busy", "Many people are trying it right now. Please come back in a few minutes."


class TooBig(Exception):
    pass


@dataclass
class Copy:
    app: FastAPI
    file: Path
    used_at: float

    def remove(self) -> None:
        self.app.state.engine.dispose()
        self.file.unlink(missing_ok=True)


def most_bytes(path: str) -> int:
    if path == "/stock/challans":
        return 3 * MB
    if path.endswith("/turns") or path in ("/reports/drafts", "/announcements/check", "/ask"):
        return MB
    return 100 * KB


def is_closed(request: Request) -> bool:
    """There is no phone agent here, and nobody signs in."""
    path = request.url.path
    return path.startswith(("/tools", "/hooks", "/cowork")) or (path in ("/login", "/api/session") and request.method == "POST")


async def read_body(request: Request, most: int) -> bytes:
    body = bytearray()
    async with asyncio.timeout(SLOWEST_UPLOAD):
        async for piece in request.stream():
            body += piece
            if len(body) > most:
                raise TooBig
    return bytes(body)


class PublicDemo:
    def __init__(self, folder: Path, spent: Path, sarvam=None, clock=monotonic):
        self.folder, self.clock = folder, clock
        self.settings = blank_settings()
        self.health = Health()
        given = Settings()
        key = given.sarvam_api_key.get_secret_value()
        self.settings.cowork_agent_id = given.cowork_agent_id
        self.sarvam = sarvam or Sarvam(key, health=self.health)
        self.budget, self.replies = Budget(spent), Replies()
        self.site = create_app(self.settings, demo=True)
        self.site.middleware_stack = self.site.build_middleware_stack()
        self.salt = secrets.token_bytes(16)
        self.copies: dict[str, Copy] = {}
        self.making = asyncio.Lock()
        self.new_copies = Counts(3600, COPIES_AN_HOUR)
        self.requests = Counts(60, REQUESTS_A_MINUTE)
        self.pristine, self.made_for, self.made_at = folder / "pristine.db", None, 0.0
        self.renew()

    def renew(self) -> None:
        """Makes the records that every copy starts from, and the pages for people who have no copy yet."""
        self.pristine.unlink(missing_ok=True)
        fill_records(self.pristine).dispose()
        self.made_for, self.made_at = site_now().date(), self.clock()
        self.door = self.make_copy("door", "door")

    def is_old(self) -> bool:
        return self.made_for != site_now().date() or self.clock() - self.made_at > NEW_WEEKS_EVERY

    async def renew_if_old(self) -> None:
        async with self.making:
            if self.is_old():
                old = self.door
                await run_in_threadpool(self.renew)
                old.remove()

    def make_copy(self, visitor: str, address: str) -> Copy:
        file = self.folder / f"{secrets.token_hex(16)}.db"
        with closing(sqlite3.connect(self.pristine)) as made, closing(sqlite3.connect(file)) as new:
            made.backup(new)
        engine = make_engine(f"sqlite:///{file}", poolclass=NullPool)
        # The pages are the same for everyone. Only what they work with belongs to the visitor.
        app = copy.copy(self.site)
        meter = Metered(self.sarvam, self.budget, self.replies, visitor, address)
        app.state = State(
            {
                "settings": self.settings,
                "engine": engine,
                "sarvam": WithSamples(meter),
                "visitor": meter,
                "outbound": Outbound(self.settings),
                "call_log": CallLog(self.settings),
                "health": self.health,
                "demo": True,
                "door": visitor == "door",
                # Nobody has a place of their own in the copy that everyone sees.
                "last_page": None if visitor == "door" else "",
                "tried": {},
                "undo": {},
                "asked_now": Counts(60, ask.IN_A_MINUTE),
                "asked_today": Counts(24 * 3600, ask.IN_A_DAY),
                "feedback_from": self.site.state.feedback_from,
            }
        )
        return Copy(app, file, self.clock())

    def address_of(self, request: Request) -> str:
        """Kept only as a mark that means nothing elsewhere. One home often has many IPv6 addresses."""
        given = request.client.host if request.client else ""
        with suppress(ValueError):
            if ip_address(given).version == 6:
                given = str(ip_network(f"{given}/64", strict=False))
        return hashlib.sha256(self.salt + given.encode()).hexdigest()

    def clean(self, idle: float = IDLE_SECONDS) -> None:
        now = self.clock()
        for visitor in [visitor for visitor, theirs in self.copies.items() if now - theirs.used_at > idle]:
            self.copies.pop(visitor).remove()

    async def open(self, visitor: str, address: str) -> str | None:
        """Gives a fresh copy. The visitor keeps their name, so the limit does not start again."""
        await self.renew_if_old()
        async with self.making:
            if self.new_copies.is_too_many(address, self.clock()):
                return None
            if visitor in self.copies:
                self.copies.pop(visitor).remove()
            if len(self.copies) >= MAX_COPIES:
                self.clean(SPARE_AFTER)
            if len(self.copies) >= MAX_COPIES:
                return None
            visitor = visitor or secrets.token_urlsafe(32)
            self.copies[visitor] = await run_in_threadpool(self.make_copy, visitor, address)
            return visitor

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.live(receive, send)
        if scope["type"] != "http":
            return None
        request = Request(scope, receive)
        asked_for = request.cookies.get(COOKIE, "")
        visitor = asked_for if asked_for in self.copies else ""
        is_gone, opened = bool(asked_for) and not visitor, ""
        scope["state"] = {"copy_is_gone": is_gone}
        if scope["method"] == "HEAD":
            scope = scope | {"method": "GET"}

        async def send_marked(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # A page has to be allowed to be read for this to be seen, so there is no robots.txt.
                headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
                if opened:
                    secure = "; Secure" if scope["scheme"] == "https" else ""
                    headers.append("Set-Cookie", f"{COOKIE}={opened}; Path=/; Max-Age={COOKIE_SECONDS}; HttpOnly; SameSite=Lax{secure}")
                elif is_gone and path == "/":
                    headers.append("Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
            await send(message)

        async def to_the_start():
            if is_app:
                return await JSONResponse({"detail": "This copy of the demo is gone"}, 410)(scope, receive, send_marked)
            back = {"HX-Redirect": "/"} if "hx-request" in request.headers else {}
            await RedirectResponse("/", 200 if back else 303, back)(scope, receive, send_marked)

        async def refuse(title: str, advice: str, status: int):
            if is_app:
                return await JSONResponse({"detail": f"{title}. {advice}"}, status)(scope, receive, send_marked)
            scope["app"] = self.door.app
            page = {"title": title, "advice": advice}
            response = templates.TemplateResponse(request, "error.html", page, status_code=status)
            await response(scope, receive, send_marked)

        path, address = request.url.path, self.address_of(request)
        is_app = path.startswith("/api/")
        if path.startswith("/static/"):
            return await self.door.app(scope, receive, send_marked)
        if is_closed(request):
            return await PlainTextResponse("Not part of the demo", 404)(scope, receive, send_marked)
        if self.requests.is_too_many(address, self.clock()):
            return await refuse(*BUSY, 429)
        try:
            body = await read_body(request, most_bytes(path))
        except TooBig:
            return await refuse("That is too big", "The demo takes a recording of up to 2 minutes or a photo of up to 3 MB.", 413)
        except TimeoutError:
            return await refuse("That did not work", "The connection was too slow. Try again.", 408)
        if is_gone and path not in ("/", *APP_BEGINS):
            return await to_the_start()
        starts = path in STARTS or (request.method == "POST" and path not in AT_THE_DOOR)
        if (starts and not visitor) or (visitor and path == "/logout"):
            if path.startswith("/voice/calls/"):
                # The call was in a copy that is gone.
                return await to_the_start()
            opened = await self.open(visitor, address)
            if not opened and path != "/today":
                return await refuse(*BUSY, 503)
        theirs = self.copies.get(opened or visitor, self.door)
        # An open page looks for news by itself, which is not a person using it.
        if path != "/live":
            theirs.used_at = self.clock()
        if request.method == "POST" and path != "/logout" and theirs.file.stat().st_size > MAX_RECORDS:
            return await refuse("Your copy is full", "Go back to the start page and choose Start fresh.", 413)
        given = False

        async def receive_again():
            nonlocal given
            if given:
                return await receive()
            given = True
            return {"type": "http.request", "body": body, "more_body": False}

        is_missing = False

        async def send_unless_missing(message):
            """A link to something that is not in this copy leads to the start page, not to an error."""
            nonlocal is_missing
            if message["type"] == "http.response.start":
                is_missing = message["status"] == 404 and not is_app
            if not is_missing:
                await send_marked(message)

        await theirs.app(scope, receive_again, send_unless_missing)
        if is_missing:
            await to_the_start()

    async def keep_clean(self) -> None:
        while True:
            await asyncio.sleep(CLEAN_EVERY)
            self.clean()
            await self.renew_if_old()

    async def live(self, receive, send) -> None:
        await receive()
        cleaning = asyncio.create_task(self.keep_clean())
        await send({"type": "lifespan.startup.complete"})
        await receive()
        cleaning.cancel()
        self.clean(idle=-1)
        self.door.remove()
        self.pristine.unlink()
        await send({"type": "lifespan.shutdown.complete"})


def main() -> None:
    """Only what was spent today is kept from one start to the next."""
    spent = Path(sys.argv[1] if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "site-khabar-spent.json")
    with tempfile.TemporaryDirectory() as folder:
        print(f"The public demo is on http://localhost:{PORT}. Stop it with Ctrl+C.")
        options = {"log_level": "warning", "limit_concurrency": 200, "server_header": False}
        uvicorn.run(PublicDemo(Path(folder), spent), host=os.environ.get("HOST", "127.0.0.1"), port=PORT, **options)


if __name__ == "__main__":
    main()
