"""``lynx aggiorna`` and ``lynx stato``: run what changed, with everything that follows from it.

    lynx aggiorna                 every dataset whose sources, configuration or mappings changed
    lynx aggiorna person          only these datasets (if changed)
    lynx aggiorna --tutto         everything, changed or not
    lynx stato                    what is up to date and what is not

For each dataset of lynx.yaml, in its order, `aggiorna`:

1. converts the Excel of the Schede US into the CSV of the dataset when it changed (``workbook:``);
2. runs the dataset (export, persons, RDF, places: as ``lynx run``) when its inputs changed: its
   sources, stylesheet, mappings and configuration, and the datasets it uses (places for the person
   timeline, person for the artwork authors): a change upstream re-runs what depends on it;
3. runs the steps after the RDF of the dataset (``after:``): the Harris Matrix, the excavation
   documentation (also when only its folders changed), the layers of the WebGIS (when their files changed);

then, if anything ran, the reconciliation (``lynx reconcile``) and the SHACL check (``lynx validate``),
and prints what changed. Next: ``lynx pubblica``.

What ran is kept in <output_dir>/.lynx-stato.json (fingerprints of the inputs).
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
from datetime import datetime
from pathlib import Path

STATE_FILE = ".lynx-stato.json"


# --- inputs and fingerprints ------------------------------------------------------------------------

def _files(spec: str) -> list[Path]:
    location = spec.partition("::")[0]
    if location.startswith(("http://", "https://")):
        return []
    return [Path(p) for p in sorted(glob.glob(location))]


def file_hash(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def folder_listing(folders: list[Path]) -> str:
    """Fingerprint of folders by their files (path and size): photos are many and large."""

    digest = hashlib.sha1()
    for folder in folders:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else []:
            digest.update(f"{path.relative_to(folder)}\t{path.stat().st_size}\n".encode())
    return digest.hexdigest()


def inputs(project, dataset) -> tuple[dict[str, str], list[str], list[str]]:
    """(file -> hash, datasets whose runs it uses, remote sources) of a dataset."""

    from lynx.paths import MAPPINGS_DIR
    from lynx.pipeline.project import DatasetFile, load_dataset

    files: list[Path] = [dataset.file]
    remote: list[str] = []
    uses: list[str] = []
    for spec in dataset.sources + dataset.xml_sources:
        found = _files(spec)
        if spec.partition("::")[0].startswith(("http://", "https://")):
            remote.append(spec)
        files += found
    if dataset.stylesheet:
        files.append(dataset.stylesheet)
    files += [MAPPINGS_DIR / mapping for mapping, _ in dataset.mappings]
    if dataset.workbook:
        files.append(dataset.workbook)
    if dataset.entities and dataset.entities.place_uris:
        uses.append("places")
    if dataset.person_links:
        uses.append("person")
    other = []
    if dataset.persons:
        for item in dataset.persons.lists:
            if isinstance(item, DatasetFile):
                other.append(item.dataset)
            else:
                files += _files(str(item))
    if dataset.places:
        for names in dataset.places.names:
            if names.dataset:
                other.append(names.dataset)
            elif names.path and not str(names.path).startswith(str(project.output_dir)):
                files += _files(str(names.path))
    for name in other:                    # their sources are read by this dataset's export
        if name != dataset.name:
            try:
                files += [f for s in load_dataset(project, name).sources for f in _files(s)]
            except Exception:
                pass
    hashes = {str(f): file_hash(f) for f in files if f.is_file()}
    return hashes, [u for u in uses if u in project.datasets and u != dataset.name], remote


def gis_listing(gis) -> str:
    """What the GIS layers depend on: settings and the files (with .dbf, .cpg, .prj, world files)."""

    parts = [gis.site, gis.crs, gis.proj4 or ""]
    for layer in gis.layers:
        parts.append(f"{layer.name}|{layer.file}|{layer.layer}|{layer.kind}|{layer.field}|{layer.prefix}|{layer.visible}")
        if layer.file.is_file():
            for sidecar in sorted(layer.file.parent.glob(layer.file.stem + ".*")):
                parts.append(f"{sidecar.name}:{file_hash(sidecar)}")
        else:
            parts.append(f"{layer.file}: mancante")
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()


def fingerprint(hashes: dict[str, str], upstream: list[str]) -> str:
    digest = hashlib.sha1()
    for key in sorted(hashes):
        digest.update(f"{key}\t{hashes[key]}\n".encode())
    for value in upstream:
        digest.update(f"<{value}>\n".encode())
    return digest.hexdigest()


class State:
    def __init__(self, project):
        self.path = project.output_dir / STATE_FILE
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("datasets", {})

    def get(self, name: str) -> dict:
        return self.data["datasets"].get(name, {})

    def set(self, name: str, **values) -> None:
        entry = self.data["datasets"].setdefault(name, {})
        entry.update(values, when=datetime.now().strftime("%Y-%m-%d %H:%M"))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")


def plan(project, names: list[str], state: State) -> list[dict]:
    """What each dataset needs: its fingerprint, why it must run (or not)."""

    from lynx.pipeline.project import load_dataset

    prints: dict[str, str] = {}
    steps = []
    for name in project.datasets:
        dataset = load_dataset(project, name)
        hashes, uses, remote = inputs(project, dataset)
        known = state.get(name)
        upstream = [prints.get(u, "") for u in uses]
        value = fingerprint(hashes, upstream)
        prints[name] = value
        if name not in names:
            continue
        reasons = []
        if not dataset.sources and not dataset.xml_sources:
            reasons = []
        elif not known.get("fingerprint"):
            reasons.append("mai eseguito")
        elif known.get("fingerprint") != value:
            old = known.get("files", {})
            changed = [Path(f).name for f in hashes if old.get(f) != hashes[f]]
            gone = [Path(f).name for f in old if f not in hashes]
            moved = [u for u, p in zip(uses, upstream) if known.get("upstream", {}).get(u) != p]
            if changed:
                reasons.append("cambiati: " + ", ".join(sorted(changed)[:6]) + (" ..." if len(changed) > 6 else ""))
            if gone:
                reasons.append("tolti: " + ", ".join(sorted(gone)[:6]))
            if moved:
                reasons.append("aggiornati prima: " + ", ".join(moved))
            if not reasons:
                reasons.append("configurazione cambiata")
        if remote:
            reasons.append("sorgente online (sempre)")
        documentation = None
        if dataset.after and dataset.after.documentation and dataset.after.documentation.folders:
            listing = folder_listing(dataset.after.documentation.folders)
            documentation = (listing, listing != known.get("documentation"))
        gis = None
        if dataset.after and dataset.after.gis:
            listing = gis_listing(dataset.after.gis)
            gis = (listing, listing != known.get("gis"))
        steps.append({"name": name, "dataset": dataset, "fingerprint": value, "files": hashes,
                      "upstream": dict(zip(uses, upstream)), "reasons": reasons, "documentation": documentation,
                      "gis": gis,
                      "skip": not dataset.sources and not dataset.xml_sources})
    return steps


# --- aggiorna -----------------------------------------------------------------------------------------

def _section(title: str) -> None:
    print(f"\n=== {title}", flush=True)


def run_update(project, names: list[str], everything: bool = False, offline: bool = False) -> int:
    from lynx.pipeline.run import Options, run_datasets

    state = State(project)
    summary: list[str] = []
    ran: list[str] = []
    failed = False
    for step in plan(project, names or project.datasets, state):
        name, dataset = step["name"], step["dataset"]
        if step["skip"]:
            summary.append(f"- {name}: nessuna sorgente configurata, saltato")
            continue

        # 1. the Excel of the Schede US -> CSV
        if dataset.workbook:
            if not dataset.workbook.is_file():
                summary.append(f"- {name}: Excel non trovato ({dataset.workbook}): uso i CSV presenti")
            elif everything or state.get(name).get("workbook") != file_hash(dataset.workbook):
                from lynx.ingest.us_workbook import convert

                out = Path(dataset.sources[0].partition("::")[0]).parent
                _section(f"{name}: {dataset.workbook.name} -> CSV")
                for file, rows, new in convert(dataset.workbook, out):
                    print(f"   {file}: {rows} US ({new} nuovi Unique_ID)")
                state.set(name, workbook=file_hash(dataset.workbook))
                state.save()
                step = next(s for s in plan(project, [name], state))      # the CSV changed: new inputs

        changed = everything or bool(step["reasons"])
        if changed:
            _section(f"{name}: " + ("; ".join(step["reasons"]) or "tutto"))
            if run_datasets(project, [name], Options(offline=offline)) != 0:
                summary.append(f"- {name}: ERRORE (vedi sopra); i dataset successivi non sono stati aggiornati")
                failed = True
                break
            ran.append(name)
            state.set(name, fingerprint=step["fingerprint"], files=step["files"], upstream=step["upstream"])
            state.save()
            summary.append(f"- {name}: aggiornato ({'; '.join(step['reasons']) or 'tutto'})"
                           + _warnings(project, name))
            if dataset.after and dataset.after.matrix:
                from lynx.matrix import run as matrix_run

                _section(f"{name}: Matrix")
                matrix_run(project, [name])
                summary.append(f"  - Matrix rifatto")
        else:
            summary.append(f"- {name}: invariato")

        documentation = step["documentation"]
        if documentation and (changed or documentation[1]):
            from lynx.documentation import run as documentation_run

            doc = dataset.after.documentation
            _section(f"{name}: documentazione di scavo")
            us_csv = str(Path(dataset.sources[0].partition("::")[0]).parent / "US_data_*.csv") if dataset.sources else ""
            if documentation_run(project, doc.folders, None, doc.site, us_csv, doc.max_size) == 0:
                state.set(name, documentation=documentation[0])
                state.save()
                summary.append("  - documentazione rifatta: copia le immagini nuove sul server (lynx pubblica)")
                ran.append(f"{name}:documentazione")

        gis = step["gis"]
        if gis and not failed and (everything or gis[1]):
            from lynx.gis import GisError, run as gis_run

            _section(f"{name}: strati del WebGIS")
            try:
                gis_run(project, [name])
                state.set(name, gis=gis[0])
                state.save()
                summary.append("  - strati del WebGIS rifatti: copiali sul server (lynx pubblica)")
                ran.append(f"{name}:gis")
            except GisError as exc:
                summary.append(f"  - strati del WebGIS NON rifatti: {exc}")

    if ran and not failed:
        from lynx.reconcile.main import run as reconcile_run
        from lynx.validate import run as validate_run

        _section("riconciliazione (Wikidata, GND, GeoNames ...)")
        try:
            reconcile_run(project, project.datasets, offline=offline)
        except Exception as exc:                      # offline, service down: the rest is still valid
            summary.append(f"- riconciliazione non eseguita: {exc}")
        _section("controllo SHACL")
        try:
            validate_run(project, project.datasets)
        except Exception as exc:
            summary.append(f"- controllo SHACL non eseguito: {exc}")

    _section("riepilogo")
    print("\n".join(summary))
    if ran and not failed:
        print("\nProssimo passo: uv run lynx pubblica  (prepara i file da caricare in ResearchSpace)")
    elif not ran and not failed:
        print("\nTutto è già aggiornato (--tutto per rifare comunque).")
    return 1 if failed else 0


def _warnings(project, name: str) -> str:
    from lynx.reconcile.collect import latest_run

    run = latest_run(project.output_dir / name)
    report = run / "report.md" if run else None
    if not report or not report.is_file():
        return ""
    lines = report.read_text(encoding="utf-8").splitlines()
    if "## Warnings" not in lines:
        return ""
    count = sum(1 for line in lines[lines.index("## Warnings") + 1:] if line.startswith("- "))
    return f"; {count} avvisi nei dati: {report}" if count else ""


# --- stato --------------------------------------------------------------------------------------------

def run_status(project) -> int:
    state = State(project)
    print(f"Configurazione: {project.file}\nDati: {project.variables.get('lynx_dataset', '-')}\n"
          f"Risultati: {project.output_dir}\n")
    for step in plan(project, project.datasets, state):
        name, known = step["name"], state.get(step["name"])
        if step["skip"]:
            line = "nessuna sorgente configurata"
        elif step["reasons"]:
            line = "DA AGGIORNARE: " + "; ".join(step["reasons"])
        else:
            line = f"aggiornato ({known.get('when', '')})"
        dataset = step["dataset"]
        if dataset.workbook and dataset.workbook.is_file() and known.get("workbook") != file_hash(dataset.workbook):
            line = "DA AGGIORNARE: Excel cambiato" if not step["reasons"] else line
        print(f"{name:20} {line}" + _warnings(project, name))
        documentation = step["documentation"]
        if documentation:
            print(f"{'':20} documentazione: {'DA AGGIORNARE' if documentation[1] else 'aggiornata'}")
        elif dataset.after and dataset.after.documentation:
            print(f"{'':20} documentazione: cartelle non indicate in {dataset.file.name} (after.documentation.folders)")
        if step["gis"]:
            print(f"{'':20} strati del WebGIS: {'DA AGGIORNARE' if step['gis'][1] else 'aggiornati'}")
    print("\nlynx aggiorna   rifà quello che è da aggiornare")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx aggiorna", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="*", help="Only these datasets (default: all of lynx.yaml).")
    parser.add_argument("--tutto", action="store_true", help="Run everything, changed or not.")
    parser.add_argument("--offline", action="store_true", help="No web services (GND, Wikidata, GeoNames online).")
    return parser
