"""Many calls and many open consoles at once, on this computer, with a stand-in for Sarvam. Costs nothing.

uv run python -m evals.load                   # each scene for half a minute
uv run python -m evals.load --long 30         # one scene without a break, for so many minutes
"""

import argparse
import asyncio
import json
import random
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from itertools import count
from pathlib import Path
from statistics import median, quantiles

import httpx

from evals.load_server import PASSWORD, SECRET, WORKERS, phone_of
from evals.sentences import ANSWERS

KEPT = ANSWERS / "load.json"
# Seconds that a person needs to listen and speak, from the real test calls.
TALKS = (6, 12)
# The phone agent gives up after ten seconds.
TOO_LATE = 10
LAST_CALLS = 75
PAGES = ("/", "/attendance", "/review", "/requests", "/workers", "/calls", "/issues")


class Site:
    """The server in a process of its own, with an empty register and many workers."""

    def __init__(self, folder: str):
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.file, self.address = Path(folder) / "site.db", f"http://127.0.0.1:{port}"
        self.process = subprocess.Popen([sys.executable, "-m", "evals.load_server", str(self.file), str(port)])
        for _ in range(200):
            if self.process.poll() is not None:
                sys.exit("The server did not start")
            try:
                httpx.get(f"{self.address}/health", timeout=1)
                break
            except httpx.HTTPError:
                time.sleep(0.1)

    def memory(self) -> float:
        """In megabytes."""
        return int(subprocess.run(["ps", "-o", "rss=", "-p", str(self.process.pid)], capture_output=True, text=True, check=True).stdout) / 1024

    def saved(self) -> list[tuple]:
        with sqlite3.connect(f"file:{self.file}?mode=ro", uri=True) as records:
            days = records.execute("SELECT worker_id, 'day', overtime_minutes FROM attendance").fetchall()
            return days + records.execute("SELECT worker_id, topic, item_count FROM report").fetchall()

    def stop(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()


class Scene:
    def __init__(self, site: Site, client: httpx.AsyncClient, workers, hurry: bool = False):
        self.site, self.client, self.workers, self.hurry = site, client, workers, hurry
        self.times, self.pages, self.errors, self.told = [], [], [], []
        self.calls = 0

    async def ask(self, kept: list, method: str, path: str, **more):
        began = time.monotonic()
        try:
            answer = await self.client.request(method, self.site.address + path, **more)
        except httpx.HTTPError as problem:
            self.errors.append(type(problem).__name__)
            return None
        kept.append(time.monotonic() - began)
        if answer.status_code != 200:
            self.errors.append(str(answer.status_code))
            return None
        return answer

    async def tool(self, path: str, body: dict) -> dict:
        answer = await self.ask(self.times, "POST", path, json=body, headers={"Authorization": f"Bearer {SECRET}"})
        found = answer.json() if answer else {}
        if found.get("status") == "failed":
            self.errors.append("failed")
        return found

    async def talks(self) -> None:
        await asyncio.sleep(random.uniform(0.2, 0.5) if self.hurry else random.uniform(*TALKS))

    async def call(self) -> None:
        """A whole call: a day with overtime, some helmets, that was all, and the yes. The yes is sent twice."""
        worker = next(self.workers)
        helmets = worker % 9 + 1
        who = {"interaction_id": f"load-{worker}", "phone": phone_of(worker), "language_name": "Hindi"}
        await self.tool("/tools/caller", who)
        for words in ("आज पूरा दिन काम किया और दो घंटे ओवरटाइम किया", f"मुझे {helmets} हेलमेट चाहिए"):
            await self.talks()
            await self.tool("/tools/request", who | {"words": words})
        await self.talks()
        read = await self.tool("/tools/request", who | {"finished": True})
        await self.talks()
        yes = who | {"draft_id": read.get("draft_id", ""), "answer": "yes"}
        answers = await asyncio.gather(self.tool("/tools/confirm", yes), self.tool("/tools/confirm", yes))
        if any(one.get("status") == "saved" for one in answers):
            self.told += [(worker, "day", 120), (worker, "tools", helmets)]
        self.calls += 1

    async def keeps_calling(self, until: float) -> None:
        await asyncio.sleep(0 if self.hurry else random.uniform(0, TALKS[1]))
        while time.monotonic() < until:
            await self.call()

    async def manager(self, cookies: dict, until: float) -> None:
        """An open screen asks for news every five seconds, and the manager opens another page now and then."""
        await asyncio.sleep(random.uniform(0, 5))
        while time.monotonic() < until:
            await self.ask(self.pages, "GET", "/live", headers=cookies)
            if random.random() < 0.3:
                await self.ask(self.pages, "GET", random.choice(PAGES), headers=cookies)
            await asyncio.sleep(5)


def spread(times: list[float]) -> dict:
    if len(times) < 2:
        return {}
    cuts = quantiles(times, n=100)
    return {"middle": round(median(times), 3), "slow": round(cuts[94], 3), "slowest": round(max(times), 3), "late": sum(one > TOO_LATE for one in times)}


async def play(site: Site, workers, name: str, calls: int, managers: int, seconds: float, hurry: bool = False) -> dict:
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=None)
    async with httpx.AsyncClient(timeout=40, limits=limits, follow_redirects=False) as client:
        scene = Scene(site, client, workers, hurry)
        signed = await client.post(f"{site.address}/login", data={"password": PASSWORD})
        cookies = {"Cookie": "; ".join(f"{name}={value}" for name, value in signed.cookies.items())}
        client.cookies.clear()
        began, memory = time.monotonic(), [site.memory()]
        until = began + seconds
        jobs = [scene.keeps_calling(until) for _ in range(calls)] + [scene.manager(cookies, until) for _ in range(managers)]
        running = [asyncio.create_task(job) for job in jobs]
        # Calls that have begun may end, but a scene never hangs.
        while not all(job.done() for job in running) and time.monotonic() < until + LAST_CALLS:
            await asyncio.sleep(min(5, seconds / 5))
            memory.append(site.memory())
        unfinished = sum(not job.done() for job in running)
        for job in running:
            job.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        took = time.monotonic() - began
    return {
        "name": name, "calls_at_once": calls, "managers": managers, "seconds": round(took), "calls": scene.calls, "unfinished": unfinished,
        "requests": len(scene.times) + len(scene.pages), "a_second": round((len(scene.times) + len(scene.pages)) / took, 1),
        "tools": spread(scene.times), "pages": spread(scene.pages), "errors": {one: scene.errors.count(one) for one in set(scene.errors)},
        "memory": [round(one) for one in memory], "told": scene.told,
    }


def check(site: Site, scenes: list[dict]) -> dict:
    """Everything that got a yes is there exactly once, and nothing else is."""
    told, saved = [tuple(one) for scene in scenes for one in scene.pop("told")], site.saved()
    return {"told": len(told), "saved": len(saved), "lost": len(set(told) - set(saved)), "double": len(saved) - len(set(saved)), "extra": len(set(saved) - set(told))}


SCENES = [
    ("10 calls at once", 10, 5, False), ("50 calls at once", 50, 5, False), ("100 calls at once", 100, 5, False),
    ("50 calls, 50 open consoles", 50, 50, False), ("Morning rush, 60 without pauses", 60, 5, True),
    ("Morning rush, 150 without pauses", 150, 5, True), ("Morning rush, 300 without pauses", 300, 5, True),
]


def main() -> None:
    chosen = argparse.ArgumentParser(description=__doc__)
    chosen.add_argument("--long", type=float, default=0, help="Minutes for one scene without a break")
    chosen.add_argument("--scenes", type=int, nargs="*", help="Only these, counted from 0. Nothing is kept")
    given = chosen.parse_args()
    kept = json.loads(KEPT.read_text("utf-8")) if KEPT.exists() else {}
    scenes = [("Without a break", 25, 10, False)] if given.long else SCENES if given.scenes is None else [SCENES[at] for at in given.scenes]
    with tempfile.TemporaryDirectory() as folder:
        site = Site(folder)
        try:
            workers = iter(count(1))
            found = []
            for scene in scenes:
                found.append(asyncio.run(play(site, workers, *scene[:3], given.long * 60 or 25, scene[3])))
                print({key: value for key, value in found[-1].items() if key != "told"}, flush=True)
            records = check(site, found)
        finally:
            site.stop()
    assert next(workers) <= WORKERS, "More calls than workers"
    if given.scenes is not None:
        print(records)
        return
    kept["long" if given.long else "short"] = {"scenes": found, "records": records}
    KEPT.write_text(json.dumps(kept, indent=1) + "\n", "utf-8")
    print(records)


if __name__ == "__main__":
    main()
