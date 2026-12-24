from sqlalchemy import event, inspect, text
from sqlmodel import SQLModel, create_engine

from app import models  # noqa: F401


def make_engine(url: str, **options):
    engine = create_engine(url, connect_args={"check_same_thread": False}, **options)

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    SQLModel.metadata.create_all(engine)
    add_new_columns(engine)
    return engine


def add_new_columns(engine) -> None:
    """Lets a database made by an older version keep its records."""
    with engine.begin() as connection:
        for table in SQLModel.metadata.sorted_tables:
            present = {column["name"] for column in inspect(connection).get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                kind = column.type.compile(engine.dialect)
                default = "" if column.nullable else f" NOT NULL DEFAULT {plain_default(column)}"
                added = f"ADD COLUMN {column.name} {kind}{default}"
                connection.execute(text(f"ALTER TABLE {table.name} {added}"))


def plain_default(column) -> str:
    value = column.default.arg
    return f"'{value}'" if isinstance(value, str) else str(int(value))
