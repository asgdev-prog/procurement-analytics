from datetime import datetime
from decimal import Decimal

from collections import Counter

import pytest
from openpyxl import Workbook

from procurement_analytics.extract import InputError, extract
from procurement_analytics.quality import InvalidValue, parse, validate


@pytest.mark.parametrize(("field", "raw", "data_type", "code"), [
    ("quantity", " ", int, "required"),
    ("quantity", "-1", int, "nonpositive_integer"),
    ("quantity", "2147483648", int, "invalid_integer"),
    ("unit_price", "-1.00", Decimal, "nonpositive_money"),
    ("unit_price", "1.001", Decimal, "invalid_money"),
    ("unit_price", "NaN", Decimal, "invalid_money"),
    ("name", "a\x00b", str, "invalid_text"),
])
def test_invalid_values(field, raw, data_type, code):
    with pytest.raises(InvalidValue) as failure:
        parse(field, raw, data_type)
    assert failure.value.code == code
    assert failure.value.field == field


def test_duplicates_foreign_keys_and_delivery_totals(known_snapshot):
    with (known_snapshot / "order_items.csv").open("a", encoding="utf-8") as file:
        file.write("1,1,1,10,10.10\n5,99,1,1,10.10\n6,1,1,1,99.00\n")
    with (known_snapshot / "deliveries.csv").open("a", encoding="utf-8") as file:
        file.write("4,1,2024-02-04,1\n5,4,2024-02-04,1\n6,2,2024-01-28,1\n")
    validation = validate(extract(known_snapshot))
    assert Counter(event.code for event in validation.events) == {
        "duplicate": 1, "unknown_reference": 1, "price_anomaly": 1, "over_delivery": 3,
        "cancelled_order_delivery": 1, "date_sequence": 1,
    }
    assert len(validation.accepted["order_items"]) == 5
    assert len(validation.accepted["deliveries"]) == 1
    assert validation.accepted["order_items"][-1]["is_price_anomaly"] is True
    assert next(event.severity for event in validation.events if event.code == "price_anomaly") == "WARNING"



def test_excel_and_csv_in_same_snapshot(known_snapshot):
    (known_snapshot / "budgets.csv").unlink()
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["department_id", "month", "amount"])
    sheet.append([1, datetime(2024, 1, 1), 50.25])
    workbook.save(known_snapshot / "budgets.xlsx")
    snapshot = extract(known_snapshot)
    assert snapshot.files["budgets"]["filename"] == "budgets.xlsx"
    result = validate(snapshot)
    assert result.events == []
    assert result.accepted["budgets"][0]["amount"] == Decimal("50.25")


def test_rejects_bad_file_shape(known_snapshot):
    with (known_snapshot / "deliveries.csv").open("a", encoding="utf-8") as file:
        file.write("4,1,2024-01-30\n")
    with pytest.raises(InputError, match="data row 4 has 3 cells"):
        extract(known_snapshot)
