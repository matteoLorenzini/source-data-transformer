"""``lynx validate``: check the RDF of the latest runs with the SHACL shapes of shapes/.

All the RDF of the latest run of the datasets (and the latest reconciliation.rdf) is validated
together, so links between datasets are checked too (an artwork author is the E21 of the person
dataset). Every shape file of shapes/ is used: the shapes select their own targets.

Output: <output_dir>/validate/<date_time>/ (and validate/latest) with

- validation.csv: one row per result (severity, message, record, its label, dataset, path, value);
- report.md: counts by severity and message, with examples.

Exit code 1 when there is at least one sh:Violation, so a script can stop before publishing.
Needs pyshacl (uv add pyshacl).
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from datetime import datetime
from pathlib import Path

from lynx.paths import ROOT

SHAPES_DIR = ROOT / "shapes"
SEVERITY = {"Violation": "errore", "Warning": "avviso", "Info": "info"}
FIELDS = ("severity", "message", "focus", "label", "datasets", "path", "value")
EXAMPLES = 5


def best_message(messages: list) -> str:
    """The Italian message if there is one, else the first one."""

    italian = [m for m in messages if getattr(m, "language", None) == "it"]
    return str((italian or messages or [""])[0])


def results(report_graph, labels) -> list[dict[str, str]]:
    from rdflib import URIRef
    from rdflib.namespace import RDF, SH

    rows = []
    for result in report_graph.subjects(RDF.type, SH.ValidationResult):
        focus = report_graph.value(result, SH.focusNode)
        severity = str(report_graph.value(result, SH.resultSeverity) or "").rsplit("#", 1)[-1]
        path = report_graph.value(result, SH.resultPath)
        value = report_graph.value(result, SH.value)
        rows.append({
            "severity": SEVERITY.get(severity, severity),
            "message": best_message(list(report_graph.objects(result, SH.resultMessage))) or str(
                report_graph.value(result, SH.sourceConstraintComponent) or "").rsplit("#", 1)[-1],
            "focus": str(focus or ""),
            "label": labels(focus),
            "datasets": "",
            "path": str(path) if isinstance(path, URIRef) else "",      # sequence paths are blank nodes
            "value": str(value or ""),
        })
    # one row per problem: a value can break several constraints of the same property shape
    # (e.g. sh:datatype and sh:minExclusive) and give the same message twice
    rows = list({(r["severity"], r["message"], r["focus"], r["value"]): r for r in rows}.values())
    order = {"errore": 0, "avviso": 1, "info": 2}
    rows.sort(key=lambda r: (order.get(r["severity"], 3), r["message"], r["focus"]))
    return rows


def run(project, datasets: list[str], shapes_dir: Path = SHAPES_DIR, reconciliation: bool = True) -> int:
    try:
        from pyshacl import validate
    except ImportError:
        print("pyshacl is not installed: uv add pyshacl")
        return 2
    from rdflib import Graph, URIRef
    from rdflib.namespace import RDF, RDFS, SKOS

    from lynx.reconcile.collect import latest_run, load, rdf_files

    files = rdf_files(project.output_dir, datasets)
    if reconciliation:
        run_dir = latest_run(project.output_dir / "reconcile")
        if run_dir is not None:
            files += [("reconcile", p) for p in sorted(run_dir.glob("reconciliation.*"))]
    if not files:
        print("No RDF found: run the datasets first (lynx run --all).")
        return 2
    shape_files = sorted(shapes_dir.glob("*.ttl"))
    if not shape_files:
        print(f"No shapes in {shapes_dir}")
        return 2

    data = Graph()
    found_in: dict[str, set[str]] = {}
    skipped = []
    for dataset, path in files:
        try:
            graph = load(path)
        except Exception as exc:                     # report it, validate the rest
            skipped.append(f"{path}: {exc}")
            print(f"Skipped {path}: {exc}")
            continue
        for subject in set(graph.subjects(RDF.type, None)):
            found_in.setdefault(str(subject), set()).add(dataset)
        data += graph
    shapes = Graph()
    for path in shape_files:
        shapes.parse(path, format="turtle")
    print(f"Validating {len(data)} triples of {len({d for d, _ in files})} datasets with {len(shape_files)} shape files...")
    conforms, report_graph, _ = validate(data, shacl_graph=shapes, inference="none",
                                          allow_warnings=True, abort_on_first=False)

    def label(node) -> str:
        if node is None:
            return ""
        for predicate in (RDFS.label, SKOS.prefLabel):
            value = data.value(node, predicate)
            if value is not None:
                return str(value)
        return ""

    rows = results(report_graph, label)
    for row in rows:
        row["datasets"] = " ".join(sorted(found_in.get(row["focus"], ())))

    out = project.output_dir / "validate" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    with (out / "validation.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    latest = out.parent / "latest"
    if latest.is_symlink() or latest.exists():
        latest.unlink()
    try:
        latest.symlink_to(out.name, target_is_directory=True)
    except OSError:
        latest.with_suffix(".txt").write_text(out.name + "\n", encoding="utf-8")

    by_severity = Counter(r["severity"] for r in rows)
    by_message = Counter((r["severity"], r["message"]) for r in rows)
    lines = [f"# lynx validate {out.name}", "",
             f"Datasets: {', '.join(sorted({d for d, _ in files}))}",
             f"Shapes: {', '.join(p.name for p in shape_files)}", ""]
    if skipped:
        lines += ["Files not readable as RDF (not validated):"] + [f"- {s}" for s in skipped] + [""]
    lines += [
             f"Errori: {by_severity['errore']}  Avvisi: {by_severity['avviso']}  Info: {by_severity['info']}", ""]
    for (severity, message), count in sorted(by_message.items(), key=lambda i: (list(SEVERITY.values()).index(i[0][0])
                                                                               if i[0][0] in SEVERITY.values() else 9, -i[1])):
        lines.append(f"## [{severity}] {message} ({count})")
        for row in [r for r in rows if r["message"] == message and r["severity"] == severity][:EXAMPLES]:
            detail = f" → {row['value']}" if row["value"] and row["value"] != row["focus"] else ""
            lines.append(f"- {row['label'] or row['focus']} ({row['datasets'] or '?'}) {row['focus']}{detail}")
        lines.append("")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:next((i for i, l in enumerate(lines) if l.startswith("## ")), len(lines))]))
    print(f"Report: {out / 'report.md'}")
    return 1 if by_severity["errore"] else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx validate", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="*", help="Datasets to validate (default: every dataset of lynx.yaml).")
    parser.add_argument("--shapes", type=Path, default=SHAPES_DIR, help="Folder of the SHACL shapes (default shapes/).")
    parser.add_argument("--no-reconciliation", action="store_true", help="Leave out the latest reconciliation.rdf.")
    return parser
