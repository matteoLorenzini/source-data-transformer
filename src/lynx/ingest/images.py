"""Image files of the records of a dataset, found by name in a folder.

A file belongs to a record when its name starts with the record key (e.g. the inventory number
``d29``) followed by ``-``, ``_``, ``.`` or a space: ``d29-fronte.JPG``, ``d29_.JPG``, ``d29.jpg``.
The match ignores case. Each file is added to the record as ``<element>file name</element>``;
the mapping links it with pico:preview / rs:PX_has_file_name, which ResearchSpace serves from the
digilib image folder (the files must be copied there with the same names).
"""

from __future__ import annotations

from pathlib import Path
from xml.etree.ElementTree import Element, SubElement

EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".jp2", ".webp"}


def image_files(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS)


def files_of(key: str, files: list[str]) -> list[str]:
    key = key.strip().lower()
    if not key:
        return []
    return [name for name in files
            if name.lower().startswith(key) and (len(name) > len(key)) and name[len(key)] in "-_. "]


def add_images(root: Element, folder: Path, record: str, key: str, element: str) -> tuple[int, int, list[str]]:
    """Add the image files of each record; return (records with images, files, keys without images)."""

    files = image_files(folder)
    with_images, count, without = 0, 0, []
    for row in root.iter(record):
        for old in row.findall(element):
            row.remove(old)
        value = (row.findtext(key) or "").strip()
        found = files_of(value, files)
        for name in found:
            SubElement(row, element).text = name
        if found:
            with_images += 1
            count += len(found)
        elif value:
            without.append(value)
    return with_images, count, without
