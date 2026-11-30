"""lynx: one command for the whole data workflow.

    lynx run person                 run a dataset end to end (config/datasets/person.yaml)
    lynx run --all                  every dataset of config/lynx.yaml, in order
    lynx list                       datasets, sources, steps and mappings
    lynx registries [--move]        where the registries are (person ids, authority ids, reconciliation)

Single steps, with the options of the former scripts (lynx <step> --help):

    lynx export ...                 spreadsheet / Google Sheets -> XML    (download_drive_excel.py)
    lynx persons reconcile ...      link extracted persons to the sheet   (reconcile_persons.py)
    lynx persons merge ...          one persons XML from all the lists    (merge_persons.py)
    lynx persons enrich ...         missing data from GND / Wikidata      (enrich_persons.py)
    lynx map ...                    XML -> RDF with a YAML mapping        (xml_to_rdf.py)
    lynx places ...                 missing places from GeoNames          (add_missing_places.py)
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Callable

from .project import CONFIG_DIR, PROJECT_FILE, REGISTRY_FILES, SCRIPT_DIR, ConfigError, load_dataset, load_project


def _places_main(argv: list[str]) -> int:
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import add_missing_places

    return add_missing_places.main(argv)


def _step(module: str) -> Callable[[list[str]], int]:
    def run(argv: list[str]) -> int:
        from importlib import import_module

        return import_module(f"transformer.{module}").main(argv)

    return run


STEPS: dict[str, Callable[[list[str]], int]] = {
    "export": _step("cli"),
    "map": _step("rdf_mapper"),
    "places": _places_main,
}
PERSON_STEPS: dict[str, Callable[[list[str]], int]] = {
    "reconcile": _step("person_reconciliation"),
    "merge": _step("person_merge"),
    "enrich": _step("person_enrich"),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=PROJECT_FILE, help="Project file (default config/lynx.yaml).")
    commands = parser.add_subparsers(dest="command", metavar="command")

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
                            help="Copy the registries from script/config to the folder set in lynx.yaml (no overwrite).")

    for name, help_text in (("export", "Spreadsheet -> XML (download_drive_excel.py)."),
                            ("map", "XML -> RDF with a YAML mapping (xml_to_rdf.py)."),
                            ("places", "Missing places from GeoNames (add_missing_places.py)."),
                            ("persons", "reconcile | merge | enrich (reconcile_persons.py, merge_persons.py, enrich_persons.py).")):
        commands.add_parser(name, help=help_text, add_help=False)
    return parser


def cli_source(value: str) -> str:
    """A --source value: paths are relative to the current folder; URLs and ::Sheet are kept."""

    location, separator, sheet = value.partition("::")
    if location.startswith(("http://", "https://")):
        return value
    return str(Path(location).expanduser().resolve()) + (separator + sheet if separator else "")


def command_run(args: argparse.Namespace) -> int:
    from .pipeline import Options, run_datasets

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


def command_list(args: argparse.Namespace) -> int:
    project = load_project(args.config)
    print(f"Output:     {project.output_dir}")
    print(f"Registries: {project.registries}")
    for name in project.datasets + sorted({p.stem for p in (CONFIG_DIR / 'datasets').glob('*.yaml')} - set(project.datasets)):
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
        legacy = CONFIG_DIR / file_name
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
              f"  2. remove the old copies:  git rm {' '.join(str(p.relative_to(SCRIPT_DIR.parent)) for p in copied)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Single steps keep the options of the former scripts: everything after the step name is theirs.
    if argv and argv[0] in STEPS:
        return STEPS[argv[0]](argv[1:]) or 0
    if argv and argv[0] == "persons":
        if len(argv) < 2 or argv[1] not in PERSON_STEPS:
            print("usage: lynx persons {reconcile,merge,enrich} [options]   (lynx persons <step> --help)", file=sys.stderr)
            return 2
        return PERSON_STEPS[argv[1]](argv[2:]) or 0
    parser = build_parser()
    args = parser.parse_args(argv)
    commands = {"run": command_run, "list": command_list, "registries": command_registries}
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
