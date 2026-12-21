"""lynx: dai fogli di lavoro ai dati di ResearchSpace.

Uso quotidiano:

    lynx aggiorna                   rifà tutto quello che è cambiato (dataset, Matrix, documentazione,
                                    riconciliazione, controllo SHACL)
    lynx stato                      cosa è aggiornato e cosa no, avvisi sui dati
    lynx pubblica                   i file da caricare in ResearchSpace, con le istruzioni (LEGGIMI.txt)

Opzioni: lynx aggiorna <dataset> (solo quelli), --tutto (anche se non è cambiato niente), --offline.

Comandi avanzati (per chi sviluppa la pipeline):

    lynx run person                 run a dataset end to end (config/datasets/person.yaml)
    lynx run --all                  every dataset of config/lynx.yaml, in order
    lynx list                       datasets, sources, steps and mappings
    lynx registries [--move]        where the registries are (person ids, authority ids, reconciliation)
    lynx reconcile [datasets]       link every person (E21) and place (E53) to Wikidata, GND, VIAF, ULAN, GeoNames
    lynx validate [datasets]        check the RDF of the latest runs with the SHACL shapes of shapes/
    lynx matrix [datasets]          Harris Matrix of every excavation from the US sequence relations
    lynx documentation <folders>    excavation photos and records -> web images, documents and RDF
    lynx gis [datasets]             shapefiles and georeferenced images -> layers of the WebGIS (after.gis)

Single stages (lynx <stage> --help for their options):

    lynx export ...                 spreadsheet / Google Sheets -> XML    (lynx.ingest)
    lynx persons reconcile ...      link extracted persons to the sheet   (lynx.persons)
    lynx persons merge ...          one persons XML from all the lists
    lynx persons enrich ...         missing data from GND / Wikidata
    lynx map ...                    XML -> RDF with a YAML mapping        (lynx.rdf)
    lynx places ...                 missing places from GeoNames          (lynx.places)
    lynx us-workbook ...            Excel of the Schede US -> US_data_<trench>.csv  (lynx.ingest)
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Callable

from lynx.paths import LEGACY_REGISTRIES_DIR, ROOT
from lynx.pipeline.project import PROJECT_FILE, REGISTRY_FILES, ConfigError, load_dataset, load_project


def _step(module: str) -> Callable[[list[str]], int]:
    """main() of a step module, imported only when the step runs."""

    def run(argv: list[str]) -> int:
        from importlib import import_module

        return import_module(module).main(argv)

    return run


STEPS: dict[str, Callable[[list[str]], int]] = {
    "export": _step("lynx.ingest.export"),
    "map": _step("lynx.rdf.mapper"),
    "places": _step("lynx.places.missing"),
    "documentation": _step("lynx.documentation"),
    "us-workbook": _step("lynx.ingest.us_workbook"),
}
PERSON_STEPS: dict[str, Callable[[list[str]], int]] = {
    "reconcile": _step("lynx.persons.reconciliation"),
    "merge": _step("lynx.persons.merge"),
    "enrich": _step("lynx.persons.enrich"),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=None,
                        help="Project file (default: config/local/lynx.yaml if it exists, else config/lynx.yaml).")
    commands = parser.add_subparsers(dest="command", metavar="command")

    from lynx.update import build_parser as update_parser

    update = commands.add_parser("aggiorna", help="Rifà tutto quello che è cambiato.",
                                 description=update_parser().description,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    for action in update_parser()._actions:
        if action.dest != "help":
            update._add_action(action)
    commands.add_parser("stato", help="Cosa è aggiornato e cosa no.")
    commands.add_parser("pubblica", help="I file da caricare in ResearchSpace, con le istruzioni.")

    run = commands.add_parser("run", help="Run datasets end to end.")
    run.add_argument("datasets", nargs="*", help="Dataset names (files in config/datasets/).")
    run.add_argument("--all", action="store_true", help="Every dataset listed in lynx.yaml, in order.")
    run.add_argument("--source", action="append", default=[],
                     help="Source to process instead of the configured ones (one dataset only): .xlsx, .csv, "
                     "Google Sheets URL or exported .xml; PATH::Sheet for one worksheet. Repeatable.")
    run.add_argument("--from-xml", action="store_true", help="Use the dataset's xml_sources (skip the export).")
    run.add_argument("--extract", action="store_true", help="Run entity extraction on the spreadsheets first.")
    run.add_argument("--offline", action="store_true", help="Person enrichment without network (registry and cache).")
    run.add_argument("--format", choices=["xml", "turtle", "trig", "nt", "nquads"], help="RDF format for this run.")
    run.add_argument("--publish", type=Path, help="Also copy the RDF to this folder (one dataset only).")
    run.add_argument("--output-dir", help="Output folder for this run (instead of output_dir in lynx.yaml).")
    run.add_argument("--dry-run", action="store_true", help="Show the steps without running them.")

    commands.add_parser("list", help="Datasets, sources, steps and mappings.")

    registries = commands.add_parser("registries", help="Where the registries are; --move copies them there.")
    registries.add_argument("--move", action="store_true",
                            help="Copy the registries from their former place (script/config) to the folder set in lynx.yaml (no overwrite).")

    from lynx.reconcile.main import build_parser as reconcile_parser
    from lynx.matrix import build_parser as matrix_parser
    from lynx.validate import build_parser as validate_parser
    from lynx.gis import build_parser as gis_parser

    for name, make in (("reconcile", reconcile_parser), ("validate", validate_parser), ("matrix", matrix_parser),
                       ("gis", gis_parser)):
        template = make()
        sub = commands.add_parser(name, help=template.description.splitlines()[0].split(": ", 1)[-1],
                                  description=template.description, formatter_class=argparse.RawDescriptionHelpFormatter)
        for action in template._actions:
            if action.dest != "help":
                sub._add_action(action)

    for name, help_text in (("export", "Spreadsheet -> XML."),
                            ("map", "XML -> RDF with a YAML mapping."),
                            ("places", "Missing places from GeoNames."),
                            ("documentation", "Excavation documentation -> images, documents, RDF."),
                            ("us-workbook", "Excel of the Schede US -> CSV per trench."),
                            ("persons", "reconcile | merge | enrich.")):
        commands.add_parser(name, help=help_text, add_help=False)
    return parser


def cli_source(value: str) -> str:
    """A --source value: paths are relative to the current folder; URLs and ::Sheet are kept."""

    location, separator, sheet = value.partition("::")
    if location.startswith(("http://", "https://")):
        return value
    return str(Path(location).expanduser().resolve()) + (separator + sheet if separator else "")


def command_run(args: argparse.Namespace) -> int:
    from lynx.pipeline.run import Options, run_datasets

    project = load_project(args.config, args.output_dir)
    if args.all and args.datasets:
        raise ConfigError("use either --all or dataset names")
    names = project.datasets if args.all else args.datasets
    if not names:
        raise ConfigError("name a dataset (lynx list) or use --all")
    if (args.source or args.publish) and len(names) != 1:
        raise ConfigError("--source and --publish work with one dataset")
    if args.extract and args.from_xml:
        raise ConfigError("--extract and --from-xml cannot be combined")
    options = Options(
        sources=[cli_source(s) for s in args.source],
        from_xml=args.from_xml, extract=args.extract, offline=args.offline, dry_run=args.dry_run,
        format=args.format or "", publish=args.publish.expanduser().resolve() if args.publish else None,
    )
    return run_datasets(project, names, options)


def command_update(args: argparse.Namespace) -> int:
    from lynx.update import run_update

    project = load_project(args.config)
    unknown = [n for n in args.datasets if n not in project.datasets]
    if unknown:
        raise ConfigError(f"dataset non in lynx.yaml: {', '.join(unknown)}; noti: {', '.join(project.datasets)}")
    return run_update(project, args.datasets, everything=args.tutto, offline=args.offline)


def command_status(args: argparse.Namespace) -> int:
    from lynx.update import run_status

    return run_status(load_project(args.config))


def command_publish(args: argparse.Namespace) -> int:
    from lynx.publish import run

    return run(load_project(args.config))


def command_list(args: argparse.Namespace) -> int:
    project = load_project(args.config)
    print(f"Output:     {project.output_dir}")
    print(f"Registries: {project.registries}")
    for name in project.datasets + sorted({p.stem for p in project.datasets_dir.glob('*.yaml')} - set(project.datasets)):
        try:
            dataset = load_dataset(project, name)
        except ConfigError as exc:
            print(f"\n{name}: CONFIGURATION ERROR: {exc}")
            continue
        order = "" if name in project.datasets else "   (not in lynx.yaml datasets: not run by --all)"
        print(f"\n{name}{order}")
        if dataset.description:
            print(f"  {dataset.description}")
        for label, values in (("sources", dataset.sources), ("xml", dataset.xml_sources)):
            for value in values:
                location = value.partition("::")[0]
                missing = "" if location.startswith("http") or any(c in location for c in "*?[") or Path(location).is_file() else "   (missing)"
                print(f"  {label:9} {value}{missing}")
        if not dataset.sources and not dataset.xml_sources:
            print("  sources   none: skipped until configured")
        steps = ["sources"]
        if dataset.entities:
            steps.append("timeline")
        if dataset.persons:
            steps.append("persons" + (f" + {'/'.join(dataset.persons.enrich)}" if dataset.persons.enrich else ""))
        steps.append("rdf")
        if dataset.places:
            steps.append("places")
        if dataset.publish:
            steps.append(f"publish -> {dataset.publish}")
        print(f"  steps     {' -> '.join(steps)}")
        print(f"  mappings  {', '.join(f'{m} ({i})' for m, i in dataset.mappings) or 'none'}")
    return 0


def command_registries(args: argparse.Namespace) -> int:
    project = load_project(args.config)
    print(f"Registries folder (lynx.yaml): {project.registries}")
    copied = []
    for role, file_name in REGISTRY_FILES.items():
        target = project.registry(role)
        legacy = LEGACY_REGISTRIES_DIR / file_name
        same = legacy.resolve() == target.resolve()
        if target.is_file():
            state = "ok"
        elif legacy.is_file() and not same:
            if args.move:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(legacy, target)
                copied.append(legacy)
                state = f"copied from {legacy}"
            else:
                state = f"still in {legacy} (lynx registries --move)"
        else:
            state = "not created yet (written on the first run)"
        print(f"  {file_name:28} {state}")
    if copied:
        print("\nNext:\n"
              f"  1. commit the registries with the data:  cd {project.registries} && git add . && git commit\n"
              f"  2. remove the old copies:  git rm {' '.join(str(p.relative_to(ROOT)) for p in copied)}")
    return 0


def command_reconcile(args: argparse.Namespace) -> int:
    from lynx.reconcile.main import run

    project = load_project(args.config)
    return run(project, args.datasets or project.datasets, offline=args.offline, no_llm=args.no_llm,
               limit=args.limit, kinds=args.kind, fmt=args.format)


def command_matrix(args: argparse.Namespace) -> int:
    from lynx.matrix import run

    project = load_project(args.config)
    return run(project, args.datasets or project.datasets, args.format)


def command_gis(args: argparse.Namespace) -> int:
    from lynx.gis import GisError, describe, describe_folder, run

    if args.mostra:
        try:
            for path in args.mostra:
                path = path.expanduser()
                print(describe_folder(path) if path.is_dir() else describe(path))
            return 0
        except (GisError, OSError) as exc:
            print(f"ERRORE: {exc}", file=sys.stderr)
            return 1

    project = load_project(args.config)
    names = args.datasets or [n for n in project.datasets
                              if (d := load_dataset(project, n)).after and d.after.gis]
    if not names:
        print("Nessun dataset con strati del WebGIS: aggiungi after: gis: in config/datasets/<dataset>.yaml "
              "(esempio commentato in stratigraphic_unit.yaml)", file=sys.stderr)
        return 1
    try:
        return run(project, names)
    except GisError as exc:
        print(f"ERRORE: {exc}", file=sys.stderr)
        return 1


def command_validate(args: argparse.Namespace) -> int:
    from lynx.validate import run

    project = load_project(args.config)
    return run(project, args.datasets or project.datasets, args.shapes.expanduser().resolve(),
               reconciliation=not args.no_reconciliation)


def _run_step(name: str, step: Callable[[list[str]], int], argv: list[str]) -> int:
    """Run a single stage; its --help and errors show `lynx <stage>` as the program name."""

    saved = sys.argv[0]
    sys.argv[0] = name
    try:
        return step(argv) or 0
    finally:
        sys.argv[0] = saved


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Single steps keep the options of the former scripts: everything after the step name is theirs.
    if argv and argv[0] in STEPS:
        return _run_step(f"lynx {argv[0]}", STEPS[argv[0]], argv[1:])
    if argv and argv[0] == "persons":
        if len(argv) < 2 or argv[1] not in PERSON_STEPS:
            print("usage: lynx persons {reconcile,merge,enrich} [options]   (lynx persons <step> --help)", file=sys.stderr)
            return 2
        return _run_step(f"lynx persons {argv[1]}", PERSON_STEPS[argv[1]], argv[2:])
    parser = build_parser()
    args = parser.parse_args(argv)
    commands = {"aggiorna": command_update, "stato": command_status, "pubblica": command_publish,
                "run": command_run, "list": command_list, "registries": command_registries,
                "reconcile": command_reconcile, "validate": command_validate,
                "matrix": command_matrix, "gis": command_gis}
    if args.command not in commands:
        parser.print_help()
        return 0 if args.command is None else 2
    try:
        return commands[args.command](args)
    except ConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def entry() -> int:
    """Console entry point: like main(), quiet when the output is cut (lynx list | head)."""

    try:
        return main()
    except BrokenPipeError:
        sys.stderr.close()
        return 0


if __name__ == "__main__":
    raise SystemExit(entry())
