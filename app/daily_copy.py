"""Keeps a copy of the records for each of the last days, in a folder that BACKUP_FOLDER names."""

import logging
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)

DAYS = 7


def keep_copy(engine, folder: str, today: date) -> None:
    if not folder:
        return
    copies = Path(folder)
    file = copies / f"site-khabar-{today}.db"
    if not file.exists():
        half_done = copies / "copying.part"
        half_done.unlink(missing_ok=True)
        # SQLite's own copy is whole even while the app is writing.
        with closing(engine.raw_connection()) as records, closing(sqlite3.connect(half_done)) as copy:
            records.driver_connection.backup(copy)
        half_done.chmod(0o600)
        half_done.rename(file)
        log.info("A copy of the records was made")
    for old in sorted(copies.glob("site-khabar-????-??-??.db"))[:-DAYS]:
        old.unlink()
