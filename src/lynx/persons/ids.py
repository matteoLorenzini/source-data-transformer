"""Unique_ID for persons that are not in the spreadsheet: random once, then always the same.

A person found only in the texts or in another list (e.g. an artwork author) gets a random
Unique_ID the first time it is seen. The id is stored in a registry YAML file, keyed by the
normalized name (``friedrich-matz``), and reused on every later run, so the URIs
(``person/{Unique_ID}``) stay stable. Commit the registry together with the data.

Registry file::

    friedrich-matz: 7c1e4a90b2d3
    giovanni-fattori: 0f5d29e6a8b1

A spreadsheet Unique_ID always wins: when a person is added to the spreadsheet, the sheet id is
used and the registry entry is no longer read.
"""

from __future__ import annotations

import uuid
from pathlib import Path

HEADER = """# Unique_ID assigned automatically to persons that are not in the spreadsheet
# (written by lynx persons merge and lynx persons reconcile --ids).
# Keys are normalized names. Do not change the ids: they are part of the RDF URIs (person/{Unique_ID}).
# To give a person another id, change its value here; to link it to a spreadsheet row instead,
# add it to the reconcile: section of person_reconciliation.yaml.
"""


class IdRegistry:
    def __init__(self, path: Path | None = None, id_length: int = 12):
        self.path = path
        self.id_length = id_length
        self.ids: dict[str, str] = {}
        self.changed = False
        if path is not None and path.is_file():
            import yaml

            try:
                document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError as exc:
                raise ValueError(f"Invalid YAML in {path}: {exc}") from exc
            if not isinstance(document, dict):
                raise ValueError(f"{path} must be a YAML mapping of normalized names to ids.")
            self.ids = {str(key): str(value).strip() for key, value in document.items() if str(value).strip()}

    def assign(self, key: str, taken: set[str] | frozenset[str] = frozenset()) -> str:
        """The id of ``key``; a new random id the first time (never one in ``taken`` or already used)."""

        if key in self.ids:
            return self.ids[key]
        used = set(self.ids.values()) | set(taken)
        while True:
            value = uuid.uuid4().hex[: self.id_length]
            if value not in used and not value.isdigit():
                break
        self.ids[key] = value
        self.changed = True
        return value

    def save(self) -> bool:
        """Write the registry if ids were added; return whether it was written."""

        if self.path is None or not self.changed:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"{key}: '{value}'" for key, value in sorted(self.ids.items())]
        self.path.write_text(HEADER + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
        self.changed = False
        return True
