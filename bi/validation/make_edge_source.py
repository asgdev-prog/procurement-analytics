"""Write a synthetic edge fixture with partial deliveries and a missing budget."""

import argparse
from pathlib import Path

from procurement_analytics.model import TABLES
from procurement_analytics.synthetic import write_csv

ROWS = {
    "units": [("PCS", "штука"), ("KG", "килограмм")],
    "suppliers": [(1, "Контрольный поставщик 1", 3), (2, "Контрольный поставщик 2", 4)],
    "categories": [(1, "Контрольная категория")],
    "departments": [(1, "Контрольный цех")],
    "materials": [(1, 1, "Материал А", "KG"), (2, 1, "Материал Б", "PCS")],
    "budgets": [(1, "2024-01-01", "50.00")],
    "price_history": [(1, "2024-01-01", "10.11"), (2, "2024-01-01", "10.00")],
    "purchase_orders": [
        (1, 1, 1, "2024-01-29", "2024-02-01", "ACTIVE"),
        (2, 2, 1, "2024-02-01", "2024-02-05", "ACTIVE"),
        (3, 2, 1, "2024-02-29", "2024-03-04", "CANCELLED"),
    ],
    "order_items": [(1, 1, 1, "4.125", "12.03"), (2, 2, 2, 2, "10.00"), (3, 3, 2, 100, "10.00")],
    "deliveries": [(1, 1, "2024-01-30", "1.125"), (2, 1, "2024-02-02", "3.000"), (3, 2, "2024-02-07", 2)],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    target = parser.parse_args().output
    target.mkdir(parents=True)
    for name, table in TABLES.items():
        write_csv(target / f"{name}.csv", table.columns,
                  (dict(zip(table.columns, row, strict=True)) for row in ROWS[name]))


if __name__ == "__main__":
    main()
