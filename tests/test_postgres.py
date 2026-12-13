import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text

from procurement_analytics import database
from procurement_analytics.model import TABLES
from procurement_analytics.pipeline import PipelineError, run_etl
from procurement_analytics.report import report

pytestmark = pytest.mark.integration
D = Decimal


def test_kpis_match_known_fixture(engine, known_snapshot):
    load = run_etl(engine, known_snapshot)
    assert load["rejected_count"] == 0
    kpi = report(engine, date(2024, 2, 5))
    assert kpi["overview"] == [{
        "order_count": 3, "item_count": 3, "ordered_units": 16, "ordered_value": D("162.50"),
        "received_units": 14, "received_value": D("122.00"),
        "ordered_unit_code": "PCS", "received_unit_code": "PCS",
    }]
    jan, feb = kpi["monthly"]
    assert (jan["order_count"], jan["ordered_value"], jan["received_value"]) == (1, D("141.50"), D("40.40"))
    assert (feb["order_count"], feb["ordered_value"], feb["received_value"]) == (2, D("21"), D("81.60"))
    assert [(row["category_id"], row["ordered_value"], row["share_pct"]) for row in kpi["categories"]] == [
        (1, D("122"), D("75.08")), (2, D("40.50"), D("24.92")), (3, D("0"), D("0")),
    ]
    assert [(row["supplier_id"], row["spend_rank"]) for row in kpi["top_suppliers"]] == [(1, 1), (2, 2)]
    jan_1, jan_2, feb_1, feb_2 = kpi["budgets"]
    assert (jan_1["variance"], jan_1["utilization_pct"]) == (D("-9.60"), D("80.80"))
    assert (jan_2["variance"], jan_2["utilization_pct"]) == (D("-12"), D("0"))
    assert (feb_1["received_value"], feb_1["variance"], feb_1["utilization_pct"]) == (D("60.60"), None, None)
    assert (feb_2["variance"], feb_2["utilization_pct"]) == (D("1"), D("105"))
    assert kpi["delivery_timeliness"] == [{"receipt_count": 3, "on_time_count": 2, "on_time_pct": D("66.67")}]
    assert kpi["line_fulfillment"] == {
        "as_of": date(2024, 2, 5), "due_line_count": 3, "fully_on_time_count": 1, "fully_on_time_pct": D("33.33"),
    }
    assert report(engine, date(2024, 1, 31))["line_fulfillment"]["fully_on_time_pct"] is None


def core_counts(engine):
    with engine.connect() as connection:
        return {name: connection.scalar(text(f"SELECT COUNT(*) FROM core.{name}")) for name in TABLES}


def test_repeat_etl_preserves_counts_and_lineage(engine, known_snapshot):
    with (known_snapshot / "order_items.csv").open("a", encoding="utf-8") as file:
        file.write("1,1,1,10,10.10\n5,1,1,-1,10.10\n")
    with (known_snapshot / "suppliers.csv").open("a", encoding="utf-8") as file:
        file.write("4,bad\x00name,3\n")
    first = run_etl(engine, known_snapshot, override_reason="known rejection fixture")
    before = core_counts(engine)
    second = run_etl(engine, known_snapshot, override_reason="known rejection fixture")
    assert core_counts(engine) == before == first["accepted_by_table"]
    assert first["source_sha256"] == second["source_sha256"]
    assert first["run_id"] != second["run_id"]
    assert second["rejected_count"] == 3
    assert second["duplicate_count"] == 1
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT status, input_count, accepted_count, rejected_count, duplicate_count, finished_at
            FROM audit.etl_runs WHERE run_id = :id
        """), {"id": second["run_id"]}).one()
        assert tuple(row[:5]) == ("succeeded", second["input_count"], second["accepted_count"], 3, 1)
        assert row.finished_at is not None
        rejected = connection.execute(text("""
            SELECT r.source_row, e.source_key, s.payload, r.code
            FROM audit.rejected_records r
            JOIN audit.data_quality_events e USING (run_id, entity, source_row, code, field)
            JOIN staging.source_records s USING (run_id, entity, source_row)
            WHERE r.run_id = :id AND r.entity = 'order_items' ORDER BY r.source_row
        """), {"id": second["run_id"]}).all()
        assert [(row[0], row[1]["item_id"], row[2]["quantity"], row[3]) for row in rejected] == [
            (5, "1", "10", "duplicate"), (6, "5", "-1", "nonpositive_quantity"),
        ]


def test_failed_copy_rolls_back_core_and_preserves_audit(engine, known_snapshot, monkeypatch):
    completed = run_etl(engine, known_snapshot)
    original_load = database.replace_core
    baseline = report(engine)

    def corrupt_load(connection, accepted):
        accepted["order_items"][0]["order_id"] = 2_000_000_000
        original_load(connection, accepted)

    monkeypatch.setattr(database, "replace_core", corrupt_load)
    with pytest.raises(PipelineError, match="23503"):
        run_etl(engine, known_snapshot)
    assert report(engine) == baseline
    with engine.connect() as connection:
        run = connection.execute(text("""
            SELECT run_id, status, error_type, accepted_count FROM audit.etl_runs
            WHERE source_path = :path AND status = 'failed'
        """), {"path": str(known_snapshot.resolve())}).one()
        assert run.status == "failed"
        assert "23503" in run.error_type
        assert run.accepted_count == completed["accepted_count"]
        assert connection.scalar(text("""
            SELECT COUNT(*) FROM staging.source_records WHERE run_id = :id
        """), {"id": run.run_id}) == completed["input_count"]


def test_malformed_snapshot_fails_before_publish(engine, known_snapshot):
    run_etl(engine, known_snapshot)
    baseline = core_counts(engine)
    path = known_snapshot / "categories.csv"
    path.write_text("wrong_header\n", encoding="utf-8")
    with pytest.raises(PipelineError, match="extract: InputError"):
        run_etl(engine, known_snapshot)
    assert core_counts(engine) == baseline
    with engine.connect() as connection:
        run = connection.execute(text("""
            SELECT status, input_count, error_type FROM audit.etl_runs
            WHERE source_path = :path AND status = 'failed'
        """), {"path": str(known_snapshot.resolve())}).one()
        assert run.status == "failed"
        assert run.input_count is None
        assert "categories.csv" in run.error_type


def test_concurrent_publications_leave_one_complete_snapshot(engine, known_snapshot):
    other = shutil.copytree(known_snapshot, known_snapshot.with_name("second"))
    for filename, old, new in (
        ("suppliers.csv", "Поставщик 1", "Поставщик второй версии"),
        ("budgets.csv", "50.00", "100.00"),
    ):
        path = other / filename
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(run_etl, engine, known_snapshot)
        second = workers.submit(run_etl, engine, other)
        loads = [first.result(), second.result()]
    assert loads[0]["source_sha256"] != loads[1]["source_sha256"]
    assert core_counts(engine) == loads[0]["accepted_by_table"] == loads[1]["accepted_by_table"]
    kpi = report(engine)
    observed = (kpi["top_suppliers"][0]["name"], kpi["budgets"][0]["budget_amount"])
    assert observed in {("Поставщик 1", D("50.00")), ("Поставщик второй версии", D("100.00"))}
