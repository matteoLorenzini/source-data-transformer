"""Wikidata candidates for persons and places, with the ids of the other authorities.

Wikidata is the hub: one item gives the GND (P227), VIAF (P214), ULAN (P245), TGN (P1667) and
GeoNames (P1566) ids, so the other authorities need no search of their own. Requests go through
lynx.persons.enrich.Http (file cache, polite pacing, retries, --offline).
"""

from __future__ import annotations

from typing import Any

from lynx.persons.enrich import WIKIDATA_API, Http, claim_values, pick_label, wikidata_time
from lynx.reconcile.model import Candidate, first_year

ID_PROPERTIES = {"gnd": "P227", "viaf": "P214", "ulan": "P245", "tgn": "P1667", "geonames": "P1566"}
HUMAN = "Q5"
# Large areas (country, sovereign state, federated state, region of Italy, first-level division,
# geographic region): their coordinates are a centroid, so the distance neither confirms nor excludes.
AREAS = {"Q6256", "Q3624078", "Q107390", "Q16110", "Q10864048", "Q82794", "Q35657"}


def string_claim(entity: dict[str, Any], prop: str) -> str:
    values = [v for v in claim_values(entity, prop) if isinstance(v, str)]
    return values[0] if values else ""


def item_claims(entity: dict[str, Any], prop: str) -> list[str]:
    return [v["id"] for v in claim_values(entity, prop) if isinstance(v, dict) and "id" in v]


def year_claim(entity: dict[str, Any], prop: str) -> int | None:
    values = [v for v in claim_values(entity, prop) if isinstance(v, dict)]
    return first_year(wikidata_time(values[0])) if values else None


def point_claim(entity: dict[str, Any]) -> tuple[float, float] | None:
    for value in claim_values(entity, "P625"):
        if isinstance(value, dict) and "latitude" in value and "longitude" in value:
            return float(value["latitude"]), float(value["longitude"])
    return None


def parse_candidate(entity: dict[str, Any], languages: list[str], labels: dict[str, str]) -> Candidate:
    """``labels``: label of referenced items (the country), in the first available language."""

    names: list[str] = []
    for language in languages:
        if language in entity.get("labels", {}):
            names.append(entity["labels"][language]["value"])
        names += [alias["value"] for alias in entity.get("aliases", {}).get(language, [])]
    descriptions = entity.get("descriptions", {})
    point = point_claim(entity)
    instance_of = item_claims(entity, "P31")
    is_person = HUMAN in instance_of
    ids = {name: value for name, prop in ID_PROPERTIES.items() if (value := string_claim(entity, prop))}
    countries = item_claims(entity, "P17")
    is_area = bool(AREAS & set(instance_of))
    # A place has a GeoNames / TGN id, or coordinates and an administrative location (P131) or is a
    # large area. Coordinates alone are not enough: languages, ships and teams can have P625 and P17.
    is_place = not is_person and bool("geonames" in ids or "tgn" in ids
                                      or (point and (item_claims(entity, "P131") or is_area)))
    return Candidate(
        qid=entity.get("id", ""),
        label=pick_label(entity, languages),
        names=list(dict.fromkeys(n for n in names if n)),
        description=next((descriptions[l]["value"] for l in languages if l in descriptions), ""),
        is_person=is_person,
        is_place=is_place,
        birth=year_claim(entity, "P569"),
        death=year_claim(entity, "P570"),
        point=point,
        country=labels.get(countries[0], "") if countries else "",
        ids=ids,
        is_area=is_area,
    )


class WikidataLookup:
    def __init__(self, http: Http, languages: list[str], limit: int = 10):
        self.http = http
        self.languages = languages or ["it", "en"]
        self.limit = limit

    def _get_entities(self, ids: list[str], props: str) -> dict[str, Any]:
        entities: dict[str, Any] = {}
        for start in range(0, len(ids), 50):
            data = self.http.get(WIKIDATA_API, {
                "action": "wbgetentities", "ids": "|".join(ids[start:start + 50]), "format": "json",
                "props": props, "languages": "|".join(self.languages),
            })
            entities.update((data or {}).get("entities", {}))
        return entities

    def candidates(self, ids: list[str]) -> list[Candidate]:
        ids = [i for i in dict.fromkeys(ids) if i]
        if not ids:
            return []
        entities = self._get_entities(ids, "labels|aliases|descriptions|claims")
        countries = sorted({c for e in entities.values() for c in item_claims(e, "P17")})
        country_labels = {qid: pick_label(entity, self.languages)
                          for qid, entity in self._get_entities(countries, "labels").items()} if countries else {}
        return [parse_candidate(entities[qid], self.languages, country_labels)
                for qid in ids if qid in entities and "missing" not in entities[qid]]

    def search_ids(self, name: str) -> list[str]:
        """Item ids whose label or alias matches the name, in any of the languages."""

        found: list[str] = []
        for language in self.languages:
            data = self.http.get(WIKIDATA_API, {
                "action": "wbsearchentities", "search": name, "language": language, "uselang": language,
                "type": "item", "limit": str(self.limit), "format": "json",
            })
            found += [hit["id"] for hit in (data or {}).get("search", []) if hit.get("id")]
        return list(dict.fromkeys(found))

    def search(self, names: list[str], max_names: int = 2) -> list[Candidate]:
        ids: list[str] = []
        for name in names[:max_names]:
            ids += self.search_ids(name)
        return self.candidates(ids)

    def get(self, qid: str) -> Candidate | None:
        found = self.candidates([qid])
        return found[0] if found else None
