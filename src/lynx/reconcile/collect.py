"""Collect every person (E21) and place (E53) of the RDF of the latest runs, with its context."""

from __future__ import annotations

import logging
from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from lynx.reconcile.model import PERSON, PLACE, Entity, authority_of, first_year, parse_point

LOGGER = logging.getLogger(__name__)
CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
GEO = Namespace("http://www.opengis.net/ont/geosparql#")
LYNX = "http://www.lynx.com/resource/"
PRIMARY_APPELLATION = URIRef("http://www.researchspace.org/resource/system/vocab/resource_type/primary_appellation")
LANGUAGE_ORDER = ("it", "", "en")       # Italian, then no language, then English, then any other
# Only RDF suffixes: the stage folders also hold plain XML exports (.xml), which are not RDF.
RDF_SUFFIXES = {".rdf": "xml", ".owl": "xml", ".ttl": "turtle", ".nt": "nt", ".trig": "trig", ".nq": "nquads"}
STAGES = ("3_rdf", "4_places")
KIND_CLASSES = {PERSON: CRM.E21_Person, PLACE: CRM.E53_Place}
MAX_CONTEXT = 5


def latest_run(dataset_dir: Path) -> Path | None:
    """The folder of the latest run of a dataset (``latest`` symlink, or ``latest.txt`` with its name)."""

    latest = dataset_dir / "latest"
    if latest.is_dir():
        return latest
    note = dataset_dir / "latest.txt"
    if note.is_file():
        run = dataset_dir / note.read_text(encoding="utf-8").strip()
        return run if run.is_dir() else None
    return None


def rdf_files(output_dir: Path, datasets: list[str]) -> list[tuple[str, Path]]:
    """(dataset, file) for every RDF file of the latest run of each dataset."""

    files = []
    for name in datasets:
        run = latest_run(output_dir / name)
        if run is None:
            LOGGER.warning("%s: no run in %s (lynx run %s)", name, output_dir / name, name)
            continue
        for stage in STAGES:
            for path in sorted((run / stage).rglob("*")) if (run / stage).is_dir() else []:
                if path.is_file() and path.suffix in RDF_SUFFIXES:
                    files.append((name, path))
    return files


def load(path: Path) -> Graph:
    fmt = RDF_SUFFIXES[path.suffix]
    if fmt in {"trig", "nquads"}:
        from rdflib import Dataset

        dataset = Dataset()
        dataset.parse(path, format=fmt)
        graph = Graph()
        for s, p, o, _ in dataset.quads((None, None, None, None)):
            graph.add((s, p, o))
        return graph
    graph = Graph()
    graph.parse(path, format=fmt)
    return graph


class GraphReader:
    """Names and context of the nodes of one graph."""

    def __init__(self, graph: Graph):
        self.g = graph

    def texts(self, node, *predicates) -> list[str]:
        return [str(o).strip() for p in predicates for o in self.g.objects(node, p)
                if isinstance(o, Literal) and str(o).strip()]

    def names(self, node) -> list[str]:
        names = self.texts(node, RDFS.label, SKOS.prefLabel)
        for appellation in self.g.objects(node, CRM.P1_is_identified_by):
            if (appellation, RDF.type, CRM.E42_Identifier) in self.g:
                continue
            names += self.texts(appellation, SKOS.prefLabel, RDFS.label, CRM.P190_has_symbolic_content)
        return list(dict.fromkeys(n for n in names if not n.isdigit()))

    def display_name(self, node) -> str:
        """The name to show: Italian first, then without language, then English, then any other."""

        found: list[Literal] = []
        for predicate in (RDFS.label, SKOS.prefLabel):
            found += [o for o in self.g.objects(node, predicate) if isinstance(o, Literal)]
        for appellation in self.g.objects(node, CRM.P1_is_identified_by):
            if (appellation, RDF.type, CRM.E42_Identifier) in self.g:
                continue
            for predicate in (SKOS.prefLabel, RDFS.label, CRM.P190_has_symbolic_content):
                found += [o for o in self.g.objects(appellation, predicate) if isinstance(o, Literal)]
        found = [o for o in found if str(o).strip() and not str(o).strip().isdigit()]

        def order(literal: Literal) -> int:
            language = (literal.language or "").lower()
            return LANGUAGE_ORDER.index(language) if language in LANGUAGE_ORDER else len(LANGUAGE_ORDER)
        return str(min(found, key=order)).strip() if found else ""

    def has_primary_appellation(self, node) -> bool:
        return any((appellation, CRM.P2_has_type, PRIMARY_APPELLATION) in self.g
                   for appellation in self.g.objects(node, CRM.P1_is_identified_by))

    def name(self, node) -> str:
        names = self.names(node)
        return names[0] if names else ""

    def linked(self, node) -> dict[str, str]:
        """Authority ids already in the graph: owl:sameAs, or an E42 typed lynx:wikidata / lynx:gnd ..."""

        found: dict[str, str] = {}
        for other in self.g.objects(node, OWL.sameAs):
            authority = authority_of(str(other))
            if authority:
                found.setdefault(*authority)
        for identifier in self.g.objects(node, CRM.P1_is_identified_by):
            for kind in self.g.objects(identifier, CRM.P2_has_type):
                authority = str(kind)[len(LYNX):] if str(kind).startswith(LYNX) else ""
                value = self.texts(identifier, RDFS.label, CRM.P190_has_symbolic_content)
                if authority in {"wikidata", "gnd", "viaf", "ulan", "tgn", "geonames"} and value:
                    found.setdefault(authority, value[0])
        return found

    def year(self, event) -> int | None:
        for span in self.g.objects(event, CRM["P4_has_time-span"]):
            for text in self.texts(span, CRM.P82a_begin_of_the_begin, CRM.P82_at_some_time_within,
                                   CRM.P82b_end_of_the_end, RDFS.label):
                year = first_year(text)
                if year is not None:
                    return year
        return None

    def person(self, node, entity: Entity) -> None:
        for predicate, attribute in ((CRM.P98i_was_born, "birth"), (CRM.P100i_died_in, "death")):
            for event in self.g.objects(node, predicate):
                if getattr(entity, attribute) is None:
                    setattr(entity, attribute, self.year(event))
                entity.places += [self.name(p) for p in self.g.objects(event, CRM.P7_took_place_at) if self.name(p)]
        works = []
        for activity in self.g.subjects(CRM.P14_carried_out_by, node):
            works += [self.name(w) for w in self.g.subjects(CRM.P108i_was_produced_by, activity) if self.name(w)]
        entity.context += [f"opera: {w}" for w in dict.fromkeys(works)][:MAX_CONTEXT]
        entity.places = list(dict.fromkeys(entity.places))

    def place(self, node, entity: Entity) -> None:
        for definition in list(self.g.objects(node, CRM.P168_place_is_defined_by)) + [
                wkt for geometry in self.g.objects(node, GEO.hasGeometry) for wkt in self.g.objects(geometry, GEO.asWKT)]:
            texts = [str(definition)] + self.texts(definition, RDFS.label)
            entity.point = next((p for p in map(parse_point, texts) if p), None)
            if entity.point:
                break
        entity.within = list(dict.fromkeys(self.name(p) for p in self.g.objects(node, CRM.P89_falls_within) if self.name(p)))
        kinds = [self.name(t) or str(t).rsplit("/", 1)[-1] for t in self.g.objects(node, CRM.P2_has_type)]
        entity.context += [f"tipo: {k}" for k in dict.fromkeys(kinds) if k][:MAX_CONTEXT]


def collect(files: list[tuple[str, Path]]) -> tuple[list[Entity], Graph]:
    """Every E21 / E53 of the files (one entity per URI, merged across datasets) and the union graph."""

    union = Graph()
    found_in: dict[str, list[str]] = {}
    for dataset, path in files:
        try:
            graph = load(path)
        except Exception as exc:                     # one broken file must not stop the others
            LOGGER.warning("Skipped %s: %s", path, exc)
            continue
        for kind_class in KIND_CLASSES.values():
            for subject in graph.subjects(RDF.type, kind_class):
                if isinstance(subject, URIRef):
                    found_in.setdefault(str(subject), [])
                    if dataset not in found_in[str(subject)]:
                        found_in[str(subject)].append(dataset)
        union += graph
    reader = GraphReader(union)
    entities = []
    for kind, kind_class in KIND_CLASSES.items():
        for subject in sorted(set(union.subjects(RDF.type, kind_class)), key=str):
            if not isinstance(subject, URIRef) or authority_of(str(subject)):
                continue                             # authority URIs typed by a mapping are not ours
            entity = Entity(str(subject), kind, names=reader.names(subject), linked=reader.linked(subject),
                            datasets=found_in.get(str(subject), []), label=reader.display_name(subject),
                            has_primary=reader.has_primary_appellation(subject))
            (reader.person if kind == PERSON else reader.place)(subject, entity)
            entities.append(entity)
    return entities, union
