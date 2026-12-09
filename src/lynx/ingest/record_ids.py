"""Stable numeric ids for the records of a dataset: given once, then always the same.

The URIs of the archival units and of their components are built from an id, not from the
signature or the order number (lynx:archival-unit/{ID}, lynx:archival-component/{ID}): a
signature can be corrected and an order number repeats in every unit, while the id stays and
keeps the links of the graph. The ids are kept in a registry YAML file, versioned with the data
(registries/archival_ids.yaml), keyed by the record key:

    unit:
      B/8: 1
      D/119: 2
    component:
      B/8 | 7: 1
      B/8 | 12: 2
      D/119 | 63: 3

A new record gets the next free number of its kind; a known record always gets its number back.
A component key is the key of its unit, " | ", and its own key (the N° ORDINE), so the 7 of B/8
and the 7 of D/119 are different components.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

HEADER = """# Ids of the archival units and of their components (written by lynx run, dataset archival_magnani).
# They are part of the RDF URIs (archival-unit/{ID}, archival-component/{ID}): do not change or reuse them.
# Keys: the unit signature (Nuova segnatura) and, for a component, "<signature> | <N° ORDINE>".
# When a signature is corrected in the workbook, correct the key here too, so the record keeps its id.
"""
SEPARATOR = " | "


@dataclass
class RecordSpec:
    """Records of one kind: ``record`` elements, keyed by the text of their ``key`` child; with
    ``parent``, nested in records of that kind and keyed by the parent key and their own."""

    kind: str                  # registry section (unit, component)
    record: str                # element of the prepared XML (unit, component)
    key: str                   # child element whose text is the key (Segnatura, Numero_ordine)
    parent: str | None = None  # kind of the enclosing record, for nested records
    element: str = "ID"        # child element written with the id


class RecordIds:
    def __init__(self, path: Path | None):
        self.path = path
        self.ids: dict[str, dict[str, int]] = {}
        self.changed = False
        if path is not None and path.is_file():
            import yaml

            try:
                document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError as exc:
                raise ValueError(f"Invalid YAML in {path}: {exc}") from exc
            if not isinstance(document, dict):
                raise ValueError(f"{path} must map record kinds to {{key: id}}.")
            for kind, section in document.items():
                if not isinstance(section, dict):
                    raise ValueError(f"{path}: {kind} must map keys to ids.")
                self.ids[str(kind)] = {str(k): int(v) for k, v in section.items()}

    def assign(self, kind: str, key: str) -> int:
        section = self.ids.setdefault(kind, {})
        if key not in section:
            section[key] = max(section.values(), default=0) + 1
            self.changed = True
        return section[key]

    def save(self) -> bool:
        if self.path is None or not self.changed:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = [HEADER.rstrip()]
        for kind in self.ids:
            lines.append(f"{kind}:")
            for key, value in sorted(self.ids[kind].items(), key=lambda item: item[1]):
                quoted = key.replace("'", "''")
                lines.append(f"  '{quoted}': {value}")
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.changed = False
        return True


def assign_ids(root, registry: RecordIds, specs: list[RecordSpec]) -> tuple[dict[str, int], list[str]]:
    """Write <ID> into each record of ``specs`` (in document order); return how many records of
    each kind got an id, and the records left without one (no key)."""

    counts: dict[str, int] = {spec.kind: 0 for spec in specs}
    missing: list[str] = []
    by_kind = {spec.kind: spec for spec in specs}

    def visit(element, parent_keys: dict[str, str]) -> None:
        for child in list(element):
            spec = next((s for s in specs if s.record == child.tag), None)
            keys = parent_keys
            if spec is not None:
                for old in child.findall(spec.element):
                    child.remove(old)
                own = (child.findtext(spec.key) or "").strip()
                parent_key = parent_keys.get(spec.parent) if spec.parent else ""
                if not own or (spec.parent and not parent_key):
                    missing.append(f"{child.tag} {child.get('index', '')}".strip())
                else:
                    key = f"{parent_key}{SEPARATOR}{own}" if spec.parent else own
                    sub = child.makeelement(spec.element, {})
                    sub.text = str(registry.assign(spec.kind, key))
                    child.insert(0, sub)
                    counts[spec.kind] += 1
                    keys = {**parent_keys, spec.kind: key}
            visit(child, keys)

    for spec in specs:
        if spec.parent and spec.parent not in by_kind:
            raise ValueError(f"ids: {spec.kind} has parent {spec.parent}, which is not a record kind")
    visit(root, {})
    return counts, missing
