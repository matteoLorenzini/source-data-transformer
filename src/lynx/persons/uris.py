"""Person ids shared with other datasets (``person_uris.yaml``).

The person stage decides the Unique_ID of every person (sheet row, person of the texts, artwork
author, ...). It writes them by name, so that another dataset can give its person elements the
same ids: ``lynx run artwork`` sets ``unique_id`` on each ``<Autore>`` and e22.yaml then uses
``person/{Unique_ID}``, the same IRI as e21_persons.yaml.

``person_uris.yaml``::

    giovanni-fattori: b6fba18eeb63        # normalized name (name_key) -> Unique_ID

Names are normalized as in the person reconciliation (case, accents, punctuation and
"Surname, Name" order do not matter). A name shared by two different persons is left out.
"""

from __future__ import annotations

from pathlib import Path
from xml.etree.ElementTree import parse

from lynx.persons.reconciliation import name_key

HEADER = """# Unique_ID of every person of the person dataset, by normalized name (written by lynx run person).
# Other datasets use it to link their persons (e.g. the artwork authors) to person/{Unique_ID}.
"""


def person_ids(merged_xml: Path) -> tuple[dict[str, str], list[str]]:
    """Name key -> Unique_ID for the names and name variants of a merged persons XML.

    Return the table and the ambiguous keys (same name, different persons), which are left out."""

    table: dict[str, str] = {}
    ambiguous: set[str] = set()
    for person in parse(merged_xml).getroot().iter("person"):
        unique_id = (person.findtext("unique_id") or person.get("uri") or "").strip()
        if not unique_id:
            continue
        names = [person.findtext("name") or ""] + [variant.text or "" for variant in person.findall("name_variant")]
        for name in names:
            key = name_key(name)
            if not key:
                continue
            if key in table and table[key] != unique_id:
                ambiguous.add(key)
            table.setdefault(key, unique_id)
    for key in ambiguous:
        table.pop(key, None)
    return table, sorted(ambiguous)


def write_person_uris(merged_xml: Path, target: Path) -> tuple[int, list[str]]:
    table, ambiguous = person_ids(merged_xml)
    lines = [HEADER] + [f"{key}: '{unique_id}'" for key, unique_id in sorted(table.items())]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(table), ambiguous


def read_person_uris(path: Path) -> dict[str, str]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected 'name: Unique_ID' entries")
    return {str(key): str(value) for key, value in data.items()}


def set_person_ids(source: Path, target: Path, elements: list[str], ids: dict[str, str]) -> tuple[int, list[str]]:
    """Copy an XML, setting unique_id="..." on each element named in ``elements`` whose text is a
    known name. Return how many were linked and the names not found (once each, sorted)."""

    tree = parse(source)
    result = link_person_ids(tree.getroot(), elements, ids)
    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(target, encoding="utf-8", xml_declaration=True)
    return result


def link_person_ids(root, elements: list[str], ids: dict[str, str]) -> tuple[int, list[str]]:
    """set_person_ids on a parsed tree, in place."""

    linked, missing = 0, set()
    wanted = set(elements)
    for element in root.iter():
        if element.tag not in wanted:
            continue
        element.attrib.pop("unique_id", None)
        name = (element.text or "").strip()
        if not name:
            continue
        unique_id = ids.get(name_key(name))
        if unique_id:
            element.set("unique_id", unique_id)
            linked += 1
        else:
            missing.add(name)
    return linked, sorted(missing)
