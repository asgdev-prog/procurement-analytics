import csv
import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from procurement_analytics.bi import EXACT_LIMIT, exact_ticks, export_bi, export_scope
from procurement_analytics.pipeline import run_etl

CONTRACT = Path(__file__).resolve().parents[1] / "bi/model/contract.json"


def rows(directory, table):
    with (directory / f"{table}.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_export_scopes_and_exact_amounts():
    assert export_scope(date(2024, 2, 1), None, None) == ("month", date(2024, 2, 1), date(2024, 2, 29))
    assert export_scope(None, None, None) == ("full", None, None)
    with pytest.raises(ValueError):
        export_scope(date(2024, 2, 29), None, None)
    with pytest.raises(ValueError):
        export_scope(None, date(2024, 2, 2), None)
    with pytest.raises(ValueError):
        export_scope(None, date(2024, 3, 1), date(2024, 2, 28))
    assert exact_ticks(Decimal("170374.62125"), 100_000) == 17037462125
    assert exact_ticks(None, 100_000) is None
    with pytest.raises(ValueError):
        exact_ticks(Decimal(EXACT_LIMIT + 1), 1)
    with pytest.raises(ValueError):
        exact_ticks(Decimal("0.000001"), 100_000)


@pytest.mark.integration
def test_full_bi_export_joins_contract_keys_and_control_totals(engine, known_snapshot, tmp_path):
    load = run_etl(engine, known_snapshot)
    target = tmp_path / "report"
    manifest = export_bi(engine, target)
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    data = {table: rows(target, table) for table in contract["tables"]}

    assert manifest["format_version"] == 2
    assert manifest["snapshot_id"] == load["snapshot_id"]
    assert manifest["run_id"] == load["run_id"]
    assert manifest["source_sha256"] == load["source_sha256"]
    assert manifest["rows"]["fact_order_lines"] == load["accepted_by_table"]["order_items"]
    assert manifest["rows"]["fact_deliveries"] == load["accepted_by_table"]["deliveries"]
    assert len(data["dim_calendar"]) == 366
    assert data["dim_calendar"][0]["date_key"] == "2024-01-01"
    assert data["dim_calendar"][-1]["date_key"] == "2024-12-31"
    assert manifest["control_totals_rub"] == {
        "ordered_amount": "162.50000", "received_amount": "122.00000", "reference_amount": "162.50000",
        "purchase_price_variance": "0.00000", "indicative_price_reserve": "0.00000", "budget_amount": "82.00000",
    }
    assert {row["item_id"]: row["reference_effective_date"] for row in data["fact_order_lines"]} == {
        "1": "2024-01-01", "2": "2024-01-01", "3": "2024-01-01", "4": "",
    }
    assert {row["status"] for row in data["fact_orders"]} == {"ACTIVE", "CANCELLED"}
    for table, definition in contract["tables"].items():
        filename = f"{table}.csv"
        assert hashlib.sha256((target / filename).read_bytes()).hexdigest() == manifest["file_sha256"][filename]
        with (target / filename).open(encoding="utf-8") as file:
            assert next(csv.reader(file)) == list(definition["columns"])
        keys = [tuple(row[col] for col in definition["key"]) for row in data[table]]
        assert len(keys) == len(set(keys)) == manifest["rows"][table]
        assert all(all(key) for key in keys)
    for child, parent, *_ in contract["relationships"]:
        child_table, child_key = child.split(".")
        parent_table, parent_key = parent.split(".")
        target_keys = {row[parent_key] for row in data[parent_table]}
        assert len(target_keys) == len(data[parent_table])
        assert all(row[child_key] in target_keys for row in data[child_table])
    audit = {field for name in ("dim_audit_runs", "agg_quality_events") for field in contract["tables"][name]["columns"]}
    assert not audit & {"source_path", "source_files", "source_key", "publication_decision", "error_type", "payload"}


@pytest.mark.integration
def test_interval_and_legacy_month_export_and_empty_period(engine, known_snapshot, tmp_path):
    run_etl(engine, known_snapshot)
    january = export_bi(engine, tmp_path / "january", date(2024, 1, 1))
    period = export_bi(engine, tmp_path / "interval", start=date(2024, 1, 30), end=date(2024, 2, 2))
    empty = export_bi(engine, tmp_path / "empty", start=date(2023, 3, 1), end=date(2023, 3, 31))
    assert january["scope"] == "month" and january["rows"]["fact_budgets"] == 2
    assert january["control_totals_rub"]["received_amount"] == "40.40000"
    assert period["scope"] == "range"
    assert period["rows"]["fact_orders"] == 3 and period["rows"]["fact_order_lines"] == 2
    assert period["rows"]["fact_deliveries"] == 3 and period["rows"]["fact_budgets"] == 0
    assert period["file_sha256"]["agg_material_portfolio.csv"] == january["file_sha256"]["agg_material_portfolio.csv"]
    assert empty["rows"]["fact_orders"] == empty["rows"]["fact_deliveries"] == 0
    assert empty["control_totals_rub"]["ordered_amount"] == "0.00000"
    assert empty["snapshot_id"] == january["snapshot_id"]
