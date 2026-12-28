import re
from contextlib import contextmanager

from sqlalchemy import JSON, String, UniqueConstraint, event, inspect, null, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateTable
from sqlmodel import AutoString, SQLModel, create_engine

from app import models  # noqa: F401

# A caller is waiting, and the phone agent gives up after ten seconds.
WAIT_FOR_LOCK = 2
KEPT_OPEN = 10
# The default that marks a column as made optional by an older version, which did not know what to write there.
UNKNOWN_HERE = "NULL"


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


def write_alone(session) -> None:
    """From here to the commit nobody else writes, and every record is read again as it stands now. For a step that looks
    first and then writes. What was not saved before is dropped."""
    session.rollback()
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")


def match_columns(engine) -> None:
    """Brings a database made by an older version up to date and keeps its records, also what a newer version has added."""
    with all_or_nothing(engine) as connection:
        for table in SQLModel.metadata.sorted_tables:
            present = {column["name"]: column for column in inspect(connection).get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    # Two empty ones would be the same where each has to be different.
                    if present[column.name]["default"] == UNKNOWN_HERE and not column.nullable and not column.unique:
                        fill(connection, column)
                    continue
                kind = column.type.compile(engine.dialect)
                of_site = column.name == "site_id"
                default = "" if column.nullable or of_site else f" NOT NULL DEFAULT {plain_default(column)}"
                added = f"ADD COLUMN {column.name} {kind}{default}"
                connection.execute(text(f"ALTER TABLE {table.name} {added}"))
                if of_site:
                    first = f"UPDATE {table.name} SET site_id = (SELECT min(id) FROM site)"
                    connection.execute(text(first))


def fill(connection, column) -> None:
    """An older version that did not know this column has left it empty in the records it wrote."""
    default = column.default
    if default is not None:
        value = default.arg(None) if default.is_callable else default.arg
    elif isinstance(column.type, (JSON, String, AutoString)):
        value = [] if isinstance(column.type, JSON) else ""
    else:
        # Nobody knows the right day or number.
        return
    connection.execute(column.table.update().where(column.is_(null())).values({column.name: value}))


def keys_of(table) -> set[frozenset[str]]:
    unique = [rule for rule in table.constraints if isinstance(rule, UniqueConstraint)]
    return {frozenset(rule.columns.keys()) for rule in (table.primary_key, *unique)}


def match_keys(engine) -> None:
    """SQLite cannot change a key or make a column optional, so such a table is copied into a new one.
    Columns that only a newer version knows go with it. They have to be optional, because nothing is written into them here."""
    present, quoted = inspect(engine), engine.dialect.identifier_preparer.quote
    for table in SQLModel.metadata.sorted_tables:
        name = table.name
        old = [present.get_pk_constraint(name)["constrained_columns"]]
        old += [rule["column_names"] for rule in present.get_unique_constraints(name)]
        columns = present.get_columns(name)
        optional = {column["name"] for column in columns if column["nullable"]}
        newer = {column["name"]: column["type"] for column in columns if column["name"] not in table.columns}
        needed = {column.name for column in table.columns if column.nullable} | set(newer)
        same_keys = {frozenset(columns) for columns in old} == keys_of(table)
        if same_keys and optional >= needed:
            continue
        create = str(CreateTable(table).compile(engine)).replace(f"TABLE {name} ", f"TABLE new_{name} ", 1)
        for column in optional & set(table.columns.keys()):
            # Some records may have nothing there already.
            create = re.sub(rf'(\n\t"?{column}"? .*) NOT NULL', r"\1", create)
        leads_to = {
            key["constrained_columns"][0]: f" REFERENCES {quoted(key['referred_table'])} ({quoted(key['referred_columns'][0])})"
            for key in present.get_foreign_keys(name) if len(key["constrained_columns"]) == 1
        }
        kept = ", ".join(map(quoted, [*table.columns.keys(), *newer]))
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
            with connection.begin():
                connection.exec_driver_sql("BEGIN IMMEDIATE")
                connection.exec_driver_sql(create)
                for column, kind in newer.items():
                    added = f"{quoted(column)} {kind.compile(engine.dialect)} DEFAULT {UNKNOWN_HERE}{leads_to.get(column, '')}"
                    connection.exec_driver_sql(f"ALTER TABLE new_{name} ADD COLUMN {added}")
                connection.exec_driver_sql(f"INSERT INTO new_{name} ({kept}) SELECT {kept} FROM {name}")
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
