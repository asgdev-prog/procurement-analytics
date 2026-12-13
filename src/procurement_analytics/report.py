"""Read KPIs and snapshot metadata under one PostgreSQL MVCC view."""

from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.engine import Engine

from .audit import current_snapshot
from .migrations import require_current
from .model import END_DATE
from .settings import AnalyticsSettings

ABC_XYZ = """
SELECT a.*, x.unit_code, x.observation_months, x.purchased_months,
       x.mean_quantity, x.stddev_quantity, x.coefficient_of_variation,
       CASE WHEN a.spend_share IS NULL THEN NULL
            WHEN a.preceding_share < :abc_a THEN 'A'
            WHEN a.preceding_share < :abc_b THEN 'B' ELSE 'C' END AS abc,
       CASE WHEN x.observation_months < :min_months OR x.coefficient_of_variation IS NULL THEN NULL
            WHEN x.coefficient_of_variation <= :xyz_x THEN 'X'
            WHEN x.coefficient_of_variation <= :xyz_y THEN 'Y' ELSE 'Z' END AS xyz,
       CASE WHEN x.observation_months < :min_months THEN 'insufficient_history'
            WHEN x.mean_quantity = 0 THEN 'zero_mean' END AS xyz_exclusion
FROM mart.material_abc a JOIN mart.material_xyz x USING (material_id)
ORDER BY a.ordered_value DESC, a.material_id
"""
SCORECARD = """
WITH metrics AS (
    SELECT m.*,
           CASE WHEN receipt_count >= :min_obs THEN on_time_rate END AS party_score,
           CASE WHEN due_line_count >= :min_obs THEN full_on_time_rate END AS line_score,
           CASE WHEN due_line_count >= :min_obs THEN fulfillment_rate END AS fulfillment_score,
           CASE WHEN priced_lines >= :min_obs AND weighted_reference_deviation IS NOT NULL
                THEN 1 - GREATEST(0, LEAST(1, weighted_reference_deviation)) END AS price_score
    FROM mart.supplier_metrics m
)
SELECT m.*, s.score, s.criteria_used
FROM metrics m CROSS JOIN LATERAL (
    SELECT ROUND(100 * SUM(value * weight) / NULLIF(SUM(weight), 0), 2) AS score,
           COUNT(*) AS criteria_used
    FROM (VALUES (party_score, :weight_party), (line_score, :weight_line),
                 (fulfillment_score, :weight_fulfillment), (price_score, :weight_price)) criteria(value, weight)
    WHERE value IS NOT NULL AND weight > 0
) s ORDER BY s.score DESC NULLS LAST, m.supplier_id
"""
REPORTS = {
    "overview": "SELECT * FROM mart.overview",
    "volume_by_unit": "SELECT * FROM mart.volume_by_unit ORDER BY unit_code",
    "monthly": "SELECT * FROM mart.monthly_procurement ORDER BY month",
    "categories": "SELECT * FROM mart.category_spend ORDER BY ordered_value DESC, category_id",
    "top_suppliers": "SELECT * FROM mart.supplier_ranking ORDER BY spend_rank, supplier_id LIMIT 10",
    "budgets": "SELECT * FROM mart.department_budget ORDER BY month, department_id",
    "delivery_timeliness": "SELECT * FROM mart.delivery_timeliness",
    "material_abc_xyz": ABC_XYZ,
    "supplier_scorecard": SCORECARD,
    "price_summary": """SELECT COUNT(*) FILTER (WHERE is_price_anomaly) AS anomaly_count,
                               COUNT(reference_price) AS priced_lines, SUM(ppv) AS ppv,
                               SUM(indicative_reserve) AS indicative_reserve
                        FROM mart.price_lines""",
    "material_price_monthly": """SELECT * FROM mart.material_prices_monthly
                                 ORDER BY month DESC, material_id LIMIT :detail_limit""",
    "supplier_material_prices": """SELECT * FROM mart.supplier_material_prices
                                   ORDER BY month DESC, material_id, supplier_id LIMIT :detail_limit""",
    "price_anomalies": """SELECT item_id, supplier_id, material_id, unit_code, order_date, unit_price,
                                 reference_price, reference_effective_date, ppv
                          FROM mart.price_lines WHERE is_price_anomaly
                          ORDER BY ABS(ppv) DESC NULLS LAST, item_id LIMIT :detail_limit""",
    "trends": "SELECT * FROM mart.procurement_trends ORDER BY month",
    "concentration": "SELECT * FROM mart.supplier_concentration ORDER BY category_id NULLS FIRST",
    "budget_trends": "SELECT * FROM mart.budget_trends ORDER BY month, department_id",
}


def analytics_parameters(analytics: AnalyticsSettings) -> dict:
    return {
        "abc_a": Decimal(str(analytics.abc_a)), "abc_b": Decimal(str(analytics.abc_b)),
        "xyz_x": Decimal(str(analytics.xyz_x)), "xyz_y": Decimal(str(analytics.xyz_y)),
        "min_months": analytics.xyz_min_months, "min_obs": analytics.score_min_observations,
        **{f"weight_{key}": Decimal(str(value)) for key, value in analytics.score_weights.items()},
    }


def report(
    engine: Engine, fulfillment_as_of: date = END_DATE, analytics: AnalyticsSettings | None = None,
    detail_limit: int = 50,
) -> dict:
    analytics = analytics or AnalyticsSettings()
    params = {**analytics_parameters(analytics), "detail_limit": detail_limit}
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        with connection.begin():
            connection.execute(text("SET TRANSACTION READ ONLY"))
            require_current(connection)
            snapshot = current_snapshot(connection)
            result = {
                name: [dict(row) for row in connection.execute(text(query), params).mappings()]
                for name, query in REPORTS.items()
            }
            line_result = connection.execute(text("""
                SELECT COUNT(*) AS due_line_count,
                       COUNT(*) FILTER (WHERE fulfilled_on_time) AS fully_on_time_count,
                       ROUND(100.0 * COUNT(*) FILTER (WHERE fulfilled_on_time)
                             / NULLIF(COUNT(*), 0), 2) AS fully_on_time_pct
                FROM mart.line_fulfillment
                WHERE due_date <= :as_of
            """), {"as_of": fulfillment_as_of}).mappings().one()
            for material in result["material_abc_xyz"]:
                material["abc_xyz"] = material["abc"] + material["xyz"] if material["abc"] and material["xyz"] else None
            return {
                "currency": "RUB",
                "snapshot": snapshot,
                **result,
                "line_fulfillment": {"as_of": fulfillment_as_of, **line_result},
            }
