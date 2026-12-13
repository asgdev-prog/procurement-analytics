from collections import Counter
from decimal import Decimal
from pathlib import Path

from procurement_analytics.extract import extract
from procurement_analytics.model import TABLES
from procurement_analytics.publication import publication_decision
from procurement_analytics.quality import validate
from procurement_analytics.settings import PublicationPolicy, QualitySettings
from procurement_analytics.synthetic import write_csv


def empty_source(path: Path, legacy: bool = False) -> Path:
    path.mkdir()
    for name, table in TABLES.items():
        if legacy and name == "units":
            continue
        columns = [field for field in table.columns if not (legacy and field == "unit_code")]
        write_csv(path / f"{name}.csv", columns, [])
    return path


def test_empty_legacy_headers_fail_publication(tmp_path):
    validation = validate(extract(empty_source(tmp_path / "empty", legacy=True)))
    assert validation.summary()["input_count"] == 0
    decision = publication_decision(validation, {}, PublicationPolicy(), "attempt")
    assert not decision["allowed"]
    assert {reason["code"] for reason in decision["hard"]} == {"empty_snapshot", "min_rows"}


def test_permutation_keeps_quarantine_and_accepted_records(known_snapshot):
    with (known_snapshot / "order_items.csv").open("a", encoding="utf-8") as file:
        file.write("2,1,2,2,99.00\n3,3,3,4,5.25\n")
    with (known_snapshot / "deliveries.csv").open("a", encoding="utf-8") as file:
        file.write("4,1,2024-02-04,1\n5,1,2024-01-28,1\n")
    before = validate(extract(known_snapshot))
    for file in known_snapshot.glob("*.csv"):
        header, *body = file.read_text(encoding="utf-8").splitlines()
        file.write_text("\n".join([header, *reversed(body)]) + "\n", encoding="utf-8")
    after = validate(extract(known_snapshot))
    assert before.accepted == after.accepted
    assert before.summary() == after.summary()
    assert Counter(entry.code for entry in after.events) == {
        "conflicting_key": 2, "duplicate": 1, "over_delivery": 3, "date_sequence": 1,
    }
    assert [row["delivery_id"] for row in after.accepted["deliveries"]] == [3]


def test_warning_threshold_is_configurable(known_snapshot):
    snapshot = extract(known_snapshot)
    normal = validate(snapshot)
    narrowed = validate(snapshot, QualitySettings(price_min_ratio=1.0, price_max_ratio=1.0))
    assert narrowed.events == normal.events == []
    path = known_snapshot / "order_items.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("1,1,1,10,10.10", "1,1,1,10,20.00"), encoding="utf-8")
    snapshot = extract(known_snapshot)
    warning = validate(snapshot, QualitySettings(price_max_ratio=1.50))
    assert warning.summary()["rejected_count"] == 0
    assert warning.accepted["order_items"][0]["unit_price"] == Decimal("20.00")
    assert warning.accepted["order_items"][0]["is_price_anomaly"]
    assert warning.events[0].severity == "WARNING"
    assert validate(snapshot).events == []


def test_critical_entity_threshold_is_separate_from_snapshot_and_coverage(known_snapshot):
    with (known_snapshot / "order_items.csv").open("a", encoding="utf-8") as file:
        file.write("1,1,1,10,10.10\n")
    validation = validate(extract(known_snapshot))
    blocked = publication_decision(validation, {}, PublicationPolicy(), None)
    assert blocked["soft"] == [{
        "code": "rejection_rate", "entity": "order_items", "actual": 0.20, "limit": 0.10,
    }]
    assert publication_decision(validation, {}, PublicationPolicy(), "supplier confirmed duplicate")["allowed"]
    coverage = publication_decision(
        validation, {}, PublicationPolicy(min_active_order_coverage=0.90), "documented exception"
    )
    assert not coverage["allowed"]
    assert coverage["hard"][0]["code"] == "active_order_coverage"
