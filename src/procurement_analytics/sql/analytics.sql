CREATE VIEW mart.volume_by_unit AS
WITH activity AS (
    SELECT unit_code, quantity AS ordered_quantity, 0::numeric AS received_quantity FROM mart.ordered_lines
    UNION ALL
    SELECT unit_code, 0::numeric, quantity FROM mart.receipt_events
)
SELECT unit_code, SUM(ordered_quantity) AS ordered_quantity, SUM(received_quantity) AS received_quantity
FROM activity GROUP BY unit_code;

CREATE VIEW mart.material_abc AS
WITH amounts AS (
    SELECT material_id, SUM(ordered_value) AS ordered_value FROM mart.ordered_lines GROUP BY material_id
), ranked AS (
    SELECT *,
           SUM(ordered_value) OVER () AS total,
           SUM(ordered_value) OVER (ORDER BY ordered_value DESC, material_id ROWS UNBOUNDED PRECEDING) AS running
    FROM amounts
)
SELECT m.material_id, m.name, COALESCE(r.ordered_value, 0) AS ordered_value,
       r.ordered_value / NULLIF(r.total, 0) AS spend_share,
       r.running / NULLIF(r.total, 0) AS cumulative_share,
       (r.running - r.ordered_value) / NULLIF(r.total, 0) AS preceding_share
FROM core.materials m LEFT JOIN ranked r USING (material_id);

CREATE VIEW mart.material_monthly_quantities AS
SELECT material_id, unit_code, date_trunc('month', order_date::timestamp)::date AS month,
       SUM(quantity) AS quantity
FROM mart.ordered_lines GROUP BY 1, 2, 3;

CREATE VIEW mart.order_observation AS
SELECT date_trunc('month', MIN(order_date)::timestamp)::date AS first_month,
       date_trunc('month', MAX(order_date)::timestamp)::date AS last_month
FROM mart.active_orders;

CREATE VIEW mart.material_xyz AS
WITH window_size AS (
    SELECT COALESCE(
        (EXTRACT(YEAR FROM age(last_month, first_month)) * 12
           + EXTRACT(MONTH FROM age(last_month, first_month)) + 1)::int, 0
    ) AS months FROM mart.order_observation
), moments AS (
    SELECT material_id, COUNT(*) AS purchased_months, SUM(quantity) AS total,
           SUM(quantity * quantity) AS squares
    FROM mart.material_monthly_quantities GROUP BY material_id
), stats AS (
    SELECT m.material_id, m.unit_code, w.months AS observation_months,
           COALESCE(purchased_months, 0) AS purchased_months,
           COALESCE(total, 0) / NULLIF(w.months, 0) AS mean_quantity,
           SQRT(GREATEST(0, (COALESCE(squares, 0) * w.months - COALESCE(total, 0)^2))
                / NULLIF(w.months::numeric ^ 2, 0)) AS stddev_quantity
    FROM core.materials m CROSS JOIN window_size w LEFT JOIN moments USING (material_id)
)
SELECT *, stddev_quantity / NULLIF(mean_quantity, 0) AS coefficient_of_variation FROM stats;

CREATE VIEW mart.price_lines AS
SELECT l.*, ref.reference_price, ref.effective_date AS reference_effective_date,
       l.quantity * ref.reference_price AS reference_value,
       l.quantity * (l.unit_price - ref.reference_price) AS ppv,
       (l.unit_price - ref.reference_price) / NULLIF(ref.reference_price, 0) AS reference_deviation,
       CASE WHEN ref.reference_price IS NOT NULL
            THEN GREATEST(l.quantity * (l.unit_price - ref.reference_price), 0) END AS indicative_reserve
FROM mart.ordered_lines l
LEFT JOIN LATERAL (
    SELECT reference_price, effective_date
    FROM core.price_history h
    WHERE h.material_id = l.material_id AND h.effective_date <= l.order_date
    ORDER BY effective_date DESC LIMIT 1
) ref ON TRUE;

CREATE VIEW mart.material_prices_monthly AS
SELECT material_id, unit_code, date_trunc('month', order_date::timestamp)::date AS month,
       SUM(quantity) AS quantity, COUNT(*) AS item_count,
       SUM(ordered_value) / NULLIF(SUM(quantity), 0) AS weighted_unit_price,
       SUM(ppv) AS ppv, SUM(indicative_reserve) AS indicative_reserve,
       COUNT(*) FILTER (WHERE is_price_anomaly) AS anomaly_count
FROM mart.price_lines GROUP BY 1, 2, 3;

CREATE VIEW mart.supplier_material_prices AS
SELECT material_id, unit_code, supplier_id, date_trunc('month', order_date::timestamp)::date AS month,
       SUM(quantity) AS quantity,
       SUM(ordered_value) / NULLIF(SUM(quantity), 0) AS weighted_unit_price,
       SUM(ppv) AS ppv,
       SUM(ppv) / NULLIF(SUM(reference_value), 0) AS weighted_reference_deviation,
       SUM(indicative_reserve) AS indicative_reserve
FROM mart.price_lines GROUP BY 1, 2, 3, 4;

CREATE VIEW mart.supplier_metrics AS
WITH horizon AS (
    SELECT GREATEST((SELECT MAX(order_date) FROM mart.active_orders),
                    (SELECT MAX(delivery_date) FROM mart.receipt_events)) AS as_of
), orders AS (
    SELECT supplier_id, COUNT(*) AS order_count FROM mart.active_orders GROUP BY supplier_id
), prices AS (
    SELECT supplier_id, SUM(ordered_value) AS ordered_value,
           COUNT(reference_price) AS priced_lines,
           SUM(ppv) / NULLIF(SUM(reference_value), 0) AS weighted_reference_deviation
    FROM mart.price_lines GROUP BY supplier_id
), deliveries AS (
    SELECT supplier_id, COUNT(*) AS receipt_count, SUM(received_value) AS received_value,
           COUNT(*) FILTER (WHERE on_time)::numeric / NULLIF(COUNT(*), 0) AS on_time_rate,
           AVG(delay_days) AS mean_delay_days,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY delay_days) AS median_delay_days
    FROM mart.receipt_events GROUP BY supplier_id
), lines AS (
    SELECT supplier_id, COUNT(*) AS due_line_count,
           COUNT(*) FILTER (WHERE fulfilled_on_time)::numeric / NULLIF(COUNT(*), 0) AS full_on_time_rate,
           AVG(LEAST(1, received_units / NULLIF(ordered_units, 0))) AS fulfillment_rate
    FROM mart.line_fulfillment CROSS JOIN horizon WHERE due_date <= as_of GROUP BY supplier_id
)
SELECT s.supplier_id, s.name, h.as_of, COALESCE(o.order_count, 0) AS order_count,
       COALESCE(d.receipt_count, 0) AS receipt_count, COALESCE(l.due_line_count, 0) AS due_line_count,
       COALESCE(p.priced_lines, 0) AS priced_lines, COALESCE(p.ordered_value, 0) AS ordered_value,
       COALESCE(d.received_value, 0) AS received_value,
       COALESCE(p.ordered_value, 0) / NULLIF(SUM(p.ordered_value) OVER (), 0) AS spend_share,
       d.on_time_rate, l.full_on_time_rate, d.mean_delay_days, d.median_delay_days,
       l.fulfillment_rate, p.weighted_reference_deviation
FROM core.suppliers s CROSS JOIN horizon h LEFT JOIN orders o USING (supplier_id)
LEFT JOIN prices p USING (supplier_id) LEFT JOIN deliveries d USING (supplier_id)
LEFT JOIN lines l USING (supplier_id);

CREATE VIEW mart.procurement_trends AS
WITH history AS (
    SELECT *,
           LAG(ordered_value) OVER (ORDER BY month) AS prev_ordered,
           LAG(ordered_value, 12) OVER (ORDER BY month) AS prev_year_ordered,
           LAG(received_value) OVER (ORDER BY month) AS prev_received,
           LAG(received_value, 12) OVER (ORDER BY month) AS prev_year_received,
           CASE WHEN COUNT(*) OVER ma_window = 3 THEN AVG(ordered_value) OVER ma_window END AS ordered_ma3,
           CASE WHEN COUNT(*) OVER ma_window = 3 THEN AVG(received_value) OVER ma_window END AS received_ma3,
           SUM(ordered_value) OVER cumulative AS ordered_cumulative,
           SUM(received_value) OVER cumulative AS received_cumulative
    FROM mart.monthly_procurement
    WINDOW ma_window AS (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW),
           cumulative AS (ORDER BY month ROWS UNBOUNDED PRECEDING)
)
SELECT month, order_count, item_count, ordered_value, received_value, ordered_ma3, received_ma3,
       100 * (ordered_value - prev_ordered) / NULLIF(prev_ordered, 0) AS ordered_mom_pct,
       100 * (ordered_value - prev_year_ordered) / NULLIF(prev_year_ordered, 0) AS ordered_yoy_pct,
       100 * (received_value - prev_received) / NULLIF(prev_received, 0) AS received_mom_pct,
       100 * (received_value - prev_year_received) / NULLIF(prev_year_received, 0) AS received_yoy_pct,
       ordered_cumulative, received_cumulative
FROM history;

CREATE VIEW mart.supplier_concentration AS
WITH amounts AS (
    SELECT category_id, supplier_id, SUM(ordered_value) AS amount
    FROM mart.ordered_lines GROUP BY GROUPING SETS ((category_id, supplier_id), (supplier_id))
), shares AS (
    SELECT category_id, supplier_id, amount / NULLIF(SUM(amount) OVER (PARTITION BY category_id), 0) AS share,
           ROW_NUMBER() OVER (PARTITION BY category_id ORDER BY amount DESC, supplier_id) AS position
    FROM amounts
), indicators AS (
    SELECT category_id, COUNT(*) AS supplier_count,
           MAX(supplier_id) FILTER (WHERE position = 1) AS largest_supplier_id,
           MAX(share) FILTER (WHERE position = 1) AS largest_supplier_share,
           SUM(share) FILTER (WHERE position <= 5) AS top5_share, 10000 * SUM(share * share) AS hhi
    FROM shares GROUP BY category_id
), scopes AS (
    SELECT NULL::int AS category_id, 'TOTAL'::text AS scope
    UNION ALL SELECT category_id, 'CATEGORY' FROM core.categories
)
SELECT s.scope, s.category_id, COALESCE(i.supplier_count, 0) AS supplier_count,
       i.largest_supplier_id, i.largest_supplier_share, i.top5_share, i.hhi
FROM scopes s LEFT JOIN indicators i ON s.category_id IS NOT DISTINCT FROM i.category_id;

CREATE VIEW mart.budget_trends AS
WITH months AS (
    SELECT month FROM mart.monthly_procurement
), series AS (
    SELECT d.department_id, m.month, p.budget_amount,
           COALESCE(p.received_value, 0) AS received_value,
           p.variance, p.utilization_pct
    FROM core.departments d CROSS JOIN months m
    LEFT JOIN mart.department_budget p USING (department_id, month)
), history AS (
    SELECT *, SUM(budget_amount) OVER cumulative AS cumulative_known_plan,
           SUM(received_value) OVER cumulative AS cumulative_received,
           COUNT(*) FILTER (WHERE budget_amount IS NULL) OVER cumulative AS missing_budget_months
    FROM series
    WINDOW cumulative AS (PARTITION BY department_id ORDER BY month ROWS UNBOUNDED PRECEDING)
)
SELECT *, CASE WHEN missing_budget_months = 0 THEN cumulative_known_plan END AS cumulative_plan,
       CASE WHEN missing_budget_months = 0 THEN cumulative_received - cumulative_known_plan END AS cumulative_variance,
       CASE WHEN missing_budget_months = 0 THEN 100 * cumulative_received / NULLIF(cumulative_known_plan, 0) END
           AS cumulative_utilization_pct,
       CASE WHEN budget_amount IS NOT NULL THEN variance > 0 END AS over_budget
FROM history;
