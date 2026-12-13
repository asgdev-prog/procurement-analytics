"""Row diagnostics and deterministic quarantine for ambiguous source data."""

import re
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .extract import RawRow, Snapshot
from .model import TABLES, Quantity, Record, Value
from .settings import QualitySettings

MAX_INT = 2_147_483_647
DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?: 00:00:00)?")
MONEY_PATTERN = re.compile(r"[+-]?[0-9]{1,10}(?:\.[0-9]{1,2})?")
QUANTITY_PATTERN = re.compile(r"[+-]?[0-9]{1,10}(?:\.[0-9]{1,3})?")
INTEGER_PATTERN = re.compile(r"[+-]?[0-9]{1,10}")
UNIT_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,11}")


class InvalidValue(ValueError):
    def __init__(self, code: str, field: str):
        super().__init__(code, field)
        self.code = code
        self.field = field


@dataclass(frozen=True)
class Event:
    table: str
    source_row: int
    source_key: dict[str, str]
    code: str
    field: str
    severity: str

    @property
    def disposition(self) -> str:
        return "rejected" if self.severity == "ERROR" else "accepted"


@dataclass(frozen=True)
class Validation:
    accepted: dict[str, list[Record]]
    events: list[Event]

    def summary(self) -> dict:
        counts = Counter(event.code for event in self.events)
        by_table = Counter(event.table for event in self.events if event.severity == "ERROR")
        accepted_by_table = {table: len(rows) for table, rows in self.accepted.items()}
        accepted, rejected = sum(accepted_by_table.values()), sum(by_table.values())
        return {
            "input_count": accepted + rejected, "accepted_count": accepted,
            "rejected_count": rejected, "duplicate_count": counts["duplicate"],
            "events_by_code": dict(counts),
            "events_by_severity": dict(Counter(event.severity for event in self.events)),
            "accepted_by_table": accepted_by_table, "rejected_by_table": dict(by_table),
        }


def parse(field: str, raw: str, data_type: type) -> Value:
    cleaned = raw.strip()
    if not cleaned:
        raise InvalidValue("required", field)
    if data_type is str:
        value = " ".join(unicodedata.normalize("NFKC", raw).split())
        if field in {"status", "unit_code"}:
            value = value.upper()
        if not value:
            raise InvalidValue("required", field)
        if field == "unit_code" and not UNIT_PATTERN.fullmatch(value):
            raise InvalidValue("invalid_unit", field)
        if len(value) > 160 or any(unicodedata.category(char).startswith("C") for char in value):
            raise InvalidValue("invalid_text", field)
        return value
    if data_type is int:
        if not INTEGER_PATTERN.fullmatch(cleaned) or int(cleaned) > MAX_INT:
            raise InvalidValue("invalid_integer", field)
        integer = int(cleaned)
        if integer <= 0:
            raise InvalidValue("nonpositive_integer", field)
        return integer
    if data_type in {Decimal, Quantity}:
        pattern, label = (QUANTITY_PATTERN, "quantity") if data_type is Quantity else (MONEY_PATTERN, "money")
        if not pattern.fullmatch(cleaned):
            raise InvalidValue(f"invalid_{label}", field)
        amount = Decimal(cleaned)
        if amount <= 0:
            raise InvalidValue(f"nonpositive_{label}", field)
        return amount
    if not DATE_PATTERN.fullmatch(cleaned):
        raise InvalidValue("invalid_date", field)
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError as error:
        raise InvalidValue("invalid_date", field) from error


def event(row: RawRow, code: str, field: str, severity: str = "ERROR") -> Event:
    key = {field: row.values[field] for field in TABLES[row.table].key}
    return Event(row.table, row.number, key, code, field, severity)


def unique_candidates(name: str, rows: list[RawRow], events: list[Event]):
    table = TABLES[name]
    groups: dict[tuple[Value, ...], list[RawRow]] = defaultdict(list)
    for row in rows:
        try:
            key = tuple(parse(field, row.values[field], table.columns[field]) for field in table.key)
        except InvalidValue as error:
            events.append(event(row, error.code, error.field))
        else:
            groups[key].append(row)

    for key, group in sorted(groups.items()):
        first, *copies = group
        key_field = ",".join(table.key)
        if any(row.values != first.values for row in copies):
            events.extend(event(row, "conflicting_key", key_field) for row in group)
            continue
        events.extend(event(row, "duplicate", key_field) for row in copies)
        yield key, first


def business_checks(
    name: str,
    record: Record,
    accepted: dict[str, dict[tuple[Value, ...], Record]],
    prices: dict[int, tuple[list[date], list[Decimal]]],
    ratios: tuple[Decimal, Decimal],
) -> None:
    if name == "budgets" and record["month"].day != 1:
        raise InvalidValue("not_month_start", "month")
    if name == "purchase_orders":
        if record["status"] not in {"ACTIVE", "CANCELLED"}:
            raise InvalidValue("invalid_status", "status")
        if record["due_date"] < record["order_date"]:
            raise InvalidValue("date_sequence", "due_date")
    if name not in {"order_items", "deliveries"}:
        return

    if name == "order_items":
        item = record
    else:
        item = accepted["order_items"][(record["item_id"],)]
    order = accepted["purchase_orders"][(item["order_id"],)]
    material = accepted["materials"][(item["material_id"],)]
    if material["unit_code"] == "PCS" and record["quantity"] % 1:
        raise InvalidValue("fractional_piece", "quantity")

    if name == "order_items":
        dates, history = prices.get(record["material_id"], ([], []))
        index = bisect_right(dates, order["order_date"]) - 1
        if index < 0:
            raise InvalidValue("missing_price_reference", "unit_price")
        reference = history[index]
        low, high = ratios
        record["is_price_anomaly"] = not low * reference <= record["unit_price"] <= high * reference
    else:
        if order["status"] == "CANCELLED":
            raise InvalidValue("cancelled_order_delivery", "item_id")
        if record["delivery_date"] < order["order_date"]:
            raise InvalidValue("date_sequence", "delivery_date")


def validate(snapshot: Snapshot, settings: QualitySettings | None = None) -> Validation:
    ratios = (settings or QualitySettings()).ratios
    accepted: dict[str, dict[tuple[Value, ...], Record]] = {name: {} for name in TABLES}
    events: list[Event] = []
    prices: dict[int, tuple[list[date], list[Decimal]]] = {}
    for name, table in TABLES.items():
        delivery_origins: dict[Value, list[tuple[tuple[Value, ...], RawRow]]] = defaultdict(list)
        for key, row in unique_candidates(name, snapshot.rows[name], events):
            try:
                record = {
                    field: parse(field, row.values.get(field, "PCS" if field == "unit_code" else ""), data_type)
                    for field, data_type in table.columns.items()
                }
                for field, parent in table.references:
                    if (record[field],) not in accepted[parent]:
                        raise InvalidValue("unknown_reference", field)
                business_checks(name, record, accepted, prices, ratios)
            except InvalidValue as error:
                events.append(event(row, error.code, error.field))
                continue

            accepted[name][key] = record
            if name == "deliveries":
                delivery_origins[record["item_id"]].append((key, row))
            if record.get("is_price_anomaly"):
                events.append(event(row, "price_anomaly", "unit_price", "WARNING"))
            for field, data_type in table.columns.items():
                if data_type is str and field in row.values and record[field] != row.values[field]:
                    events.append(event(row, "normalized_text", field, "INFO"))

        if name == "price_history":
            for quote in sorted(accepted[name].values(), key=lambda row: row["effective_date"]):
                dates, history = prices.setdefault(quote["material_id"], ([], []))
                dates.append(quote["effective_date"])
                history.append(quote["reference_price"])
        for item_id, group in delivery_origins.items():
            total = sum(accepted[name][key]["quantity"] for key, _ in group)
            if total > accepted["order_items"][(item_id,)]["quantity"]:
                for key, row in group:
                    del accepted[name][key]
                    events.append(event(row, "over_delivery", "quantity"))

    return Validation({name: list(rows.values()) for name, rows in accepted.items()}, events)
