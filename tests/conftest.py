import os
from pathlib import Path

import pytest

from procurement_analytics import database
from procurement_analytics.model import TABLES
from procurement_analytics.synthetic import write_csv


@pytest.fixture
def known_snapshot(tmp_path: Path) -> Path:
    raw = {
        "units": [("PCS", "штука")],
        "suppliers": [(1, "Поставщик 1", 3), (2, "Поставщик 2", 4), (3, "Поставщик 3", 5)],
        "categories": [(1, "A"), (2, "B"), (3, "C")],
        "departments": [(1, "Цех"), (2, "Склад")],
        "materials": [(1, 1, "M1", "PCS"), (2, 2, "M2", "PCS"), (3, 1, "M3", "PCS")],
        "budgets": [(1, "2024-01-01", "50.00"), (2, "2024-01-01", "12.00"), (2, "2024-02-01", "20.00")],
        "price_history": [(1, "2024-01-01", "10.10"), (2, "2024-01-01", "20.25"),
                          (3, "2024-01-01", "5.25"), (1, "2024-02-01", "100.00")],
        "purchase_orders": [
            (1, 1, 1, "2024-01-29", "2024-02-01", "ACTIVE"),
            (2, 3, 1, "2024-02-01", "2024-02-05", "CANCELLED"),
            (3, 2, 2, "2024-02-01", "2024-02-05", "ACTIVE"),
            (4, 1, 1, "2024-02-02", "2024-02-06", "ACTIVE"),
        ],
        "order_items": [(1, 1, 1, 10, "10.10"), (2, 1, 2, 2, "20.25"),
                        (3, 3, 3, 4, "5.25"), (4, 2, 1, 7, "100.00")],
        "deliveries": [(1, 1, "2024-01-30", 4), (2, 1, "2024-02-02", 6), (3, 3, "2024-02-02", 4)],
    }
    source = tmp_path / "source"
    source.mkdir()
    for name, table in TABLES.items():
        write_csv(source / f"{name}.csv", table.columns,
                  (dict(zip(table.columns, row, strict=True)) for row in raw[name]))
    return source


@pytest.fixture(scope="session")
def engine():
    if not os.environ.get("TEST_DATABASE_URL"):
        pytest.skip("set TEST_DATABASE_URL to run PostgreSQL integration tests")
    engine = database.connect("TEST_DATABASE_URL")
    if not (engine.url.database or "").endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a dedicated database ending in _test")
    try:
        database.init_db(engine)
        database.init_db(engine)
        yield engine
    finally:
        engine.dispose()
