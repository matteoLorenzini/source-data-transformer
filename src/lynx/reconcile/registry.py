"""The authority registry of the graph (``authorities.yaml``), one entry per entity URI.

::

    http://www.lynx.com/resource/person/1000:
      status: approved             # approved | proposed | rejected
      name: Giovanni Fattori
      wikidata: Q370711
      gnd: '118532308'
      ulan: '500016224'
      method: exact                # graph, person_registry, exact, name_only, llm, manual
      reason: unico candidato con lo stesso nome, confermato da anni di vita

- ``approved`` entries are written to reconciliation.rdf and never changed by a run (correct an id
  by hand if needed);
- ``proposed`` entries wait for review: change ``status`` to ``approved`` to confirm, or to
  ``rejected``; a run refreshes them;
- ``rejected``: the entity is never reconciled again;
- to confirm a candidate of the review CSV, add an entry with ``status: approved`` and its
  ``wikidata`` id (the other ids are filled on the next run).

The persons already confirmed in ``person_authorities.yaml`` (lynx persons enrich) are taken as
approved, so nothing is searched twice.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from lynx.reconcile.model import APPROVED, AUTHORITIES, PROPOSED, REJECTED, STATUSES, Decision, Entity

HEADER = """# Authority ids of the persons (E21) and places (E53) of the graph, by entity URI (lynx reconcile).
# status: approved (used in reconciliation.rdf, never changed by a run) | proposed (to review:
# set it to approved or rejected) | rejected (never reconciled). See src/lynx/reconcile/registry.py.
"""
FIELD_ORDER = ("status", "name", "wikidata", "gnd", "viaf", "ulan", "tgn", "geonames", "method", "confidence", "reason")
ID_FIELDS = {a for ids in AUTHORITIES.values() for a in ids}
PERSON_URI = "http://www.lynx.com/resource/person/"


def is_none(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() == "none")


class AuthorityFile:
    def __init__(self, path: Path | None):
        self.path = path
        self.entries: dict[str, dict[str, Any]] = {}
        self.changed = False
        if path is not None and path.is_file():
            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if not isinstance(document, dict):
                raise ValueError(f"{path} must be a YAML mapping of entity URIs to entries.")
            for uri, value in document.items():
                if is_none(value) or value == REJECTED:
                    value = {"status": REJECTED}
                if not isinstance(value, dict):
                    raise ValueError(f"{path}: entry {uri!r} must be a mapping")
                status = str(value.get("status") or PROPOSED)
                if status not in STATUSES:
                    raise ValueError(f"{path}: {uri}: status must be one of {', '.join(STATUSES)}")
                self.entries[str(uri)] = {**value, "status": status}

    def get(self, uri: str) -> dict[str, Any] | None:
        return self.entries.get(uri)

    def ids(self, uri: str) -> dict[str, str]:
        """Authority ids of an entry ('none' and empty values left out)."""

        entry = self.entries.get(uri) or {}
        return {k: str(v).strip() for k, v in entry.items() if k in ID_FIELDS and not is_none(v) and str(v).strip()}

    def fixed(self, uri: str) -> bool:
        """Approved or rejected: a run does not change the entry (it may only add missing ids)."""

        return (self.entries.get(uri) or {}).get("status") in (APPROVED, REJECTED)

    def record(self, entity: Entity, decision: Decision) -> None:
        """Store a run's decision, unless the entry is approved or rejected."""

        if self.fixed(entity.uri) or not decision.status or not (decision.qid or decision.ids):
            return
        entry: dict[str, Any] = {"status": decision.status, "name": entity.name}
        if decision.qid:
            entry["wikidata"] = decision.qid
        entry.update({k: v for k, v in decision.ids.items() if k in AUTHORITIES[entity.kind] and v})
        entry["method"] = decision.method
        if decision.confidence is not None:
            entry["confidence"] = round(decision.confidence, 2)
        if decision.reason:
            entry["reason"] = decision.reason
        if self.entries.get(entity.uri) != entry:
            self.entries[entity.uri] = entry
            self.changed = True

    def reject(self, entity: Entity, method: str, reason: str) -> None:
        if not self.fixed(entity.uri):
            self.entries[entity.uri] = {"status": REJECTED, "name": entity.name, "method": method, "reason": reason}
            self.changed = True

    def complete(self, uri: str, ids: dict[str, str]) -> None:
        """Add the ids an approved entry lacks (e.g. the VIAF id of its Wikidata item)."""

        entry = self.entries.get(uri)
        if not entry or entry.get("status") != APPROVED:
            return
        for key, value in ids.items():
            if value and key not in entry:
                entry[key] = value
                self.changed = True

    def save(self) -> None:
        if self.path is None or not self.changed:
            return
        blocks = []
        for uri in sorted(self.entries):
            entry = self.entries[uri]
            keys = [k for k in FIELD_ORDER if k in entry] + sorted(k for k in entry if k not in FIELD_ORDER)
            body = yaml.safe_dump({k: (str(entry[k]) if k in ID_FIELDS and not is_none(entry[k]) else entry[k])
                                   for k in keys}, allow_unicode=True, sort_keys=False, width=1000)
            blocks.append(yaml.safe_dump({uri: None}, allow_unicode=True, width=1000).replace(" null", "").rstrip()
                          + "\n" + "".join(f"  {line}\n" for line in body.splitlines()))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(HEADER + "\n" + "\n".join(blocks), encoding="utf-8")
        self.changed = False


def person_registry_ids(path: Path | None) -> dict[str, dict[str, str] | None]:
    """person_authorities.yaml as {person URI: ids} (None: the person must not be reconciled)."""

    if path is None or not path.is_file():
        return {}
    document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    result: dict[str, dict[str, str] | None] = {}
    for unique_id, value in document.items():
        uri = PERSON_URI + str(unique_id)
        if is_none(value):
            result[uri] = None
        elif isinstance(value, dict):
            result[uri] = {k: str(v).strip() for k, v in value.items() if not is_none(v) and str(v).strip()}
    return result
