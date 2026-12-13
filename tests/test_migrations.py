from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from procurement_analytics.migrations import migrate, revision, run_sql
from procurement_analytics.report import report

pytestmark = pytest.mark.integration


def test_upgrade_preserves_alpha1_core_audit_and_snapshot(engine):
    name = f"procurement_migrate_{uuid4().hex}_test"
    admin = engine.execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.exec_driver_sql(f"CREATE DATABASE {name}")
    legacy = create_engine(engine.url.set(database=name), hide_parameters=True)
    try:
        run_id = uuid4()
        with legacy.begin() as connection:
            run_sql(connection, "core.sql")
            run_sql(connection, "mart.sql")
            for sql in (
                "INSERT INTO core.suppliers VALUES (1, 'supplier', 1)",
                "INSERT INTO core.categories VALUES (1, 'category')",
                "INSERT INTO core.departments VALUES (1, 'department')",
                "INSERT INTO core.materials VALUES (1, 1, 'material')",
                "INSERT INTO core.purchase_orders VALUES (1, 1, 1, '2024-01-01', '2024-01-02', 'ACTIVE')",
                "INSERT INTO core.order_items VALUES (1, 1, 1, 4, 10.00)",
                "INSERT INTO core.deliveries VALUES (1, 1, '2024-01-02', 3)",
            ):
                connection.exec_driver_sql(sql)
            connection.execute(text("""
                INSERT INTO audit.etl_runs
                    (run_id, source_path, source_sha256, status, finished_at, input_count, accepted_count, rejected_count)
                VALUES (:id, 'fixture', repeat('a',64), 'succeeded', clock_timestamp(), 7, 7, 0)
            """), {"id": run_id})
            connection.execute(text("""
                INSERT INTO staging.source_records VALUES (:id, 'suppliers', 1, '{"supplier_id":"1"}')
            """), {"id": run_id})
            connection.execute(text("""
                INSERT INTO audit.data_quality_events
                VALUES (:id, 'suppliers', 1, '{"supplier_id":"1"}', 'normalized_text', 'name', 'accepted')
            """), {"id": run_id})
            assert revision(connection) == 0
        assert migrate(legacy) == migrate(legacy) == 3
        kpi = report(legacy)
        assert kpi["snapshot"]["run_id"] == run_id and kpi["snapshot"]["legacy"]
        assert kpi["snapshot"]["source_sha256"] == "a" * 64
        assert kpi["overview"][0]["ordered_value"] == 40
        assert kpi["overview"][0]["received_value"] == 30
        assert kpi["overview"][0]["ordered_unit_code"] == "PCS"
        with legacy.connect() as connection:
            assert revision(connection) == 3
            assert connection.scalar(text("SELECT severity FROM audit.data_quality_events")) == "INFO"
            assert connection.scalar(text("SELECT COUNT(*) FROM staging.source_records")) == 1
    finally:
        legacy.dispose()
        with admin.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE {name}")
