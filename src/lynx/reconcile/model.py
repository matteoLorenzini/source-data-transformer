"""Data of the reconciliation: local entities, authority candidates, decisions, small helpers."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from lynx.persons.reconciliation import name_key

PERSON = "person"
PLACE = "place"
KINDS = (PERSON, PLACE)

# Authority ids kept for each kind, in the order they are written.
AUTHORITIES = {
    PERSON: ("wikidata", "gnd", "viaf", "ulan"),
    PLACE: ("wikidata", "geonames", "tgn", "gnd"),
}
# URI of an authority record from its id.
AUTHORITY_URIS = {
    "wikidata": "http://www.wikidata.org/entity/{id}",
    "gnd": "https://d-nb.info/gnd/{id}",
    "viaf": "http://viaf.org/viaf/{id}",
    "ulan": "http://vocab.getty.edu/ulan/{id}",
    "tgn": "http://vocab.getty.edu/tgn/{id}",
    "geonames": "https://sws.geonames.org/{id}/",
}
AUTHORITY_PATTERNS = {
    "wikidata": re.compile(r"^https?://www\.wikidata\.org/(?:entity|wiki)/(Q\d+)$"),
    "gnd": re.compile(r"^https?://d-nb\.info/gnd/([0-9X-]+)$"),
    "viaf": re.compile(r"^https?://viaf\.org/viaf/(\d+)/?$"),
    "ulan": re.compile(r"^https?://vocab\.getty\.edu/(?:page/)?ulan/(\d+)$"),
    "tgn": re.compile(r"^https?://vocab\.getty\.edu/(?:page/)?tgn/(\d+)$"),
    "geonames": re.compile(r"^https?://(?:sws\.)?geonames\.org/(\d+)/?"),
}
YEAR = re.compile(r"(?<!\d)(-?\d{3,4})(?!\d)")
NUMBER = r"[-+]?\d+(?:\.\d+)?"
WKT_POINT = re.compile(rf"POINT\s*\(\s*({NUMBER})\s+({NUMBER})\s*\)", re.I)
LAT_LON = re.compile(rf"^\s*({NUMBER})\s*[,;\s]\s*({NUMBER})\s*$")


def authority_of(uri: str) -> tuple[str, str] | None:
    """('wikidata', 'Q42') for an authority URI, None for any other URI."""

    for authority, pattern in AUTHORITY_PATTERNS.items():
        match = pattern.match(uri)
        if match:
            return authority, match.group(1)
    return None


def parse_point(text: str) -> tuple[float, float] | None:
    """(lat, lon) from 'POINT(lon lat)' (CRM / GeoSPARQL WKT) or 'lat, lon'; None if not a point."""

    text = text or ""
    match = WKT_POINT.search(text)
    if match:
        lon, lat = float(match.group(1)), float(match.group(2))
    else:
        match = LAT_LON.match(text)
        if not match:
            return None
        lat, lon = float(match.group(1)), float(match.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance between two (lat, lon) points."""

    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, h)))


def first_year(text: str) -> int | None:
    match = YEAR.search(text or "")
    return int(match.group(1)) if match else None


@dataclass
class Entity:
    """A person or place of the graph, with what helps to recognise it."""

    uri: str
    kind: str                                         # PERSON or PLACE
    names: list[str] = field(default_factory=list)    # first = preferred
    birth: int | None = None
    death: int | None = None
    places: list[str] = field(default_factory=list)   # persons: birth / death / activity places
    within: list[str] = field(default_factory=list)   # places: names of the places it falls within
    point: tuple[float, float] | None = None          # places: (lat, lon)
    linked: dict[str, str] = field(default_factory=dict)   # authority ids already in the graph
    context: list[str] = field(default_factory=list)  # other labels around it (works, roles, ...)
    datasets: list[str] = field(default_factory=list)
    label: str = ""                                   # name to show (Italian first), for the primary appellation
    has_primary: bool = False                         # the graph already gives it a primary appellation

    @property
    def name(self) -> str:
        return self.names[0] if self.names else self.uri.rsplit("/", 1)[-1]

    def keys(self) -> set[str]:
        return {name_key(n) for n in self.names if name_key(n)}

    def summary(self) -> str:
        """One line for the review CSV and the language model."""

        parts = [self.name]
        if self.birth or self.death:
            parts.append(f"{self.birth or '?'}-{self.death or '?'}")
        if self.places:
            parts.append("luoghi: " + ", ".join(self.places[:4]))
        if self.within:
            parts.append("in: " + ", ".join(self.within[:3]))
        if self.point:
            parts.append(f"coordinate {self.point[0]:.4f}, {self.point[1]:.4f}")
        if self.context:
            parts.append("contesto: " + "; ".join(self.context[:5]))
        if len(self.names) > 1:
            parts.append("altri nomi: " + ", ".join(self.names[1:4]))
        return " | ".join(parts)


@dataclass
class Candidate:
    """A Wikidata item that may be the entity."""

    qid: str
    label: str
    names: list[str] = field(default_factory=list)
    description: str = ""
    is_person: bool = False
    is_place: bool = False
    birth: int | None = None
    death: int | None = None
    point: tuple[float, float] | None = None
    country: str = ""
    ids: dict[str, str] = field(default_factory=dict)  # gnd, viaf, ulan, tgn, geonames
    is_area: bool = False      # country, region, state: its point says nothing about the distance

    def keys(self) -> set[str]:
        return {name_key(n) for n in [self.label, *self.names] if name_key(n)}

    def summary(self) -> str:
        parts = [f"{self.qid}: {self.label}"]
        if self.description:
            parts.append(self.description)
        if self.birth or self.death:
            parts.append(f"{self.birth or '?'}-{self.death or '?'}")
        if self.country:
            parts.append(f"paese: {self.country}")
        if self.point:
            parts.append(f"coordinate {self.point[0]:.4f}, {self.point[1]:.4f}")
        return " | ".join(parts)


# Status of a registry entry.
APPROVED = "approved"   # used for the output; never changed by a run
PROPOSED = "proposed"   # waiting for review; refreshed by every run
REJECTED = "rejected"   # never reconcile this entity; never changed by a run
STATUSES = (APPROVED, PROPOSED, REJECTED)


@dataclass
class Decision:
    """What a run concludes for one entity."""

    status: str                      # APPROVED, PROPOSED or "" (nothing found)
    method: str                      # graph, person_registry, exact, llm, ...
    qid: str = ""
    ids: dict[str, str] = field(default_factory=dict)
    confidence: float | None = None
    reason: str = ""
    candidates: list[Candidate] = field(default_factory=list)
