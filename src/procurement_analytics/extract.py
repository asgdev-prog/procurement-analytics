"""Read raw rows and fingerprints without coercing business values."""

import csv
import hashlib
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path

import pandas as pd

from .model import STANDARD_UNITS, TABLES


class InputError(ValueError):
    """The source cannot be interpreted as a complete snapshot."""


@dataclass(frozen=True)
class RawRow:
    table: str
    number: int
    values: dict[str, str]


@dataclass(frozen=True)
class Snapshot:
    rows: dict[str, list[RawRow]]
    files: dict[str, dict[str, str]]
    fingerprint: str

    @property
    def input_count(self) -> int:
        return sum(map(len, self.rows.values()))


def read_rows(path: Path, content: bytes) -> list[list[str]]:
    try:
        if path.suffix == ".csv":
            return list(csv.reader(StringIO(content.decode("utf-8-sig"), newline=""), strict=True))
        frame = pd.read_excel(
            BytesIO(content), sheet_name=0, header=None, dtype=str,
            keep_default_na=False, engine="openpyxl",
        )
        return frame.values.tolist()
    except Exception as error:
        raise InputError(f"{path.name}: unable to parse {path.suffix} ({type(error).__name__})") from error


def extract(source: Path) -> Snapshot:
    rows: dict[str, list[RawRow]] = {}
    files: dict[str, dict[str, str]] = {}
    fingerprint = hashlib.sha256()
    legacy_units = not any((source / f"units{ext}").is_file() for ext in (".csv", ".xlsx"))
    for name, table in TABLES.items():
        if name == "units" and legacy_units:
            rows[name] = []
            continue
        candidates = [source / f"{name}{ext}" for ext in (".csv", ".xlsx")]
        paths = [path for path in candidates if path.is_file()]
        if len(paths) != 1:
            raise InputError(f"{name}: expected exactly one matching .csv or .xlsx file in {source}")
        path = paths[0]
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        files[name] = {"filename": path.name, "sha256": digest}
        fingerprint.update(f"{path.name}:{digest}\n".encode())
        records = read_rows(path, content)
        columns = set(table.columns)
        if name == "materials" and legacy_units:
            columns.remove("unit_code")
        if not records or sorted(records[0]) != sorted(columns):
            raise InputError(f"{path.name}: expected columns {', '.join(table.columns)}")
        header, *body = records
        rows[name] = []
        for number, values in enumerate(body, 1):
            if len(values) != len(header):
                raise InputError(f"{path.name}: data row {number} has {len(values)} cells, expected {len(header)}")
            rows[name].append(RawRow(name, number, dict(zip(header, values, strict=True))))
    if legacy_units and rows["materials"]:
        rows["units"] = [RawRow("units", 1, {"unit_code": "PCS", "name": STANDARD_UNITS["PCS"]})]
        files["units"] = {"origin": "legacy_pcs_default"}
        fingerprint.update(b"virtual:units:legacy_pcs_default\n")
    return Snapshot(rows, files, fingerprint.hexdigest())
