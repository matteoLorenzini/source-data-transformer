"""Run one dataset end to end, in fixed stages (``lynx run``).

    1 sources   spreadsheets (.xlsx, .csv, Google Sheets) -> XML        (optional entity extraction first)
    2 persons   timeline reconciliation and place URIs, persons of the texts, person merge, GND/Wikidata enrichment
    3 rdf       the mappings of the dataset
    4 places    missing places from GeoNames, person timeline normalized   (places datasets)
    5 publish   copy of the RDF to the publish folder                      (when configured)

Every run writes ``<output_dir>/<dataset>/<date_time>/`` with one folder per stage and a
``report.md``; ``<output_dir>/<dataset>/latest`` points to the last run. Each stage calls the
same Python functions as the single commands (``lynx export``, ``lynx persons ...``, ``lynx map``).
"""

from __future__ import annotations

import csv
import glob
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from xml.etree.ElementTree import Element, ElementTree, SubElement, indent, parse

from lynx.paths import LEGACY_REGISTRIES_DIR, MAPPINGS_DIR
from lynx.pipeline.project import FORMATS, REGISTRY_FILES, Dataset, DatasetFile, Project, is_url, load_dataset

DERIVED_XML = ("_relations", "_sample", "_entities", "_timeline")


class StepError(RuntimeError):
    pass


@dataclass
class Options:
    sources: list[str] = field(default_factory=list)     # --source: replaces the configured sources
    from_xml: bool = False
    extract: bool = False
    offline: bool = False
    dry_run: bool = False
    format: str = ""
    publish: Path | None = None


@dataclass
class Unit:
    """One main XML (one worksheet) and what was produced from it."""

    name: str
    main_xml: Path
    timeline: Path | None = None             # extracted timeline of the source
    persons: dict[str, Path] = field(default_factory=dict)   # reconciled timeline, merged / enriched persons
    rdf: list[Path] = field(default_factory=list)


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def say(message: str) -> None:
    print(message, flush=True)


def heading(message: str) -> None:
    say(f"\n==> {message}")


def warn(report: Report, message: str) -> None:
    report.warnings.append(message)
    say(f"   ! {message}")


def call_main(main: Callable[[list[str]], Any], argv: list[str], what: str) -> None:
    """Run an existing command's main() in-process; argparse errors become StepError."""

    say("   $ " + what + " " + " ".join(argv))
    try:
        status = main(argv)
    except SystemExit as exc:
        status = exc.code
    except Exception as exc:                   # an unexpected error in the step: report it, stop the dataset
        if os.environ.get("LYNX_DEBUG"):
            raise
        raise StepError(f"{what} failed: {type(exc).__name__}: {exc} (LYNX_DEBUG=1 for the traceback)") from exc
    if status not in (0, None):
        raise StepError(f"{what} failed (exit {status})")


def csv_rows(path: Path) -> int:
    if not path.is_file():
        return 0
    with path.open(encoding="utf-8", newline="") as handle:
        return max(sum(1 for _ in csv.reader(handle)) - 1, 0)


def check_registries(project: Project, roles: set[str]) -> None:
    """Refuse to run when a registry is still at its old place and missing at the configured one:
    running would create new random ids and lose the confirmed links."""

    moved = []
    for role in sorted(roles):
        target = project.registry(role)
        legacy = LEGACY_REGISTRIES_DIR / REGISTRY_FILES[role]
        if not target.is_file() and legacy.is_file() and legacy.resolve() != target.resolve():
            moved.append(f"{legacy} -> {target}")
    if moved:
        raise StepError("Registries not found where lynx.yaml says (registries: " + str(project.registries) + "):\n   "
                        + "\n   ".join(moved) + "\nRun  lynx registries --move  (copies them, nothing is overwritten), "
                        "or point 'registries' in config/lynx.yaml to their folder.")


class DatasetRun:
    def __init__(self, project: Project, dataset: Dataset, options: Options):
        self.project = project
        self.dataset = dataset
        self.options = options
        self.format = options.format or dataset.format
        self.ext = FORMATS[self.format]
        self.root = project.output_dir / dataset.name
        self.run_dir = self.root / datetime.now().strftime("%Y-%m-%d_%H%M%S")
        self.xml_dir = self.run_dir / "1_xml"
        self.report = Report()
        self.units: list[Unit] = []

    # --- helpers ----------------------------------------------------------------------------

    def stage_dir(self, stage: str, unit: Unit) -> Path:
        path = self.run_dir / stage / unit.name
        if not self.options.dry_run:
            path.mkdir(parents=True, exist_ok=True)
        return path

    def pattern(self, value: str, source: str) -> Path | None:
        """{dir} / {stem} of the source in the entity paths; for a URL the dataset cache folder and name."""

        if not value:
            return None
        if is_url(source):
            directory, stem = self.root / "cache", self.dataset.name
        else:
            directory, stem = Path(source).parent, Path(source).stem
        return Path(value.replace("{dir}", str(directory)).replace("{stem}", stem))

    def sources(self) -> list[str]:
        if self.options.sources:
            configured = self.options.sources
        elif self.dataset.sources and not self.options.from_xml:
            configured = self.dataset.sources
        else:
            configured = self.dataset.xml_sources
            if self.options.extract and self.dataset.entities and self.dataset.entities.fields:
                raise StepError("--extract needs a spreadsheet: set 'sources' in the dataset file or pass --source")
        expanded = []
        for spec in configured:
            location, separator, sheet = spec.partition("::")
            if is_url(location):
                expanded.append(spec)
                continue
            if any(ch in location for ch in "*?["):
                matches = sorted(m for m in glob.glob(location)
                                 if not (m.endswith(".xml") and any(tag in Path(m).stem for tag in DERIVED_XML)))
                if not matches:
                    raise StepError(f"No file matches {location}")
            elif not Path(location).is_file():
                raise StepError(f"Source not found: {location}")
            else:
                matches = [location]
            expanded += [m + (separator + sheet if separator else "") for m in matches]
        return expanded

    # --- run --------------------------------------------------------------------------------

    def run(self) -> bool:
        """Run the dataset; False when it has no sources (skipped)."""

        sources = self.sources()
        if not sources:
            say(f"\n==> {self.dataset.name}: no sources configured, skipped (set 'sources' or pass --source)")
            return False
        roles = {"person_ids", "person_reconciliation"} if (self.dataset.persons or self.dataset.entities) else set()
        if self.dataset.persons and self.dataset.persons.enrich:
            roles.add("person_authorities")
        if self.dataset.places:
            roles.add("place_reconciliation")
        check_registries(self.project, roles)

        heading(f"{self.dataset.name}: {len(sources)} source(s) -> {self.run_dir}")
        if not self.options.dry_run:
            self.run_dir.mkdir(parents=True, exist_ok=True)
        heading("1 sources")
        for source in sources:
            self.units += self.stage_sources(source)
        self.name_units()
        if self.dataset.combine and len(self.units) > 1:
            self.units = [self.combine_units(self.units)]
        for unit in self.units:
            if self.dataset.persons or (self.dataset.entities and unit.timeline):
                heading(f"2 persons [{unit.name}]")
                self.stage_persons(unit)
            if self.dataset.person_links or self.dataset.dates or self.dataset.images or self.dataset.record_ids:
                heading(f"2 prepare [{unit.name}]")
                self.stage_prepare(unit)
            heading(f"3 rdf [{unit.name}]")
            self.stage_rdf(unit)
            if self.dataset.places:
                heading(f"4 places [{unit.name}]")
                self.stage_places(unit)
        if self.options.publish or self.dataset.publish:
            heading("5 publish")
            self.stage_publish(self.options.publish or self.dataset.publish)
        self.finish()
        return True

    # --- 1 sources --------------------------------------------------------------------------

    def name_units(self) -> None:
        """Workbooks whose sheets have the same name (Foglio1) would write to the same folders:
        such units are named after their workbook too (ES._Campione_B8_ASMagnani_Foglio1)."""

        names = [unit.name for unit in self.units]
        for unit in self.units:
            if names.count(unit.name) > 1:
                unit.name = f"{unit.main_xml.parent.name}_{unit.name}"

    def combine_units(self, units: list[Unit]) -> Unit:
        """One main XML with the records of all the sources (combine: true), in source order."""

        stem = self.dataset.name
        target = self.xml_dir / stem / f"{stem}.xml"
        say(f"   combine {len(units)} sources -> {target.relative_to(self.run_dir) if not self.options.dry_run else target.name}")
        if not self.options.dry_run:
            from lxml import etree

            merged = None
            for unit in units:
                root = etree.parse(str(unit.main_xml)).getroot()
                if merged is None:
                    merged = etree.Element(root.tag)
                merged.extend(list(root))
            target.parent.mkdir(parents=True, exist_ok=True)
            etree.ElementTree(merged).write(str(target), encoding="utf-8", xml_declaration=True, pretty_print=True)
            relations = [u.main_xml.with_name(f"{u.main_xml.stem}_relations.xml") for u in units]
            if all(r.is_file() for r in relations):
                rel_root = None
                for r in relations:
                    root = etree.parse(str(r)).getroot()
                    if rel_root is None:
                        rel_root = etree.Element(root.tag)
                    rel_root.extend(list(root))
                etree.ElementTree(rel_root).write(str(target.with_name(f"{stem}_relations.xml")),
                                                  encoding="utf-8", xml_declaration=True, pretty_print=True)
        self.report.lines.append(f"Combined {len(units)} sources into {stem}.xml")
        return Unit(stem, target)

    def stage_sources(self, spec: str) -> list[Unit]:
        location, _, sheet = spec.partition("::")
        sheet = sheet or self.dataset.sheet
        entities = self.dataset.entities
        entities_json = self.pattern(entities.json, location) if entities else None
        timeline = self.pattern(entities.timeline, location) if entities else None
        lower = location.lower()

        if lower.endswith(".xml"):
            if self.options.extract:
                warn(self.report, f"--extract ignored for {location}: it needs the spreadsheet")
            say(f"   {location} (already exported)")
            return [Unit(Path(location).stem, Path(location), timeline if timeline and timeline.is_file() else None)]

        if lower.endswith(".csv") and sheet:
            raise StepError(f"A CSV file has no worksheets: {spec}")
        stem = self.dataset.name if is_url(location) else Path(location).stem
        workbook = location
        if self.options.extract and not (entities and entities.fields):
            say(f"   --extract: no 'entities.fields' in {self.dataset.file.name}, nothing to extract")
        elif self.options.extract:
            extract_input = workbook
            if is_url(location):
                if "gid=" in location:
                    raise StepError("--extract needs the whole workbook: remove gid=... from the URL and add ::Sheet")
                self.export(location, stem, sheet, None)            # download the workbook first
                workbook = extract_input = str(self.xml_dir / stem / f"{stem}.xlsx")
            elif lower.endswith(".csv"):
                extract_input = str(self.csv_workbook(Path(location), stem))
            elif not lower.endswith(".xlsx"):
                raise StepError(f"--extract needs a spreadsheet (.xlsx, .csv or Google Sheets): {location}")
            self.extract(extract_input, sheet, entities_json, timeline)
        self.export(workbook, stem, sheet, entities_json)
        if self.options.dry_run:
            return [Unit(stem, self.xml_dir / stem / f"{stem}.xml", timeline)]
        sheets = sorted(p for p in (self.xml_dir / stem).glob("*.csv") if not p.stem.endswith("_candidates"))
        if not sheets:
            raise StepError(f"No worksheet exported from {location}")
        return [Unit(p.stem, p.with_suffix(".xml"), timeline if timeline and timeline.is_file() else None) for p in sheets]

    def export(self, source: str, stem: str, sheet: str, entities_json: Path | None) -> None:
        from lynx.ingest.export import main as export_main

        argv = ["--url" if is_url(source) else "--file", source, "--output-dir", str(self.xml_dir), "--base-name", stem]
        if sheet:
            argv += ["--sheet-name", sheet]
        if self.dataset.stylesheet:
            argv += ["--stylesheet-map", str(self.dataset.stylesheet)]
        if entities_json is not None:
            if entities_json.is_file() or self.options.dry_run:
                argv += ["--entities", str(entities_json)]
                reconcile = self.project.registry("person_reconciliation")
                if reconcile.is_file():
                    argv += ["--reconcile-persons", str(reconcile)]
            else:
                warn(self.report, f"entity extraction cache not found, entities skipped: {entities_json} (use --extract)")
        if self.options.dry_run:
            say("   $ export " + " ".join(argv))
            return
        call_main(export_main, argv, "export")

    def csv_workbook(self, csv_path: Path, stem: str) -> Path:
        """The entity extraction reads .xlsx: copy a CSV source into a one-sheet workbook of this run."""

        target = self.xml_dir / stem / f"{stem}_for_extraction.xlsx"
        say(f"   {csv_path.name} -> {target.name} (workbook for the entity extraction)")
        if self.options.dry_run:
            return target
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = stem[:31]
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.reader(handle):
                sheet.append(row)
        target.parent.mkdir(parents=True, exist_ok=True)
        workbook.save(target)
        return target

    def extract(self, workbook: str, sheet: str, entities_json: Path | None, timeline: Path | None) -> None:
        directory = Path(self.project.variables.get("entity_extraction", ""))
        if not (directory / "extract_entities.py").is_file():
            raise StepError(f"--extract: entity-extraction not found at {directory} (paths.entity_extraction in lynx.yaml)")
        runner = ["uv", "run", "python"] if shutil.which("uv") else [sys.executable]
        command = runner + ["extract_entities.py", "--file", workbook, "--fields", *self.dataset.entities.fields,
                            "--output", str(entities_json), "--xml-output", str(timeline)]
        if sheet:
            command += ["--sheet-name", sheet]
        say("   $ (entity-extraction) " + " ".join(command))
        if self.options.dry_run:
            return
        entities_json.parent.mkdir(parents=True, exist_ok=True)
        if subprocess.run(command, cwd=directory).returncode != 0:
            raise StepError("entity extraction failed")

    # --- 2 persons --------------------------------------------------------------------------

    PERSON_PLACES = ["birth_place", "death_place"]

    def place_uris(self) -> dict[str, str] | None:
        """place_uris.yaml of the latest places run (entities.place_uris), or None in a dry run."""

        from lynx.places.ids import read_place_uris

        pattern = str(self.dataset.entities.place_uris)
        found = sorted(glob.glob(pattern)) if glob.has_magic(pattern) else [p for p in [pattern] if Path(p).is_file()]
        if self.options.dry_run:
            return None
        if len(found) != 1:
            hint = f"remove entities.place_uris from {self.dataset.file.name} to keep place/<name>"
            if Path(pattern).is_relative_to(self.project.output_dir):
                dataset = Path(pattern).relative_to(self.project.output_dir).parts[0]
                hint = (f"run  lynx run {dataset}  first, with the same output folder "
                        f"({self.project.output_dir}), or {hint}")
            raise StepError(f"place URIs: {len(found)} files match {pattern}, 1 expected\n   {hint}")
        return read_place_uris(Path(found[0]))

    def missing_places(self, what: str, missing: list[str]) -> None:
        if missing:
            shown = ", ".join(missing[:8]) + (" ..." if len(missing) > 8 else "")
            warn(self.report, f"{len(missing)} {what} not in the latest places run ({shown}): they keep their "
                              f"own IRI; run  lynx run places person  again")

    def set_place_uris(self, unit: Unit, timeline: Path) -> None:
        """Give the places of the timeline the URIs of the latest places run (E53)."""

        from lynx.places.ids import set_place_uris

        say(f"   place URIs <- {self.dataset.entities.place_uris}")
        uris = self.place_uris()
        if uris is None:
            return
        linked, missing = set_place_uris(timeline, uris)
        self.report.lines.append(f"Places [{unit.name}]: {linked} places of the timeline with their E53 URI")
        self.missing_places("places of the timeline", missing)

    def set_person_place_uris(self, unit: Unit, persons_xml: Path) -> None:
        """Give the birth / death places of the persons the URIs of the latest places run (E53)."""

        from lynx.places.ids import set_field_place_uris

        say("   birth / death places <- place URIs")
        uris = self.place_uris()
        if uris is None:
            return
        linked, missing = set_field_place_uris(persons_xml, self.PERSON_PLACES, uris)
        self.report.lines.append(f"Places [{unit.name}]: {linked} birth / death places with their E53 URI")
        self.missing_places("birth / death places", missing)

    def stage_persons(self, unit: Unit) -> None:
        from lynx.entities.lists import write_person_list
        from lynx.persons.merge import merge_files
        from lynx.persons.reconciliation import reconcile_file

        out = self.stage_dir("2_persons", unit)
        ids = self.project.registry("person_ids")
        reconcile = self.project.registry("person_reconciliation")
        reconcile = reconcile if reconcile.is_file() else None
        if unit.timeline:
            target = out / "timeline_reconciled.xml"
            say(f"   reconcile timeline {unit.timeline.name}")
            if not self.options.dry_run:
                summary = reconcile_file(unit.main_xml, unit.timeline, target, reconcile,
                                         out / "timeline_person_candidates.csv", ids_path=ids)
                self.report.lines.append(f"Timeline [{unit.name}]: {summary}")
            if self.dataset.entities and self.dataset.entities.place_uris:
                self.set_place_uris(unit, target)
            unit.persons["timeline"] = target
        elif self.dataset.entities:
            warn(self.report, f"[{unit.name}] no extracted timeline: timeline mappings skipped")

        lists = []
        if unit.timeline:
            say("   persons of the texts -> persons.xml")
            if not self.options.dry_run:
                n_persons = write_person_list(unit.timeline, out / "persons.xml")
                self.report.lines.append(f"Texts [{unit.name}]: {n_persons} persons")
            lists.append(out / "persons.xml")

        persons = self.dataset.persons
        if not persons:
            return
        for entry in persons.lists:
            if isinstance(entry, DatasetFile):
                lists += self.dataset_files(entry, out)
                continue
            path = entry
            matches = sorted(Path(p) for p in glob.glob(str(path))) if glob.has_magic(str(path)) else [path]
            found = [p for p in matches if p.is_file()]
            if found or self.options.dry_run:
                lists += found or matches
            else:
                # A missing list would silently drop its persons from the RDF: stop instead.
                hint = f"remove it from persons.lists in {self.dataset.file.name} if it is not needed"
                if path.is_relative_to(self.project.output_dir):
                    dataset = path.relative_to(self.project.output_dir).parts[0]
                    hint = (f"run  lynx run {dataset}  first, with the same output folder "
                            f"({self.project.output_dir}), or {hint}")
                raise StepError(f"person list not found: {path}\n   {hint}")
        merged = out / "persons_merged.xml"
        say(f"   merge persons: sheet + {', '.join(p.name for p in lists) or 'no other list'}")
        if not self.options.dry_run:
            result = merge_files([unit.main_xml], lists, merged, reconcile, out / "persons_merged_person_candidates.csv",
                                 out / "persons_merged_conflicts.csv", ids)
            self.report.lines.append(f"Persons [{unit.name}]: {result}")
            from lynx.persons.uris import write_person_uris

            count, ambiguous = write_person_uris(merged, out / "person_uris.yaml")
            self.report.lines.append(f"Person ids [{unit.name}]: {count} names in person_uris.yaml (used by other datasets)")
            if ambiguous:
                warn(self.report, f"names shared by different persons, not in person_uris.yaml: {', '.join(ambiguous)}")
        unit.persons["persons"] = merged
        if persons.enrich:
            self.enrich(unit, out, merged)
        if self.dataset.entities and self.dataset.entities.place_uris:
            self.set_person_place_uris(unit, unit.persons["persons"])

    def dataset_files(self, entry: DatasetFile, out: Path) -> list[Path]:
        """The ``file``s written by the export of another dataset (e.g. the artwork authors,
        person.xml written by artwork.xsl), exported into this run."""

        say(f"   {entry.file} of dataset '{entry.dataset}': export its sources")
        files = self.export_files(entry.dataset, entry.file, out)
        return files if not self.options.dry_run else [out / f"{entry.dataset}_export" / "1_xml" / entry.file]

    def give_record_ids(self, unit: Unit, root) -> None:
        """ids: a stable numeric <ID> in each record, from the registry (new records get the next number)."""

        config = self.dataset.record_ids
        path = self.project.registry(config.registry)
        say(f"   ids: {', '.join(s.record for s in config.records)} <- {path}")
        if root is None:
            return
        from lynx.ingest.record_ids import RecordIds, assign_ids

        registry = RecordIds(path)
        known = {kind: len(section) for kind, section in registry.ids.items()}
        counts, missing = assign_ids(root.getroot(), registry, config.records)
        new = {kind: len(registry.ids.get(kind, {})) - known.get(kind, 0) for kind in counts}
        if registry.save():
            say(f"   {path.name}: " + ", ".join(f"{n} new {kind}" for kind, n in new.items() if n))
        self.report.lines.append(f"Ids [{unit.name}]: " + ", ".join(
            f"{counts[k]} {k} ({new[k]} new)" for k in counts) + f" — {path}")
        if missing:
            warn(self.report, f"{len(missing)} records without a key, no ID: {', '.join(missing[:8])}")

    def stage_prepare(self, unit: Unit) -> None:
        """A copy of the main XML for the mapping (2_prepared/<unit>/), with the person ids of the
        person run (person_links), the spans of the datings (dates) and the image files (images)."""

        root = None if self.options.dry_run else parse(unit.main_xml)
        if self.dataset.record_ids:
            self.give_record_ids(unit, root)
        if self.dataset.person_links:
            self.link_persons(unit, root)
        if self.dataset.dates:
            say(f"   dates: {', '.join(self.dataset.dates)} -> begin / end")
            if root is not None:
                from lynx.ingest.dates import set_dates

                converted, unknown = set_dates(root.getroot(), self.dataset.dates)
                self.report.lines.append(f"Dates [{unit.name}]: {converted} converted to begin / end")
                if unknown:
                    warn(self.report, f"{len(unknown)} datings not recognized, no time-span: {'; '.join(unknown[:8])} "
                                      "(formats: lynx/ingest/dates.py)")
        images = self.dataset.images
        if images:
            say(f"   images of each {images.record} by {images.key} <- {images.folder}")
            if root is not None:
                from lynx.ingest.images import add_images

                if not images.folder.is_dir():
                    warn(self.report, f"image folder not found: {images.folder}")
                with_images, count, without = add_images(root.getroot(), images.folder, images.record,
                                                         images.key, images.element)
                self.report.lines.append(f"Images [{unit.name}]: {count} files for {with_images} records")
                if without:
                    shown = ", ".join(without[:8]) + (" ..." if len(without) > 8 else "")
                    warn(self.report, f"{len(without)} records without images ({shown})")
        if root is None:
            return
        target = self.stage_dir("2_prepared", unit) / unit.main_xml.name
        root.write(target, encoding="utf-8", xml_declaration=True)
        unit.persons["main"] = target

    def link_persons(self, unit: Unit, root) -> None:
        """Give the person elements of this dataset (e.g. <Autore>) the Unique_IDs of the person run."""

        from lynx.persons.uris import link_person_ids, read_person_uris

        links = self.dataset.person_links
        pattern = str(links.file)
        say(f"   person ids <- {pattern} ({', '.join(links.elements)})")
        found = sorted(glob.glob(pattern)) if glob.has_magic(pattern) else [p for p in [pattern] if Path(p).is_file()]
        if root is None:
            return
        if len(found) != 1:
            hint = f"remove person_links from {self.dataset.file.name} to keep the names"
            if Path(pattern).is_relative_to(self.project.output_dir):
                dataset = Path(pattern).relative_to(self.project.output_dir).parts[0]
                hint = (f"run  lynx run {dataset}  first, with the same output folder "
                        f"({self.project.output_dir}), or {hint}")
            raise StepError(f"person ids: {len(found)} files match {pattern}, 1 expected\n   {hint}")
        linked, missing = link_person_ids(root.getroot(), links.elements, read_person_uris(Path(found[0])))
        self.report.lines.append(f"Person ids [{unit.name}]: {linked} {'/'.join(links.elements)} linked to person/{{Unique_ID}}")
        if missing:
            shown = ", ".join(missing[:8]) + (" ..." if len(missing) > 8 else "")
            warn(self.report, f"{len(missing)} names not among the persons of the latest person run ({shown}): "
                              f"they keep their own IRI; run  lynx run person {self.dataset.name}  again")

    def enrich(self, unit: Unit, out: Path, merged: Path) -> None:
        from lynx.persons.enrich import enrich_file

        persons = self.dataset.persons
        enriched = out / "persons_enriched.xml"
        mode = " (offline)" if self.options.offline else ""
        say(f"   enrich persons from {', '.join(persons.enrich)}{mode}")
        if not self.options.dry_run:
            result = enrich_file(merged, enriched, self.project.registry("person_authorities"), persons.enrich,
                                 persons.languages, self.root / "cache" / "authorities.json", self.options.offline,
                                 out / "persons_authority_candidates.csv", out / "persons_enriched_conflicts.csv",
                                 contact=self.project.wikidata_contact)
            self.report.lines.append(f"Enrichment [{unit.name}]: {result}")
            if result.failed_requests:
                warn(self.report, f"{result.failed_requests} GND/Wikidata request(s) failed: run again to retry them")
        unit.persons["persons"] = enriched

    # --- 3 rdf ------------------------------------------------------------------------------

    def stage_rdf(self, unit: Unit) -> None:
        out = self.stage_dir("3_rdf", unit)
        stem = unit.main_xml.stem
        for mapping_file, source in self.dataset.mappings:
            xml = {
                "main": unit.persons.get("main", unit.main_xml),
                "relations": unit.main_xml.with_name(f"{stem}_relations.xml"),
                "entities": unit.main_xml.with_name(f"{stem}_entities.xml"),
                "timeline": unit.persons.get("timeline"),
                "persons": unit.persons.get("persons"),
            }[source]
            if xml is None:
                warn(self.report, f"[{unit.name}] {mapping_file} skipped: no {source} input")
                continue
            if not self.options.dry_run and not xml.is_file():
                warn(self.report, f"[{unit.name}] {mapping_file} skipped: input not found ({xml})")
                continue
            name = Path(mapping_file).stem
            if re.fullmatch(r".*_SAS\d+", unit.name):        # Schede US: a8_a2_SAS3.rdf, a8_a2_relations_SAS3.rdf
                name += "_" + unit.name.rsplit("_", 1)[1]
            target = out / f"{name}.{self.ext}"
            say(f"   map {mapping_file} <- {xml.name}")
            if not self.options.dry_run:
                from lynx.rdf.mapper import load_mapping, write_rdf

                try:
                    count = write_rdf(load_mapping(MAPPINGS_DIR / mapping_file), xml, target, self.format)
                except (OSError, ValueError) as exc:
                    raise StepError(f"{mapping_file}: {exc}") from exc
                self.report.lines.append(f"RDF [{unit.name}] {target.name}: {count} triples")
            unit.rdf.append(target)

    # --- 4 places ---------------------------------------------------------------------------

    def stage_places(self, unit: Unit) -> None:
        places = self.dataset.places
        geonames = self.project.geonames
        if self.format != "xml":
            warn(self.report, "places step skipped: it needs format: xml")
            return
        out = self.stage_dir("4_places", unit)
        places_xml = places.places_xml
        if places_xml is None:
            places_xml = self.texts_places(places.texts, out)
            if places_xml is None:
                return
        elif not places_xml.is_file():
            warn(self.report, f"places step skipped: places XML not found ({places_xml})")
            return
        rdf = self.run_dir / "3_rdf" / unit.name / f"{Path(places.mapping).stem}.rdf"
        argv = ["--rdf", str(rdf), "--places", str(places_xml),
                "--out", str(out / f"{Path(places.mapping).stem}_with_places.rdf"),
                "--uris-out", str(out / "place_uris.yaml"),
                "--ids", str(self.project.registry("place_ids"))]
        if geonames is not None and geonames.is_file():
            argv += ["--geonames", str(geonames)]
        else:
            warn(self.report, f"GeoNames dump not found ({geonames}): the added places get no coordinates; "
                              "see the tutorial, 2.3")
        reconcile = self.project.registry("place_reconciliation")
        if reconcile.is_file():
            argv += ["--reconcile", str(reconcile)]
        if self.options.dry_run:
            say("   $ places " + " ".join(argv))
            return
        from lynx.places.missing import main as places_main

        call_main(places_main, argv, "places")
        unit.rdf += sorted(out.glob("*.rdf"))
        self.report.lines.append(f"Place URIs [{unit.name}]: {out.relative_to(self.run_dir) / 'place_uris.yaml'} "
                                 f"(used by the timeline of '{places.texts}')")

    def texts_places(self, texts: str, out: Path) -> Path | None:
        """places.xml: the places of the entity timeline(s) of the dataset ``texts``, then the place
        names of places.names (birth / death places of the persons, of the artwork authors, ...),
        each once. A field value is keyed as in place_uris.yaml (place_key: "Graz (Austria)" ->
        graz-austria), its name without the parenthesis ("Graz")."""

        from lynx.entities.lists import place_list
        from lynx.places.ids import place_key, place_name

        root = Element("places")
        seen: set[str] = set()

        def add(key: str, name: str, lang: str) -> None:
            if key and name and key not in seen:
                seen.add(key)
                place = SubElement(root, "place", {"id": key, "lang": lang})
                SubElement(place, "name").text = name

        dataset = load_dataset(self.project, texts)
        n_texts = 0
        if dataset.entities and dataset.entities.timeline:
            timelines = []
            for source in dataset.sources:
                path = self.pattern(dataset.entities.timeline, source.partition("::")[0])
                if path not in timelines:
                    timelines.append(path)
            found = [path for path in timelines if path.is_file()]
            if not found:
                warn(self.report, f"no entity timeline of '{texts}' ({', '.join(map(str, timelines))}): "
                                  f"its places are missing; run  lynx run {texts} --extract")
            for path in found if not self.options.dry_run else []:
                for place in place_list(parse(path).getroot()):
                    before = len(seen)
                    add(place.get("id", ""), place.findtext("name") or "", "en")
                    n_texts += len(seen) - before

        counts = []
        for names in self.dataset.places.names:
            label = names.dataset or str(names.path)
            say(f"   place names: {', '.join(names.elements)} of {label}" + (f" ({names.file})" if names.file else ""))
            if names.dataset:
                files = self.export_files(names.dataset, names.file, out)
            else:
                pattern = str(names.path)
                files = [Path(p) for p in sorted(glob.glob(pattern))] if glob.has_magic(pattern) else \
                        [p for p in [names.path] if p.is_file()]
                if not files and not self.options.dry_run:
                    message = f"place names: no file matches {pattern}"
                    if names.optional:
                        say(f"   {message} (optional, skipped)")
                    else:
                        raise StepError(message)
            if self.options.dry_run:
                continue
            before = len(seen)
            wanted = set(names.elements)
            for path in files:
                for element in parse(path).getroot().iter():
                    if element.tag in wanted and (element.text or "").strip():
                        text = element.text.strip()
                        add(place_key(text), place_name(text), names.lang)
            counts.append(f"{len(seen) - before} from {label}")

        target = out / "places.xml"
        say(f"   places -> {target.name}")
        if self.options.dry_run:
            return target
        if not len(root):
            warn(self.report, "places step skipped: no places in the texts or in places.names")
            return None
        indent(root)
        ElementTree(root).write(target, encoding="utf-8", xml_declaration=True)
        self.report.lines.append(f"Places to resolve: {len(root)} ({n_texts} from the texts of '{texts}'"
                                 + "".join(f", {c}" for c in counts) + ")")
        return target

    def export_files(self, dataset_name: str, file: str | None, out: Path) -> list[Path]:
        """Export another dataset's sources (stage 1 only) into ``out`` and return its main XMLs, or
        the files named ``file`` written next to them by its stylesheet."""

        sub = DatasetRun(self.project, load_dataset(self.project, dataset_name),
                         Options(dry_run=self.options.dry_run, offline=self.options.offline))
        sub.run_dir = out / f"{dataset_name}_export"
        sub.xml_dir = sub.run_dir / "1_xml"
        units = []
        for source in sub.sources():
            units += sub.stage_sources(source)
        if self.options.dry_run:
            return []
        if file is None:
            return [unit.main_xml for unit in units]
        found = sorted({path for unit in units for path in unit.main_xml.parent.glob(file)})
        if not found:
            raise StepError(f"{file} not written by the export of dataset '{dataset_name}' "
                            f"(looked next to {', '.join(str(u.main_xml) for u in units)})")
        return found

    # --- 5 publish and report ---------------------------------------------------------------

    def stage_publish(self, target: Path) -> None:
        for unit in self.units:
            folder = target if len(self.units) == 1 else target / unit.name
            for file in unit.rdf:
                say(f"   copy {file.name} -> {folder}")
                if not self.options.dry_run:
                    folder.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(file, folder / file.name)
        self.report.lines.append(f"Published to {target}")

    def finish(self) -> None:
        if self.options.dry_run:
            heading(f"{self.dataset.name}: dry run, nothing written")
            return
        latest = self.root / "latest"
        if latest.is_symlink() or latest.exists():
            latest.unlink()
        try:
            latest.symlink_to(self.run_dir.name, target_is_directory=True)
        except OSError:          # file systems without symlinks: write the name instead
            latest.with_suffix(".txt").write_text(self.run_dir.name + "\n", encoding="utf-8")
        checks = [
            ("persons_authority_candidates.csv", "GND/Wikidata candidates: confirm them in", "person_authorities"),
            ("persons_merged_person_candidates.csv", "possible person matches: confirm them in", "person_reconciliation"),
            ("timeline_person_candidates.csv", "possible person matches in the timeline: confirm them in", "person_reconciliation"),
            ("persons_merged_conflicts.csv", "values that differ between sources (the first is kept)", ""),
            ("persons_enriched_conflicts.csv", "values that differ from the GND/Wikidata (kept)", ""),
        ]
        for name, text, role in checks:
            for path in sorted(self.run_dir.glob(f"2_persons/*/{name}")):
                rows = csv_rows(path)
                if rows:
                    where = f" {self.project.registry(role)}" if role else ""
                    self.report.review.append(f"{rows} {text}{where} — {path.relative_to(self.run_dir)}")
        self.write_report()
        heading(f"{self.dataset.name}: done -> {self.run_dir}")
        for unit in self.units:
            for file in unit.rdf:
                say(f"   {file.relative_to(self.run_dir)}")
        for item in self.report.review:
            say(f"   review: {item}")

    def write_report(self) -> None:
        lines = [f"# {self.dataset.name} — {self.run_dir.name}", ""]
        if self.dataset.description:
            lines += [self.dataset.description, ""]
        lines += ["## Results", ""] + [f"- {line}" for line in self.report.lines]
        lines += ["", "## Files", ""] + [f"- {f.relative_to(self.run_dir)}" for u in self.units for f in u.rdf]
        if self.report.review:
            lines += ["", "## To review", ""] + [f"- {line}" for line in self.report.review]
        if self.report.warnings:
            lines += ["", "## Warnings", ""] + [f"- {line}" for line in self.report.warnings]
        (self.run_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_datasets(project: Project, names: list[str], options: Options) -> int:
    """Run datasets in order; stop at the first error. Return the exit code."""

    from lynx.pipeline.project import ConfigError, load_dataset

    done, skipped = [], []
    for name in names:
        try:
            dataset = load_dataset(project, name)
            ran = DatasetRun(project, dataset, options).run()
        except Exception as exc:
            if os.environ.get("LYNX_DEBUG") or not isinstance(exc, (StepError, ConfigError, OSError, ValueError)):
                if os.environ.get("LYNX_DEBUG"):
                    raise
                exc = f"{type(exc).__name__}: {exc} (LYNX_DEBUG=1 for the traceback)"
            say(f"\nERROR in {name}: {exc}")
            if done:
                say(f"Completed before the error: {', '.join(done)}")
            return 1
        (done if ran else skipped).append(name)
    if len(names) > 1:
        heading(f"completed: {', '.join(done) or 'none'}" + (f"; skipped (no sources): {', '.join(skipped)}" if skipped else ""))
    return 0
