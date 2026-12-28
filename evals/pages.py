"""How fast the console opens, with the full sample data, on this computer. Asks no model and costs nothing.

uv run python -m evals.pages
"""

import json
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

from app.demo import blank_settings, fill_records
from app.main import create_app
from app.sample_site import Nobody
from app.samples import WithSamples
from evals.sentences import ANSWERS

PAGES = (
    "/", "/attendance", "/review", "/plan", "/requests", "/workers", "/workers/1", "/wages", "/issues", "/reports", "/stock",
    "/gear", "/announcements", "/calls", "/changes", "/emergency", "/settings", "/search?q=railing",
)
TIMES = 10
MEASURE = """() => {
  const page = performance.getEntriesByType('navigation')[0]
  const all = [page, ...performance.getEntriesByType('resource')]
  return {server: page.responseEnd - page.requestStart, ready: page.loadEventEnd, sent: all.reduce((sum, one) => sum + one.transferSize, 0)}
}"""


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        app = create_app(blank_settings(), engine=fill_records(Path(folder) / "site.db"), sarvam=WithSamples(Nobody()), demo=True)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
        threading.Thread(target=server.run, daemon=True).start()
        while not server.started:
            time.sleep(0.05)
        address = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
        found = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-audio-output"])
            for first in (True, False):
                visitor = browser.new_context()
                page = visitor.new_page()
                for path in PAGES:
                    for _ in range(1 if first else TIMES):
                        if first:
                            visitor.close()
                            visitor = browser.new_context()
                            page = visitor.new_page()
                        answer = page.goto(address + path)
                        assert answer.status == 200, f"{path} gave {answer.status}"
                        page.wait_for_function("() => performance.getEntriesByType('navigation')[0].loadEventEnd > 0")
                        found.append({"page": path, "first": first} | page.evaluate(MEASURE))
            browser.close()
        server.should_exit = True
    (ANSWERS / "pages.json").write_text(json.dumps(found, indent=1) + "\n", "utf-8")
    print(f"{len(found)} times a page was opened")


if __name__ == "__main__":
    main()
