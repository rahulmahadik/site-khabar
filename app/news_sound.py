"""The sound of the news in the demo. The app speaks the news of the sample site once a day by itself and keeps it in files, so
everybody hears it, also when the tries of the day are used up. It pays from a purse of its own, not from what visitors have."""

import asyncio
import hashlib
import logging
import re
import time
from base64 import b64decode, b64encode
from collections.abc import AsyncIterator
from contextlib import suppress
from html import unescape
from pathlib import Path

import httpx

from app.budget import Replies
from app.story import ADDRESS

log = logging.getLogger(__name__)
HOUSE = "house"
# Sarvam gets at most one line a second from here, so visitors never wait for it.
EVERY = 1.1
KEPT_SECONDS = 3 * 24 * 60 * 60
READY, PENDING = re.compile(r'type="hidden" name="words" value="([^"]+)"'), re.compile(r'name="pending" value="([^"]+)"')
SOUND = re.compile(r'data-(?:sound|unheard)="([^"]+)"')


class NewsSounds(Replies):
    """What visitors have heard stays in memory. Only the news of the sample site is in files, never words of a visitor."""

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder

    def file(self, key) -> Path:
        return self.folder / f"{hashlib.sha256(repr(key).encode()).hexdigest()}.mp3"

    def get(self, key):
        if clips := super().get(key):
            return clips
        with suppress(OSError):
            return [b64encode(self.file(key).read_bytes()).decode()]


class HouseSounds:
    """The same sounds for the visitor that the app itself is. What it hears is written into files."""

    def __init__(self, sounds: NewsSounds):
        self._sounds = sounds
        self.get = sounds.get

    def keep(self, key, clips: list[str]) -> None:
        self._sounds.keep(key, clips)
        with suppress(OSError):
            self._sounds.folder.mkdir(exist_ok=True)
            file = self._sounds.file(key)
            new = file.with_suffix(".new")
            new.write_bytes(b"".join(map(b64decode, clips)))
            new.replace(file)


def forget_old(folder: Path) -> None:
    for file in folder.glob("*.mp3"):
        with suppress(OSError):
            if time.time() - file.stat().st_mtime > KEPT_SECONDS:
                file.unlink()


def visitor_of(demo) -> httpx.AsyncClient:
    way = httpx.ASGITransport(app=demo, client=(HOUSE, 0))
    return httpx.AsyncClient(transport=way, base_url="http://localhost", follow_redirects=True, headers={"User-Agent": "robot"})


async def start_fresh(visitor: httpx.AsyncClient, language: str) -> None:
    """Without the cookies it is somebody new, with a new copy of the sample site."""
    visitor.cookies.clear()
    await visitor.get("/today")
    await visitor.post("/language", data={"language": language})


async def guided_days(visitor: httpx.AsyncClient, language: str = "en") -> AsyncIterator[str]:
    """Taps through the guided day with every ready answer, each time as somebody new, and then twice as somebody who comes
    back. Gives the last page of each call so far, and each evening."""
    for fresh in (language, "", ""):
        async for page in every_answer(visitor, fresh):
            yield page


async def every_answer(visitor: httpx.AsyncClient, fresh: str) -> AsyncIterator[str]:
    waiting = [()]
    while waiting:
        taps = waiting.pop()
        if fresh:
            await start_fresh(visitor, fresh)
        morning = await visitor.get(ADDRESS, params={"said": "true"})
        ringing = await visitor.post(f"{ADDRESS}/yes", data={"pending": unescape(PENDING.search(morning.text)[1])})
        call = ringing.url.path
        page = await visitor.post(call, data={"act": "pick_up"})
        for words in taps:
            page = await visitor.post(call, data={"words": words})
        yield page.text
        if answers := READY.findall(page.text):
            waiting += [(*taps, unescape(words)) for words in answers]
        else:
            yield (await visitor.get(f"{call}/evening")).text


async def speak_the_news(demo, every: float = EVERY) -> int:
    """Asks for every line that a visitor of the news or the guided day can hear. Returns how many there are."""
    heard = set()

    async def hear(page: str) -> None:
        for address in SOUND.findall(page):
            if address not in heard:
                heard.add(address)
                await visitor.get(address)
                await asyncio.sleep(every)

    try:
        async with visitor_of(demo) as visitor:
            for language in ("en", "hi"):
                await start_fresh(visitor, language)
                await hear((await visitor.get("/khabar")).text)
                async for page in guided_days(visitor, language):
                    await hear(page)
    finally:
        demo.leave(demo.house)
    return len(heard)


async def keep_the_news_ready(demo) -> None:
    """The sample weeks are made again every hour. What has a sound already costs nothing."""
    spoken = None
    while demo.sarvam.ready:
        try:
            await demo.renew_if_old()
            if spoken != demo.made_at:
                await speak_the_news(demo)
                forget_old(demo.sounds.folder)
                spoken = demo.made_at
        except Exception:
            log.warning("The news could not be spoken ahead")
        await asyncio.sleep(60)
