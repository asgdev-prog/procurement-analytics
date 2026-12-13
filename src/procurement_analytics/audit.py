"""Audit maintenance. Session leases protect active run IDs."""

from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from .migrations import lock_publication, require_current

LEASE = "hashtextextended(CAST(:id AS text), 277147)"


@contextmanager
def leased_connection(engine: Engine, run_id: UUID):
    with engine.connect() as connection:
        params = {"id": run_id}
        with connection.begin():
            require_current(connection)
            connection.execute(text(f"SELECT pg_advisory_lock({LEASE})"), params)
        try:
            yield connection
        finally:
            if connection.in_transaction():
                connection.rollback()
            if not connection.invalidated:
                try:
                    with connection.begin():
                        connection.execute(text(f"SELECT pg_advisory_unlock({LEASE})"), params)
                except Exception:
                    connection.invalidate()


def current_snapshot(connection: Connection) -> dict | None:
    row = connection.execute(text("""
        SELECT s.snapshot_id, s.run_id, s.source_sha256, s.published_at, s.counts, s.legacy
        FROM audit.current_snapshot c JOIN audit.published_snapshots s USING (snapshot_id)
    """)).mappings().one_or_none()
    return dict(row) if row else None


def recover_runs(engine: Engine, minutes: int, apply: bool = False) -> dict:
    if minutes < 1:
        raise ValueError("Minimum recovery age must be at least one minute")
    with engine.begin() as connection:
        require_current(connection)
        candidates = connection.scalars(text("""
            SELECT run_id FROM audit.etl_runs
            WHERE status = 'running' AND started_at < clock_timestamp() - make_interval(mins => :minutes)
            ORDER BY started_at, run_id
        """), {"minutes": minutes}).all()
        recoverable = []
        for run_id in candidates:
            params = {"id": run_id}
            if not connection.scalar(text(f"SELECT pg_try_advisory_xact_lock({LEASE})"), params):
                continue
            if apply:
                run = connection.scalar(text("""
                    UPDATE audit.etl_runs
                    SET status = 'failed', finished_at = clock_timestamp(), error_type = 'interrupted: lease expired'
                    WHERE run_id = :id AND status = 'running' RETURNING run_id
                """), params)
            else:
                run = connection.scalar(text("""
                    SELECT run_id FROM audit.etl_runs WHERE run_id = :id AND status = 'running'
                """), params)
            if run:
                recoverable.append(run)
    return {"dry_run": not apply, "run_ids": recoverable}


def prune_audit(engine: Engine, days: int, apply: bool = False) -> dict:
    if days < 1:
        raise ValueError("Audit retention must be at least one day")
    with engine.begin() as connection:
        require_current(connection)
        lock_publication(connection)
        candidates = connection.scalars(text("""
            SELECT r.run_id FROM audit.etl_runs r
            WHERE r.finished_at < clock_timestamp() - make_interval(days => :days)
              AND NOT EXISTS (
                  SELECT 1 FROM audit.current_snapshot c JOIN audit.published_snapshots s USING (snapshot_id)
                  WHERE s.run_id = r.run_id
              )
            ORDER BY r.finished_at, r.run_id
        """), {"days": days}).all()
        if apply and candidates:
            for table in (
                "audit.rejected_records", "audit.data_quality_events", "staging.source_records",
                "audit.published_snapshots", "audit.etl_runs",
            ):
                connection.execute(text(f"DELETE FROM {table} WHERE run_id = ANY(CAST(:ids AS uuid[]))"),
                                   {"ids": candidates})
    return {"dry_run": not apply, "run_count": len(candidates), "run_ids": candidates}
