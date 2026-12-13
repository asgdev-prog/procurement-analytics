"""Atomic, versioned PostgreSQL migrations with recognition of the alpha.1 schema."""

from importlib.resources import files

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from .model import TABLES

SCHEMA_VERSION = 3
PUBLISH_LOCK = 735014992


def lock_publication(connection: Connection) -> None:
    connection.execute(text("SELECT pg_advisory_xact_lock(:lock)"), {"lock": PUBLISH_LOCK})


def run_sql(connection: Connection, filename: str) -> None:
    script = files(__package__).joinpath("sql", filename).read_text(encoding="utf-8")
    with connection.connection.driver_connection.cursor() as cursor:
        cursor.execute(script)


def revision(connection: Connection) -> int:
    if connection.scalar(text("SELECT to_regclass('audit.schema_version')")) is None:
        return 0
    revisions = connection.scalars(text("SELECT revision FROM audit.schema_version ORDER BY revision")).all()
    if revisions != list(range(1, len(revisions) + 1)):
        raise ValueError("Database schema version history is incomplete")
    return len(revisions)


def require_current(connection: Connection) -> None:
    current = revision(connection)
    if current != SCHEMA_VERSION:
        raise ValueError(f"Database schema version {current} differs from required {SCHEMA_VERSION}. Run migrate.")


def recognize_v1(connection: Connection) -> bool:
    names = {f"core.{name}" for name in TABLES if name != "units"} | {
        "audit.etl_runs", "audit.data_quality_events", "audit.rejected_records", "staging.source_records",
    }
    present = {
        row[0] for row in connection.execute(text("""
            SELECT table_schema || '.' || table_name FROM information_schema.tables
            WHERE table_schema IN ('core', 'audit', 'staging', 'mart') AND table_type = 'BASE TABLE'
        """))
    }
    if not present:
        return False
    if present != names:
        raise ValueError("Unversioned database does not match the alpha.1 table set")
    quantity_types = connection.scalars(text("""
        SELECT data_type FROM information_schema.columns
        WHERE table_schema = 'core' AND table_name IN ('order_items', 'deliveries')
          AND column_name = 'quantity'
    """)).all()
    if quantity_types != ["integer", "integer"]:
        raise ValueError("Unversioned database does not match alpha.1 quantities")
    return True


def migrate(engine: Engine) -> int:
    with engine.begin() as connection:
        lock_publication(connection)
        current = revision(connection)
        if current > SCHEMA_VERSION:
            raise ValueError("Database schema is newer than this application")
        if current == 0:
            if not recognize_v1(connection):
                run_sql(connection, "core.sql")
                run_sql(connection, "mart.sql")
            connection.execute(text("""
                CREATE TABLE audit.schema_version (
                    revision INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
                )
            """))
            connection.execute(text("INSERT INTO audit.schema_version (revision) VALUES (1)"))
        if current < 2:
            for filename in ("upgrade_002.sql", "base_v2.sql", "analytics.sql", "bi.sql"):
                run_sql(connection, filename)
            connection.execute(text("INSERT INTO audit.schema_version (revision) VALUES (2)"))
        if current < 3:
            run_sql(connection, "upgrade_003.sql")
            connection.execute(text("INSERT INTO audit.schema_version (revision) VALUES (3)"))
    return SCHEMA_VERSION
