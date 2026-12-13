"""Portable, typed CSV exports of one published PostgreSQL snapshot."""

import csv
import hashlib
import json
from calendar import monthrange
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from .audit import current_snapshot
from .migrations import require_current
from .model import TABLES
from .report import ABC_XYZ, SCORECARD, analytics_parameters
from .settings import AnalyticsSettings

EXPORT_VERSION = 2
MONEY_SCALE = 100_000
QUANTITY_SCALE = 1_000
EXACT_LIMIT = 2**53 - 1
CONTROL_FIELDS = {
    "fact_order_lines": {
        "ordered_amount": "ordered_ticks", "reference_amount": "reference_ticks",
        "purchase_price_variance": "ppv_ticks", "indicative_price_reserve": "reserve_ticks",
    },
    "fact_deliveries": {"received_amount": "received_ticks"},
    "fact_budgets": {"budget_amount": "budget_ticks"},
}

AUDIT_CODES = (
    "required", "invalid_text", "invalid_integer", "invalid_money", "invalid_date", "invalid_quantity",
    "invalid_unit", "nonpositive_integer", "nonpositive_money", "nonpositive_quantity",
    "fractional_piece", "duplicate", "conflicting_key", "unknown_reference", "not_month_start",
    "invalid_status", "date_sequence", "missing_price_reference", "price_anomaly",
    "cancelled_order_delivery", "over_delivery", "normalized_text",
)

CALENDAR = """
SELECT day::date AS date_key, date_trunc('month', day)::date AS month_start,
       EXTRACT(YEAR FROM day)::int AS year, EXTRACT(QUARTER FROM day)::int AS quarter,
       EXTRACT(MONTH FROM day)::int AS month_number, EXTRACT(ISODOW FROM day)::int AS iso_weekday,
       to_char(day, 'YYYY-MM') AS year_month,
       EXTRACT(YEAR FROM day)::int * 100 + EXTRACT(MONTH FROM day)::int AS year_month_key
FROM (
    SELECT date_trunc('year', MIN(date_key)::timestamp) AS first_day,
           date_trunc('year', MAX(date_key)::timestamp) + INTERVAL '1 year - 1 day' AS last_day
    FROM bi.dim_calendar
) b CROSS JOIN LATERAL generate_series(b.first_day, b.last_day, INTERVAL '1 day') day
"""
ORDER_LINES = """
SELECT f.*, p.reference_price, p.reference_effective_date, p.reference_value, p.ppv,
       p.indicative_reserve, p.reference_deviation,
       CASE WHEN p.reference_deviation < -0.20 THEN 'Ниже −20%'
            WHEN p.reference_deviation < -0.05 THEN 'От −20% до −5%'
            WHEN p.reference_deviation <= 0.05 THEN 'В пределах ±5%'
            WHEN p.reference_deviation <= 0.20 THEN 'От +5% до +20%'
            WHEN p.reference_deviation > 0.20 THEN 'Выше +20%' END AS deviation_band,
       CASE WHEN p.reference_deviation < -0.20 THEN 1 WHEN p.reference_deviation < -0.05 THEN 2
            WHEN p.reference_deviation <= 0.05 THEN 3 WHEN p.reference_deviation <= 0.20 THEN 4
            WHEN p.reference_deviation > 0.20 THEN 5 END AS deviation_band_key,
       COALESCE(f.due_date <= :score_as_of AND f.status = 'ACTIVE', FALSE) AS eligible_due_line,
       COALESCE(l.fulfilled_on_time, FALSE) AS fulfilled_on_time,
       CASE WHEN f.status = 'ACTIVE' THEN LEAST(1, l.received_units / NULLIF(l.ordered_units, 0)) END AS fulfillment_ratio
FROM bi.fact_order_lines f
LEFT JOIN mart.price_lines p USING (item_id)
LEFT JOIN mart.line_fulfillment l USING (item_id)
"""
HORIZON = """
WITH dates AS (
    SELECT order_date AS first_day, order_date AS last_day FROM bi.fact_orders
    UNION ALL SELECT delivery_date, delivery_date FROM bi.fact_deliveries
    UNION ALL SELECT month, (month + INTERVAL '1 month - 1 day')::date FROM bi.fact_budgets
)
SELECT MIN(first_day) AS observed_start, MAX(last_day) AS observed_end,
       (SELECT MIN(order_date) FROM mart.active_orders) AS classification_start,
       (SELECT MAX(order_date) FROM mart.active_orders) AS classification_end,
       GREATEST((SELECT MAX(order_date) FROM mart.active_orders),
                (SELECT MAX(delivery_date) FROM bi.fact_deliveries)) AS score_as_of
FROM dates
"""


@dataclass(frozen=True)
class ExportTable:
    query: str
    order_by: str
    day: str | None = None
    scaled: tuple[tuple[str, str, int], ...] = ()


TABLE_EXPORTS = {
    "dim_calendar": ExportTable(CALENDAR, "date_key"),
    "dim_suppliers": ExportTable("SELECT * FROM bi.dim_suppliers", "supplier_id"),
    "dim_categories": ExportTable("SELECT * FROM bi.dim_categories", "category_id"),
    "dim_materials": ExportTable("SELECT * FROM bi.dim_materials", "material_id"),
    "dim_departments": ExportTable("SELECT * FROM bi.dim_departments", "department_id"),
    "dim_units": ExportTable("SELECT * FROM bi.dim_units", "unit_code"),
    "fact_orders": ExportTable("SELECT * FROM bi.fact_orders", "order_id", "order_date"),
    "fact_order_lines": ExportTable(ORDER_LINES, "item_id", "order_date", (
        ("ordered_value", "ordered_ticks", MONEY_SCALE),
        ("reference_value", "reference_ticks", MONEY_SCALE),
        ("ppv", "ppv_ticks", MONEY_SCALE),
        ("indicative_reserve", "reserve_ticks", MONEY_SCALE),
        ("quantity", "quantity_milli", QUANTITY_SCALE),
    )),
    "fact_deliveries": ExportTable("SELECT * FROM bi.fact_deliveries", "delivery_id", "delivery_date", (
        ("received_value", "received_ticks", MONEY_SCALE), ("quantity", "quantity_milli", QUANTITY_SCALE),
    )),
    "fact_budgets": ExportTable("SELECT * FROM bi.fact_budgets", "department_id, month", "month", (
        ("plan_value", "budget_ticks", MONEY_SCALE),
    )),
    "agg_material_portfolio": ExportTable(f"""
        SELECT p.*, CASE WHEN p.abc IS NOT NULL AND p.xyz IS NOT NULL
                         THEN p.abc || p.xyz END AS abc_xyz,
               ROW_NUMBER() OVER (ORDER BY p.ordered_value DESC, p.material_id) AS abc_position
        FROM ({ABC_XYZ}) p
    """, "material_id", scaled=(("ordered_value", "ordered_ticks", MONEY_SCALE),)),
    "agg_supplier_scorecard": ExportTable(SCORECARD, "supplier_id", scaled=(
        ("ordered_value", "ordered_ticks", MONEY_SCALE), ("received_value", "received_ticks", MONEY_SCALE),
    )),
    "dim_audit_runs": ExportTable("""
        SELECT run_id, started_at, finished_at, status, input_count, accepted_count, rejected_count,
               duplicate_count, CASE WHEN status = 'succeeded' THEN 'published'
                   WHEN error_type = 'publication_blocked' THEN 'blocked' ELSE status END AS publication_state,
               run_id = :current_run AS is_current
        FROM audit.etl_runs
    """, "started_at, run_id"),
    "agg_quality_events": ExportTable("""
        SELECT run_id, CASE WHEN entity = ANY(:entities) THEN entity ELSE 'other' END AS entity,
               severity, CASE WHEN code = ANY(:audit_codes) THEN code ELSE 'other' END AS code,
               COUNT(*) AS event_count
        FROM audit.data_quality_events GROUP BY 1, 2, 3, 4
    """, "run_id, entity, severity, code"),
    "dim_snapshot": ExportTable("""
        SELECT CAST(:snapshot_id AS uuid) AS snapshot_id, CAST(:current_run AS uuid) AS run_id,
               CAST(:source_sha256 AS text) AS source_sha256, CAST(:published_at AS timestamptz) AS published_at,
               CAST(:observed_start AS date) AS observed_start, CAST(:observed_end AS date) AS observed_end,
               CAST(:start_date AS date) AS export_start, CAST(:end_date AS date) AS export_end,
               CAST(:classification_start AS date) AS classification_start,
               CAST(:classification_end AS date) AS classification_end, CAST(:score_as_of AS date) AS score_as_of,
               CAST(:export_scope AS text) AS export_scope
    """, "snapshot_id"),
}


def export_scope(month: date | None, start: date | None, end: date | None) -> tuple[str, date | None, date | None]:
    if month:
        if start or end or month.day != 1:
            raise ValueError("Use the first day of a month and omit range arguments with --month")
        return "month", month, month.replace(day=monthrange(month.year, month.month)[1])
    if start or end:
        if start is None or end is None or start > end:
            raise ValueError("Provide both range dates, with start on or before end")
        return "range", start, end
    return "full", None, None


def csv_value(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def exact_ticks(value: Decimal | None, scale: int) -> int | None:
    if value is None:
        return None
    ticks = Decimal(value) * scale
    if ticks != ticks.to_integral_value() or abs(ticks) > EXACT_LIMIT:
        raise ValueError("The export contains a numeric value outside the exact PBIP range")
    return int(ticks)


def write_table(
    connection: Connection, directory: Path, name: str, table: ExportTable, params: dict,
) -> tuple[int, str, dict[str, int]]:
    where = ""
    if table.day and params["export_scope"] != "full":
        where = f" WHERE exported.{table.day} BETWEEN :start_date AND :end_date"
        if name == "fact_budgets":
            where += " AND exported.month + INTERVAL '1 month - 1 day' <= :end_date"
    statement = text(f"SELECT * FROM ({table.query}) exported{where} ORDER BY {table.order_by}")
    path = directory / f"{name}.csv"
    absolute_sums = dict.fromkeys((target for _, target, _ in table.scaled), 0)
    totals = dict.fromkeys(CONTROL_FIELDS.get(name, {}), 0)
    count = 0

    with connection.execute(statement, params) as result, path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow([*result.keys(), *absolute_sums])
        for row in result.mappings():
            scaled = {target: exact_ticks(row[source], scale) for source, target, scale in table.scaled}
            for column, value in scaled.items():
                absolute_sums[column] += abs(value or 0)
            if name != "fact_order_lines" or row["status"] == "ACTIVE":
                for metric, column in CONTROL_FIELDS.get(name, {}).items():
                    totals[metric] += scaled[column] or 0
            writer.writerow([*(csv_value(value) for value in row.values()), *scaled.values()])
            count += 1

    if any(total > EXACT_LIMIT for total in absolute_sums.values()):
        raise ValueError(f"{name} exceeds the exact PBIP sum range; export a smaller interval")
    with path.open("rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    return count, checksum, totals


def export_bi(
    engine: Engine, target: Path, month: date | None = None, *,
    start: date | None = None, end: date | None = None, analytics: AnalyticsSettings | None = None,
) -> dict:
    scope, start, end = export_scope(month, start, end)
    if target.exists():
        raise FileExistsError(f"BI export directory already exists: {target}")
    analytics = analytics or AnalyticsSettings()
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="bi-export-", dir=target.parent) as temp:
        directory = Path(temp) / "snapshot"
        directory.mkdir()
        counts, hashes, totals = {}, {}, {}
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                require_current(connection)
                snapshot = current_snapshot(connection)
                if snapshot is None:
                    raise ValueError("Publish a snapshot before exporting BI data")
                horizon = dict(connection.execute(text(HORIZON)).mappings().one())
                params = {
                    **analytics_parameters(analytics), **horizon, "export_scope": scope,
                    "start_date": start or horizon["observed_start"], "end_date": end or horizon["observed_end"],
                    "snapshot_id": snapshot["snapshot_id"], "current_run": snapshot["run_id"],
                    "source_sha256": snapshot["source_sha256"], "published_at": snapshot["published_at"],
                    "audit_codes": list(AUDIT_CODES), "entities": list(TABLES),
                }
                exported_at = connection.scalar(text("SELECT transaction_timestamp()"))
                for name, table in TABLE_EXPORTS.items():
                    count, digest, controls = write_table(connection, directory, name, table, params)
                    counts[name] = count
                    hashes[f"{name}.csv"] = digest
                    totals.update(controls)

        manifest = {
            "format_version": EXPORT_VERSION, "snapshot_id": str(snapshot["snapshot_id"]),
            "run_id": str(snapshot["run_id"]) if snapshot["run_id"] else None,
            "source_sha256": snapshot["source_sha256"], "generated_at": csv_value(exported_at),
            "scope": scope, "month": month, "start": params["start_date"], "end": params["end_date"],
            "observation": horizon, "analytics": asdict(analytics), "money_scale": MONEY_SCALE,
            "rows": counts, "file_sha256": hashes,
            "control_totals_rub": {key: format(Decimal(ticks) / MONEY_SCALE, ".5f") for key, ticks in totals.items()},
        }
        manifest = json.loads(json.dumps(manifest, default=str))
        (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        directory.rename(target)
    return manifest
