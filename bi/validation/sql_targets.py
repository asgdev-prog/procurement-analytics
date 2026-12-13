"""Generate independent PostgreSQL targets and DAX queries for desktop reconciliation."""

import argparse
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text

from procurement_analytics.audit import current_snapshot
from procurement_analytics.bi import HORIZON
from procurement_analytics.database import connect
from procurement_analytics.report import ABC_XYZ, SCORECARD, analytics_parameters
from procurement_analytics.settings import load_settings

JAN = date(2024, 1, 1), date(2024, 1, 31)
FEB = date(2024, 2, 1), date(2024, 2, 29)
JAN25 = date(2025, 1, 1), date(2025, 1, 31)
DATES = {
    "jan": JAN, "feb": FEB, "jan25": JAN25,
    "march": (date(2024, 3, 1), date(2024, 3, 31)),
    "year": (date(2025, 1, 1), date(2025, 12, 31)),
    "none": (date(2027, 1, 1), date(2027, 1, 31)),
}


@dataclass(frozen=True)
class Case:
    key: str
    window: str | None = None
    department: int | None = None
    supplier: int | None = None
    material: int | None = None


CASES = {
    "demo": [
        Case("demo_all"), Case("jan_2024", "jan"), Case("year_2025", "year"),
        Case("dept_1_january", "jan", department=1), Case("supplier_1", supplier=1),
        Case("material_126", material=126), Case("february_mom", "feb"),
        Case("january_yoy", "jan25"), Case("march_rolling", "march"), Case("no_fact_period", "none"),
    ],
    "showcase": [Case("showcase_all"), Case("regular_material", material=1),
                 Case("without_demand", material=201), Case("late_material", material=161)],
    "full": [Case("full_all"), Case("full_january", "jan"), Case("full_year_2025", "year")],
    "edge": [Case("edge_all"), Case("edge_missing_budget", "feb", department=1),
             Case("edge_only_kg", material=1), Case("edge_supplier_budget", "jan", supplier=1)],
}
MONEY = Decimal("0.00001")
RATIO = Decimal("0.000000001")

SUMMARY = """
WITH lines AS (
    SELECT * FROM mart.price_lines WHERE order_date BETWEEN :first_day AND :last_day
        AND department_id = COALESCE(CAST(:department AS int), department_id)
        AND supplier_id = COALESCE(CAST(:supplier AS int), supplier_id)
        AND material_id = COALESCE(CAST(:material AS int), material_id)
), receipts AS (
    SELECT * FROM mart.receipt_events WHERE delivery_date BETWEEN :first_day AND :last_day
        AND department_id = COALESCE(CAST(:department AS int), department_id)
        AND supplier_id = COALESCE(CAST(:supplier AS int), supplier_id)
        AND material_id = COALESCE(CAST(:material AS int), material_id)
), headers AS (
    SELECT * FROM mart.active_orders WHERE order_date BETWEEN :first_day AND :last_day
        AND department_id = COALESCE(CAST(:department AS int), department_id)
        AND supplier_id = COALESCE(CAST(:supplier AS int), supplier_id)
), due AS (
    SELECT f.* FROM lines l JOIN mart.line_fulfillment f USING (item_id)
    WHERE f.due_date <= :score_as_of
), plans AS (
    SELECT * FROM core.budgets WHERE month >= :first_day AND (month + INTERVAL '1 month - 1 day')::date <= :last_day
        AND department_id = COALESCE(CAST(:department AS int), department_id)
), plan_totals AS (
    SELECT COUNT(*) AS plan_count, SUM(amount) AS plan_amount FROM plans
)
SELECT
    (SELECT SUM(ordered_value) FROM lines) AS ordered,
    (SELECT SUM(received_value) FROM receipts) AS received,
    CASE WHEN CAST(:material AS int) IS NOT NULL THEN (SELECT NULLIF(COUNT(DISTINCT order_id), 0) FROM lines)
         ELSE (SELECT NULLIF(COUNT(*), 0) FROM headers) END AS orders,
    CASE WHEN CAST(:material AS int) IS NOT NULL THEN (SELECT NULLIF(COUNT(DISTINCT supplier_id), 0) FROM lines)
         ELSE (SELECT NULLIF(COUNT(DISTINCT supplier_id), 0) FROM headers) END AS suppliers,
    (SELECT NULLIF(COUNT(*), 0) FROM lines) AS items,
    (SELECT NULLIF(COUNT(*), 0) FROM receipts) AS deliveries,
    (SELECT CASE WHEN COUNT(*) > 0 THEN COUNT(*) FILTER (WHERE on_time) END FROM receipts) AS on_time,
    (SELECT COUNT(*) FILTER (WHERE on_time)::numeric / NULLIF(COUNT(*), 0) FROM receipts) AS on_time_rate,
    (SELECT COUNT(*) FILTER (WHERE fulfilled_on_time)::numeric / NULLIF(COUNT(*), 0) FROM due) AS line_rate,
    (SELECT AVG(LEAST(1, received_units / NULLIF(ordered_units, 0))) FROM due) AS fulfillment,
    (SELECT AVG(delay_days) FROM receipts) AS average_delay,
    (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY delay_days)::numeric FROM receipts) AS median_delay,
    (SELECT CASE WHEN COUNT(*) > 0 THEN COUNT(*) FILTER (WHERE is_price_anomaly) END FROM lines) AS anomalies,
    (SELECT COUNT(*) FILTER (WHERE is_price_anomaly)::numeric / NULLIF(COUNT(*), 0) FROM lines) AS anomaly_rate,
    (SELECT SUM(ordered_value) / NULLIF(SUM(quantity), 0) FROM lines) AS unit_price,
    (SELECT SUM(reference_value) FROM lines) AS reference,
    (SELECT SUM(ppv) FROM lines) AS ppv,
    (SELECT SUM(abs(ppv)) FROM lines) AS absolute_lines,
    (SELECT SUM(reference_value) / NULLIF(SUM(quantity) FILTER (WHERE reference_price IS NOT NULL), 0)
     FROM lines) AS weighted_reference_price,
    (SELECT COUNT(reference_price)::numeric / NULLIF(COUNT(*), 0) FROM lines) AS quote_coverage,
    (SELECT SUM(ppv) / NULLIF(SUM(reference_value), 0) FROM lines) AS reference_deviation,
    (SELECT SUM(indicative_reserve) FROM lines) AS reserve,
    plan_count, plan_amount, (SELECT COUNT(*) FROM core.departments) AS departments
FROM plan_totals
"""

CONCENTRATION = """
WITH totals AS (
    SELECT supplier_id, SUM(ordered_value) AS value FROM mart.ordered_lines
    WHERE order_date BETWEEN :first_day AND :last_day
      AND department_id = COALESCE(CAST(:department AS int), department_id)
      AND material_id = COALESCE(CAST(:material AS int), material_id)
    GROUP BY supplier_id
), shares AS (
    SELECT *, value / NULLIF(SUM(value) OVER (), 0) AS share,
           ROW_NUMBER() OVER (ORDER BY value DESC, supplier_id) AS rank,
           DENSE_RANK() OVER (ORDER BY value DESC) AS supplier_rank
    FROM totals
)
SELECT SUM(share * share) * 10000 AS hhi,
       MAX(share) FILTER (WHERE rank = 1) AS top1,
       SUM(share) FILTER (WHERE rank <= 5) AS top5,
       SUM(share) FILTER (WHERE supplier_id = :supplier) AS spend_share,
       MAX(supplier_rank) FILTER (WHERE supplier_id = :supplier) AS supplier_rank
FROM shares
"""

ORDERED = """
SELECT SUM(ordered_value) FROM mart.ordered_lines WHERE order_date BETWEEN :first_day AND :last_day
"""
RECEIVED = """
SELECT SUM(received_value) FROM mart.receipt_events WHERE delivery_date BETWEEN :first_day AND :last_day
"""


def date_literal(day):
    return f"DATE ({day.year}, {day.month}, {day.day})"


def dax_query(case, measure_names):
    filters = []
    if case.window:
        first, last = DATES[case.window]
        filters.append(f"FILTER ( ALL ( dim_calendar ), dim_calendar[date_key] >= {date_literal(first)}"
                       f" && dim_calendar[date_key] <= {date_literal(last)} )")
    for value, table in ((case.department, "department"), (case.supplier, "supplier"), (case.material, "material")):
        if value is not None:
            filters.append(f"TREATAS ( {{{value}}}, dim_{table}s[{table}_id] )")
    names = ", ".join(f'"{name}", [{name}]' for name in measure_names)
    query = "ROW ( " + names + " )"
    if filters:
        query = "CALCULATETABLE ( " + query + ", " + ", ".join(filters) + " )"
    return "EVALUATE\n" + query


def cumulative_values(connection, params, start, end, compare_budget):
    amounts = dict.fromkeys(("Cumulative Ordered", "Cumulative Received", "Cumulative Budget",
                            "Cumulative Budget Variance"))
    if end < params["first_day"] or end < start:
        return amounts
    summary = connection.execute(text(SUMMARY), {**params, "first_day": start, "last_day": end}).mappings().one()
    amounts.update({"Cumulative Ordered": summary["ordered"], "Cumulative Received": summary["received"]})
    months = (end.year - start.year) * 12 + end.month - start.month + 1
    expected = months * (1 if params["department"] is not None else summary["departments"])
    if compare_budget and summary["plan_count"] == expected:
        plan = summary["plan_amount"]
        amounts["Cumulative Budget"] = plan
        amounts["Cumulative Budget Variance"] = (summary["received"] or Decimal(0)) - plan
    return amounts


def overspent(connection, params, first, last):
    return connection.scalar(text("""
        WITH periods AS (
            SELECT department_id, COUNT(*) AS plans, SUM(amount) AS plan FROM core.budgets
            WHERE month BETWEEN :first_day AND :last_day
            GROUP BY department_id
        ), spend AS (
            SELECT department_id, SUM(received_value) AS value FROM mart.receipt_events
            WHERE delivery_date BETWEEN :first_day AND :last_day GROUP BY department_id
        )
        SELECT COUNT(*) FROM periods JOIN spend USING (department_id)
        WHERE plans=:months AND value>plan
          AND department_id=COALESCE(CAST(:department AS int), department_id)
    """), {**params, "months": (last.year - first.year) * 12 + last.month - first.month + 1})


def compare_case(connection, case, observation, analytics):
    first, last = DATES[case.window] if case.window else (observation["observed_start"], observation["observed_end"])
    params = {"first_day": first, "last_day": last, "score_as_of": observation["score_as_of"],
              "department": case.department, "supplier": case.supplier, "material": case.material}
    s = connection.execute(text(SUMMARY), params).mappings().one()
    c = connection.execute(text(CONCENTRATION), params).mappings().one()
    money_measures = {
        "Ordered Amount": s["ordered"], "Received Amount": s["received"], "Reference Amount": s["reference"],
        "Purchase Price Variance": s["ppv"], "Indicative Price Reserve": s["reserve"],
        "Absolute Net PPV": abs(s["ppv"]) if s["ppv"] is not None else None,
        "Total Absolute Line PPV": s["absolute_lines"],
        "Weighted Reference Price": s["weighted_reference_price"] if case.material else None,
        "Weighted Unit Price": s["unit_price"] if case.material else None,
    }
    counts = {
        "Active Orders": s["orders"], "Active Order Lines": s["items"], "Active Suppliers": s["suppliers"],
        "Delivery Count": s["deliveries"], "On-Time Delivery Count": s["on_time"], "Price Anomaly Count": s["anomalies"],
    }
    ratios = {
        "On-Time Delivery Rate": s["on_time_rate"], "Fully On-Time Line Rate": s["line_rate"],
        "Fulfillment Rate": s["fulfillment"], "Average Delivery Delay": s["average_delay"],
        "Median Delivery Delay": s["median_delay"], "Price Anomaly Rate": s["anomaly_rate"],
        "Weighted Reference Deviation": s["reference_deviation"], "HHI": c["hhi"],
        "Price Observation Coverage": s["quote_coverage"],
        "Top-1 Supplier Share": c["top1"], "Top-5 Supplier Share": c["top5"],
    }

    budget_scope = first >= observation["observed_start"] and last <= observation["observed_end"]
    comparable = budget_scope and case.supplier is None and case.material is None
    cells = ((last.year - first.year) * 12 + last.month - first.month + 1) * (1 if case.department else s["departments"])
    budget = s["plan_amount"] if comparable else None
    complete_budget = budget if s["plan_count"] == cells else None
    received = s["received"] or Decimal(0)
    money_measures["Budget Amount"] = budget
    money_measures["Budget Variance"] = received - complete_budget if complete_budget is not None else None
    ratios["Budget Utilization"] = received / complete_budget if complete_budget else None
    counts["Missing Budget Cells"] = cells - s["plan_count"] if comparable else None
    if case.supplier:
        ratios["Supplier Spend Share"] = c["spend_share"]
        score = connection.execute(text(f"SELECT score FROM ({SCORECARD}) s WHERE supplier_id = :supplier"),
                                   {**analytics, **params}).scalar_one()
        ratios["Supplier Score"] = score
        counts["Supplier Rank"] = c["supplier_rank"]

    if case.window == "feb" and case.key == "february_mom":
        for name, value, sql in (("Ordered Amount MoM", s["ordered"], ORDERED),
                                 ("Received Amount MoM", s["received"], RECEIVED)):
            prior = connection.scalar(text(sql), {"first_day": JAN[0], "last_day": JAN[1]})
            ratios[name] = ((value or 0) - prior) / prior if prior else None
    if case.window == "jan25":
        for title, value, sql in (("Ordered Amount", s["ordered"], ORDERED),
                                  ("Received Amount", s["received"], RECEIVED)):
            prior = connection.scalar(text(sql), {"first_day": JAN[0], "last_day": JAN[1]})
            money_measures[f"{title} Prior Year"] = prior
            ratios[f"{title} YoY"] = ((value or 0) - prior) / prior if prior else None
    if case.key == "no_fact_period":
        ratios.update({"Ordered Amount MoM": None, "Received Amount YoY": None})

    visible_start = max(first, observation["observed_start"])
    visible_end = min(last, observation["observed_end"])
    classifications = {
        "Observation Period": f"{visible_start:%d.%m.%Y} – {visible_end:%d.%m.%Y}"
        if visible_start <= visible_end else None,
    }
    if case.material:
        row = connection.execute(text(f"SELECT * FROM ({ABC_XYZ}) p WHERE material_id=:material"),
                                 {**analytics, **params}).one()
        classifications.update({"ABC Class": row.abc, "XYZ Class": row.xyz,
                                "ABC/XYZ Segment": row.abc + row.xyz if row.abc and row.xyz else None,
                                "Portfolio History Status": {
                                    "zero_mean": "Нулевой спрос", "insufficient_history": "Недостаточно истории",
                                }.get(row.xyz_exclusion)})
        ratios["Cumulative Spend Share"] = row.cumulative_share
        ratios["Portfolio CV"] = row.coefficient_of_variation
    if case.key.endswith("_all") or case.material:
        portfolio = connection.execute(text(f"""
            SELECT COUNT(*) AS materials, SUM(ordered_value) AS value,
                   COUNT(*) FILTER (WHERE abc IS NULL OR xyz IS NULL) AS unclassified
            FROM ({ABC_XYZ}) p WHERE material_id=COALESCE(CAST(:material AS int), material_id)
        """), {**analytics, **params}).one()
        total = connection.scalar(text("SELECT SUM(ordered_value) FROM mart.material_abc"))
        counts["Portfolio Material Count"] = portfolio.materials
        counts["Unclassified Materials"] = portfolio.unclassified
        counts["Matrix Material Count"] = portfolio.materials - portfolio.unclassified
        money_measures["Portfolio Amount"] = portfolio.value
        ratios["Material Spend Share"] = portfolio.value / total if total else None
    if case.key in {"year_2025", "dept_1_january", "edge_missing_budget", "edge_supplier_budget", "no_fact_period"}:
        cumulative = cumulative_values(connection, params, observation["observed_start"], visible_end, comparable)
        money_measures.update(cumulative)
    if case.key == "march_rolling":
        amount = connection.scalar(text(ORDERED), {"first_day": JAN[0], "last_day": last})
        money_measures["Rolling Average 3M"] = (amount or Decimal(0)) / 3
    if case.key in {"demo_all", "dept_1_january", "edge_missing_budget", "edge_supplier_budget"}:
        counts["Overspent Departments"] = overspent(connection, params, first, last) if comparable else None
    result = []
    for measures, source, tolerance in (
        (money_measures, "mart.price_lines / mart.receipt_events / core.budgets", MONEY),
        (counts, "mart.active_orders / mart.ordered_lines / mart.receipt_events / core.budgets", 0),
        (ratios, "mart SQL aggregates; relevant filter scope", RATIO),
        (classifications, "mart.material_abc / mart.material_xyz", 0),
    ):
        result.extend(dict(measure=key, expected=value, tolerance=tolerance, sql_source=source)
                      for key, value in measures.items())
    return {"scenario": case.key, "dax": dax_query(case, [item["measure"] for item in result]), "checks": result}


def audit_case(connection, snapshot):
    totals = connection.execute(text("""
        SELECT SUM(input_count) AS input_count, SUM(accepted_count) AS accepted_count,
               SUM(rejected_count) AS rejected_count, SUM(duplicate_count) AS duplicate_count,
               SUM(accepted_count)::numeric / NULLIF(SUM(accepted_count) + SUM(rejected_count), 0) AS acceptance
        FROM audit.etl_runs
    """)).mappings().one()
    errors = dict(connection.execute(text("""
        SELECT severity, COUNT(*) FROM audit.data_quality_events GROUP BY severity
    """)).all())
    latest = connection.scalar(text("""
        SELECT 25569 + EXTRACT(EPOCH FROM MAX(finished_at)) / 86400
        FROM audit.etl_runs WHERE status='succeeded'
    """))
    current = connection.execute(text("""
        SELECT input_count, accepted_count, rejected_count,
               accepted_count::numeric / NULLIF(accepted_count + rejected_count, 0) AS acceptance
        FROM audit.etl_runs WHERE run_id=:run
    """), {"run": snapshot["run_id"]}).mappings().one()
    warnings = connection.scalar(text("""
        SELECT NULLIF(COUNT(*),0) FROM audit.data_quality_events WHERE run_id=:run AND severity='WARNING'
    """), {"run": snapshot["run_id"]})
    expected = {
        "Quality Event Count": sum(errors.values()) if errors else None,
        "Last Successful ETL": latest,
        "Current Input Records": current["input_count"], "Current Accepted Records": current["accepted_count"],
        "Current Rejected Records": current["rejected_count"], "Current Acceptance Rate": current["acceptance"],
        "Current Warning Count": warnings, "Publication Label": "Опубликован",
        "Input Records": totals["input_count"], "Accepted Records": totals["accepted_count"],
        "Rejected Records": totals["rejected_count"], "Duplicate Count": totals["duplicate_count"],
        "Acceptance Rate": totals["acceptance"], "Error Count": errors.get("ERROR"),
        "Warning Count": errors.get("WARNING"), "Current Snapshot": str(snapshot["snapshot_id"]),
        "Current Publication State": "published",
    }
    return {
        "scenario": "audit", "dax": dax_query(Case("audit"), expected).replace(
            '"Last Successful ETL", [Last Successful ETL]',
            '"Last Successful ETL", CONVERT ( [Last Successful ETL], DOUBLE )'),
        "checks": [{"measure": name, "expected": value, "tolerance": Decimal("0.00000006") if name == "Last Successful ETL" else RATIO,
                    "sql_source": "audit aggregate views; Excel serial UTC date" if name == "Last Successful ETL"
                    else "audit aggregate views"}
                   for name, value in expected.items()],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=CASES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = load_settings()
    engine = connect()
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                snapshot = current_snapshot(connection)
                if snapshot is None:
                    raise ValueError("Publish a snapshot before reconciliation")
                observation = connection.execute(text(HORIZON)).mappings().one()
                analytics = analytics_parameters(settings.analytics)
                checks = [compare_case(connection, case, observation, analytics) for case in CASES[args.dataset]]
                checks.append(audit_case(connection, snapshot))
                if args.dataset == "demo":
                    checks.extend([
                        {"scenario": "supplier_filters_budget_by_category",
                         "dax": "EVALUATE ROW ( \"plan\", CALCULATE ( [Budget Amount], TREATAS ( {1}, dim_categories[category_id] ) ) )",
                         "checks": [dict(measure="Budget Amount", expected=None, tolerance=0,
                                         sql_source="Budget grain: department and month")]},
                        {"scenario": "history_filter_keeps_current",
                         "dax": "EVALUATE ROW ( \"input\", CALCULATE ( [Current Input Records], dim_audit_runs[is_current] = FALSE () ) )",
                         "checks": [dict(measure="Current Input Records",
                                         expected=connection.scalar(text("SELECT input_count FROM audit.etl_runs WHERE run_id=:run"),
                                                                    {"run": snapshot["run_id"]}),
                                         tolerance=0, sql_source="audit.etl_runs for snapshot run_id")]},
                    ])
        args.output.write_text(json.dumps(checks, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
