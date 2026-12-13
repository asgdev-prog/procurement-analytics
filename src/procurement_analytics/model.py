"""The input schema, shared by generation, extraction and validation."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TypeAlias

Value: TypeAlias = int | str | date | Decimal
Record: TypeAlias = dict[str, Value]

START_DATE = date(2024, 1, 1)
END_DATE = date(2026, 12, 31)
CENT = Decimal("0.01")
STANDARD_UNITS = {"PCS": "штука", "M": "метр", "KG": "килограмм", "L": "литр", "PACK": "упаковка"}


class Quantity:
    """Schema marker for Decimal quantities with a scale of three."""


@dataclass(frozen=True)
class Table:
    columns: dict[str, type]
    key: tuple[str, ...]
    references: tuple[tuple[str, str], ...] = ()


TABLES = {
    "units": Table({"unit_code": str, "name": str}, ("unit_code",)),
    "suppliers": Table({"supplier_id": int, "name": str, "lead_days": int}, ("supplier_id",)),
    "categories": Table({"category_id": int, "name": str}, ("category_id",)),
    "departments": Table({"department_id": int, "name": str}, ("department_id",)),
    "materials": Table(
        {"material_id": int, "category_id": int, "name": str, "unit_code": str},
        ("material_id",),
        (("category_id", "categories"), ("unit_code", "units")),
    ),
    "budgets": Table(
        {"department_id": int, "month": date, "amount": Decimal},
        ("department_id", "month"),
        (("department_id", "departments"),),
    ),
    "price_history": Table(
        {"material_id": int, "effective_date": date, "reference_price": Decimal},
        ("material_id", "effective_date"),
        (("material_id", "materials"),),
    ),
    "purchase_orders": Table(
        {
            "order_id": int, "supplier_id": int, "department_id": int,
            "order_date": date, "due_date": date, "status": str,
        },
        ("order_id",),
        (("supplier_id", "suppliers"), ("department_id", "departments")),
    ),
    "order_items": Table(
        {"item_id": int, "order_id": int, "material_id": int, "quantity": Quantity, "unit_price": Decimal},
        ("item_id",),
        (("order_id", "purchase_orders"), ("material_id", "materials")),
    ),
    "deliveries": Table(
        {"delivery_id": int, "item_id": int, "delivery_date": date, "quantity": Quantity},
        ("delivery_id",),
        (("item_id", "order_items"),),
    ),
}
