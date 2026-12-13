"""PostgreSQL connection, schema installation, and batch I/O."""

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import ArgumentError

from .migrations import migrate
from .model import TABLES, Record


def connect(variable: str = "DATABASE_URL") -> Engine:
    load_dotenv(Path(".env"))
    configured = os.environ.get(variable)
    if not configured:
        raise ValueError(f"Configure {variable} using .env.example or the environment")
    try:
        url = make_url(configured)
    except (ArgumentError, ValueError) as error:
        raise ValueError(f"{variable} must be a PostgreSQL SQLAlchemy URL") from error
    if url.drivername != "postgresql+psycopg":
        raise ValueError(f"{variable} must start with postgresql+psycopg://")
    return create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 5})


def init_db(engine: Engine) -> None:
    migrate(engine)


def copy_rows(
    connection: Connection,
    target: str,
    columns: Iterable[str],
    rows: Iterable[Iterable[Any]],
) -> None:
    # Only module-owned table and column identifiers are passed to this function.
    with connection.connection.driver_connection.cursor() as cursor:
        with cursor.copy(f"COPY {target} ({', '.join(columns)}) FROM STDIN") as batch:
            for row in rows:
                batch.write_row(row)


def replace_core(connection: Connection, accepted: dict[str, list[Record]]) -> None:
    for name in reversed(TABLES):
        connection.execute(text(f"DELETE FROM core.{name}"))
    for name, table in TABLES.items():
        columns = list(table.columns)
        if name == "order_items":
            columns.append("is_price_anomaly")
        copy_rows(
            connection, f"core.{name}", columns,
            (tuple(record[column] for column in columns) for record in accepted[name]),
        )
