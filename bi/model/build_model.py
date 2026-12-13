"""Build a documented PBIP TMDL model and embed a verified CSV snapshot."""

import argparse
import base64
import csv
import hashlib
import json
import re
import textwrap
import uuid
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
BI = HERE.parent
PROJECT = BI / "project"
MODEL = PROJECT / "Procurement.SemanticModel"
CONTRACT = HERE / "contract.json"
MEASURES = "_Measures"
TYPES = {"whole": "int64", "number": "double", "date": "dateTime", "datetime": "dateTime",
         "logical": "boolean", "text": "string"}


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8", newline="\n")


def write_json(path: Path, data: dict) -> None:
    write(path, json.dumps(data, ensure_ascii=False, indent=2))


def read_measures() -> list[tuple[str, str, str, bool, str]]:
    text = (BI / "dax/measures.dax").read_text(encoding="utf-8").strip()
    parts = re.split(r"^-- @measure ", text, flags=re.MULTILINE)[1:]
    measures = []
    for part in parts:
        header, _, dax = part.partition("\n")
        name, folder, pattern, *options = [value.strip() for value in header.split("|")]
        measures.append((name, folder, pattern, "hidden" in options, dax.strip()))
    if len({item[0] for item in measures}) != len(measures):
        raise ValueError("Measure names must be unique")
    return measures


def table_tmdl(name: str, table: dict, sort_columns: dict) -> str:
    lines = [f"table {name}"]
    if name == "dim_calendar":
        lines.append("\tdataCategory: Time")
    for field, kind in table["columns"].items():
        lines.extend(("", f"\tcolumn {field}", f"\t\tdataType: {TYPES[kind]}",
                      f"\t\tsourceColumn: {field}", "\t\tsummarizeBy: none"))
        if table["key"] == [field]:
            lines.append("\t\tisKey")
        if kind in {"date", "datetime"}:
            lines.append("\t\tformatString: " + ("MMM yyyy" if field == "month_start" else "dd.MM.yyyy" if kind == "date" else "dd.MM.yyyy HH:mm"))
        if field.endswith(("_ticks", "_milli", "_key")) and field != "date_key":
            lines.append("\t\tisHidden")
        if sort := sort_columns.get(f"{name}.{field}"):
            lines.append(f"\t\tsortByColumn: {sort}")
    types = ", ".join(f'{{"{field}", "{kind}"}}' for field, kind in table["columns"].items())
    lines.extend(("", f"\tpartition {name} = m", "\t\tmode: import",
                  f'\t\tsource = LoadCsv("{name}", {{{types}}})',
                  "", "\tannotation PBI_ResultType = Table"))
    return "\n".join(lines)


def measures_tmdl() -> str:
    lines = [f"table {MEASURES}"]
    for name, folder, pattern, hidden, expression in read_measures():
        lines.extend(("", f"\tmeasure '{name.replace(chr(39), chr(39) * 2)}' =",
                      textwrap.indent(expression, "\t\t\t")))
        if pattern:
            lines.append(f"\t\tformatString: {pattern}")
        lines.append(f"\t\tdisplayFolder: {folder}")
        if hidden:
            lines.append("\t\tisHidden")
    lines.extend(("", "\tcolumn measure_host", "\t\tdataType: int64", "\t\tisHidden",
                  "\t\tsummarizeBy: none", "\t\tsourceColumn: measure_host",
                  "", f"\tpartition {MEASURES} = m", "\t\tmode: import",
                  '\t\tsource = #table(type table [measure_host = Int64.Type], {{0}})',
                  "", "\tannotation PBI_ResultType = Table"))
    return "\n".join(lines)


def embedded_csv(source: Path, tables: dict) -> str:
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if manifest["format_version"] != 2 or set(manifest["rows"]) != set(tables):
        raise ValueError("Expected the procurement BI export v2 contract")
    entries = []
    for name, table in tables.items():
        path = source / f"{name}.csv"
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["file_sha256"][path.name]:
            raise ValueError(f"{path.name} differs from its manifest checksum")
        with path.open(encoding="utf-8", newline="") as file:
            csv_reader = csv.reader(file)
            if next(csv_reader) != list(table["columns"]):
                raise ValueError(f"{path.name} has an unexpected header")
            if sum(1 for _ in csv_reader) != manifest["rows"][name]:
                raise ValueError(f"{path.name} has an unexpected record count")
        compressor = zlib.compressobj(level=9, wbits=-15)
        encoded = base64.b64encode(compressor.compress(data) + compressor.flush()).decode("ascii")
        parts = ",\n".join(f'\t\t\t"{piece}"' for piece in textwrap.wrap(encoded, 4000))
        entries.append(f"\t\t{name} = Text.Combine({{\n{parts}\n\t\t}})")
    return "\t[\n" + ",\n".join(entries) + "\n\t]"


def build(source: Path, model: Path = MODEL, on_time_target: float = 0.95) -> None:
    if not 0 < on_time_target <= 1:
        raise ValueError("on_time_target must be in (0, 1]")
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    tables = contract["tables"]
    export_source = textwrap.indent(embedded_csv(source, tables), '\t')
    definition = model / "definition"
    names = [*tables, 'abc_axis', 'xyz_axis', 'bi_settings', MEASURES]
    write_json(model / "definition.pbism", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/item/semanticModel/definitionProperties/1.0.0/schema.json",
        "version": "4.0", "settings": {},
    })
    write_json(model / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": "Procurement"},
        "config": {"version": "2.0", "logicalId": str(uuid.uuid5(uuid.NAMESPACE_URL, "procurement/semantic-model"))},
    })
    write(definition / "database.tmdl", "database\n\tcompatibilityLevel: 1600")
    order = json.dumps(["ExportFolder", "EmbeddedCsv", "LoadCsv", *names])
    write(definition / "model.tmdl", "model Model\n\tculture: ru-RU\n\tdefaultPowerBIDataSourceVersion: powerBI_V3"
          "\n\tsourceQueryCulture: en-US\n\n\tannotation __PBI_TimeIntelligenceEnabled = 0"
          f"\n\tannotation PBI_QueryOrder = {order}\n\n" + "\n".join(f"ref table {name}" for name in names))
    relationships = []
    for child, parent, *active in contract["relationships"]:
        name = uuid.uuid5(uuid.NAMESPACE_URL, child + "/" + parent)
        lines = [f"relationship {name}", f"\tfromColumn: {child}", f"\ttoColumn: {parent}",
                 "\tfromCardinality: many", "\ttoCardinality: one", "\tcrossFilteringBehavior: oneDirection"]
        if active == [False]:
            lines.append("\tisActive: false")
        relationships.append("\n".join(lines))
    write(definition / "relationships.tmdl", "\n\n".join(relationships))

    query = textwrap.indent((BI / "power_query/LoadCsv.m").read_text(encoding="utf-8").rstrip(), "\t\t")
    write(definition / "expressions.tmdl",
          'expression ExportFolder = "" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=false]\n'
          "\tannotation PBI_ResultType = Text\n\n"
          f"expression EmbeddedCsv =\n{export_source}\n\tannotation PBI_ResultType = Record\n\n"
          f"expression LoadCsv =\n{query}\n\tannotation PBI_ResultType = Function")
    for name, table in tables.items():
        write(definition / "tables" / f"{name}.tmdl", table_tmdl(name, table, contract["sort"]))
    write(definition / "tables" / f"{MEASURES}.tmdl", measures_tmdl())
    for name, column, tmdl_type, m_type, values in (
        ("abc_axis", "class_key", "string", "text", '{"A"}, {"B"}, {"C"}'),
        ("xyz_axis", "class_key", "string", "text", '{"X"}, {"Y"}, {"Z"}'),
        ("bi_settings", "on_time_target", "double", "number", f'{{{on_time_target}}}'),
    ):
        write(definition / "tables" / f"{name}.tmdl",
              f"table {name}\n\tcolumn {column}\n\t\tdataType: {tmdl_type}\n\t\tsourceColumn: {column}"
              f"\n\t\tsummarizeBy: none\n\n\tpartition {name} = m\n\t\tmode: import"
              f"\n\t\tsource = #table(type table [{column} = {m_type}], {{{values}}})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True, help="directory with BI export v2")
    parser.add_argument("--model", type=Path, default=MODEL, help="semantic model directory")
    parser.add_argument("--on-time-target", type=float, default=0.95)
    args = parser.parse_args()
    build(args.data, args.model, args.on_time_target)
