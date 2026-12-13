"""Deterministic procurement snapshots and a row-level defect manifest."""

import csv
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from numpy.random import Generator

from .model import END_DATE, STANDARD_UNITS, START_DATE, TABLES, Record


@dataclass(frozen=True)
class Scenario:
    suppliers: int
    materials: int
    orders: int
    showcase: bool = False


SCENARIOS = {"demo": Scenario(40, 200, 200), "full": Scenario(260, 5_000, 26_000),
             "showcase": Scenario(104, 640, 5_000, showcase=True)}
DEFAULT_SEED = 20261212
CATEGORIES = (
    "Электрика", "Кабельная продукция", "Крепёж", "Подшипники", "Гидравлика",
    "СИЗ", "Упаковка", "Инструменты", "Режущие материалы", "Смазочные материалы",
    "Складское оснащение", "Пневматика", "Автоматика", "Измерительные приборы",
    "Водоснабжение", "Вентиляция", "Фильтры", "Запчасти транспорта",
    "Канцелярия", "Расходные материалы ИТ",
)
DEPARTMENTS = (
    "Механический цех", "Сборка", "Энергетика", "Логистика", "Склад", "Ремонт",
    "ИТ", "Контроль качества", "Лаборатория", "Снабжение", "Транспорт",
    "Строительство", "Охрана труда", "Эксплуатация", "Администрация",
)
# Months account for seasonal maintenance and a fourth-quarter purchasing peak.
SEASONALITY = np.array([0.75, 0.80, 0.95, 1.05, 1.12, 0.96, 0.82, 0.90, 1.04, 1.16, 1.28, 1.32])


def money(cents: int) -> Decimal:
    return Decimal(cents).scaleb(-2)


def scheduled_showcase(category: int, month: int, batch: int, rng: Generator) -> tuple[list[int], set[int]]:
    """Each category has a small recurring replenishment plan and an ad hoc catalog."""
    regular = [2 * batch, 2 * batch + 1]
    seasonal = 4 + batch
    active_months = range(2 + 2 * batch, 9 + 2 * batch)
    filler = iter(rng.choice(np.arange(12, 32), 2, replace=False))
    third = seasonal if month % 12 + 1 in active_months else int(next(filler))
    if month in ({3, 20} if batch == 0 else {10, 30}):
        fourth = 6 + batch
    elif month >= 33:
        fourth = 8 + batch
    else:
        fourth = int(next(filler))
    return ([category + len(CATEGORIES) * slot for slot in (*regular, third, fourth)],
            set(regular) | {seasonal})


def build_reference(scenario: Scenario, rng: Generator) -> dict[str, list[Record]]:
    tables: dict[str, list[Record]] = {name: [] for name in TABLES}
    tables["units"] = [{"unit_code": code, "name": name} for code, name in STANDARD_UNITS.items()]
    tables["categories"] = [
        {"category_id": idx, "name": name} for idx, name in enumerate(CATEGORIES, 1)
    ]
    tables["departments"] = [
        {"department_id": idx, "name": name} for idx, name in enumerate(DEPARTMENTS, 1)
    ]
    lead_times = rng.integers(5, 23, size=scenario.suppliers)
    reliability = rng.normal(0.5, 2.8, size=scenario.suppliers)
    supplier_markup = rng.uniform(0.87, 1.17, size=scenario.suppliers)
    if scenario.showcase:
        profiles = np.arange(scenario.suppliers) % 5
        reliability = np.array([-4.0, 7.0, -3.0, 0.0, 2.0])[profiles]
        supplier_markup = rng.uniform(0.96, 1.04, scenario.suppliers) * np.array([1.13, 0.98, 0.90, 0.83, 1.22])[profiles]
    tables["suppliers"] = [
        {"supplier_id": idx, "name": f"Поставщик {idx:03d}", "lead_days": int(lead)}
        for idx, lead in enumerate(lead_times, 1)
    ]
    category_count = len(CATEGORIES)
    tables["materials"] = [
        {
            "material_id": idx + 1,
            "category_id": idx % category_count + 1,
            "unit_code": tuple(STANDARD_UNITS)[idx % category_count % len(STANDARD_UNITS)],
            "name": f"{CATEGORIES[idx % category_count]} / артикул M{idx + 1:05d}",
        }
        for idx in range(scenario.materials)
    ]
    material_cents = np.clip(rng.lognormal(10.3, 0.9, size=scenario.materials), 2_500, 300_000)
    quarterly_inflation = np.cumprod([1.0, 1.02, 1.019, 1.024, 1.018, 1.021, 1.022,
                                    1.015, 1.015, 1.017, 1.016, 1.014])
    drift = np.cumprod(rng.uniform(0.97, 1.03, (12, scenario.materials)), axis=0)
    reference = np.rint(material_cents * quarterly_inflation[:, None] * drift).astype(int)
    for quarter, cents in enumerate(reference):
        quarter_start = date(2024 + quarter // 4, 1 + 3 * (quarter % 4), 1)
        tables["price_history"].extend(
            {"material_id": idx, "effective_date": quarter_start, "reference_price": money(int(price))}
            for idx, price in enumerate(cents, 1)
            if not scenario.showcase or (idx - 1) // category_count not in {8, 9} or quarter >= 11
        )

    days = [START_DATE + timedelta(days=n) for n in range((END_DATE - START_DATE).days + 1)]
    weights = np.array([SEASONALITY[day.month - 1] * (1 + 0.08 * (day.year - 2024)) for day in days])
    day_indices = rng.choice(len(days), scenario.orders, p=weights / weights.sum())
    day_indices[:2] = [0, len(days) - 1]
    day_indices.sort()
    dept_weights = np.linspace(1.75, 0.55, len(DEPARTMENTS))
    dept_weights /= dept_weights.sum()
    departments = rng.choice(len(DEPARTMENTS), scenario.orders, p=dept_weights)
    categories = rng.choice(category_count, scenario.orders)
    quantities = np.clip(rng.lognormal(3.35, 0.86, (scenario.orders, 4)), 1, 500).astype(int)
    price_jitter = rng.uniform(0.94, 1.06, (scenario.orders, 4))
    cancelled = rng.random(scenario.orders) < 0.055
    schedule = [(day, int(category), None) for day, category in zip(day_indices, categories, strict=True)]
    if scenario.showcase:
        firsts = {day: index for index, day in enumerate(days) if day.day == 1}
        planned = [
            (first + 7 + batch * 13 + category % 5, category, batch)
            for first in firsts.values() for category in range(category_count) for batch in range(2)
        ]
        ad_hoc = rng.choice(np.arange(1, len(schedule) - 1), len(schedule) - len(planned) - 2, replace=False)
        schedule = sorted([schedule[0], *(schedule[i] for i in ad_hoc), schedule[-1], *planned],
                          key=lambda entry: entry[0])
    delivery_id = 0

    for idx, (day_index, category, batch) in enumerate(schedule):
        order_id, order_date = idx + 1, days[day_index]
        month_index = (order_date.year - 2024) * 12 + order_date.month - 1
        if batch is not None:
            cancelled[idx] = False
        candidates = np.arange(category, scenario.suppliers, category_count)
        supplier = int(rng.choice(candidates))
        lead = int(lead_times[supplier]) + int(rng.integers(0, 7))
        due_date = order_date + timedelta(days=lead)
        quarter = (order_date.year - 2024) * 4 + (order_date.month - 1) // 3
        tables["purchase_orders"].append({
            "order_id": order_id, "supplier_id": supplier + 1,
            "department_id": int(departments[idx]) + 1, "order_date": order_date,
            "due_date": due_date, "status": "CANCELLED" if cancelled[idx] else "ACTIVE",
        })

        supplier_catalog = np.arange(category, scenario.materials, category_count)
        stable_slots = set()
        if batch is not None:
            materials, stable_slots = scheduled_showcase(category, month_index, batch, rng)
        else:
            if scenario.showcase:
                supplier_catalog = supplier_catalog[12:]
            materials = rng.choice(supplier_catalog, 4, replace=False)
        for offset, material in enumerate(materials):
            item_id = idx * 4 + offset + 1
            slot = int(material) // category_count
            quantity = int(quantities[idx, offset])
            if slot in stable_slots:
                quantity = 18 + (int(material) * 7) % 73 + int(rng.integers(-2, 3))
            if scenario.showcase and slot in {6, 7}:
                quantity = int(rng.integers(160, 330))
            unit = tables["materials"][material]["unit_code"]
            fraction = Decimal(item_id % 8) / 8 if unit in {"M", "KG", "L"} else 0
            discount = min(0.17, (quantity - 1) / 850)
            quote = int(round(
                reference[quarter, material] * supplier_markup[supplier]
                * (1 - discount) * price_jitter[idx, offset]
            ))
            tables["order_items"].append({
                "item_id": item_id, "order_id": order_id, "material_id": int(material) + 1,
                "quantity": quantity + fraction, "unit_price": money(quote),
            })

            if cancelled[idx]:
                continue
            if scenario.showcase:
                profile = supplier % 5
                delivery_delay = int(round(rng.normal(reliability[supplier], (1.4, 2.7, 1.6, 3.2, 4)[profile])))
                if profile == 2 and rng.random() < 0.08:
                    delivery_delay += int(rng.integers(13, 30))
            else:
                delivery_delay = int(round(rng.normal(reliability[supplier], 4.5)))
            actual = max(order_date, due_date + timedelta(days=delivery_delay))
            parts = [(actual, quantity)]
            if quantity >= 2 and rng.random() < 0.16:
                first_qty = int(rng.integers(1, quantity))
                second_date = actual + timedelta(days=int(rng.integers(1, 10)))
                parts = [(actual, first_qty), (second_date, quantity - first_qty)]
            for index, (delivery_date, delivered) in enumerate(parts):
                if delivery_date <= END_DATE:
                    delivery_id += 1
                    tables["deliveries"].append({
                        "delivery_id": delivery_id, "item_id": item_id,
                        "delivery_date": delivery_date, "quantity": delivered + (fraction if index == len(parts) - 1 else 0),
                    })

    forecast_cents = scenario.orders * 4 * quantities.mean() * material_cents.mean()
    for year in range(2024, 2027):
        for month in range(1, 13):
            quarter = (year - 2024) * 4 + (month - 1) // 3
            expected = forecast_cents * weights[
                [day.year == year and day.month == month for day in days]
            ].sum() / weights.sum()
            for dept_idx, share in enumerate(dept_weights, 1):
                planned = expected * share * quarterly_inflation[quarter] * rng.uniform(0.85, 1.11)
                tables["budgets"].append({
                    "department_id": dept_idx, "month": date(year, month, 1),
                    "amount": money(int(round(planned))),
                })
    return tables


def write_csv(path: Path, columns: Iterable[str], records: Iterable[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


@dataclass(frozen=True)
class Defect:
    kind: str
    table: str
    field: str
    replacement: str | int | None
    code: str
    severity: str = "ERROR"


ITEM_DEFECTS = (
    Defect("missing_value", "order_items", "quantity", "", "required"),
    Defect("negative_price", "order_items", "unit_price", "-10.00", "nonpositive_money"),
    Defect("negative_quantity", "order_items", "quantity", -3, "nonpositive_quantity"),
    Defect("unknown_identifier", "order_items", "material_id", 2_000_000_000, "unknown_reference"),
    Defect("price_anomaly", "order_items", "unit_price", None, "price_anomaly", "WARNING"),
)
MANIFEST_COLUMNS = ("kind", "table", "source_row", "source_key", "field", "expected_code", "expected_severity", "expected_disposition")


def inject_defects(
    reference: dict[str, list[Record]], rng: Generator
) -> tuple[dict[str, list[Record]], list[dict]]:
    incoming = {name: rows.copy() for name, rows in reference.items()}
    manifest: list[dict] = []
    items = incoming["order_items"]
    count = max(1, len(items) // 1_000)
    selected = rng.choice(len(items), count * (len(ITEM_DEFECTS) + 1), replace=False)
    rejected_items: set[int] = set()

    def change(defect: Defect, index: int) -> None:
        row = incoming[defect.table][index]
        replacement = defect.replacement
        if defect.kind == "price_anomaly":
            replacement = format((Decimal(row[defect.field]) * Decimal("4.5")).quantize(Decimal("0.01")), "f")
        incoming[defect.table][index] = {**row, defect.field: replacement}
        manifest.append({
            "kind": defect.kind, "table": defect.table, "source_row": index + 1,
            "source_key": "|".join(str(row[key]) for key in TABLES[defect.table].key),
            "field": defect.field, "expected_code": defect.code,
            "expected_severity": defect.severity,
            "expected_disposition": "rejected" if defect.severity == "ERROR" else "accepted",
        })

    for group, defect in enumerate(ITEM_DEFECTS):
        for index in selected[group * count : (group + 1) * count]:
            if defect.severity == "ERROR":
                rejected_items.add(int(items[index]["item_id"]))
            change(defect, int(index))

    for index in selected[-count:]:
        items.append(items[index])
        manifest.append({
            "kind": "duplicate", "table": "order_items", "source_row": len(items),
            "source_key": items[index]["item_id"], "field": "item_id",
            "expected_code": "duplicate", "expected_severity": "ERROR", "expected_disposition": "rejected",
        })

    eligible = [
        index for index, row in enumerate(incoming["deliveries"])
        if row["item_id"] not in rejected_items
    ]
    for index in rng.choice(eligible, count, replace=False):
        change(Defect("invalid_date", "deliveries", "delivery_date", "2026-02-31", "invalid_date"), int(index))

    suppliers = incoming["suppliers"]
    for index in rng.choice(len(suppliers), count, replace=False):
        name = suppliers[index]["name"]
        changed = f"  {str(name).replace(' ', '   ')}  "
        change(Defect("name_variant", "suppliers", "name", changed, "normalized_text", "INFO"), int(index))

    return incoming, manifest


def generate(target: Path, mode: str, seed: int = DEFAULT_SEED) -> dict:
    if target.exists():
        raise FileExistsError(f"Dataset output already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    reference_rng, defects_rng = [np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(2)]
    reference = build_reference(SCENARIOS[mode], reference_rng)
    incoming, manifest = inject_defects(reference, defects_rng)
    summary = {
        "mode": mode, "seed": seed, "period": [START_DATE.isoformat(), END_DATE.isoformat()],
        "reference_rows": {name: len(rows) for name, rows in reference.items()},
        "incoming_rows": {name: len(rows) for name, rows in incoming.items()},
        "injected": dict(Counter(row["kind"] for row in manifest)),
    }
    with TemporaryDirectory(prefix="procurement-", dir=target.parent) as temp:
        snapshot = Path(temp) / "snapshot"
        for folder, tables in (("reference", reference), ("incoming", incoming)):
            (snapshot / folder).mkdir(parents=True)
            for name, rows in tables.items():
                write_csv(snapshot / folder / f"{name}.csv", TABLES[name].columns, rows)
        write_csv(snapshot / "defects.csv", MANIFEST_COLUMNS, manifest)
        (snapshot / "generation.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if target.exists():
            raise FileExistsError(f"Dataset output already exists: {target}")
        snapshot.rename(target)
    return summary
