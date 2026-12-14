"""Add places from a source XML to an existing CIDOC-CRM RDF file.

Each <place> in the source XML is reconciled with an existing E53_Place (or site)
either through a mapping file or by matching its English or Italian label. Places
that are not found are added as new E53_Place entities, with English and Italian
appellations and coordinates from a local GeoNames dump.

--uris-out writes the URI of every place (place_uris.yaml); lynx run person sets them on the
places of the timeline, so e21_timeline.rdf uses the E53 URIs directly. --timeline still
rewrites the place URIs of an existing timeline RDF.

Usage:
    lynx places --rdf e53.rdf --places places.xml --geonames allCountries.txt
        --reconcile registries/place_reconciliation.yaml --ids registries/place_ids.yaml
        --out e53_with_places.rdf --uris-out place_uris.yaml
"""

from __future__ import annotations

import argparse
import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote
from xml.sax.saxutils import quoteattr

import yaml
from lxml import etree
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, RDFS, SKOS

from lynx.places.ids import PlaceIds, write_place_uris
from lynx.rdf.mapper import NESTING_DEPTH, RDF_ROOT

CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
LYNX = Namespace("http://www.lynx.com/resource/")
DEFAULT_MODEL = "Helsinki-NLP/opus-mt-en-it"

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class SourcePlace:
    place_id: str
    name: str
    lang: str = "en"  # language of the name: "en" (translated to Italian) or "it"


@dataclass(frozen=True)
class GeoMatch:
    geonames_id: str
    name: str
    country: str
    point: str  # WKT in CRM form: POINT(lon lat)


@dataclass
class Resolution:
    place: SourcePlace
    italian: str
    entity: URIRef
    is_new: bool


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.replace("’", "'"))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


def read_places(path: Path) -> list[SourcePlace]:
    root = etree.parse(str(path)).getroot()
    places = []
    for element in root.iter("place"):
        name = (element.findtext("name") or "").strip()
        if not name:
            LOGGER.warning("Skipping place %r without a name", element.get("id"))
            continue
        places.append(SourcePlace(element.get("id"), name, element.get("lang") or "en"))
    return places


@dataclass(frozen=True)
class Reconciliation:
    targets: dict[str, URIRef]  # source place id -> existing RDF entity
    geonames_ids: dict[str, str]  # source place id -> GeoNames id, when the name is ambiguous


def read_reconciliation(path: Path | None) -> Reconciliation:
    if path is None:
        return Reconciliation({}, {})
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    targets = {place_id: URIRef(target) for place_id, target in (data.get("reconcile") or {}).items()}
    geonames_ids = {place_id: str(geo_id) for place_id, geo_id in (data.get("geonames") or {}).items()}
    return Reconciliation(targets, geonames_ids)


def label_index(graph: Graph) -> dict[str, URIRef]:
    """Map each normalized label of an existing E53_Place to its entity."""
    index: dict[str, URIRef] = {}
    for entity in graph.subjects(RDF.type, CRM.E53_Place):
        for label in entity_labels(graph, entity):
            index.setdefault(normalize(label), entity)
    return index


def entity_labels(graph: Graph, entity: URIRef) -> list[str]:
    labels = []
    for appellation in graph.objects(entity, CRM.P1_is_identified_by):
        for predicate in (SKOS.prefLabel, RDFS.label):
            labels.extend(str(value) for value in graph.objects(appellation, predicate))
    return labels


def italian_name(translate: Callable[[str], str], name: str) -> str:
    """Return the Italian name, or the original name when the model output is not a clean phrase.

    The model appends boilerplate to many proper nouns (e.g. "MarburgCity name (optional...)").
    """
    candidate = translate(name).strip()
    is_boilerplate = candidate.startswith(name) and candidate != name
    if not candidate or is_boilerplate or len(candidate) > 2 * len(name) + 10:
        LOGGER.warning("Keeping %r as Italian name: translation %r is not a clean phrase", name, candidate)
        return name
    return candidate


CITY_CODES = {"PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5", "PPLG"}


def feature_rank(feature_class: str, code: str, population: int) -> int:
    """Lower is better among GeoNames records with the same name.

    A city beats the administrative division named after it: Firenze is the city (PPLA), not the
    province (ADM2, more inhabitants, its point in the middle of the province) or the comune (ADM3).
    A region (ADM1) beats a hamlet with its name (Toscana), but not a capital or a seat (Madrid).
    """

    if feature_class == "A" and code.startswith("PCL"):
        return 0                                   # countries
    if feature_class == "P" and code in CITY_CODES:
        return 1                                   # capitals and seats of administrative divisions
    if (feature_class == "A" and code == "ADM1") or (feature_class == "P" and population > 0):
        return 2                                   # regions, inhabited places
    if feature_class == "P":
        return 3                                   # places without population data
    if feature_class == "A":
        return 4                                   # provinces, comuni and the other divisions
    return 5                                       # mountains, rivers, sites ...


def find_geonames(path: Path, names: set[str], geonames_ids: set[str],
                  italian: set[str] = frozenset()) -> tuple[dict[str, GeoMatch], dict[str, GeoMatch]]:
    """Stream GeoNames; return the best match per name and the match per requested id.

    Primary names beat alternate names, then the kind of feature (``feature_rank``), then larger
    population wins. For Italian names (``italian``) an alternate name of a place in Italy counts as
    primary: "Roma" is Rome (alternate name), not Roma, Queensland; so does every name of a country
    ("Italy" is the Italian Republic, not Italy, Texas).
    """
    italian_keys = {normalize(name) for name in italian}
    wanted = {normalize(name): name for name in names}
    prefilter = [name.lower() for name in names]
    best: dict[str, tuple[tuple, GeoMatch]] = {}
    by_id: dict[str, GeoMatch] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            lowered = line.lower()
            if not any(term in lowered for term in prefilter) and line.split("\t", 1)[0] not in geonames_ids:
                continue
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 15:
                continue
            match = GeoMatch(cols[0], cols[1], cols[8], f"POINT({cols[5]} {cols[4]})")
            if cols[0] in geonames_ids:
                by_id[cols[0]] = match
            primary = {normalize(cols[1]), normalize(cols[2])}
            alternates = {normalize(alt) for alt in cols[3].split(",")} if cols[3] else set()
            rank_of_feature = feature_rank(cols[6], cols[7], int(cols[14] or 0))
            population = int(cols[14] or 0)
            for key in wanted.keys() & (primary | alternates):
                # a country is known by its alternate names: Italy, not Italian Republic
                is_country = cols[6] == "A" and cols[7].startswith("PCL")
                tier = 0 if key in primary or is_country or (key in italian_keys and cols[8] == "IT") else 1
                rank = (tier, rank_of_feature, -population)
                if key not in best or rank < best[key][0]:
                    best[key] = (rank, match)
    return {wanted[key]: match for key, (_, match) in best.items()}, by_id


def has_label(graph: Graph, entity: URIRef, label: str) -> bool:
    return any(normalize(existing) == normalize(label) for existing in entity_labels(graph, entity))


def add_appellation(graph: Graph, entity: URIRef, label: str, lang: str) -> None:
    appellation = URIRef(f"{entity}/{quote(label)}")
    graph.add((entity, CRM.P1_is_identified_by, appellation))
    graph.add((appellation, RDF.type, CRM.E41_Appellation))
    graph.add((appellation, SKOS.prefLabel, Literal(label, lang=lang)))


PLACE_NUMBER = re.compile(r"/place/(\d+)$")


def next_place_number(graph: Graph) -> int:
    """Next free number in the existing place/N URIs, so new places continue the sequence."""
    numbers = [
        int(match.group(1))
        for entity in graph.subjects(RDF.type, CRM.E53_Place)
        if (match := PLACE_NUMBER.search(str(entity)))
    ]
    return max(numbers, default=0) + 1


def resolve(
    graph: Graph,
    place: SourcePlace,
    reconciliation: dict[str, URIRef],
    translate: Callable[[str], str],
    new_entity: URIRef,
) -> Resolution:
    italian = place.name if place.lang == "it" else italian_name(translate, place.name)
    if place.place_id in reconciliation:
        return Resolution(place, italian, reconciliation[place.place_id], is_new=False)
    index = label_index(graph)
    for label in (place.name, italian):
        if normalize(label) in index:
            return Resolution(place, italian, index[normalize(label)], is_new=False)
    return Resolution(place, italian, new_entity, is_new=True)


def apply(graph: Graph, resolution: Resolution, geo: GeoMatch | None) -> str:
    place, entity = resolution.place, resolution.entity
    if resolution.is_new:
        if (entity, RDF.type, CRM.E53_Place) not in graph:
            graph.add((entity, RDF.type, CRM.E53_Place))
            place_type = LYNX["place/place"]
            graph.add((entity, CRM.P2_has_type, place_type))
            graph.add((place_type, RDF.type, CRM.E55_Type))
    elif (entity, RDF.type, CRM.E53_Place) not in graph:
        raise ValueError(f"Reconciliation target {entity} is not an E53_Place in the RDF")

    if place.lang == "it":
        if not has_label(graph, entity, place.name):
            add_appellation(graph, entity, place.name, "it")
        if geo and not has_label(graph, entity, geo.name):
            add_appellation(graph, entity, geo.name, "en")   # GeoNames name, e.g. Florence for Firenze
    else:
        if not has_label(graph, entity, place.name):
            add_appellation(graph, entity, place.name, "en")
        if not has_label(graph, entity, resolution.italian):
            add_appellation(graph, entity, resolution.italian, "it")

    if geo and (entity, CRM.P168_place_is_defined_by, None) not in graph:
        graph.add((entity, CRM.P168_place_is_defined_by, Literal(geo.point)))

    if resolution.is_new:
        return "added"
    return "reconciled"


def add_places(
    graph: Graph,
    places: list[SourcePlace],
    reconciliation: Reconciliation,
    geonames_path: Path | None,
    translate: Callable[[str], str],
    ids: PlaceIds | None = None,
) -> list[tuple[SourcePlace, str, GeoMatch | None, URIRef]]:
    """Reconcile or add each place. New places take their URI from the id registry when given
    (``place_ids.yaml``), otherwise the next free place/N in order."""
    by_name, by_id = find_geonames(
        geonames_path,
        {place.name for place in places},
        set(reconciliation.geonames_ids.values()),
        {place.name for place in places if place.lang == "it"},
    ) if places and geonames_path is not None else ({}, {})

    def geo_of(place: SourcePlace) -> GeoMatch | None:
        geo_id = reconciliation.geonames_ids.get(place.place_id)
        return by_id.get(geo_id) if geo_id else by_name.get(place.name)

    resolutions = []
    number = next_place_number(graph)
    added: dict[str, URIRef] = {}       # labels of the places added in this run -> entity
    added_geo: dict[str, URIRef] = {}   # their GeoNames ids -> entity
    for place in places:
        res = resolve(graph, place, reconciliation.targets, translate, LYNX[f"place/{number}"])
        if res.is_new:
            geo = geo_of(place)
            same = next((added[normalize(label)] for label in (place.name, res.italian)
                         if normalize(label) in added), None)
            if same is None and geo is not None:
                same = added_geo.get(geo.geonames_id)   # "Roma" and "Rome": the same GeoNames place
            if same is not None:
                # e.g. "Roma" of a person sheet and "Rome" of the texts, added in this run
                res = Resolution(res.place, res.italian, same, is_new=True)
                if ids is not None:
                    ids.record(place.place_id, str(same))
            elif ids is not None and place.place_id:
                uri, number = ids.uri(place.place_id, number)
                res = Resolution(res.place, res.italian, URIRef(uri), is_new=True)
            else:
                number += 1
            for label in (place.name, res.italian):
                added.setdefault(normalize(label), res.entity)
            if geo is not None:
                added_geo.setdefault(geo.geonames_id, res.entity)
        resolutions.append(res)
    results = []
    for res in resolutions:
        geo = geo_of(res.place)
        if (res.entity, CRM.P168_place_is_defined_by, None) not in graph and geo is None and geonames_path is not None:
            LOGGER.warning("No GeoNames match for %r", res.place.name)
        status = apply(graph, res, geo)
        results.append((res.place, status, geo, res.entity))
    return results


def normalize_timeline(
    graph: Graph, results: list[tuple[SourcePlace, str, GeoMatch | None, URIRef]]
) -> None:
    targets: dict[URIRef, URIRef] = {}
    for place, _, _, entity in results:
        if not place.place_id:
            raise ValueError(f"Source place {place.name!r} has no id")
        source = LYNX[f"place/{quote(place.place_id.strip(), safe='/-._~')}"]
        if source in targets and targets[source] != entity:
            raise ValueError(f"Source place {source} resolves to multiple entities")
        targets[source] = entity

    resolved_entities = set(targets.values())
    replacements = {}
    for place in set(graph.objects(None, CRM.P7_took_place_at)):
        if place in targets:
            if place != targets[place]:
                replacements[place] = targets[place]
        elif place not in resolved_entities:
            LOGGER.warning("No places pipeline match for timeline place %s", place)

    triples = list(graph)
    for subject, predicate, obj in triples:
        if subject in replacements or obj in replacements:
            graph.remove((subject, predicate, obj))
    for subject, predicate, obj in triples:
        if subject in replacements or obj in replacements:
            graph.add((replacements.get(subject, subject), predicate, replacements.get(obj, obj)))


class Translator:
    """Lazily loaded English-to-Italian Marian model."""

    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        self.model_name = model_name
        self._tokenizer = None
        self._model = None

    def __call__(self, text: str) -> str:
        if self._model is None:
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

            self._tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            self._model = AutoModelForSeq2SeqLM.from_pretrained(self.model_name)
        batch = self._tokenizer([text], return_tensors="pt")
        output = self._model.generate(**batch, max_new_tokens=48)
        return self._tokenizer.decode(output[0], skip_special_tokens=True)


def declare_root_namespaces(document: str, source_rdf: Path) -> str:
    """Declare on <rdf:RDF> every namespace of the source file, as 3M does, not only those in use."""
    namespaces = {prefix: uri for prefix, uri in etree.parse(str(source_rdf)).getroot().nsmap.items() if prefix}
    namespaces.update({prefix: uri for prefix, uri in etree.fromstring(document.encode("utf-8")).nsmap.items() if prefix})
    namespaces.setdefault("rdf", str(RDF))
    declarations = "\n".join(f"    xmlns:{prefix}={quoteattr(uri)}" for prefix, uri in namespaces.items())
    return RDF_ROOT.sub(lambda _: f"<rdf:RDF\n{declarations}>", document, count=1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rdf", type=Path, required=True, help="Existing RDF/XML file to extend.")
    parser.add_argument("--places", type=Path, required=True, help="Source places XML.")
    parser.add_argument("--geonames", type=Path, help="GeoNames allCountries.txt (coordinates of the added places; "
                        "without it they get none).")
    parser.add_argument("--out", type=Path, required=True, help="Output RDF/XML file.")
    parser.add_argument("--timeline", type=Path, help="Timeline RDF/XML file to normalize.")
    parser.add_argument("--timeline-out", type=Path, help="Output path for normalized timeline RDF/XML.")
    parser.add_argument("--uris-out", type=Path, help="Write the URI of every source place (place_uris.yaml): "
                        "the person timeline uses it for its places.")
    parser.add_argument("--reconcile", type=Path, help="YAML mapping of source place id to existing entity URI.")
    parser.add_argument("--ids", type=Path, help="Place id registry YAML (place_ids.yaml in the registries folder): "
                        "URIs of the added places, reused on later runs.")
    parser.add_argument("--translation-model", default=DEFAULT_MODEL, help="Hugging Face EN-IT model.")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.timeline) != bool(args.timeline_out):
        parser.error("--timeline and --timeline-out must be supplied together")
    inputs = [args.timeline, args.rdf, args.places, args.geonames, args.reconcile]
    if args.timeline_out and args.timeline_out.resolve() in {
        path.resolve() for path in [*inputs, args.out] if path is not None
    }:
        parser.error("--timeline-out must differ from the input files and --out")
    if args.timeline and args.out.resolve() == args.timeline.resolve():
        parser.error("--out must differ from --timeline")

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")

    graph = Graph()
    graph.parse(str(args.rdf), format="xml")
    places = read_places(args.places)
    reconciliation = read_reconciliation(args.reconcile)
    if args.geonames is None:
        LOGGER.warning("No GeoNames dump: the added places get no coordinates")
    ids = PlaceIds(args.ids, str(LYNX)) if args.ids else None
    results = add_places(graph, places, reconciliation, args.geonames, Translator(args.translation_model), ids)

    if args.timeline:
        timeline = Graph()
        timeline.parse(str(args.timeline), format="xml")
        normalize_timeline(timeline, results)
        timeline_document = timeline.serialize(format="pretty-xml", max_depth=NESTING_DEPTH)

    document = graph.serialize(format="pretty-xml", max_depth=NESTING_DEPTH)
    args.out.write_text(declare_root_namespaces(document, args.rdf), encoding="utf-8", newline="\n")
    if args.timeline:
        args.timeline_out.write_text(timeline_document, encoding="utf-8", newline="\n")
        print(f"Wrote {args.timeline_out}")
    for place, status, geo, _ in results:
        detail = f"{geo.name} ({geo.country}, geonames {geo.geonames_id}) {geo.point}" if geo else "no coordinates"
        print(f"{status:10} {place.place_id:35} {place.name}: {detail}")
    print(f"Wrote {args.out}")
    if ids is not None:
        ids.save()
    if args.uris_out:
        uris = {place.place_id: str(entity) for place, _, _, entity in results if place.place_id}
        write_place_uris(args.uris_out, uris)
        print(f"Wrote {args.uris_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
