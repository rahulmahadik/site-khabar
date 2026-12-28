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
from contextlib import closing, nullcontext, suppress
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from pathlib import Path
from time import monotonic

import uvicorn
from anyio import to_thread
from fastapi import FastAPI
from sqlalchemy.pool import NullPool
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders, State
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Match

from app import ask
from app.budget import Budget, Metered, Replies, made_before
from app.call_log import CallLog
from app.config import Settings
from app.db import make_engine
from app.demo import blank_settings, fill_records
from app.deps import follow_up, get_sarvam, site_now
from app.health import Health
from app.limits import Counts
from app.main import ROUTED, create_app
from app.news_sound import FOR_THE_HOUSE, HOUSE, HouseSounds, NewsSounds, keep_the_news_ready
from app.outbound import Outbound
from app.samples import WithSamples
from app.sarvam import Sarvam
from app.templating import templates

PORT = 8030
COOKIE = "site_khabar_visitor"
# Comes with the start page, so two pages opened from it at the same moment lead to one copy.
FIRST = "site_khabar_first"
KB, MB = 1024, 1024 * 1024
# A whole room can share one address, and it still leaves more than half of the places to others.
MAX_COPIES, FROM_ONE_ADDRESS = 150, 60
IDLE_SECONDS = 2 * 60 * 60
# A copy left alone this long may make room for someone new.
SPARE_AFTER = 10 * 60
# And this long for someone on the same network, when that network has all the places it gets and nobody has the copy open.
SPARE_FOR_THEIR_OWN = 2 * 60
# An open page asks for news every five seconds, or once a minute when it is behind another one.
STILL_OPEN = 90
CLEAN_EVERY = 60
# The sample weeks end today, so they are made again before they look old.
NEW_WEEKS_EVERY = 60 * 60
COOKIE_SECONDS = 24 * 60 * 60
# Every open page asks for news twelve times a minute, and some ask for their list as often.
COPIES_AN_HOUR, REQUESTS_A_MINUTE = 200, 2000
# A browser opens up to six connections, so fifty people who come at the same moment need three hundred.
MOST_CONNECTIONS = 700
# What people send is kept in memory, so more recordings and photos at once have to wait.
UPLOADS_AT_ONCE = 100
# While Sarvam is slow, talks keep a thread busy. The pages have as many again for themselves.
TALKS_AT_ONCE, THREADS = 40, 80
# These only look whether Sarvam is there.
NO_WAIT = ("/try", "/voice", "/work-round", "/khabar", "/settings", "/reports/new", "/announcements/new", "/api/about")
MAX_RECORDS = 10 * MB
A_FORM = 100 * KB
SLOWEST_UPLOAD = 30
# Choosing one of these gives a visitor their own copy. The others change no records.
STARTS, AT_THE_DOOR = ("/today", "/try", "/khabar", "/work-round", "/work-round/day", "/work-round/story"), ("/language", "/logout", "/feedback/demo", "/reviews/demo")
# These show nothing of a copy.
FOR_EVERYBODY = ("/", "/watch", "/api-docs", "/api-docs/openapi.json", "/docs", "/redoc", "/swagger")
# The app can ask for a new copy with these, also while it still has the name of an old one.
APP_BEGINS = ("/api/about", "/api/worker-session")
BUSY = "The demo is busy", "Many people are trying it, here or on your network. Please try again later. It can take up to an hour."


class TooBig(Exception):
    pass


@dataclass
class Copy:
    app: FastAPI
    file: Path
    address: str
    used_at: float
    # An open page looks for news by itself, which is not a person using it.
    seen_at: float = 0.0

    def remove(self) -> None:
        self.app.state.engine.dispose()
        self.file.unlink(missing_ok=True)


def most_bytes(path: str) -> int:
    if path == "/stock/challans":
        return 3 * MB
    if path.endswith("/turns") or path in ("/reports/drafts", "/announcements/check", "/ask", "/api/heard"):
        return MB
    return A_FORM


def asks_sarvam(dependant) -> bool:
    return dependant.call in (get_sarvam, follow_up) or any(map(asks_sarvam, dependant.dependencies))


WAITING = [route for module in ROUTED for route in module.router.routes if asks_sarvam(route.dependant)]


def waits_for_sarvam(scope) -> bool:
    if scope["method"] == "GET" and scope["path"] in NO_WAIT:
        return False
    return any(route.matches(scope)[0] is Match.FULL for route in WAITING)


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


class Visit:
    """One request to the demo, and what is sent back."""

    def __init__(self, demo: PublicDemo, scope, receive, send):
        self.demo, self.receive, self.send = demo, receive, send
        self.request = Request(scope, receive)
        self.path = self.request.url.path
        self.is_app = self.path.startswith("/api/")
        asked_for = self.request.cookies.get(COOKIE, "")
        self.visitor = asked_for if asked_for in demo.copies else ""
        self.is_gone, self.opened = bool(asked_for) and not self.visitor, ""
        self.first = self.request.cookies.get(FIRST, "")
        self.scope = scope | {"method": "GET"} if scope["method"] == "HEAD" else scope

    @property
    def needs_a_copy(self) -> bool:
        if self.request.method == "HEAD":
            # Something that checks a link, not a person.
            return False
        starts = self.path in STARTS or (self.request.method == "POST" and self.path not in AT_THE_DOOR)
        return bool((starts and not self.visitor) or (self.visitor and self.path == "/logout"))

    async def answer(self, app) -> None:
        """A finished response is a small app too."""
        await app(self.scope, self.receive, self.send_marked)

    async def send_marked(self, message) -> None:
        if message["type"] == "http.response.start":
            headers = MutableHeaders(scope=message)
            # A page has to be allowed to be read for this to be seen, so there is no robots.txt.
            headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
            if self.opened:
                self.give(headers, COOKIE, self.opened)
            elif self.is_gone and self.path == "/":
                headers.append("Set-Cookie", f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
            if self.path == "/" and not self.visitor and not self.first:
                self.give(headers, FIRST, secrets.token_urlsafe(32))
        await self.send(message)

    def give(self, headers: MutableHeaders, name: str, value: str) -> None:
        secure = "; Secure" if self.scope["scheme"] == "https" else ""
        headers.append("Set-Cookie", f"{name}={value}; Path=/; Max-Age={COOKIE_SECONDS}; HttpOnly; SameSite=Lax{secure}")

    async def to_the_start(self, start: str = "/") -> None:
        if self.is_app:
            return await self.answer(JSONResponse({"detail": "This copy of the demo is gone"}, 410))
        back = {"HX-Redirect": start} if "hx-request" in self.request.headers else {}
        await self.answer(RedirectResponse(start, 200 if back else 303, back))

    async def refuse(self, title: str, advice: str, status: int) -> None:
        if self.is_app:
            return await self.answer(JSONResponse({"detail": f"{title}. {advice}"}, status))
        self.request.scope["app"] = self.demo.door.app
        page = {"title": title, "advice": advice}
        await self.answer(templates.TemplateResponse(self.request, "error.html", page, status_code=status))

    async def show(self, app: FastAPI, body: bytes) -> None:
        """A page of their copy. The body was read already, so the app is given it once more."""
        given = is_missing = False

        async def receive_again():
            nonlocal given
            if given:
                return await self.receive()
            given = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send_unless_missing(message):
            """A link to something that is not in this copy leads to the start page, not to an error."""
            nonlocal is_missing
            if message["type"] == "http.response.start":
                is_missing = message["status"] == 404 and not self.is_app
            if not is_missing:
                await self.send_marked(message)

        await app(self.scope, receive_again, send_unless_missing)
        if is_missing:
            await self.to_the_start()


class PublicDemo:
    def __init__(self, folder: Path, spent: Path, sarvam=None, clock=monotonic):
        self.folder, self.clock = folder, clock
        self.settings = blank_settings()
        self.health = Health()
        given = Settings()
        key = given.sarvam_api_key.get_secret_value()
        self.settings.cowork_agent_id = given.cowork_agent_id
        self.sarvam = sarvam or Sarvam(key, health=self.health)
        self.budget, self.replies = Budget(spent), Replies(made_before())
        # What the app speaks by itself is paid from here, so visitors keep all of theirs.
        self.purse = Budget(spent.with_name(f"{spent.stem}-house.json"), most=FOR_THE_HOUSE)
        self.sounds = NewsSounds(spent.with_name(f"{spent.stem}-news"))
        self.site = create_app(self.settings, demo=True)
        self.site.middleware_stack = self.site.build_middleware_stack()
        self.salt = secrets.token_bytes(16)
        self.house = self.mark(HOUSE)
        self.copies: dict[str, Copy] = {}
        self.making = asyncio.Lock()
        self.talks, self.uploads = asyncio.Semaphore(TALKS_AT_ONCE), asyncio.Semaphore(UPLOADS_AT_ONCE)
        self.new_copies = Counts(3600, COPIES_AN_HOUR)
        self.requests = Counts(60, REQUESTS_A_MINUTE)
        self.pristine, self.made_for, self.made_at = folder / "pristine.db", None, 0.0
        self.first_engine = None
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
        # What is prepared for a query is the same for every copy, and once for each would fill the memory.
        first = self.first_engine = self.first_engine or engine
        engine.dialect, engine._compiled_cache = first.dialect, first._compiled_cache
        # The pages are the same for everyone. Only what they work with belongs to the visitor.
        app = copy.copy(self.site)
        is_house = address == self.house
        meter = Metered(self.sarvam, self.purse if is_house else self.budget, self.replies, visitor, address)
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
                # The same line of the news is spoken once for everybody.
                "news_sound": HouseSounds(self.sounds) if is_house else self.sounds,
            }
        )
        return Copy(app, file, address, self.clock())

    def address_of(self, request: Request) -> str:
        """Kept only as a mark that means nothing elsewhere. One home often has many IPv6 addresses."""
        given = request.client.host if request.client else ""
        with suppress(ValueError):
            if ip_address(given).version == 6:
                given = str(ip_network(f"{given}/64", strict=False))
        return self.mark(given)

    def mark(self, address: str) -> str:
        return hashlib.sha256(self.salt + address.encode()).hexdigest()

    def clean(self, idle: float = IDLE_SECONDS) -> None:
        now = self.clock()
        for visitor in [visitor for visitor, theirs in self.copies.items() if now - theirs.used_at > idle]:
            self.copies.pop(visitor).remove()

    def leave(self, address: str) -> None:
        for visitor in [visitor for visitor, theirs in self.copies.items() if theirs.address == address]:
            self.copies.pop(visitor).remove()

    def has_room(self, address: str) -> bool:
        """A network that has all its places, or comes when all are taken, gives up the one of its own that was left alone longest."""
        if len(self.copies) >= MAX_COPIES:
            self.clean(SPARE_AFTER)
        own = [visitor for visitor, theirs in self.copies.items() if theirs.address == address]
        if len(self.copies) < MAX_COPIES and len(own) < FROM_ONE_ADDRESS:
            return True
        now, spare = self.clock(), []
        for visitor in own:
            theirs = self.copies[visitor]
            if now - theirs.used_at > (SPARE_AFTER if now - theirs.seen_at < STILL_OPEN else SPARE_FOR_THEIR_OWN):
                spare.append((theirs.used_at, visitor))
        if not spare:
            return False
        self.copies.pop(min(spare)[1]).remove()
        return True

    async def open(self, visitor: str, address: str, first: str) -> str | None:
        """Gives a fresh copy. The visitor keeps their name, so the limit does not start again."""
        await self.renew_if_old()
        named = hashlib.sha256(self.salt + first.encode()).hexdigest() if first else ""
        async with self.making:
            if not visitor and named in self.copies:
                return named
            if self.new_copies.is_too_many(address, self.clock()):
                return None
            old = self.copies.pop(visitor, None)
            if not self.has_room(address):
                if old:
                    self.copies[visitor] = old
                return None
            if old:
                old.remove()
            visitor = visitor or named or secrets.token_urlsafe(32)
            self.copies[visitor] = await run_in_threadpool(self.make_copy, visitor, address)
            return visitor

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.live(receive, send)
        if scope["type"] != "http":
            return None
        visit = Visit(self, scope, receive, send)
        request, path, address = visit.request, visit.path, self.address_of(visit.request)
        if path.startswith("/static/"):
            return await visit.answer(self.door.app)
        if is_closed(request):
            return await visit.answer(PlainTextResponse("Not part of the demo", 404))
        if self.requests.is_too_many(address, self.clock()):
            return await visit.refuse(*BUSY, 429)
        async with self.uploads if most_bytes(path) > A_FORM else nullcontext():
            await self.let_in(visit, address)

    async def let_in(self, visit: Visit, address: str) -> None:
        request, path = visit.request, visit.path
        try:
            body = await read_body(request, most_bytes(path))
        except TooBig:
            return await visit.refuse("That is too big", "The demo takes a recording of up to 2 minutes or a photo of up to 3 MB.", 413)
        except TimeoutError:
            return await visit.refuse("That did not work", "The connection was too slow. Try again.", 408)
        # Somebody who comes back later gets a new copy without a word, wherever a visit can start.
        if visit.is_gone and path not in (*FOR_EVERYBODY, *APP_BEGINS) and not (path in STARTS and request.method == "GET"):
            return await visit.to_the_start()
        if visit.needs_a_copy:
            if path.startswith("/voice/calls/"):
                # The call was in a copy that is gone, or the browser keeps no cookies.
                return await visit.to_the_start("/" if request.cookies else "/?cookies=off")
            visit.opened = await self.open(visit.visitor, address, visit.first)
            if not visit.opened and path != "/today":
                return await visit.refuse(*BUSY, 503)
        theirs = self.copies.get(visit.opened or visit.visitor, self.door)
        theirs.seen_at = self.clock()
        if path != "/live":
            theirs.used_at = self.clock()
        if request.method == "POST" and path != "/logout" and theirs.file.stat().st_size > MAX_RECORDS:
            return await visit.refuse("Your copy is full", "Go back to the start page and choose Start fresh.", 413)
        if request.method == "HEAD" and path == "/try" and not visit.visitor:
            return await visit.answer(HTMLResponse())
        async with self.talks if waits_for_sarvam(visit.scope) else nullcontext():
            await visit.show(theirs.app, body)

    async def keep_clean(self) -> None:
        while True:
            await asyncio.sleep(CLEAN_EVERY)
            self.clean()
            await self.renew_if_old()

    async def live(self, receive, send) -> None:
        await receive()
        to_thread.current_default_thread_limiter().total_tokens = THREADS
        cleaning, speaking = asyncio.create_task(self.keep_clean()), asyncio.create_task(keep_the_news_ready(self))
        await send({"type": "lifespan.startup.complete"})
        await receive()
        cleaning.cancel()
        speaking.cancel()
        await asyncio.wait([speaking])
        self.clean(idle=-1)
        self.door.remove()
        self.pristine.unlink()
        await send({"type": "lifespan.shutdown.complete"})


def most_connections() -> int:
    """Each one can have a picture open too, and each thread the records. A machine often allows 1024 open files at first, a Mac 256."""
    others = 2 * THREADS + 100
    with suppress(ImportError):
        import resource

        allowed, highest = resource.getrlimit(resource.RLIMIT_NOFILE)
        allowed = max(allowed, min(highest, 2 * MOST_CONNECTIONS + others))
        resource.setrlimit(resource.RLIMIT_NOFILE, (allowed, highest))
        return min(MOST_CONNECTIONS, (allowed - others) // 2)
    return MOST_CONNECTIONS


def main() -> None:
    """Only what was spent today is kept from one start to the next."""
    spent = Path(sys.argv[1] if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "site-khabar-spent.json")
    with tempfile.TemporaryDirectory() as folder:
        print(f"The public demo is on http://localhost:{PORT}. Stop it with Ctrl+C.")
        options = {"log_level": "warning", "limit_concurrency": most_connections(), "server_header": False}
        uvicorn.run(PublicDemo(Path(folder), spent), host=os.environ.get("HOST", "127.0.0.1"), port=PORT, **options)


if __name__ == "__main__":
    main()
