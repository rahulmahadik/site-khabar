import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.daily_copy import DAYS, keep_copy
from app.models import Attendance

TODAY = date(2026, 12, 25)


@pytest.fixture
def copies(tmp_path):
    folder = tmp_path / "copies"
    folder.mkdir()
    return folder


def names(folder):
    return sorted(file.name for file in folder.iterdir())


def test_a_copy_can_be_opened_and_holds_the_records(client, copies):
    engine = client.app.state.engine
    keep_copy(engine, str(copies), TODAY)
    assert names(copies) == ["site-khabar-2026-12-25.db"]
    with closing(sqlite3.connect(copies / "site-khabar-2026-12-25.db")) as copy:
        assert copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert copy.execute("SELECT count(*) FROM worker").fetchone()[0] == 8


def test_only_the_last_days_are_kept_and_nothing_else_is_touched(client, copies):
    (copies / "mine.db").write_text("mine")
    for day in range(DAYS + 3):
        keep_copy(client.app.state.engine, str(copies), TODAY + timedelta(days=day))
    assert names(copies) == ["mine.db", *(f"site-khabar-{TODAY + timedelta(days=day)}.db" for day in range(3, DAYS + 3))]


def test_a_copy_that_stopped_halfway_is_made_again(client, copies):
    (copies / "copying.part").write_text("half")
    keep_copy(client.app.state.engine, str(copies), TODAY)
    keep_copy(client.app.state.engine, str(copies), TODAY)
    assert names(copies) == ["site-khabar-2026-12-25.db"]


def test_a_day_is_in_the_copy_of_the_next_day(client, copies, db):
    engine, tomorrow = client.app.state.engine, TODAY + timedelta(days=1)
    keep_copy(engine, str(copies), TODAY)
    db.add(Attendance(worker_id=1, day=TODAY, half_days=2))
    db.commit()
    for day in (TODAY, tomorrow):
        keep_copy(engine, str(copies), day)
    found = []
    for day in (TODAY, tomorrow):
        with closing(sqlite3.connect(copies / f"site-khabar-{day}.db")) as copy:
            found += copy.execute("SELECT count(*) FROM attendance").fetchone()
    assert found == [0, 1] and "everything up to the day before" in Path("docs/setup.md").read_text("utf-8")


def test_no_folder_means_no_copies(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    keep_copy(client.app.state.engine, "", TODAY)
    assert not list(tmp_path.glob("site-khabar-*")) and not (tmp_path / "copying.part").exists()
