CREATE SCHEMA bi;

CREATE VIEW bi.dim_calendar AS
WITH dates AS (
    SELECT order_date AS day FROM core.purchase_orders
    UNION ALL SELECT due_date FROM core.purchase_orders
    UNION ALL SELECT delivery_date FROM core.deliveries
    UNION ALL SELECT month FROM core.budgets
    UNION ALL SELECT (month + INTERVAL '1 month - 1 day')::date FROM core.budgets
), bounds AS (
    SELECT MIN(day) AS first_day, MAX(day) AS last_day FROM dates
)
SELECT day::date AS date_key, date_trunc('month', day)::date AS month_start,
       EXTRACT(YEAR FROM day)::int AS year, EXTRACT(QUARTER FROM day)::int AS quarter,
       EXTRACT(MONTH FROM day)::int AS month_number, EXTRACT(ISODOW FROM day)::int AS iso_weekday
FROM bounds CROSS JOIN LATERAL generate_series(first_day, last_day, INTERVAL '1 day') day;

CREATE VIEW bi.dim_suppliers AS SELECT * FROM core.suppliers;
CREATE VIEW bi.dim_categories AS SELECT * FROM core.categories;
CREATE VIEW bi.dim_materials AS SELECT * FROM core.materials;
CREATE VIEW bi.dim_departments AS SELECT * FROM core.departments;
CREATE VIEW bi.dim_units AS SELECT * FROM core.units;

CREATE VIEW bi.fact_orders AS SELECT * FROM core.purchase_orders;

CREATE VIEW bi.fact_order_lines AS
SELECT i.item_id, o.order_id, o.supplier_id, o.department_id, i.material_id,
       o.order_date, o.due_date, o.status, i.quantity, i.unit_price,
       i.quantity * i.unit_price AS ordered_value, i.is_price_anomaly
FROM core.order_items i JOIN core.purchase_orders o USING (order_id);

CREATE VIEW bi.fact_deliveries AS
SELECT delivery_id, order_id, item_id, supplier_id, department_id, material_id,
       delivery_date, due_date, quantity, received_value, on_time, delay_days
FROM mart.receipt_events;

CREATE VIEW bi.fact_budgets AS SELECT department_id, month, amount AS plan_value FROM core.budgets;
