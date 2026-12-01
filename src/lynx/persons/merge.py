"""Merge the person lists of the different sources into one persons XML for the RDF mapping.

Inputs (any number of each, in this priority order):

- the spreadsheet main XML (``/scheda/row`` with ``Unique_ID`` and ``Name_Surname``): the authority;
- ``persons.xml`` from the entity-extraction project (``/persons/person[@id]`` with ``<name>``,
  ``subject="true"`` for biography subjects, optional ``<occupation ref="occupation-..."/>``);
- row-based person lists such as the ``person.xml`` written by ``xslt/artwork.xsl``
  (``/persons/row`` with ``Author`` or ``Name_Surname`` and ``Birth_place``, ``Birth_date``, ...).

A person found in several inputs becomes one ``<person>``. Matching uses the person
reconciliation rules (``person_reconciliation.yaml`` in the registries folder, exact normalized names; initials and
similar names are only reported as candidates). Every person gets a ``<unique_id>``: the
spreadsheet Unique_ID, or for the other persons a random id from the id registry
(``person_ids.yaml`` in the registries folder, see lynx.persons.ids) marked ``assigned="true"``, the same id the
timeline reconciliation gives them. ``@uri`` is that id (``person/{Unique_ID}``). Without a
registry the other persons keep ``by-name/{id}`` (``person/by-name/{id}``).

Output::

    <persons>
      <person uri="1000" match="sheet">
        <unique_id>1000</unique_id>
        <name>Bernard Andreae</name>
        <birth_place source="sheet">Graz</birth_place>
        ...
        <occupation id="scientific-director" source="text"/>
        <source type="sheet" file="Person.xml" ref="1000"/>
        <source type="text" file="persons.xml" ref="bernard-andreae" subject="true"/>
      </person>
      <person uri="7c1e4a90b2d3" match="text">
        <unique_id assigned="true">7c1e4a90b2d3</unique_id>
        <name>Friedrich Matz</name> ...
      </person>
    </persons>

A field keeps the value of the first source that has it; different values from other sources are
written to the conflicts CSV and not to the XML.
"""

from __future__ import annotations

import argparse
import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable
from xml.etree.ElementTree import Element, ElementTree, SubElement, indent

from lynx.persons.reconciliation import (
    DEFAULT_FUZZY_THRESHOLD,
    PersonIndex,
    PersonMatcher,
    Reconciliation,
    SpreadsheetPerson,
    name_key,
    parse,
    write_candidates,
)

LOGGER = logging.getLogger(__name__)

# Spreadsheet / row fields -> merged element names, in output order.
FIELDS = {
    "Birth_place": "birth_place",
    "Birth_date": "birth_date",
    "Death_place": "death_place",
    "Death_date": "death_date",
    "Biography": "biography",
    "Role": "role",
    "Contribution": "contribution",
}
NAME_FIELDS = ("Name_Surname", "Author", "Name", "name")
CONFLICT_FIELDS = ("uri", "name", "field", "kept_value", "kept_source", "other_value", "other_source")


@dataclass
class MergedPerson:
    uri: str
    name: str
    match: str
    unique_id: str = ""
    assigned: bool = False
    fields: dict[str, tuple[str, str]] = field(default_factory=dict)     # element -> (value, source type)
    variants: dict[str, str] = field(default_factory=dict)               # other names -> source type
    occupations: dict[str, str] = field(default_factory=dict)            # occupation id -> source type
    sources: list[dict[str, str]] = field(default_factory=list)


@dataclass
class MergeResult:
    persons: list[MergedPerson] = field(default_factory=list)
    candidates: list[dict[str, str]] = field(default_factory=list)
    conflicts: list[dict[str, str]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def __str__(self) -> str:
        linked = sum(1 for person in self.persons if len(person.sources) > 1)
        by_type = ", ".join(f"{kind}: {count}" for kind, count in sorted(self.counts.items()))
        return f"{len(self.persons)} persons ({linked} from several sources; read {by_type})"


class PersonMerger:
    def __init__(self, reconciliation: Reconciliation | None = None, fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
                 ids=None):
        self.reconciliation = reconciliation or Reconciliation()
        self.ids = ids
        self.fuzzy_threshold = fuzzy_threshold
        self.result = MergeResult()
        self.by_uri: dict[str, MergedPerson] = {}
        self.by_key: dict[str, MergedPerson] = {}       # normalized name -> person without Unique_ID
        self.sheet: list[SpreadsheetPerson] = []
        self._matcher: PersonMatcher | None = None

    # --- inputs ---------------------------------------------------------------------------------

    def add_file(self, path: Path, kind: str = "") -> None:
        root = parse(path).getroot()
        kind = kind or detect_kind(root)
        if kind == "sheet":
            self.add_sheet(root, path.name)
        elif kind == "text":
            self.add_text_persons(root, path.name)
        elif kind == "rows":
            self.add_person_rows(root, path.name)
        else:
            raise ValueError(f"{path}: not a spreadsheet XML, persons.xml or person row list.")

    def add_sheet(self, root: Element, file_label: str) -> None:
        if self._matcher is not None:
            raise ValueError("Spreadsheet XML files must come before the other person lists.")
        for row in root.iter("row"):
            unique_id = (row.findtext("Unique_ID") or "").strip()
            name = (row.findtext("Name_Surname") or "").strip()
            if not unique_id or not name:
                continue
            if unique_id in self.by_uri:
                LOGGER.warning("Duplicate Unique_ID %s in %s; rows merged.", unique_id, file_label)
                person = self.by_uri[unique_id]
            else:
                person = MergedPerson(uri=unique_id, name=name, match="sheet", unique_id=unique_id)
                self.by_uri[unique_id] = person
                self.result.persons.append(person)
                self.sheet.append(SpreadsheetPerson(unique_id, name))
            self._add_fields(person, row, "sheet")
            person.sources.append({"type": "sheet", "file": file_label, "ref": unique_id})
            self._count("sheet")

    def add_text_persons(self, root: Element, file_label: str) -> None:
        for element in root.findall("person"):
            name = (element.findtext("name") or "").strip()
            if not name:
                continue
            ref = element.get("id", "") or name_key(name)
            person = self._place(name, ref, "text", file_label)
            source = {"type": "text", "file": file_label, "ref": ref}
            if element.get("subject") == "true":
                source["subject"] = "true"
            person.sources.append(source)
            for occupation in element.findall("occupation"):
                occupation_id = occupation.get("ref") or occupation.get("id") or ""
                occupation_id = occupation_id.removeprefix("occupation-").strip()
                if occupation_id:
                    person.occupations.setdefault(occupation_id, "text")
            self._count("text")

    def add_person_rows(self, root: Element, file_label: str) -> None:
        # Rows with <Author> come from the artwork export (xslt/artwork.xsl).
        kind = "artwork" if root.find("row/Author") is not None else "list"
        for number, row in enumerate(root.findall("row"), start=1):
            name = next(((row.findtext(tag) or "").strip() for tag in NAME_FIELDS if (row.findtext(tag) or "").strip()), "")
            if not name:
                continue
            person = self._place(name, "", kind, file_label)
            self._add_fields(person, row, kind)
            person.sources.append({"type": kind, "file": file_label, "ref": str(number)})
            self._count(kind)

    # --- matching -------------------------------------------------------------------------------

    @property
    def matcher(self) -> PersonMatcher:
        if self._matcher is None:
            self._matcher = PersonMatcher(PersonIndex(self.sheet), self.reconciliation, self.fuzzy_threshold)
        return self._matcher

    def _place(self, name: str, ref: str, kind: str, file_label: str) -> MergedPerson:
        """The merged person for a name from a non-spreadsheet list, created when there is none."""

        result = self.matcher.match(name, ref)
        if result.unique_id:
            person = self.by_uri[result.unique_id]
        else:
            for candidate, method, score in result.candidates:
                self.result.candidates.append({
                    "file": file_label, "subject": "", "element_id": ref, "name": name, "method": method,
                    "score": f"{score:.3f}", "candidate_unique_id": candidate.unique_id, "candidate_name": candidate.name,
                })
            key = name_key(name)
            person = self.by_key.get(key)
            if person is None:
                if self.ids is not None:
                    uri = self.ids.assign(key, {p.unique_id for p in self.sheet} | set(self.by_uri))
                    person = MergedPerson(uri=uri, name=name, match=kind, unique_id=uri, assigned=True)
                else:
                    uri = f"by-name/{ref or key}"
                    if uri in self.by_uri:          # same id, different name: keep both apart
                        uri = f"by-name/{key}"
                    person = MergedPerson(uri=uri, name=name, match=kind)
                self.by_uri[uri] = person
                self.by_key[key] = person
                self.result.persons.append(person)
        if name_key(name) != name_key(person.name):
            person.variants.setdefault(name, kind)
        return person

    def _add_fields(self, person: MergedPerson, row: Element, kind: str) -> None:
        for tag, target in FIELDS.items():
            value = " ".join((row.findtext(tag) or "").split()) if target in {"birth_place", "death_place", "birth_date", "death_date"} \
                else (row.findtext(tag) or "").strip()
            if not value:
                continue
            if target not in person.fields:
                person.fields[target] = (value, kind)
            elif person.fields[target][0] != value:
                kept_value, kept_source = person.fields[target]
                self.result.conflicts.append({
                    "uri": person.uri, "name": person.name, "field": target, "kept_value": kept_value,
                    "kept_source": kept_source, "other_value": value, "other_source": kind,
                })

    def _count(self, kind: str) -> None:
        self.result.counts[kind] = self.result.counts.get(kind, 0) + 1

    # --- output ---------------------------------------------------------------------------------

    def to_xml(self) -> ElementTree:
        root = Element("persons")
        for person in self.result.persons:
            element = SubElement(root, "person", {"uri": person.uri, "match": person.match})
            if person.unique_id:
                SubElement(element, "unique_id", {"assigned": "true"} if person.assigned else {}).text = person.unique_id
            SubElement(element, "name").text = person.name
            for variant, kind in person.variants.items():
                SubElement(element, "name_variant", {"source": kind}).text = variant
            for target in FIELDS.values():
                if target in person.fields:
                    value, kind = person.fields[target]
                    SubElement(element, target, {"source": kind}).text = value
            for occupation_id, kind in person.occupations.items():
                SubElement(element, "occupation", {"id": occupation_id, "source": kind})
            for source in person.sources:
                SubElement(element, "source", source)
        indent(root)
        return ElementTree(root)


def detect_kind(root: Element) -> str:
    if root.tag == "scheda" and root.find("row/Unique_ID") is not None:
        return "sheet"
    if root.tag == "persons" and root.find("person/name") is not None:
        return "text"
    if root.tag == "persons" and root.find("row") is not None:
        return "rows"
    return ""


def write_csv(path: Path, fields: Iterable[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows)


def merge_files(
    sheets: list[Path],
    others: list[Path],
    output: Path,
    reconciliation_path: Path | None = None,
    candidates_path: Path | None = None,
    conflicts_path: Path | None = None,
    ids_path: Path | None = None,
) -> MergeResult:
    from lynx.persons.ids import IdRegistry

    ids = IdRegistry(ids_path) if ids_path is not None else None
    merger = PersonMerger(Reconciliation.load(reconciliation_path), ids=ids)
    for path in sheets:
        merger.add_file(path, "sheet")
    for path in others:
        merger.add_file(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    merger.to_xml().write(output, encoding="utf-8", xml_declaration=True)
    if ids is not None:
        ids.save()
    if candidates_path is not None:
        write_candidates(candidates_path, merger.result.candidates)
    if conflicts_path is not None:
        write_csv(conflicts_path, CONFLICT_FIELDS, merger.result.conflicts)
    return merger.result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Merge the spreadsheet persons, persons.xml from entity-extraction and other person lists "
        "(e.g. artwork authors) into one persons XML for mappings/e21_persons.yaml."
    )
    parser.add_argument("--sheet", type=Path, action="append", default=[], required=True,
                        help="Spreadsheet main XML (Unique_ID, Name_Surname); repeatable.")
    parser.add_argument("--persons", type=Path, action="append", default=[],
                        help="Other person list: persons.xml from entity-extraction or a <persons><row> list "
                        "such as the artwork person.xml; repeatable, in priority order.")
    parser.add_argument("--out", type=Path, required=True, help="Merged persons XML to write.")
    parser.add_argument("--reconcile", type=Path, help="Reconciliation YAML (person_reconciliation.yaml in the registries folder).")
    parser.add_argument("--candidates", type=Path, help="CSV of possible matches; defaults to <out>_person_candidates.csv.")
    parser.add_argument("--conflicts", type=Path, help="CSV of differing field values; defaults to <out>_conflicts.csv.")
    parser.add_argument("--ids", type=Path, help="Id registry YAML (person_ids.yaml in the registries folder): persons without a "
                        "spreadsheet Unique_ID get a random one, stored there and reused on later runs.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Detailed logging.")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    candidates = args.candidates or args.out.with_name(f"{args.out.stem}_person_candidates.csv")
    conflicts = args.conflicts or args.out.with_name(f"{args.out.stem}_conflicts.csv")
    try:
        result = merge_files(args.sheet, args.persons, args.out, args.reconcile, candidates, conflicts, args.ids)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Wrote {args.out}: {result}")
    print(f"Wrote {len(result.candidates)} candidate match(es) to {candidates} and {len(result.conflicts)} conflict(s) to {conflicts}")
    return 0
