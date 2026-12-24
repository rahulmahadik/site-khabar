from sqlalchemy import event, inspect, text
from sqlmodel import SQLModel, create_engine

from app import models  # noqa: F401


def make_engine(url: str, **options):
    engine = create_engine(url, connect_args={"check_same_thread": False}, **options)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    SQLModel.metadata.create_all(engine)
    match_columns(engine)
    match_indexes(engine)
    return engine


def match_columns(engine) -> None:
    """Brings a database made by an older version up to date and keeps its records."""
    with engine.begin() as connection:
        for table in SQLModel.metadata.sorted_tables:
            present = {column["name"] for column in inspect(connection).get_columns(table.name)}
            for name in present - set(table.columns.keys()):
                connection.execute(text(f"ALTER TABLE {table.name} DROP COLUMN {name}"))
            for column in table.columns:
                if column.name in present:
                    continue
                kind = column.type.compile(engine.dialect)
                default = "" if column.nullable else f" NOT NULL DEFAULT {plain_default(column)}"
                added = f"ADD COLUMN {column.name} {kind}{default}"
                connection.execute(text(f"ALTER TABLE {table.name} {added}"))


def match_indexes(engine) -> None:
    """Replaces indexes whose rule has changed, such as a phone that may now be shared."""
    with engine.begin() as connection:
        for table in SQLModel.metadata.sorted_tables:
            present = {index["name"]: bool(index["unique"]) for index in inspect(connection).get_indexes(table.name)}
            for index in table.indexes:
                if present.get(index.name) == bool(index.unique):
                    continue
                if index.name in present:
                    index.drop(connection)
                index.create(connection)


def plain_default(column) -> str:
    if column.default is None:
        return "'[]'"
    value = column.default.arg
    return f"'{value}'" if isinstance(value, str) else str(int(value))
