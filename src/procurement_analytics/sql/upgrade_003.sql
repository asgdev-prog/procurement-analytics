-- Availability starts at the first dated quote, clipped to the snapshot window.
CREATE OR REPLACE VIEW mart.material_xyz AS
WITH entry_dates AS (
    SELECT material_id, date_trunc('month', MIN(effective_date)::timestamp)::date AS first_quote
    FROM core.price_history GROUP BY material_id
), bounds AS (
    SELECT m.material_id, m.unit_code, GREATEST(o.first_month, e.first_quote) AS first_month, o.last_month
    FROM core.materials m CROSS JOIN mart.order_observation o LEFT JOIN entry_dates e USING (material_id)
), window_size AS (
    SELECT *, GREATEST(0, COALESCE(
        (EXTRACT(YEAR FROM age(last_month, first_month)) * 12
           + EXTRACT(MONTH FROM age(last_month, first_month)) + 1)::int, 0
    )) AS months
    FROM bounds
), moments AS (
    SELECT material_id, COUNT(*) AS purchased_months, SUM(quantity) AS total,
           SUM(quantity * quantity) AS squares
    FROM mart.material_monthly_quantities GROUP BY material_id
), stats AS (
    SELECT w.material_id, w.unit_code, w.months AS observation_months,
           COALESCE(purchased_months, 0) AS purchased_months,
           COALESCE(total, 0) / NULLIF(w.months, 0) AS mean_quantity,
           SQRT(GREATEST(0, (COALESCE(squares, 0) * w.months - COALESCE(total, 0)^2))
                / NULLIF(w.months::numeric ^ 2, 0)) AS stddev_quantity
    FROM window_size w LEFT JOIN moments USING (material_id)
)
SELECT *, stddev_quantity / NULLIF(mean_quantity, 0) AS coefficient_of_variation FROM stats;
