"""Build the runtime, direct SQL and dependency coverage matrix from actual runs."""

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measures", type=Path, required=True)
    parser.add_argument("--smoke", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("comparisons", nargs="+", type=Path)
    args = parser.parse_args()
    dax = args.measures.read_text(encoding="utf-8")
    definitions = {}
    for block in re.split(r"^-- @measure ", dax, flags=re.MULTILINE)[1:]:
        marker, _, expression = block.partition("\n")
        name, folder, pattern, *options = [part.strip() for part in marker.split("|")]
        definitions[name] = (folder, pattern, options, expression)
    with args.smoke.open(encoding="utf-8-sig", newline="") as file:
        smoke = {row["measure"]: row["status"] for row in csv.DictReader(file)}
    if set(smoke) != set(definitions) or set(smoke.values()) != {"EXECUTED"}:
        raise ValueError("A complete successful Desktop execution log is required")
    direct = defaultdict(set)
    for path in args.comparisons:
        dataset = path.stem.removeprefix("reconciliation-")
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                if row["status"] != "PASS" or row["measure"] not in definitions:
                    raise ValueError(f"{path.name}: comparison was not successful or measure is unknown")
                direct[row["measure"]].add(f"{dataset}/{row['scenario']}")
    graph = {
        name: set(re.findall(r"\[([^\[\]]+)\]", expression)) & definitions.keys()
        for name, (_, _, _, expression) in definitions.items()
    }
    downstream = defaultdict(set)
    for name in direct:
        pending, seen = list(graph[name]), {name}
        while pending:
            target = pending.pop()
            if target not in seen:
                downstream[target].add(name)
                pending.extend(graph[target])
                seen.add(target)

    with args.output.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("measure", "kind", "folder", "runtime", "coverage", "sql_cases", "checked_dependents"))
        for name, (folder, pattern, options, _) in definitions.items():
            kind = "text_or_format" if not pattern else "helper" if "hidden" in options else "business"
            level = "SQL" if direct[name] else "dependency" if downstream[name] else "execution"
            writer.writerow((name, kind, folder, smoke[name], level,
                             " | ".join(sorted(direct[name])), " | ".join(sorted(downstream[name]))))
    print(f"{len(definitions)} executed measures; {sum(bool(v) for v in direct.values())} direct SQL measures.")


if __name__ == "__main__":
    main()
