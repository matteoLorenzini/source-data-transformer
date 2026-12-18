"""``lynx pubblica``: everything to load into ResearchSpace, in one folder, with the instructions.

    lynx pubblica

Writes <output_dir>/pubblica/ (emptied first):

- the RDF files of the latest run of every dataset, of the Matrix, of the excavation documentation and of
  the reconciliation, with stable names (a8_a2_SAS1.rdf, e21_persons.rdf, matrix.rdf ...);
- 1-svuota.rq: removes from ResearchSpace what a previous upload of these files put there (the graphs
  file://<name>.rdf-<date> made by the upload page, and the graphs of Matrix and documentation);
- 3-dopo-il-caricamento.rq: the sets of the knowledge maps (config/sparql/knowledge-sets.rq);
- LEGGIMI.txt: the steps, and the commands to copy new images, documents and WebGIS layers to the server.

Nothing is sent to ResearchSpace: the upload stays by hand.
"""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

from lynx.paths import CONFIG_DIR

KNOWLEDGE_SETS = CONFIG_DIR / "sparql" / "knowledge-sets.rq"
EXTRA = (("matrix", "matrix.rdf"), ("documentation", "documentazione.rdf"), ("reconcile", "reconciliation.rdf"))
NAMED_GRAPHS = ("http://www.lynx.com/graph/matrix", "http://www.lynx.com/graph/documentation")


def collect(project) -> list[tuple[str, Path, str]]:
    """(what, file, name in pubblica/) of everything to load."""

    from lynx.reconcile.collect import latest_run, rdf_files

    chosen: list[tuple[str, Path, str]] = []
    names: set[str] = set()
    for dataset, path in rdf_files(project.output_dir, project.datasets):
        name = path.name
        if name in names:                                  # same mapping name in two datasets or units
            name = f"{dataset}_{path.parent.name}_{path.name}"
        names.add(name)
        chosen.append((dataset, path, name))
    for folder, file in EXTRA:
        run = latest_run(project.output_dir / folder)
        if run and (run / file).is_file():
            chosen.append((folder, run / file, file))
    return chosen


def clear_query(files: list[str]) -> str:
    alternatives = "|".join(re.escape(name).replace("\\", "\\\\") for name in files)
    drops = "".join(f"DROP SILENT GRAPH <{graph}> ;\n" for graph in NAMED_GRAPHS)
    return (
        "# Toglie da ResearchSpace i dati di un caricamento precedente di questi file:\n"
        "# i grafi file://<nome>.rdf-<data> creati dalla pagina di caricamento, e i grafi di Matrix e documentazione.\n"
        "# Eseguire nell'editor SPARQL PRIMA di caricare i file.\n\n"
        f"{drops}\n"
        "DELETE { GRAPH ?g { ?s ?p ?o } }\n"
        "WHERE {\n"
        "  GRAPH ?g { ?s ?p ?o }\n"
        f'  FILTER(REGEX(STR(?g), "^file://({alternatives})-"))\n'
        "}\n"
    )


def instructions(project, files: list[tuple[str, Path, str]], out: Path) -> str:
    from lynx.reconcile.collect import latest_run

    lines = ["PUBBLICARE IN RESEARCHSPACE", "",
             f"Cartella: {out}", "",
             "1. Editor SPARQL di ResearchSpace: esegui 1-svuota.rq (toglie i dati caricati la volta precedente).",
             "2. Carica tutti i file .rdf di questa cartella dalla pagina di caricamento dei dati:"]
    lines += [f"     {name:40} ({what})" for what, _, name in files]
    lines += ["3. Editor SPARQL: esegui 3-dopo-il-caricamento.rq (set delle mappe della conoscenza).", ""]
    documentation = latest_run(project.output_dir / "documentation")
    server = project.server
    if documentation and (documentation / "immagini").is_dir():
        ssh = server.get("ssh", "<utente>@<server>")
        lines += ["4. Immagini e documenti dello scavo (solo se la documentazione è cambiata):",
                  f"     rsync -av --progress {documentation}/immagini/ {ssh}:{server.get('images', '<cartella delle immagini>')}",
                  f"     rsync -av --progress --mkpath {documentation}/documenti/ {ssh}:{server.get('documents', '<cartella dei documenti>')}",
                  ""]
    gis_root = project.output_dir / "gis"
    sites = sorted(p for p in gis_root.glob("*") if (p / "layers.json").is_file()) if gis_root.is_dir() else []
    if sites:
        ssh = server.get("ssh", "<utente>@<server>")
        target = server.get("gis", "/opt/researchspace/researchspace/runtime-data/assets/gis/").rstrip("/")
        lines += [f"{5 if documentation and (documentation / 'immagini').is_dir() else 4}. "
                  "Strati del WebGIS (solo se sono cambiati: lynx stato):"]
        lines += [f"     rsync -av --progress --delete --mkpath {site}/ {ssh}:{target}/{site.name}/" for site in sites]
        lines += ["   (sul server: chown -R 100:0 della cartella, come per le immagini, se ResearchSpace non la legge)", ""]
    lines += ["Se un campo (field) o un template sembra vecchio: svuota la cache di ResearchSpace",
              "(System settings > Caches) e ricarica la pagina con Ctrl+Shift+R."]
    return "\n".join(lines) + "\n"


def run(project) -> int:
    files = collect(project)
    if not files:
        print("Niente da pubblicare: prima uv run lynx aggiorna")
        return 1
    out = project.output_dir / "pubblica"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for _, path, name in files:
        shutil.copy2(path, out / name)
    (out / "1-svuota.rq").write_text(clear_query([name for _, _, name in files]), encoding="utf-8")
    if KNOWLEDGE_SETS.is_file():
        shutil.copy2(KNOWLEDGE_SETS, out / "3-dopo-il-caricamento.rq")
    text = instructions(project, files, out)
    (out / "LEGGIMI.txt").write_text(text, encoding="utf-8")
    print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog="lynx pubblica", description=__doc__,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
