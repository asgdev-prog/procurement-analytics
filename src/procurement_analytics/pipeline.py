"""Archive each run and publish one validated snapshot atomically."""

import json
import logging
from pathlib import Path
from uuid import UUID, uuid4

from psycopg.types.json import Json
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from . import database
from .audit import current_snapshot, leased_connection
from .extract import Snapshot, extract
from .migrations import lock_publication
from .publication import publication_decision
from .quality import Validation, validate
from .settings import Settings

LOGGER = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    """The ETL terminated before committing a new core snapshot."""


class PublicationBlocked(PipelineError):
    def __init__(self, run_id: UUID, decision: dict):
        self.run_id = run_id
        self.decision = decision
        reasons = [entry["code"] for entry in decision["hard"] + decision["soft"]]
        super().__init__(f"Publication blocked for run {run_id}: {', '.join(sorted(set(reasons)))}")


def archive_source(connection: Connection, run_id: UUID, snapshot: Snapshot) -> None:
    with connection.begin():
        connection.execute(text("""
            UPDATE audit.etl_runs
            SET source_files = CAST(:files AS jsonb), source_sha256 = :fingerprint, input_count = :count
            WHERE run_id = :run_id
        """), {
            "files": json.dumps(snapshot.files), "fingerprint": snapshot.fingerprint,
            "count": snapshot.input_count, "run_id": run_id,
        })
        database.copy_rows(
            connection, "staging.source_records", ("run_id", "entity", "source_row", "payload"),
            ((run_id, name, row.number, Json(row.values))
             for name, rows in snapshot.rows.items() for row in rows),
        )


def archive_quality(connection: Connection, run_id: UUID, validation: Validation, summary: dict) -> None:
    with connection.begin():
        database.copy_rows(
            connection, "audit.data_quality_events",
            ("run_id", "entity", "source_row", "source_key", "code", "field", "disposition", "severity"),
            ((run_id, event.table, event.source_row, Json(event.source_key), event.code,
              event.field, event.disposition, event.severity) for event in validation.events),
        )
        database.copy_rows(
            connection, "audit.rejected_records", ("run_id", "entity", "source_row", "code", "field"),
            ((run_id, event.table, event.source_row, event.code, event.field)
             for event in validation.events if event.disposition == "rejected"),
        )
        connection.execute(text("""
            UPDATE audit.etl_runs
            SET accepted_count = :accepted_count, rejected_count = :rejected_count,
                duplicate_count = :duplicate_count
            WHERE run_id = :run_id
        """), {**summary, "run_id": run_id})


def finish_run(connection: Connection, run_id: UUID, error: str | None, decision: dict | None) -> None:
    connection.execute(text("""
        UPDATE audit.etl_runs
        SET status = :status, finished_at = clock_timestamp(), error_type = :error,
            publication_decision = CAST(:decision AS jsonb)
        WHERE run_id = :id AND status = 'running'
    """), {
        "id": run_id, "status": "failed" if error else "succeeded", "error": error,
        "decision": json.dumps(decision) if decision is not None else None,
    })


def record_snapshot(connection: Connection, run_id: UUID, digest: str, counts: dict) -> UUID:
    snapshot_id = uuid4()
    connection.execute(text("""
        INSERT INTO audit.published_snapshots (snapshot_id, run_id, source_sha256, counts)
        VALUES (:snapshot_id, :run, :digest, CAST(:counts AS jsonb))
    """), {"snapshot_id": snapshot_id, "run": run_id, "digest": digest, "counts": json.dumps(counts)})
    connection.execute(text("""
        INSERT INTO audit.current_snapshot (snapshot_id) VALUES (:id)
        ON CONFLICT (singleton) DO UPDATE SET snapshot_id = EXCLUDED.snapshot_id
    """), {"id": snapshot_id})
    return snapshot_id


def run_etl(
    engine: Engine, source: Path, settings: Settings | None = None, override_reason: str | None = None,
) -> dict:
    settings = settings or Settings()
    run_id = uuid4()
    decision = None
    with leased_connection(engine, run_id) as connection:
        with connection.begin():
            connection.execute(text("""
                INSERT INTO audit.etl_runs (run_id, source_path) VALUES (:run_id, :path)
            """), {"run_id": run_id, "path": str(source.resolve())})

        LOGGER.info("ETL started: run_id=%s", run_id)
        phase = "extract"
        try:
            snapshot = extract(source)
            phase = "staging"
            archive_source(connection, run_id, snapshot)
            phase = "validate"
            validation = validate(snapshot, settings.quality)
            summary = validation.summary()
            phase = "quality audit"
            archive_quality(connection, run_id, validation, summary)
            phase = "publish core"
            with connection.begin():
                lock_publication(connection)
                prior = current_snapshot(connection)
                decision = publication_decision(
                    validation, prior["counts"] if prior else {}, settings.publication, override_reason,
                )
                if decision["allowed"]:
                    database.replace_core(connection, validation.accepted)
                    snapshot_id = record_snapshot(
                        connection, run_id, snapshot.fingerprint, summary["accepted_by_table"],
                    )
                    finish_run(connection, run_id, None, decision)
                else:
                    finish_run(connection, run_id, "publication_blocked", decision)
            if not decision["allowed"]:
                raise PublicationBlocked(run_id, decision)
        except PublicationBlocked:
            raise
        except Exception as error:
            sqlstate = getattr(getattr(error, "orig", error), "sqlstate", None)
            code = f"{phase}: {type(error).__name__}" + (f" ({sqlstate})" if sqlstate else "")
            if phase == "extract":
                code += f": {error}"
            try:
                if not connection.invalidated:
                    with connection.begin():
                        finish_run(connection, run_id, code, decision)
            except Exception as audit_error:
                LOGGER.error("Unable to finalize audit run %s (%s)", run_id, type(audit_error).__name__)
            raise PipelineError(f"ETL run {run_id} failed during {code}") from error

    LOGGER.info("ETL committed: run_id=%s snapshot_id=%s", run_id, snapshot_id)
    return {
        "run_id": str(run_id), "snapshot_id": str(snapshot_id), "source_sha256": snapshot.fingerprint,
        "publication": decision, **summary,
    }
