"""Runtime defaults and validated TOML overrides."""

import os
import tomllib
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

from .model import TABLES

DEFAULT_MIN_ROWS = {
    "units": 1, "suppliers": 1, "categories": 1, "departments": 1,
    "materials": 1, "purchase_orders": 1, "order_items": 1, "price_history": 1,
}
DEFAULT_WEIGHTS = {"party": 0.25, "line": 0.30, "fulfillment": 0.30, "price": 0.15}


def fraction(value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ValueError(f"Expected a fraction between 0 and 1, got {value!r}")


@dataclass(frozen=True)
class QualitySettings:
    price_min_ratio: float = 0.30
    price_max_ratio: float = 2.50

    def __post_init__(self):
        if not 0 < self.price_min_ratio <= 1 <= self.price_max_ratio < float("inf"):
            raise ValueError("Quality price ratios must bracket 1 and be finite and positive")

    @property
    def ratios(self) -> tuple[Decimal, Decimal]:
        return Decimal(str(self.price_min_ratio)), Decimal(str(self.price_max_ratio))


@dataclass(frozen=True)
class PublicationPolicy:
    min_rows: dict[str, int] = field(default_factory=lambda: DEFAULT_MIN_ROWS.copy())
    min_active_order_coverage: float = 0.50
    max_rejected: float = 0.05
    min_total_retained: float = 0.50
    max_entity_rejected: dict[str, float] = field(default_factory=lambda: {
        "purchase_orders": 0.10, "order_items": 0.10, "deliveries": 0.10, "budgets": 0.10,
    })
    min_retained: dict[str, float] = field(default_factory=lambda: {
        "materials": 0.50, "purchase_orders": 0.50, "order_items": 0.50, "deliveries": 0.50,
    })

    def __post_init__(self):
        for mapping in (self.min_rows, self.max_entity_rejected, self.min_retained):
            if mapping.keys() - TABLES.keys():
                raise ValueError("Publication policy contains unknown entities")
        if any(type(n) is not int or n < 0 for n in self.min_rows.values()):
            raise ValueError("Publication min_rows must be non-negative integers")
        for value in (self.min_active_order_coverage, self.max_rejected, self.min_total_retained,
                      *self.max_entity_rejected.values(), *self.min_retained.values()):
            fraction(value)


@dataclass(frozen=True)
class AnalyticsSettings:
    abc_a: float = 0.80
    abc_b: float = 0.95
    xyz_x: float = 0.50
    xyz_y: float = 1.00
    xyz_min_months: int = 6
    score_min_observations: int = 5
    score_weights: dict[str, float] = field(default_factory=lambda: DEFAULT_WEIGHTS.copy())

    def __post_init__(self):
        if not 0 < self.abc_a < self.abc_b <= 1:
            raise ValueError("Analytics requires 0 < abc_a < abc_b <= 1")
        if not 0 <= self.xyz_x < self.xyz_y < float("inf"):
            raise ValueError("Analytics requires 0 <= xyz_x < xyz_y < infinity")
        if any(type(n) is not int or n < 1 for n in (self.xyz_min_months, self.score_min_observations)):
            raise ValueError("Analytics minimum observations and months must be positive integers")
        if set(self.score_weights) != set(DEFAULT_WEIGHTS):
            raise ValueError("Score weights must define party, line, fulfillment and price")
        for value in self.score_weights.values():
            fraction(value)
        if sum(self.score_weights.values()) == 0:
            raise ValueError("At least one score weight must be positive")


@dataclass(frozen=True)
class Settings:
    quality: QualitySettings = field(default_factory=QualitySettings)
    publication: PublicationPolicy = field(default_factory=PublicationPolicy)
    analytics: AnalyticsSettings = field(default_factory=AnalyticsSettings)


def load_settings() -> Settings:
    load_dotenv(Path(".env"))
    filename = os.getenv("PROCUREMENT_CONFIG")
    if not filename:
        return Settings()
    with Path(filename).open("rb") as source:
        values = tomllib.load(source)
    if values.keys() - {"quality", "publication", "analytics"}:
        raise ValueError("Unknown configuration section")
    try:
        return Settings(
            QualitySettings(**values.get("quality", {})),
            PublicationPolicy(**values.get("publication", {})),
            AnalyticsSettings(**values.get("analytics", {})),
        )
    except TypeError as error:
        raise ValueError("Invalid configuration fields or value types") from error
