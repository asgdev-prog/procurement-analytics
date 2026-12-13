CREATE OR REPLACE VIEW mart.active_orders AS
SELECT order_id, supplier_id, department_id, order_date, due_date
FROM core.purchase_orders
WHERE status = 'ACTIVE';

CREATE OR REPLACE VIEW mart.ordered_lines AS
SELECT i.item_id, o.order_id, o.department_id, o.supplier_id, o.order_date,
       m.category_id, m.unit_code, i.material_id, o.due_date, i.quantity, i.unit_price,
       i.is_price_anomaly, i.quantity * i.unit_price AS ordered_value
FROM mart.active_orders o
JOIN core.order_items i USING (order_id)
JOIN core.materials m USING (material_id);

CREATE OR REPLACE VIEW mart.receipt_events AS
SELECT d.delivery_id, i.item_id, o.order_id, o.supplier_id, o.department_id, i.material_id,
       m.unit_code, d.delivery_date, o.due_date, d.quantity, d.quantity * i.unit_price AS received_value,
       d.delivery_date <= o.due_date AS on_time, d.delivery_date - o.due_date AS delay_days
FROM mart.active_orders o
JOIN core.order_items i USING (order_id)
JOIN core.deliveries d USING (item_id)
JOIN core.materials m USING (material_id);

CREATE OR REPLACE VIEW mart.overview AS
WITH orders AS (
    SELECT COUNT(*) AS order_count FROM mart.active_orders
), ordered AS (
    SELECT COUNT(*) AS item_count, CASE WHEN COUNT(DISTINCT unit_code) <= 1 THEN COALESCE(SUM(quantity), 0) END AS ordered_units,
           CASE WHEN COUNT(DISTINCT unit_code) = 1 THEN MIN(unit_code) END AS ordered_unit_code,
           COALESCE(SUM(ordered_value), 0) AS ordered_value
    FROM mart.ordered_lines
), received AS (
    SELECT CASE WHEN COUNT(DISTINCT unit_code) <= 1 THEN COALESCE(SUM(quantity), 0) END AS received_units,
           CASE WHEN COUNT(DISTINCT unit_code) = 1 THEN MIN(unit_code) END AS received_unit_code,
           COALESCE(SUM(received_value), 0) AS received_value
    FROM mart.receipt_events
)
SELECT * FROM orders CROSS JOIN ordered CROSS JOIN received;

CREATE OR REPLACE VIEW mart.monthly_procurement AS
WITH orders AS (
    SELECT date_trunc('month', order_date::timestamp)::date AS month, COUNT(*) AS order_count
    FROM mart.active_orders GROUP BY 1
), ordered AS (
    SELECT date_trunc('month', order_date::timestamp)::date AS month,
           COUNT(*) AS item_count, CASE WHEN COUNT(DISTINCT unit_code) = 1 THEN SUM(quantity) END AS ordered_units,
           CASE WHEN COUNT(DISTINCT unit_code) = 1 THEN MIN(unit_code) END AS ordered_unit_code,
           SUM(ordered_value) AS ordered_value
    FROM mart.ordered_lines GROUP BY 1
), received AS (
    SELECT date_trunc('month', delivery_date::timestamp)::date AS month,
           CASE WHEN COUNT(DISTINCT unit_code) = 1 THEN SUM(quantity) END AS received_units,
           CASE WHEN COUNT(DISTINCT unit_code) = 1 THEN MIN(unit_code) END AS received_unit_code,
           SUM(received_value) AS received_value
    FROM mart.receipt_events GROUP BY 1
), bounds AS (
    SELECT MIN(month) AS first_month, MAX(month) AS last_month
    FROM (SELECT month FROM orders UNION ALL SELECT month FROM received
          UNION ALL SELECT month FROM core.budgets) dates
), months AS (
    SELECT series::date AS month
    FROM bounds CROSS JOIN LATERAL generate_series(first_month, last_month, INTERVAL '1 month') series
)
SELECT month, COALESCE(o.order_count, 0) AS order_count, COALESCE(l.item_count, 0) AS item_count,
       CASE WHEN l.item_count IS NULL THEN 0 ELSE l.ordered_units END AS ordered_units,
       l.ordered_unit_code, COALESCE(l.ordered_value, 0) AS ordered_value,
       CASE WHEN r.month IS NULL THEN 0 ELSE r.received_units END AS received_units,
       r.received_unit_code, COALESCE(r.received_value, 0) AS received_value
FROM months
LEFT JOIN orders o USING (month)
LEFT JOIN ordered l USING (month)
LEFT JOIN received r USING (month);

CREATE OR REPLACE VIEW mart.category_spend AS
WITH totals AS (
    SELECT c.category_id, c.name, COUNT(l.item_id) AS item_count,
           COALESCE(SUM(l.ordered_value), 0) AS ordered_value
    FROM core.categories c LEFT JOIN mart.ordered_lines l USING (category_id)
    GROUP BY c.category_id, c.name
)
SELECT *, ROUND(100 * ordered_value / NULLIF(SUM(ordered_value) OVER (), 0), 2) AS share_pct
FROM totals;

CREATE OR REPLACE VIEW mart.supplier_ranking AS
WITH totals AS (
    SELECT s.supplier_id, s.name, COUNT(DISTINCT l.order_id) AS orders_with_items,
           SUM(l.ordered_value) AS ordered_value
    FROM mart.ordered_lines l JOIN core.suppliers s USING (supplier_id)
    GROUP BY s.supplier_id, s.name
)
SELECT *, DENSE_RANK() OVER (ORDER BY ordered_value DESC) AS spend_rank
FROM totals;

CREATE OR REPLACE VIEW mart.department_budget AS
WITH received AS (
    SELECT department_id, date_trunc('month', delivery_date::timestamp)::date AS month,
           SUM(received_value) AS received_value
    FROM mart.receipt_events GROUP BY 1, 2
)
SELECT department_id, d.name, month, b.amount AS budget_amount,
       COALESCE(r.received_value, 0) AS received_value,
       COALESCE(r.received_value, 0) - b.amount AS variance,
       ROUND(100 * COALESCE(r.received_value, 0) / NULLIF(b.amount, 0), 2) AS utilization_pct
FROM core.budgets b FULL JOIN received r USING (department_id, month)
JOIN core.departments d USING (department_id);

CREATE OR REPLACE VIEW mart.delivery_timeliness AS
SELECT COUNT(*) AS receipt_count,
       COUNT(*) FILTER (WHERE on_time) AS on_time_count,
       ROUND(100.0 * COUNT(*) FILTER (WHERE on_time) / NULLIF(COUNT(*), 0), 2) AS on_time_pct
FROM mart.receipt_events;

CREATE OR REPLACE VIEW mart.line_fulfillment AS
WITH coverage AS (
    SELECT i.item_id, o.order_id, o.supplier_id, o.due_date, i.quantity AS ordered_units,
           COALESCE(SUM(d.quantity), 0) AS received_units,
           COALESCE(SUM(d.quantity) FILTER (WHERE d.delivery_date <= o.due_date), 0) AS on_time_units
    FROM mart.active_orders o JOIN core.order_items i USING (order_id)
    LEFT JOIN core.deliveries d USING (item_id)
    GROUP BY i.item_id, o.order_id, o.supplier_id, o.due_date, i.quantity
)
SELECT *, on_time_units = ordered_units AS fulfilled_on_time FROM coverage;
