import csv
from collections import Counter

from procurement_analytics.extract import extract
from procurement_analytics.model import END_DATE, START_DATE, TABLES
from procurement_analytics.quality import validate
from procurement_analytics.synthetic import generate


def test_reproducibility_and_clean_relations(tmp_path):
    a, b, c = (tmp_path / name for name in "abc")
    one = generate(a, "demo", 31)
    two = generate(b, "demo", 31)
    generate(c, "demo", 32)
    assert one == two
    for path in a.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (b / path.relative_to(a)).read_bytes()
    assert extract(a / "incoming").fingerprint != extract(c / "incoming").fingerprint

    reference = validate(extract(a / "reference"))
    assert reference.events == []
    assert set(reference.accepted) == set(TABLES)
    assert len(reference.accepted["order_items"]) == 800
    assert len(reference.accepted["departments"]) == 15
    assert len(reference.accepted["categories"]) == 20
    dates = [row["order_date"] for row in reference.accepted["purchase_orders"]]
    assert (min(dates), max(dates)) == (START_DATE, END_DATE)


def test_manifest_matches_validation_and_cascade(tmp_path):
    directory = tmp_path / "demo"
    summary = generate(directory, "demo")
    validation = validate(extract(directory / "incoming"))
    observed = {(row.table, row.source_row, row.code, row.field): row for row in validation.events}
    with (directory / "defects.csv").open(newline="", encoding="utf-8") as file:
        defects = list(csv.DictReader(file))
    assert Counter(entry["kind"] for entry in defects) == summary["injected"]
    for entry in defects:
        event = observed.pop((entry["table"], int(entry["source_row"]), entry["expected_code"], entry["field"]))
        assert "|".join(event.source_key.values()) == entry["source_key"]
        assert (event.disposition, event.severity) == (entry["expected_disposition"], entry["expected_severity"])

    assert all(event.table == "deliveries" and event.code == "unknown_reference"
               for event in observed.values())
    counts = validation.summary()
    assert counts["input_count"] == sum(summary["incoming_rows"].values())
    assert counts["input_count"] == counts["accepted_count"] + counts["rejected_count"]
    assert counts["duplicate_count"] == 1
