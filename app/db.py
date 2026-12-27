from contextlib import contextmanager

from sqlalchemy import UniqueConstraint, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateTable
from sqlmodel import SQLModel, create_engine

from app import models  # noqa: F401

# A caller is waiting, and the phone agent gives up after ten seconds.
WAIT_FOR_LOCK = 2
KEPT_OPEN = 10


def make_engine(url: str, **options):
    if "poolclass" not in options and make_url(url).database not in (None, "", ":memory:"):
        # A call keeps its connection while it waits for Sarvam. The server's threads are the limit, not the connections.
        options = {"pool_size": KEPT_OPEN, "max_overflow": -1} | options
    # An error with its parameters would put a caller's words and phone number into the log.
    engine = create_engine(
        url, connect_args={"check_same_thread": False, "timeout": WAIT_FOR_LOCK}, hide_parameters=True, **options
    )

    @event.listens_for(engine, "connect")
    def set_up(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
        # What is deleted is also wiped from the file.
        connection.execute("PRAGMA secure_delete=ON")

    SQLModel.metadata.create_all(engine)
    match_columns(engine)
    match_keys(engine)
    match_indexes(engine)
    return engine


@contextmanager
def all_or_nothing(engine):
    """SQLite's driver does not start a transaction for a change of a table, so a crash could leave it half done."""
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        yield connection


def match_columns(engine) -> None:
    """Brings a database made by an older version up to date and keeps its records."""
    with all_or_nothing(engine) as connection:
        for table in SQLModel.metadata.sorted_tables:
            present = {column["name"] for column in inspect(connection).get_columns(table.name)}
            gone = present - set(table.columns.keys())
            for index in inspect(connection).get_indexes(table.name):
                # SQLite does not drop a column that an index still uses.
                if gone & set(index["column_names"]):
                    connection.execute(text(f"DROP INDEX {index['name']}"))
            for name in gone:
                connection.execute(text(f"ALTER TABLE {table.name} DROP COLUMN {name}"))
            for column in table.columns:
                if column.name in present:
                    continue
                kind = column.type.compile(engine.dialect)
                of_site = column.name == "site_id"
                default = "" if column.nullable or of_site else f" NOT NULL DEFAULT {plain_default(column)}"
                added = f"ADD COLUMN {column.name} {kind}{default}"
                connection.execute(text(f"ALTER TABLE {table.name} {added}"))
                if of_site:
                    first = f"UPDATE {table.name} SET site_id = (SELECT min(id) FROM site)"
                    connection.execute(text(first))


def keys_of(table) -> set[frozenset[str]]:
    unique = [rule for rule in table.constraints if isinstance(rule, UniqueConstraint)]
    return {frozenset(rule.columns.keys()) for rule in (table.primary_key, *unique)}


def match_keys(engine) -> None:
    """SQLite cannot change a key or make a column optional, so such a table is copied into a new one."""
    present = inspect(engine)
    for table in SQLModel.metadata.sorted_tables:
        name = table.name
        old = [present.get_pk_constraint(name)["constrained_columns"]]
        old += [rule["column_names"] for rule in present.get_unique_constraints(name)]
        optional = {column["name"] for column in present.get_columns(name) if column["nullable"]}
        same_keys = {frozenset(columns) for columns in old} == keys_of(table)
        if same_keys and optional >= {column.name for column in table.columns if column.nullable}:
            continue
        create = str(CreateTable(table).compile(engine)).replace(f"TABLE {name} ", f"TABLE new_{name} ", 1)
        columns = ", ".join(table.columns.keys())
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
            with connection.begin():
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                connection.exec_driver_sql(create)
                connection.exec_driver_sql(f"INSERT INTO new_{name} ({columns}) SELECT {columns} FROM {name}")
                connection.exec_driver_sql(f"DROP TABLE {name}")
                connection.exec_driver_sql(f"ALTER TABLE new_{name} RENAME TO {name}")
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")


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
    if column.server_default is not None:
        return f"'{column.server_default.arg}'"
    if column.default is None:
        return "'[]'"
    value = column.default.arg
    return f"'{value}'" if isinstance(value, str) else str(int(value))
