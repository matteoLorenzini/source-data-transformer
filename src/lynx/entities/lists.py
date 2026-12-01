"""Person and place lists derived from the timeline XML of the entity extraction.

The timeline (one ``<person>`` per spreadsheet row, with dated ``<entry>`` elements) names every
person and place found in the texts. This module lists them once each, in order of first mention:

``persons.xml`` (input of ``lynx persons merge``)::

    <persons>
      <person id="bernard-andreae" subject="true">     a row of the spreadsheet (biography subject)
        <name>Bernard Andreae</name>
        <occupation id="scientific-director">Scientific director</occupation>
      </person>
      <person id="friedrich-matz">                     a person mentioned in an entry
        <name>Friedrich Matz</name>
      </person>
    </persons>

``places.xml`` (input of ``lynx places``)::

    <places>
      <place id="marburg"><name>Marburg</name></place>
    </places>

The lists are written into each run (persons.xml by the person stage, places.xml by the places
stage), so they always match the timeline they come from.
"""

from __future__ import annotations

from pathlib import Path
from xml.etree.ElementTree import Element, ElementTree, SubElement, indent, parse


def person_list(timeline: Element) -> Element:
    root = Element("persons")
    seen: set[str] = set()

    def add(person_id: str, name: str, subject: bool = False) -> Element | None:
        key = person_id or name
        if not name or key in seen:
            return None
        seen.add(key)
        attributes = {"id": person_id} if person_id else {}
        if subject:
            attributes["subject"] = "true"
        element = SubElement(root, "person", attributes)
        SubElement(element, "name").text = name
        return element

    subjects = timeline.findall("person")
    for subject in subjects:
        element = add(subject.get("id", ""), (subject.findtext("name") or "").strip(), subject=True)
        if element is not None:
            for occupation in subject.findall("occupation"):
                SubElement(element, "occupation", {"id": occupation.get("id", "")}).text = (occupation.text or "").strip()
    for subject in subjects:
        for participant in subject.iter("participant"):
            add(participant.get("id", ""), (participant.text or "").strip())
    return root


def place_list(timeline: Element) -> Element:
    root = Element("places")
    seen: set[str] = set()
    for place in timeline.iter("place"):
        place_id, name = place.get("id", ""), (place.text or "").strip()
        if not place_id or not name or place_id in seen:
            continue
        seen.add(place_id)
        SubElement(SubElement(root, "place", {"id": place_id}), "name").text = name
    return root


def write_person_list(timeline_path: Path, target: Path) -> int:
    """Write persons.xml for a timeline; return the number of persons."""

    root = person_list(parse(timeline_path).getroot())
    indent(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    ElementTree(root).write(target, encoding="utf-8", xml_declaration=True)
    return len(root)


def write_lists(timeline_path: Path, out_dir: Path) -> tuple[Path, Path, int, int]:
    """Write persons.xml and places.xml for a timeline; return their paths and sizes."""

    timeline = parse(timeline_path).getroot()
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for name, root in (("persons.xml", person_list(timeline)), ("places.xml", place_list(timeline))):
        indent(root)
        path = out_dir / name
        ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
        results.append((path, len(root)))
    (persons, n_persons), (places, n_places) = results
    return persons, places, n_persons, n_places
