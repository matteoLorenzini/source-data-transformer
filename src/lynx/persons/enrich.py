"""Fill the missing person data from the GND (lobid-gnd) and Wikidata.

Input: the merged persons XML (lynx.persons.merge). For each person:

1. Authority ids. Confirmed ids are read from the authority registry
   (``person_authorities.yaml`` in the registries folder of config/lynx.yaml, keyed by Unique_ID). Otherwise the person is looked up
   by name in the GND (https://lobid.org/gnd/search) and in Wikidata (wbsearchentities). A
   candidate is accepted automatically only when it is the single one whose preferred name or a
   variant equals the person's name and whose life years do not contradict the known ones; a
   Wikidata item is also accepted when it carries the accepted GND id (P227), and a GND record
   points to its Wikidata item (sameAs). Accepted ids are added to the registry, so later runs
   do not search again; every other candidate goes to the candidates CSV for review.
2. Data. From the accepted records the empty fields are filled: birth/death date and place,
   name variants, occupations. A value is never replaced: different values go to the conflicts
   CSV. Filled values carry ``source="gnd"`` or ``source="wikidata"``; places also carry their
   authority id (``gnd="..."``, ``wikidata="Q..."``).
3. Links. Each accepted id becomes ``<authority type="gnd|wikidata" id="..."/>``, mapped by
   e21_persons.yaml to an E42_Identifier and owl:sameAs.

Registry file::

    '1000': {gnd: '118502883', wikidata: Q95112}
    'e2ddbad22844': {gnd: '116819804'}
    '77f9c627045a': none           # never enrich this person
    '8bbcf8c04fe0': {gnd: '…', wikidata: none}   # GND only, no Wikidata

HTTP answers are cached (``--cache``), so a re-run makes no new requests; ``--offline`` uses only
the registry and the cache.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from xml.etree.ElementTree import Element, SubElement, indent

from lynx.persons.reconciliation import name_key, parse

LOGGER = logging.getLogger(__name__)

GND_SEARCH = "https://lobid.org/gnd/search"
GND_RECORD = "https://lobid.org/gnd/{id}.json"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
# Wikimedia asks for a User-Agent with contact information (URL or email) and throttles the others:
# https://meta.wikimedia.org/wiki/User-Agent_policy. --contact (or PERSON_ENRICH_CONTACT) adds yours.
DEFAULT_CONTACT = "https://github.com/matteoLorenzini/source-data-transformer"
USER_AGENT = "source-data-transformer-person-enrichment/1.1 ({contact}) python-urllib"
# Seconds between two requests to the same host (Wikidata asks for no parallel, unhurried requests).
HOST_PAUSE = {"www.wikidata.org": 1.0, "lobid.org": 0.3}
RETRY_STATUS = {429, 502, 503, 504}
MAX_RETRIES = 5
MAX_WAIT = 120
AUTHORITIES = ("gnd", "wikidata")          # search order: the GND record points to its Wikidata item
FILL_ORDER = ("wikidata", "gnd")           # fill order: Wikidata labels follow --languages, GND labels are German
DATA_FIELDS = ("birth_date", "birth_place", "death_date", "death_place")
FIELD_ORDER = ("unique_id", "name", "name_variant", "birth_place", "birth_date", "death_place", "death_date",
               "biography", "role", "contribution", "occupation", "authority", "source")
CANDIDATE_FIELDS = ("uri", "name", "authority", "candidate_id", "candidate_name", "years", "description", "reason")
CONFLICT_FIELDS = ("uri", "name", "field", "kept_value", "kept_source", "other_value", "other_source")
YEAR = re.compile(r"(?<!\d)(\d{3,4})(?!\d)")


# --- HTTP with a cache -------------------------------------------------------------------------

class Http:
    """GET JSON with a file cache, polite pacing per host and retries.

    ``offline`` answers only from the cache. On HTTP 429/5xx it waits as the server asks
    (Retry-After) or with exponential backoff, up to MAX_RETRIES times. Only successful answers
    are cached, so a failed request is retried on the next run.
    """

    def __init__(self, cache_path: Path | None = None, offline: bool = False, pause: float | None = None,
                 opener: Callable[[str], Any] | None = None, contact: str = "", sleep: Callable[[float], None] = time.sleep):
        self.cache_path = cache_path
        self.offline = offline
        self.pause = pause                       # None: HOST_PAUSE per host
        self.opener = opener or self._open
        self.user_agent = USER_AGENT.format(contact=contact or os.environ.get("PERSON_ENRICH_CONTACT") or DEFAULT_CONTACT)
        self.sleep = sleep
        self.cache: dict[str, Any] = {}
        self.changed = 0
        self.requests = 0
        self.failed = 0
        self.last: dict[str, float] = {}
        if cache_path is not None and cache_path.is_file():
            try:
                self.cache = json.loads(cache_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                LOGGER.warning("Ignoring unreadable cache %s", cache_path)

    def _open(self, url: str) -> Any:
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent, "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    def _wait_turn(self, host: str) -> None:
        pause = self.pause if self.pause is not None else HOST_PAUSE.get(host, 0.5)
        elapsed = time.monotonic() - self.last.get(host, -1e9)
        if elapsed < pause:
            self.sleep(pause - elapsed)
        self.last[host] = time.monotonic()

    @staticmethod
    def _retry_after(exc: Exception, attempt: int) -> float:
        value = getattr(exc, "headers", None) and exc.headers.get("Retry-After")
        if value and str(value).strip().isdigit():
            return min(float(value), MAX_WAIT)
        return min(5 * 2 ** (attempt - 1), MAX_WAIT)          # 5, 10, 20, 40, 80 s

    def get(self, base: str, params: dict[str, str] | None = None) -> Any:
        url = base + ("?" + urllib.parse.urlencode(sorted(params.items())) if params else "")
        if url in self.cache:
            return self.cache[url]
        if self.offline:
            return None
        host = urllib.parse.urlparse(url).netloc
        for attempt in range(1, MAX_RETRIES + 2):
            self._wait_turn(host)
            self.requests += 1
            try:
                data = self.opener(url)
                break
            except urllib.error.HTTPError as exc:
                if exc.code not in RETRY_STATUS or attempt > MAX_RETRIES:
                    return self._failed(url, exc)
                wait = self._retry_after(exc, attempt)
                LOGGER.info("HTTP %s from %s, waiting %.0f s (retry %d/%d)", exc.code, host, wait, attempt, MAX_RETRIES)
                self.sleep(wait)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                if attempt >= 2:
                    return self._failed(url, exc)
                self.sleep(5)
        self.cache[url] = data
        self.changed += 1
        if self.changed >= 20:              # keep what was fetched if the run is interrupted
            self.save()
        return data

    def _failed(self, url: str, exc: Exception) -> None:
        self.failed += 1
        LOGGER.warning("Request failed, skipped: %s (%s)", url, exc)
        return None

    def save(self) -> None:
        if self.cache_path is not None and self.changed:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
            self.changed = 0


# --- normalized authority records ---------------------------------------------------------------

@dataclass
class Place:
    label: str
    gnd: str = ""
    wikidata: str = ""


@dataclass
class Record:
    authority: str                      # gnd | wikidata
    id: str
    name: str
    names: list[str] = field(default_factory=list)       # preferred name and variants
    birth_date: str = ""
    death_date: str = ""
    birth_place: Place | None = None
    death_place: Place | None = None
    occupations: list[tuple[str, str]] = field(default_factory=list)    # (id, label)
    links: dict[str, str] = field(default_factory=dict)                 # other authority -> id
    description: str = ""
    is_person: bool = True

    def years(self) -> tuple[int | None, int | None]:
        return first_year(self.birth_date), first_year(self.death_date)


def first_year(value: str) -> int | None:
    match = YEAR.search(value or "")
    return int(match.group(1)) if match else None


def gnd_id(uri: str) -> str:
    return uri.rstrip("/").rsplit("/", 1)[-1]


def gnd_name(value: str) -> str:
    """GND names are 'Surname, Forename'; name_key handles the order."""

    return value.strip()


def parse_gnd(data: dict[str, Any]) -> Record:
    def place(key: str) -> Place | None:
        values = data.get(key) or []
        if values:
            return Place(values[0].get("label", ""), gnd=gnd_id(values[0].get("id", "")))
        literal = data.get(key + "AsLiteral") or []
        return Place(literal[0]) if literal else None

    names = [gnd_name(data.get("preferredName", ""))] + [gnd_name(v) for v in data.get("variantName", []) or []]
    links = {}
    for same in data.get("sameAs", []) or []:
        uri = same.get("id", "")
        if "wikidata.org/entity/" in uri:
            links["wikidata"] = uri.rsplit("/", 1)[-1]
    types = data.get("type", []) or []
    occupations = [(gnd_id(o.get("id", "")), o.get("label", "")) for o in data.get("professionOrOccupation", []) or []]
    return Record(
        authority="gnd",
        id=data.get("gndIdentifier") or gnd_id(data.get("id", "")),
        name=names[0],
        names=[n for n in names if n],
        birth_date=(data.get("dateOfBirth") or [""])[0],
        death_date=(data.get("dateOfDeath") or [""])[0],
        birth_place=place("placeOfBirth"),
        death_place=place("placeOfDeath"),
        occupations=[o for o in occupations if o[1]],
        links=links,
        description=", ".join(label for _, label in occupations[:3]),
        is_person="DifferentiatedPerson" in types or ("Person" in types and "UndifferentiatedPerson" not in types),
    )


def wikidata_time(value: dict[str, Any]) -> str:
    """'+1930-07-27T00:00:00Z' with precision 11 -> '1930-07-27'; 10 -> '1930-07'; 9 -> '1930'."""

    time_value = value.get("time", "")
    match = re.match(r"([+-])(\d+)-(\d\d)-(\d\d)", time_value)
    if not match:
        return ""
    sign, year, month, day = match.groups()
    year = str(int(year)) if sign == "+" else f"-{int(year)}"
    precision = value.get("precision", 11)
    if precision >= 11:
        return f"{year}-{month}-{day}"
    if precision == 10:
        return f"{year}-{month}"
    return year if precision == 9 else ""


def claim_values(entity: dict[str, Any], prop: str) -> list[Any]:
    values = []
    claims = entity.get("claims", {}).get(prop, [])
    preferred = [c for c in claims if c.get("rank") == "preferred"]
    for claim in preferred or [c for c in claims if c.get("rank") != "deprecated"]:
        snak = claim.get("mainsnak", {})
        if snak.get("snaktype") == "value":
            values.append(snak.get("datavalue", {}).get("value"))
    return values


def pick_label(entity: dict[str, Any], languages: list[str]) -> str:
    labels = {k: v for k, v in entity.get("labels", {}).items() if not k.startswith("_")}
    for language in languages:
        if language in labels:
            return labels[language]["value"]
    return next(iter(labels.values()), {}).get("value", "")


def parse_wikidata(entity: dict[str, Any], labels: dict[str, dict[str, Any]], languages: list[str]) -> Record:
    """``labels``: the label dicts of the referenced items (places in --languages, occupations in English first)."""

    def item(prop: str) -> str:
        values = claim_values(entity, prop)
        return values[0].get("id", "") if values and isinstance(values[0], dict) else ""

    def label(qid: str, order: list[str]) -> str:
        return pick_label({"labels": labels.get(qid, {})}, order) if qid in labels else ""

    def place(prop: str) -> Place | None:
        qid = item(prop)
        if not qid or not label(qid, languages):
            return None
        place_gnd = [v for v in claim_values(labels.get(qid, {}) and {"claims": labels[qid].get("_claims", {})}, "P227")
                     if isinstance(v, str)]
        return Place(label(qid, languages), wikidata=qid, gnd=place_gnd[0] if place_gnd else "")

    def date(prop: str) -> str:
        values = claim_values(entity, prop)
        return wikidata_time(values[0]) if values and isinstance(values[0], dict) else ""

    names = [pick_label(entity, languages)]
    for language in languages:
        names += [a["value"] for a in entity.get("aliases", {}).get(language, [])]
        if language in entity.get("labels", {}):
            names.append(entity["labels"][language]["value"])
    gnd = [v for v in claim_values(entity, "P227") if isinstance(v, str)]
    english_first = ["en"] + [l for l in languages if l != "en"]
    occupations = [(v.get("id", ""), label(v.get("id", ""), english_first)) for v in claim_values(entity, "P106") if isinstance(v, dict)]
    descriptions = entity.get("descriptions", {})
    description = next((descriptions[l]["value"] for l in languages if l in descriptions), "")
    return Record(
        authority="wikidata",
        id=entity.get("id", ""),
        name=names[0],
        names=list(dict.fromkeys(n for n in names if n)),
        birth_date=date("P569"),
        death_date=date("P570"),
        birth_place=place("P19"),
        death_place=place("P20"),
        occupations=[o for o in occupations if o[1]],
        links={"gnd": gnd[0]} if gnd else {},
        description=description,
        is_person=any(isinstance(v, dict) and v.get("id") == "Q5" for v in claim_values(entity, "P31")),
    )


# --- sources ------------------------------------------------------------------------------------

class Gnd:
    def __init__(self, http: Http):
        self.http = http

    def search(self, name: str) -> list[Record]:
        data = self.http.get(GND_SEARCH, {"q": f'"{name}"', "filter": "type:Person", "format": "json", "size": "10"})
        return [parse_gnd(member) for member in (data or {}).get("member", [])]

    def get(self, identifier: str) -> Record | None:
        data = self.http.get(GND_RECORD.format(id=identifier))
        return parse_gnd(data) if data else None


class Wikidata:
    def __init__(self, http: Http, languages: list[str]):
        self.http = http
        self.languages = languages

    def _entities(self, ids: list[str]) -> dict[str, Any]:
        entities: dict[str, Any] = {}
        for start in range(0, len(ids), 50):
            data = self.http.get(WIKIDATA_API, {
                "action": "wbgetentities", "ids": "|".join(ids[start:start + 50]), "format": "json",
                "props": "labels|aliases|descriptions|claims", "languages": "|".join(self.languages),
            })
            entities.update((data or {}).get("entities", {}))
        return entities

    def _labels(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        languages = list(dict.fromkeys(self.languages + ["en"]))
        labels: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), 50):
            data = self.http.get(WIKIDATA_API, {
                "action": "wbgetentities", "ids": "|".join(ids[start:start + 50]), "format": "json",
                "props": "labels|claims", "languages": "|".join(languages),
            })
            for qid, entity in (data or {}).get("entities", {}).items():
                labels[qid] = dict(entity.get("labels", {}))
                gnd = (entity.get("claims") or {}).get("P227")
                if gnd:
                    labels[qid]["_claims"] = {"P227": gnd}     # the GND id of a place
        return labels

    def _records(self, ids: list[str]) -> list[Record]:
        entities = self._entities(ids)
        referenced = sorted({
            value["id"] for entity in entities.values() for prop in ("P19", "P20", "P106")
            for value in claim_values(entity, prop) if isinstance(value, dict) and "id" in value
        })
        labels = self._labels(referenced) if referenced else {}
        return [parse_wikidata(entities[qid], labels, self.languages) for qid in ids if qid in entities]

    def search(self, name: str) -> list[Record]:
        # One search: names of persons are the same in every language; aliases are matched too.
        data = self.http.get(WIKIDATA_API, {"action": "wbsearchentities", "search": name, "language": self.languages[0],
                                            "uselang": self.languages[0], "type": "item", "limit": "10", "format": "json"})
        ids = list(dict.fromkeys(hit["id"] for hit in (data or {}).get("search", []) if hit.get("id")))
        return self._records(ids) if ids else []

    def get(self, identifier: str) -> Record | None:
        records = self._records([identifier])
        return records[0] if records else None


# --- matching -----------------------------------------------------------------------------------

def years_compatible(record: Record, birth: int | None, death: int | None) -> bool:
    record_birth, record_death = record.years()
    if birth and record_birth and abs(birth - record_birth) > 1:
        return False
    if death and record_death and abs(death - record_death) > 1:
        return False
    return True


def choose(records: list[Record], name: str, birth: int | None, death: int | None) -> tuple[Record | None, list[tuple[Record, str]]]:
    """The record to accept (or None) and the candidates to report with the reason."""

    key = name_key(name)
    exact, others = [], []
    for record in records:
        if not record.is_person:
            continue
        same_name = key in {name_key(n) for n in record.names}
        if same_name and years_compatible(record, birth, death):
            exact.append(record)
        elif same_name:
            others.append((record, "same name, different years"))
        elif years_compatible(record, birth, death) and key.split("-")[-1] in name_key(record.name):
            others.append((record, "similar name"))
    if len(exact) == 1:
        return exact[0], others
    return None, [(record, "same name, several matches") for record in exact] + others


# --- enrichment ---------------------------------------------------------------------------------

@dataclass
class EnrichResult:
    accepted: dict[str, int] = field(default_factory=dict)
    filled: int = 0
    failed_requests: int = 0
    candidates: list[dict[str, str]] = field(default_factory=list)
    conflicts: list[dict[str, str]] = field(default_factory=list)

    def __str__(self) -> str:
        found = ", ".join(f"{authority}: {self.accepted.get(authority, 0)}" for authority in AUTHORITIES)
        failed = f"; {self.failed_requests} request(s) failed, run again to retry them" if self.failed_requests else ""
        return f"linked {found}; {self.filled} values filled{failed}"


class AuthorityRegistry:
    """Confirmed authority ids per Unique_ID (YAML), like the person id registry."""

    HEADER = """# Authority ids of the persons, keyed by Unique_ID (written by lynx persons enrich).
# Automatic matches are added here; check them, correct an id by hand, confirm a candidate of
# <out>_authority_candidates.csv by writing its id, write  'Unique_ID': none  to never enrich a person,
# or  {wikidata: none}  to exclude one source. Ids here are used as they are, without searching again.
"""

    def __init__(self, path: Path | None):
        self.path = path
        self.entries: dict[str, Any] = {}
        self.changed = False
        if path is not None and path.is_file():
            import yaml

            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if not isinstance(document, dict):
                raise ValueError(f"{path} must be a YAML mapping of Unique_IDs to authority ids.")
            self.entries = {str(k): v for k, v in document.items()}

    def get(self, unique_id: str) -> dict[str, str] | None:
        """None: never enrich; {}: unknown; a value 'none' blocks one authority ({wikidata: none})."""

        value = self.entries.get(unique_id, {})
        if value is None or (isinstance(value, str) and value.strip().lower() == "none"):
            return None
        return {k: ("none" if v is None or str(v).strip().lower() == "none" else str(v).strip())
                for k, v in (value or {}).items()}

    def add(self, unique_id: str, authority: str, identifier: str) -> None:
        entry = self.entries.setdefault(unique_id, {}) or {}
        if entry.get(authority) != identifier:
            entry[authority] = identifier
            self.entries[unique_id] = entry
            self.changed = True

    def save(self) -> None:
        if self.path is None or not self.changed:
            return
        lines = []
        for key in sorted(self.entries):
            value = self.entries[key]
            if value is None or isinstance(value, str):
                lines.append(f"'{key}': none")
            else:
                inner = ", ".join(f"{k}: none" if v is None or str(v).lower() == "none" else f"{k}: '{v}'"
                                  for k, v in sorted(value.items()))
                lines.append(f"'{key}': {{{inner}}}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(self.HEADER + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
        self.changed = False


class Enricher:
    def __init__(self, sources: dict[str, Any], registry: AuthorityRegistry):
        self.sources = sources            # authority -> Gnd / Wikidata
        self.registry = registry
        self.result = EnrichResult()

    def enrich(self, root: Element) -> EnrichResult:
        for person in root.findall("person"):
            self.enrich_person(person)
            reorder(person)
        return self.result

    def enrich_person(self, person: Element) -> None:
        unique_id = person.findtext("unique_id") or person.get("uri", "")
        name = person.findtext("name") or ""
        known = self.registry.get(unique_id)
        if known is None or not name:
            return
        birth, death = first_year(person.findtext("birth_date") or ""), first_year(person.findtext("death_date") or "")
        records: dict[str, Record] = {}
        blocked = {authority for authority, identifier in known.items() if identifier == "none"}
        # 1. ids from the registry
        for authority, identifier in known.items():
            if authority in self.sources and authority not in blocked:
                record = self.sources[authority].get(identifier)
                if record:
                    records[authority] = record
        # 2. search the missing ones; GND first, its sameAs gives the Wikidata item. A second pass
        #    follows the links of records accepted later (the GND id of a Wikidata item).
        searched: set[str] = set()
        for authority in AUTHORITIES + AUTHORITIES:
            if authority not in self.sources or authority in records or authority in blocked:
                continue
            linked = next((r.links.get(authority) for r in records.values() if r.links.get(authority)), "")
            record = self.sources[authority].get(linked) if linked else None
            if record is None and authority not in searched:
                searched.add(authority)
                found = self.sources[authority].search(name)
                via_link = [r for r in found if any(r.links.get(a) == rec.id for a, rec in records.items())]
                record, candidates = (via_link[0], []) if via_link else choose(found, name, birth, death)
                for candidate, reason in candidates:
                    self.result.candidates.append({
                        "uri": person.get("uri", ""), "name": name, "authority": authority,
                        "candidate_id": candidate.id, "candidate_name": candidate.name,
                        "years": "-".join(str(y or "?") for y in candidate.years()),
                        "description": candidate.description, "reason": reason,
                    })
            if record is not None:
                records[authority] = record
                self.registry.add(unique_id, authority, record.id)
        # 3. links and data
        for authority in FILL_ORDER:
            record = records.get(authority)
            if record is None:
                continue
            self.result.accepted[authority] = self.result.accepted.get(authority, 0) + 1
            if person.find(f"authority[@type='{authority}']") is None:
                SubElement(person, "authority", {"type": authority, "id": record.id})
                SubElement(person, "source", {"type": authority, "ref": record.id})
            # GND occupations are German: used only when Wikidata has no record
            self.fill(person, record, occupations=authority == "wikidata" or "wikidata" not in records)

    def fill(self, person: Element, record: Record, occupations: bool = True) -> None:
        values: dict[str, tuple[str, dict[str, str]]] = {
            "birth_date": (record.birth_date, {}),
            "death_date": (record.death_date, {}),
        }
        for target, place in (("birth_place", record.birth_place), ("death_place", record.death_place)):
            if place and place.label:
                attributes = {k: v for k, v in (("gnd", place.gnd), ("wikidata", place.wikidata)) if v}
                values[target] = (place.label, attributes)
        for target, (value, attributes) in values.items():
            if not value:
                continue
            current = person.find(target)
            if current is None or not (current.text or "").strip():
                if current is not None:
                    person.remove(current)
                SubElement(person, target, {"source": record.authority, **attributes}).text = value
                self.result.filled += 1
            elif not (same_place(current, attributes) or same_value(target, current.text or "", value)):
                self.result.conflicts.append({
                    "uri": person.get("uri", ""), "name": person.findtext("name") or "", "field": target,
                    "kept_value": current.text or "", "kept_source": current.get("source", ""),
                    "other_value": value, "other_source": record.authority,
                })
            elif target.endswith("_place"):
                for key, value_id in attributes.items():
                    current.set(key, value_id)          # same place: keep its authority id
        known_names = {name_key(person.findtext("name") or "")} | {name_key(v.text or "") for v in person.findall("name_variant")}
        for variant in record.names:
            if name_key(variant) and name_key(variant) not in known_names:
                known_names.add(name_key(variant))
                SubElement(person, "name_variant", {"source": record.authority}).text = variant
        known_occupations = {o.get("id") for o in person.findall("occupation")}
        for occupation_id, label in (record.occupations if occupations else []):
            slug = name_key(label)
            if slug and slug not in known_occupations:
                known_occupations.add(slug)
                SubElement(person, "occupation", {"id": slug, "label": label, "source": record.authority,
                                                   record.authority: occupation_id})


def same_place(current: Element, attributes: dict[str, str]) -> bool:
    """Same place when an authority id matches (Lubecca / Lübeck)."""

    return any(current.get(key) and current.get(key) == value for key, value in attributes.items())


def same_value(target: str, kept: str, other: str) -> bool:
    if target.endswith("_date"):
        return first_year(kept) == first_year(other)        # 27/07/1930 vs 1930-07-27
    return name_key(kept) == name_key(other)


def reorder(person: Element) -> None:
    children = list(person)
    rank = {tag: index for index, tag in enumerate(FIELD_ORDER)}
    children.sort(key=lambda child: rank.get(child.tag, len(FIELD_ORDER)))
    for child in list(person):
        person.remove(child)
    person.extend(children)


def write_csv(path: Path, fields: Iterable[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows)


def enrich_file(
    xml_path: Path,
    output: Path,
    registry_path: Path | None,
    authorities: list[str],
    languages: list[str],
    cache_path: Path | None = None,
    offline: bool = False,
    candidates_path: Path | None = None,
    conflicts_path: Path | None = None,
    http: Http | None = None,
    contact: str = "",
) -> EnrichResult:
    http = http or Http(cache_path, offline, contact=contact)
    sources: dict[str, Any] = {}
    if "gnd" in authorities:
        sources["gnd"] = Gnd(http)
    if "wikidata" in authorities:
        sources["wikidata"] = Wikidata(http, languages)
    registry = AuthorityRegistry(registry_path)
    tree = parse(xml_path)
    try:
        result = Enricher(sources, registry).enrich(tree.getroot())
        result.failed_requests = http.failed
    finally:
        http.save()
        registry.save()
    indent(tree.getroot())
    output.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output, encoding="utf-8", xml_declaration=True)
    if candidates_path is not None:
        write_csv(candidates_path, CANDIDATE_FIELDS, result.candidates)
    if conflicts_path is not None:
        write_csv(conflicts_path, CONFLICT_FIELDS, result.conflicts)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fill missing person data (persons_merged.xml) from the GND and Wikidata.")
    parser.add_argument("--xml", type=Path, required=True, help="Merged persons XML (lynx persons merge).")
    parser.add_argument("--out", type=Path, required=True, help="Enriched persons XML to write.")
    parser.add_argument("--authorities", type=Path, help="Authority registry YAML (person_authorities.yaml in the registries folder).")
    parser.add_argument("--sources", default="gnd,wikidata", help="Comma-separated: gnd, wikidata (default both).")
    parser.add_argument("--languages", default="it,en,de", help="Wikidata label languages, in order (default it,en,de).")
    parser.add_argument("--cache", type=Path, help="JSON cache of the HTTP answers.")
    parser.add_argument("--offline", action="store_true", help="No requests: only the registry and the cache.")
    parser.add_argument("--contact", default="", help="Contact (URL or email) for the User-Agent sent to Wikidata; "
                        f"default $PERSON_ENRICH_CONTACT or {DEFAULT_CONTACT}.")
    parser.add_argument("--candidates", type=Path, help="CSV of candidates to review; defaults to <out>_authority_candidates.csv.")
    parser.add_argument("--conflicts", type=Path, help="CSV of differing values; defaults to <out>_conflicts.csv.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Detailed logging.")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    authorities = [s.strip() for s in args.sources.split(",") if s.strip()]
    unknown = set(authorities) - set(AUTHORITIES)
    if unknown:
        parser.error(f"Unknown source(s): {', '.join(sorted(unknown))}; use gnd and/or wikidata.")
    languages = [l.strip() for l in args.languages.split(",") if l.strip()]
    candidates = args.candidates or args.out.with_name(f"{args.out.stem}_authority_candidates.csv")
    conflicts = args.conflicts or args.out.with_name(f"{args.out.stem}_conflicts.csv")
    try:
        result = enrich_file(args.xml, args.out, args.authorities, authorities, languages, args.cache,
                             args.offline, candidates, conflicts, contact=args.contact)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Wrote {args.out}: {result}")
    print(f"Wrote {len(result.candidates)} candidate(s) to {candidates} and {len(result.conflicts)} conflict(s) to {conflicts}")
    return 0
