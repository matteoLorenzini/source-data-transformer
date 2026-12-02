"""Place URIs: the registry of added places (``place_ids.yaml``) and the table of every resolved
place of a run (``place_uris.yaml``), which the person timeline uses for its places.

Stable URIs for the places added by ``lynx places`` (registry ``place_ids.yaml``).

A place of the texts that is not already in the RDF becomes a new ``place/N``. The number is
stored here under the source place id and reused on every later run, so a place keeps its URI
when other places are added before it in the texts. New numbers continue after the highest one
in the RDF and in the registry.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

PLACE_NUMBER = re.compile(r"/place/(\d+)$")

HEADER = """# URI of each place added by `lynx places`, keyed by the source place id (written by lynx places).
# Do not change or remove an entry: the URI is used in the published RDF. To link a source place to
# an existing entity instead, add it to the reconcile: section of place_reconciliation.yaml.
"""


def place_name(text: str) -> str:
    """The place name of a field value: "Graz (Austria)" -> "Graz"."""

    return re.sub(r"\s*\([^)]*\)\s*", " ", text or "").strip(" ,;")


def place_key(text: str) -> str:
    """Key of a place name in place_uris.yaml / place_ids.yaml: "Graz (Austria)" -> "graz-austria".

    Field values of every dataset are looked up with the same key, so the places run and the
    datasets that use its URIs agree on the exact text of the field."""

    folded = unicodedata.normalize("NFKD", (text or "").replace("\u2019", "'"))
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", "-", folded).strip("-")


class PlaceIds:
    def __init__(self, path: Path | None, base: str):
        self.path = path
        self.base = base.rstrip("/") + "/"
        self.ids: dict[str, str] = {}
        self.changed = False
        if path is not None and path.is_file():
            import yaml

            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if not isinstance(data, dict):
                raise ValueError(f"{path}: expected 'place id: URI' entries")
            self.ids = {str(key): str(value) for key, value in data.items()}

    def numbers(self) -> list[int]:
        return [int(match.group(1)) for uri in self.ids.values() if (match := PLACE_NUMBER.search(uri))]

    def uri(self, place_id: str, next_number: int) -> tuple[str, int]:
        """URI of a new place and the next free number after it."""

        next_number = max([next_number, *(n + 1 for n in self.numbers())])
        if place_id in self.ids:
            return self.ids[place_id], next_number
        uri = f"{self.base}place/{next_number}"
        self.ids[place_id] = uri
        self.changed = True
        return uri, next_number + 1

    def record(self, place_id: str, uri: str) -> None:
        """Keep the URI of a source place resolved to a place added in this run (e.g. "roma" ->
        the place added for "rome"), so it stays the same in later runs."""

        if place_id and self.ids.get(place_id) != uri:
            self.ids[place_id] = uri
            self.changed = True

    def save(self) -> None:
        if self.path is None or not self.changed:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [HEADER]
        for place_id, uri in sorted(self.ids.items(), key=lambda item: natural_key(item[1])):
            lines.append(f"{quote_key(place_id)}: {uri}")
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.changed = False


def natural_key(uri: str) -> tuple[int, str]:
    match = PLACE_NUMBER.search(uri)
    return (int(match.group(1)) if match else 1 << 30, uri)


def quote_key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", key) and key.lower() not in {"yes", "no", "true", "false", "null", "on", "off", "none"} else repr(key)


URIS_HEADER = """# URI of every place of the texts, keyed by the source place id (written by lynx places).
# The person timeline uses these URIs for its places (entities.place_uris in person.yaml).
"""


def write_place_uris(path: Path, uris: dict[str, str]) -> None:
    lines = [URIS_HEADER] + [f"{quote_key(place_id)}: {uri}" for place_id, uri in uris.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_place_uris(path: Path) -> dict[str, str]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected 'place id: URI' entries")
    return {str(key): str(value) for key, value in data.items()}


def set_place_uris(timeline_path: Path, uris: dict[str, str]) -> tuple[int, list[str]]:
    """Set uri="..." on every <place id="..."> of a timeline XML found in ``uris``, in place.

    Return how many places got a URI and the ids not found (sorted, once each)."""

    from xml.etree.ElementTree import parse

    tree = parse(timeline_path)
    linked, missing = 0, set()
    for place in tree.getroot().iter("place"):
        place.attrib.pop("uri", None)
        place_id = place.get("id", "")
        if place_id in uris:
            place.set("uri", uris[place_id])
            linked += 1
        elif place_id:
            missing.add(place_id)
    tree.write(timeline_path, encoding="utf-8", xml_declaration=True)
    return linked, sorted(missing)


def set_field_place_uris(path: Path, elements: list[str], uris: dict[str, str]) -> tuple[int, list[str]]:
    """Set uri="..." on each element named in ``elements`` (e.g. birth_place) whose text has a
    URI in ``uris`` (by place_key), in place. Return how many got one and the texts not found."""

    from xml.etree.ElementTree import parse

    tree = parse(path)
    linked, missing = 0, set()
    wanted = set(elements)
    for element in tree.getroot().iter():
        if element.tag not in wanted:
            continue
        element.attrib.pop("uri", None)
        text = (element.text or "").strip()
        if not text:
            continue
        uri = uris.get(place_key(text))
        if uri:
            element.set("uri", uri)
            linked += 1
        else:
            missing.add(text)
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return linked, sorted(missing)
