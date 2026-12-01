"""Link the persons found by entity extraction to the persons of the spreadsheet.

The spreadsheet (main XML, one ``<row>`` per person with ``Unique_ID`` and
``Name_Surname``) is the authority. Persons mentioned in free text appear in

- the entities XML (``<name>_entities.xml``): ``/scheda/row/Persons/Person`` with a ``<Name>``;
- the timeline XML of the entity-extraction project: ``/persons/person//participant``
  with the name as text;
- the person list of the entity-extraction project (``persons.xml``): ``/persons/person``
  with an ``id`` and a ``<name>`` (``subject="true"`` marks the subject of a biography).

Each of those elements gets a ``match`` attribute and, when it is linked, a
``unique_id`` attribute that the RDF mappings use to mint ``person/{Unique_ID}``
instead of ``person/by-name/{id}``:

- ``config``: listed in the reconciliation file (``reconcile:`` section);
- ``exact``: the normalized name equals exactly one spreadsheet name;
- ``self``: an exact or config match on the subject of the same row (kept, but flagged);
- ``candidate``: a possible match (initials, fuzzy, or an ambiguous exact name). Not
  linked; written to the candidates CSV for review, then promoted via ``reconcile:``;
- ``none``: no match; the person stays a text-only ``by-name`` person.

With an id registry (``--ids``, see lynx.persons.ids) the persons that are not linked
(``candidate`` and ``none``) get the random Unique_ID stored for their normalized name and
``assigned="true"``, so every person has a ``unique_id`` and a ``person/{Unique_ID}`` URI.

Ids or names listed under ``distinct:`` are never linked automatically (homonyms).
Matching is deterministic, so re-running on the same input gives the same output.
"""

from __future__ import annotations

import argparse
import csv
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable, Iterator
from xml.etree.ElementTree import Element, ElementTree, TreeBuilder, XMLParser

LOGGER = logging.getLogger(__name__)

DEFAULT_FUZZY_THRESHOLD = 0.88
MATCH_ATTRIBUTES = ("unique_id", "match", "assigned")
CANDIDATE_FIELDS = ("file", "subject", "element_id", "name", "method", "score", "candidate_unique_id", "candidate_name")
PARTICLES = {"de", "di", "da", "del", "della", "dei", "degli", "van", "von", "der", "den", "le", "la"}


def name_tokens(name: str) -> list[str]:
    """Lower-case ASCII tokens of a name; 'Rossi, Giovanni' becomes ['giovanni', 'rossi']."""

    if "," in name:
        surname, _, given = name.partition(",")
        name = f"{given} {surname}"
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return [token for token in re.split(r"[^a-z0-9]+", ascii_name.lower()) if token]


def name_key(name: str) -> str:
    """Normalized key of a name, independent of case, accents, punctuation and 'Surname, Name' order."""

    return "-".join(name_tokens(name))


def reference_key(reference: str) -> str:
    """Key of a config entry: an extracted id ('person-g-rossi') or a name ('G. Rossi')."""

    reference = reference.strip()
    if reference.startswith("person-"):
        reference = reference[len("person-"):]
    return name_key(reference)


@dataclass
class SpreadsheetPerson:
    unique_id: str
    name: str


@dataclass
class Match:
    method: str
    unique_id: str = ""
    score: float = 1.0
    candidates: list[tuple[SpreadsheetPerson, str, float]] = field(default_factory=list)


@dataclass
class Reconciliation:
    """Manual decisions from the reconciliation YAML file."""

    links: dict[str, str] = field(default_factory=dict)
    distinct: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, path: Path | None) -> "Reconciliation":
        if path is None:
            return cls()
        import yaml

        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid YAML in {path}: {exc}") from exc
        if not isinstance(document, dict):
            raise ValueError(f"{path} must be a YAML object with 'reconcile' and/or 'distinct'.")
        links = document.get("reconcile") or {}
        distinct = document.get("distinct") or []
        if not isinstance(links, dict) or not isinstance(distinct, list):
            raise ValueError(f"{path}: 'reconcile' must be a mapping and 'distinct' a list.")
        return cls(
            links={reference_key(str(key)): str(value).strip() for key, value in links.items() if str(value).strip()},
            distinct={reference_key(str(item)) for item in distinct},
        )


class PersonIndex:
    """Spreadsheet persons indexed by normalized name."""

    def __init__(self, persons: Iterable[SpreadsheetPerson]):
        self.persons: dict[str, SpreadsheetPerson] = {}
        self.by_key: dict[str, list[SpreadsheetPerson]] = {}
        for person in persons:
            if person.unique_id in self.persons:
                LOGGER.warning("Duplicate Unique_ID %s in the spreadsheet; keeping the first row.", person.unique_id)
                continue
            self.persons[person.unique_id] = person
            for key in self.keys(person.name):
                bucket = self.by_key.setdefault(key, [])
                if person not in bucket:
                    bucket.append(person)

    @staticmethod
    def keys(name: str) -> list[str]:
        """The name as written and, for two-token names, the swapped order ('Rossi Giovanni')."""

        tokens = name_tokens(name)
        if not tokens:
            return []
        keys = ["-".join(tokens)]
        if len(tokens) == 2:
            keys.append("-".join(reversed(tokens)))
        return keys

    @classmethod
    def from_main_xml(cls, root: Element) -> "PersonIndex":
        persons = []
        for row in root.iter("row"):
            unique_id = (row.findtext("Unique_ID") or "").strip()
            name = (row.findtext("Name_Surname") or "").strip()
            if unique_id and name:
                persons.append(SpreadsheetPerson(unique_id, name))
        return cls(persons)

    def __len__(self) -> int:
        return len(self.persons)


class PersonMatcher:
    def __init__(self, index: PersonIndex, reconciliation: Reconciliation, fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD):
        self.index = index
        self.reconciliation = reconciliation
        self.fuzzy_threshold = fuzzy_threshold
        for key, unique_id in reconciliation.links.items():
            if unique_id not in index.persons:
                LOGGER.warning("Reconciliation entry %r points to unknown Unique_ID %s.", key, unique_id)

    def match(self, name: str, element_id: str = "") -> Match:
        keys = [key for key in (reference_key(element_id) if element_id else "", name_key(name)) if key]
        for key in keys:
            unique_id = self.reconciliation.links.get(key)
            if unique_id and unique_id in self.index.persons:
                return Match("config", unique_id)
        if not keys:
            return Match("none", score=0.0)

        if any(key in self.reconciliation.distinct for key in keys):
            return Match("none", score=0.0)
        exact = self.index.by_key.get(name_key(name), [])
        if len(exact) == 1:
            return Match("exact", exact[0].unique_id)
        candidates: list[tuple[SpreadsheetPerson, str, float]] = [(person, "exact-ambiguous", 1.0) for person in exact]

        seen = {person.unique_id for person, _, _ in candidates}
        for person, method, score in self.similar(name):
            if person.unique_id not in seen:
                seen.add(person.unique_id)
                candidates.append((person, method, score))
        if candidates:
            candidates.sort(key=lambda item: (-item[2], item[0].unique_id))
            return Match("candidate", score=candidates[0][2], candidates=candidates)
        return Match("none", score=0.0)

    def similar(self, name: str) -> Iterator[tuple[SpreadsheetPerson, str, float]]:
        """Initials-compatible names in either direction ('G. Rossi' ~ 'Giovanni Rossi') and fuzzy matches."""

        tokens = name_tokens(name)
        key = "-".join(tokens)
        for person in self.index.persons.values():
            other = name_tokens(person.name)
            if initials_compatible(tokens, other) or initials_compatible(other, tokens):
                yield person, "initials", 0.9
                continue
            score = max(SequenceMatcher(None, key, other_key).ratio() for other_key in PersonIndex.keys(person.name))
            if score >= self.fuzzy_threshold:
                yield person, "fuzzy", round(score, 3)


def initials_compatible(tokens: list[str], other: list[str]) -> bool:
    """Same surname (last token) and every other token is the full word or its initial, in order."""

    tokens = [token for token in tokens if token not in PARTICLES]
    other = [token for token in other if token not in PARTICLES]
    if len(tokens) < 2 or len(other) < 2 or tokens[-1] != other[-1] or tokens == other:
        return False
    given, other_given = tokens[:-1], other[:-1]
    if len(given) > len(other_given):
        return False
    if not any(len(token) == 1 for token in given):
        return False
    return all(token == word or (len(token) == 1 and word.startswith(token)) for token, word in zip(given, other_given))


@dataclass
class Target:
    """One mentioned-person element in an extraction XML, with the subject of its row or person."""

    element: Element
    name: str
    element_id: str
    subject: str


def iter_targets(root: Element) -> Iterator[Target]:
    """Persons to reconcile: entities XML (<row>/<Persons>/<Person>), timeline XML (<person>//<participant>)
    and persons.xml (<persons>/<person> with <name>)."""

    for row in root.iter("row"):
        subject = (row.findtext("Unique_ID") or "").strip()
        for persons in row.findall("Persons"):
            for person in persons.findall("Person"):
                yield Target(person, (person.findtext("Name") or "").strip(), person.get("id", ""), subject)
    for person in root.iter("person"):
        if person.find("unique_id") is not None:
            # Timeline XML: one <person> per spreadsheet row, mentioned persons are <participant>s.
            subject = (person.findtext("unique_id") or "").strip()
            for participant in person.iter("participant"):
                yield Target(participant, "".join(participant.itertext()).strip(), participant.get("id", ""), subject)
        elif person.find("name") is not None:
            # persons.xml: every person found in the texts, subjects included.
            yield Target(person, (person.findtext("name") or "").strip(), person.get("id", ""), "")


@dataclass
class Summary:
    counts: dict[str, int] = field(default_factory=dict)
    candidates: list[dict[str, str]] = field(default_factory=list)

    def add(self, method: str) -> None:
        self.counts[method] = self.counts.get(method, 0) + 1

    assigned: int = 0                                      # unlinked persons given a registry Unique_ID

    def __str__(self) -> str:
        count = self.counts.get
        total = sum(self.counts.values())
        linked = count("config", 0) + count("exact", 0) + count("self", 0)
        parts = [f"{total} persons mentioned",
                 f"{linked} linked to the sheet (config: {count('config', 0)}, exact: {count('exact', 0)}, self: {count('self', 0)})"]
        if self.assigned:
            parts.append(f"{self.assigned} not in the sheet, with their id from the id registry")
        unlinked = total - linked - self.assigned
        if unlinked:
            parts.append(f"{unlinked} without id")
        parts.append(f"{count('candidate', 0)} with candidates to review")
        return "; ".join(parts)


def reconcile_tree(root: Element, matcher: PersonMatcher, file_label: str = "", ids=None) -> Summary:
    """Set unique_id/match on every mentioned person of an extraction XML tree, in place.

    With ``ids`` (an IdRegistry), unlinked persons get their registry Unique_ID and assigned="true".
    """

    summary = Summary()
    for target in iter_targets(root):
        for attribute in MATCH_ATTRIBUTES:
            target.element.attrib.pop(attribute, None)
        result = matcher.match(target.name, target.element_id)
        method = result.method
        if result.unique_id:
            if result.unique_id == target.subject:
                method = "self"
            target.element.set("unique_id", result.unique_id)
        elif ids is not None and name_key(target.name):
            target.element.set("unique_id", ids.assign(name_key(target.name), matcher.index.persons.keys()))
            target.element.set("assigned", "true")
            summary.assigned += 1
        target.element.set("match", method)
        summary.add(method)
        for person, candidate_method, score in result.candidates:
            summary.candidates.append({
                "file": file_label,
                "subject": target.subject,
                "element_id": target.element_id,
                "name": target.name,
                "method": candidate_method,
                "score": f"{score:.3f}",
                "candidate_unique_id": person.unique_id,
                "candidate_name": person.name,
            })
    return summary


def parse(path: Path) -> ElementTree:
    """Parse XML keeping comments, so rewriting a file does not drop them."""

    parser = XMLParser(target=TreeBuilder(insert_comments=True))
    try:
        with path.open("rb") as handle:
            parser.feed(handle.read())
        return ElementTree(parser.close())
    except (OSError, SyntaxError) as exc:
        raise ValueError(f"Could not read XML {path}: {exc}") from exc


def write_candidates(path: Path, candidates: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_FIELDS)
        writer.writeheader()
        writer.writerows(candidates)


def reconcile_file(
    main_xml: Path,
    xml_path: Path,
    output_path: Path,
    reconciliation_path: Path | None = None,
    candidates_path: Path | None = None,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
    ids_path: Path | None = None,
) -> Summary:
    """Reconcile one extraction XML against the spreadsheet main XML and write the result."""

    from lynx.persons.ids import IdRegistry

    index = PersonIndex.from_main_xml(parse(main_xml).getroot())
    if not len(index):
        raise ValueError(f"{main_xml} has no rows with Unique_ID and Name_Surname.")
    matcher = PersonMatcher(index, Reconciliation.load(reconciliation_path), fuzzy_threshold)
    tree = parse(xml_path)
    ids = IdRegistry(ids_path) if ids_path is not None else None
    summary = reconcile_tree(tree.getroot(), matcher, xml_path.name, ids)
    if ids is not None:
        ids.save()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output_path, encoding="utf-8", xml_declaration=True)
    if candidates_path is not None:
        write_candidates(candidates_path, summary.candidates)
    return summary


def default_candidates_path(output_path: Path) -> Path:
    return output_path.with_name(f"{output_path.stem}_person_candidates.csv")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Link persons mentioned in an entities or timeline XML to the spreadsheet persons (Unique_ID)."
    )
    parser.add_argument("--main", type=Path, required=True, help="Main person XML from workflow 1 (Unique_ID, Name_Surname).")
    parser.add_argument(
        "--xml", type=Path, required=True,
        help="XML to reconcile: entities XML (<name>_entities.xml), timeline XML, or persons.xml from entity-extraction.",
    )
    parser.add_argument("--out", type=Path, help="Output XML; defaults to <xml>_reconciled.xml. May equal --xml.")
    parser.add_argument("--reconcile", type=Path, help="Reconciliation YAML (person_reconciliation.yaml in the registries folder).")
    parser.add_argument("--candidates", type=Path, help="CSV of possible matches to review; defaults to <out>_person_candidates.csv.")
    parser.add_argument("--ids", type=Path, help="Id registry YAML (person_ids.yaml in the registries folder): unlinked persons get "
                        "a random Unique_ID, stored there and reused on later runs.")
    parser.add_argument("--place-uris", type=Path, help="place_uris.yaml of a places run: set uri on the <place> "
                        "elements of a timeline, so e21_timeline.yaml uses the E53 URIs.")
    parser.add_argument(
        "--fuzzy-threshold",
        type=float,
        default=DEFAULT_FUZZY_THRESHOLD,
        help=f"Minimum similarity (0-1) for fuzzy candidates; default {DEFAULT_FUZZY_THRESHOLD}.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Detailed logging.")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    if not 0 < args.fuzzy_threshold <= 1:
        parser.error("--fuzzy-threshold must be in (0, 1].")
    output_path = args.out or args.xml.with_name(f"{args.xml.stem}_reconciled{args.xml.suffix}")
    candidates_path = args.candidates or default_candidates_path(output_path)
    try:
        summary = reconcile_file(args.main, args.xml, output_path, args.reconcile, candidates_path,
                                 args.fuzzy_threshold, args.ids)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Wrote {output_path} ({summary})")
    print(f"Wrote {len(summary.candidates)} candidate match(es) to {candidates_path}")
    if args.place_uris:
        from lynx.places.ids import read_place_uris, set_place_uris

        linked, missing = set_place_uris(output_path, read_place_uris(args.place_uris))
        print(f"Places: {linked} with their URI" + (f"; not in {args.place_uris.name}: {', '.join(missing)}" if missing else ""))
    return 0
