from datetime import date
from pathlib import Path

import pytest

from procurement_analytics.extract import extract
from procurement_analytics.pipeline import run_etl
from procurement_analytics.quality import validate
from procurement_analytics.report import report
from procurement_analytics.synthetic import generate


@pytest.fixture(scope="module")
def showcase(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("showcase") / "data"
    generate(root, "showcase")
    return root


def test_showcase_is_reproducible_and_preserves_input_contract(showcase, tmp_path):
    duplicate = tmp_path / "duplicate"
    generate(duplicate, "showcase")
    for path in showcase.rglob("*.csv"):
        assert path.read_bytes() == (duplicate / path.relative_to(showcase)).read_bytes()
    result = validate(extract(showcase / "reference"))
    assert not result.events
    assert len(result.accepted["order_items"]) == 20_000
    purchase_dates = [row["order_date"] for row in result.accepted["purchase_orders"]]
    assert (min(purchase_dates), max(purchase_dates)) == (date(2024, 1, 1), date(2026, 12, 31))
    assert {row["effective_date"] for row in result.accepted["price_history"] if row["material_id"] == 161} == {
        date(2026, 10, 1),
    }


@pytest.mark.integration
def test_showcase_exercises_unchanged_xyz_thresholds(engine, showcase, known_snapshot):
    try:
        run_etl(engine, showcase / "incoming")
        result = {row["material_id"]: row for row in report(engine)["material_abc_xyz"]}
        assert result[1]["xyz"] == "X"
        assert result[81]["xyz"] == "Y"
        assert result[121]["xyz"] == "Z"
        assert result[161]["observation_months"] == 3 and result[161]["xyz_exclusion"] == "insufficient_history"
        assert result[201]["observation_months"] == 36 and result[201]["xyz_exclusion"] == "zero_mean"
    finally:
        run_etl(engine, known_snapshot, override_reason="restore compact test fixture")
