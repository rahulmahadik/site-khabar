"""An older version on the records of a newer one, and back again."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    insert,
    inspect,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app import db
from app.models import Site, Worker


def newer_columns():
    return [
        Column("badge", String, nullable=False),
        Column("tools", JSON, nullable=False),
        Column("steps", Integer, nullable=False, default=3),
        Column("order", String),
        Column("chief", Integer, ForeignKey("worker.id")),
    ]


@pytest.fixture
def start(tmp_path, monkeypatch):
    """Starts a version of the app whose workers have these columns, on the same file each time."""

    def begin(*more):
        metadata = MetaData()
        workers = Table("worker", metadata, Column("id", Integer, primary_key=True), Column("name", String, nullable=False), *more)
        monkeypatch.setattr(db, "SQLModel", SimpleNamespace(metadata=metadata))
        return db.make_engine(f"sqlite:///{tmp_path / 'site.db'}"), workers

    return begin


def everything(engine, table):
    with engine.connect() as connection:
        return [row._asdict() for row in connection.execute(select(table).order_by(table.c.id))]


def write(engine, table, **values):
    with engine.begin() as connection:
        connection.execute(insert(table).values(**values))


def test_an_older_version_loses_nothing_of_a_newer_one(start):
    full = {"name": "Asha", "badge": "A7", "tools": ["drill"], "steps": 9, "order": "first", "chief": 1}
    write(*start(*newer_columns()), **full)
    engine, workers = start()
    write(engine, workers, name="Bimal")
    assert [row["name"] for row in everything(engine, workers)] == ["Asha", "Bimal"]
    # The second start of the older version finds nothing more to do.
    start()
    engine, workers = start(*newer_columns())
    asha, bimal = everything(engine, workers)
    assert asha == {"id": 1} | full
    assert bimal == {"id": 2, "name": "Bimal", "badge": "", "tools": [], "steps": 3, "order": None, "chief": None}
    with pytest.raises(IntegrityError):
        write(engine, workers, name="Chandan", badge="", tools=[], chief=99)


def test_a_newer_rule_for_what_is_there_once_does_not_stop_the_older_version(start):
    def badge():
        return Column("badge", String, nullable=False, index=True, unique=True)

    write(*start(badge()), name="Asha", badge="A7")
    engine, workers = start()
    for name in ("Bimal", "Chandan"):
        write(engine, workers, name=name)
    assert [(row["name"], row["badge"]) for row in everything(*start(badge()))] == [("Asha", "A7"), ("Bimal", None), ("Chandan", None)]


def test_what_a_newer_version_leaves_open_is_not_filled_in(start):
    write(*start(Column("floor", Integer)), name="Asha", floor=None)
    engine, workers = start(Column("floor", Integer, nullable=False, default=1))
    assert everything(engine, workers) == [{"id": 1, "name": "Asha", "floor": None}]


def test_an_older_version_starts_though_a_newer_one_left_something_open(start):
    write(*start(Column("floor", Integer), Column("badge", String, nullable=False)), name="Asha", floor=None, badge="A7")
    engine, workers = start(Column("floor", Integer, nullable=False))
    write(engine, workers, name="Bimal", floor=2)
    assert [row["floor"] for row in everything(engine, workers)] == [None, 2]


def test_a_day_that_nobody_can_know_stays_open(start):
    def due():
        return Column("due", DateTime, nullable=False)

    write(*start(due()), name="Asha", due=datetime(2026, 12, 28, 8, 0))
    write(*start(), name="Bimal")
    assert [row["due"] for row in everything(*start(due()))] == [datetime(2026, 12, 28, 8, 0), None]


def test_records_that_the_older_version_cannot_keep_apart_stay_as_they_are(start):
    rule = UniqueConstraint("name", "badge")
    engine, newer = start(Column("badge", String, nullable=False), rule)
    for badge in ("A7", "B2"):
        write(engine, newer, name="Asha", badge=badge)
    with pytest.raises(IntegrityError):
        start(UniqueConstraint("name"))
    assert [row["badge"] for row in everything(engine, newer)] == ["A7", "B2"]


def test_todays_records_keep_what_a_later_version_adds(tmp_path):
    url = f"sqlite:///{tmp_path / 'site.db'}"
    engine = db.make_engine(url)
    with Session(engine) as session:
        session.add(Site(id=1, name="Neem Tower"))
        session.flush()
        session.add(Worker(name="Asha", phone="+15550100000", site_id=1))
        session.commit()
    indexes = inspect(engine).get_indexes("worker")
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE worker ADD COLUMN shoes VARCHAR NOT NULL DEFAULT 'size 8'")
    engine = db.make_engine(url)
    with Session(engine) as session:
        session.add(Worker(name="Bimal", phone="+15550100001", site_id=1))
        session.commit()
        assert session.connection().exec_driver_sql("SELECT name, shoes FROM worker ORDER BY id").all() == [("Asha", "size 8"), ("Bimal", None)]
    assert indexes and inspect(engine).get_indexes("worker") == indexes
