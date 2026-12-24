from sqlalchemy import event
from sqlmodel import SQLModel, create_engine

from app import models  # noqa: F401


def make_engine(url: str, **options):
    engine = create_engine(url, connect_args={"check_same_thread": False}, **options)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    SQLModel.metadata.create_all(engine)
    return engine
