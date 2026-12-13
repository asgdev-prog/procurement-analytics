import base64
import csv
import io
import json
import re
import zlib
from itertools import combinations
from pathlib import Path

BI = Path(__file__).resolve().parents[1] / "bi"
PROJECT = BI / "project"
MODEL = PROJECT / "Procurement.SemanticModel" / "definition"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_pbip_binds_local_model_and_portable_data():
    spec = read(BI / "model/contract.json")["tables"]
    pbir = read(PROJECT / "Procurement.Report/definition.pbir")
    assert pbir["datasetReference"] == {"byPath": {"path": "../Procurement.SemanticModel"}}
    expressions = (MODEL / "expressions.tmdl").read_text(encoding="utf-8")
    assert 'expression ExportFolder = ""' in expressions
    embedded = re.findall(r'^[\t ]+(\w+) = Text.Combine\(\{\n([\s\S]+?)^\s*\}\)', expressions, re.MULTILINE)
    assert {name for name, _ in embedded} == spec.keys()
    for name, parts in embedded:
        payload = "".join(re.findall(r'"([A-Za-z0-9+/=]+)"', parts))
        csv_data = zlib.decompress(base64.b64decode(payload, validate=True), wbits=-15).decode("utf-8")
        with io.StringIO(csv_data, newline="") as file:
            assert next(csv.reader(file)) == list(spec[name]["columns"])


def test_pbir_visuals_bind_to_known_columns_and_dax_measures():
    spec = read(BI / "model/contract.json")["tables"]
    spec.update({n: {"columns": {"class_key": "text"}} for n in ("abc_axis", "xyz_axis")})
    dax = (BI / "dax/measures.dax").read_text(encoding="utf-8")
    measures = set(re.findall(r"^-- @measure (.+?) \|", dax, re.MULTILINE))
    pages_path = PROJECT / "Procurement.Report/definition/pages"
    pages = read(pages_path / "pages.json")
    assert len(set(pages["pageOrder"])) == 6
    assert pages["activePageName"] in pages["pageOrder"]
    for page_id in pages["pageOrder"]:
        folder = pages_path / page_id
        page = read(folder / "page.json")
        assert page["width"] * 9 == page["height"] * 16
        visuals = [read(path) for path in folder.glob("visuals/*/visual.json")]
        assert any(item["visual"]["visualType"] == "pageNavigator" for item in visuals)
        assert len(visuals) >= 10
        cards = [item["position"] for item in visuals if item["visual"]["visualType"] == "card"]
        for first, second in combinations(cards, 2):
            assert (
                first["x"] + first["width"] <= second["x"]
                or second["x"] + second["width"] <= first["x"]
                or first["y"] + first["height"] <= second["y"]
                or second["y"] + second["height"] <= first["y"]
            ), f"Overlapping cards on {page['displayName']}"
        for item in visuals:
            layout = item["position"]
            assert 0 <= layout["x"] < layout["x"] + layout["width"] <= page["width"]
            assert 0 <= layout["y"] < layout["y"] + layout["height"] <= page["height"]
            query = item["visual"].get("query", {}).get("queryState", {})
            projections = [ref for role in query.values() for ref in role["projections"]]
            assert len(projections) == len({ref["nativeQueryRef"] for ref in projections})
            for reference in projections:
                [kind] = reference["field"]
                field = reference["field"][kind]
                table = field["Expression"]["SourceRef"]["Entity"]
                if kind == "Measure":
                    assert table == "_Measures"
                    assert field["Property"] in measures
                else:
                    assert field["Property"] in spec[table]["columns"]
