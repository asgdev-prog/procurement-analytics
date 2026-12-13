"""Verify equivalent results and collect dense vs optimized PostgreSQL plans."""

import argparse
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text

from procurement_analytics.database import connect
from procurement_analytics.migrations import require_current

XYZ_DENSE = """
SELECT m.material_id, AVG(COALESCE(q.quantity, 0)) AS mean_quantity,
       STDDEV_POP(COALESCE(q.quantity, 0)) AS stddev_quantity
FROM core.materials m CROSS JOIN mart.order_observation b
LEFT JOIN (
    SELECT material_id, date_trunc('month', MIN(effective_date)::timestamp)::date AS first_quote
    FROM core.price_history GROUP BY material_id
) e USING (material_id)
LEFT JOIN LATERAL generate_series(GREATEST(b.first_month, e.first_quote), b.last_month, INTERVAL '1 month')
    AS calendar(month_start) ON TRUE
LEFT JOIN mart.material_monthly_quantities q ON q.material_id = m.material_id AND q.month = calendar.month_start::date
GROUP BY m.material_id ORDER BY m.material_id
"""
XYZ_SPARSE = """
SELECT material_id, mean_quantity, stddev_quantity
FROM mart.material_xyz ORDER BY material_id
"""
PRICE_RANGE = """
SELECT DISTINCT ON (l.item_id) l.item_id, h.reference_price, h.effective_date,
       l.quantity * (l.unit_price - h.reference_price) AS ppv
FROM mart.ordered_lines l
LEFT JOIN core.price_history h ON h.material_id = l.material_id AND h.effective_date <= l.order_date
ORDER BY l.item_id, h.effective_date DESC
"""
PRICE_LATERAL = """
SELECT item_id, reference_price, reference_effective_date, ppv
FROM mart.price_lines ORDER BY item_id
"""


def compare(connection, directory, slug, name, baseline, optimized, labels, tolerance=None):
    before = connection.execute(text(baseline)).all()
    after = connection.execute(text(optimized)).all()
    if not before or len(before) != len(after):
        raise ValueError(f"{name}: load the synthetic full snapshot before benchmarking")
    for reference, actual in zip(before, after, strict=True):
        if tolerance is None:
            assert reference == actual
        else:
            assert reference[0] == actual[0]
            assert all(abs(ref - val) <= tolerance for ref, val in zip(reference[1:], actual[1:], strict=True))
    precision = f"с допуском {tolerance}" if tolerance else "точно"
    sections = [
        f"# Планы выполнения {name}",
        f"Результаты совпали {precision} для {len(before)} строк.",
        "Планы получены в одном сеансе после прогрева обоими запросами. Время зависит от среды и кеша.",
    ]
    for label, query in zip(labels, (baseline, optimized), strict=True):
        plan = connection.scalars(text("EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) " + query)).all()
        # Align the monospace plan without carrying unrelated trailing whitespace into Markdown.
        sections += [f"## {label}", "```text\n" + "\n".join(line.rstrip() for line in plan) + "\n```"]
    (directory / f"explain_{slug}.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    engine = connect()
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                require_current(connection)
                compare(connection, args.output_dir, "xyz", "XYZ", XYZ_DENSE, XYZ_SPARSE,
                        ("Плотная сетка материалов и месяцев", "Агрегация моментов без плотной сетки"),
                        Decimal("0.000000001"))
                compare(connection, args.output_dir, "price", "PPV", PRICE_RANGE, PRICE_LATERAL,
                        ("Соединение всех подходящих котировок и сортировка",
                         "Адресный поиск котировки через LATERAL и LIMIT"))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
