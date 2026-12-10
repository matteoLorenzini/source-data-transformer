r"""``lynx reconcile``: link every person and place of the graph to Wikidata and its authorities.

Settings in config/lynx.yaml (all optional)::

    reconcile:
      kinds: [person, place]
      languages: [it, en]          # Wikidata search and labels
      max_km: 25                   # places: same place if closer than this
      year_tolerance: 1            # persons: years may differ by this much
      accept_name_only: false      # accept a single same-name candidate without years / coordinates
      include:                     # regular expressions on the URI: only matching entities are reconciled
        person: ['.']
        place: ['^http://www\.lynx\.com/resource/(place|site)/']   # not excavation areas, shelves, paper mills
      llm:
        provider: ollama           # ollama | openai (any OpenAI-compatible API) | none
        model: qwen2.5:7b-instruct
        url: http://localhost:11434          # openai: e.g. https://api.openai.com/v1
        api_key_env: ""                      # openai: name of the environment variable with the key

Output: <output_dir>/reconcile/<date_time>/ (and reconcile/latest) with reconciliation.rdf, review.csv
(proposed and ambiguous entities with their candidates), duplicates.csv (same name, different URIs,
no shared authority) and report.md. The registry is authorities.yaml in the registries folder.
"""

from __future__ import annotations

import argparse
import csv
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from lynx.persons.reconciliation import name_key
from lynx.pipeline.project import ConfigError, Project, check_keys
from lynx.reconcile.decide import Rules, judge
from lynx.reconcile.llm import PROVIDERS, LlmRanker, LlmSettings
from lynx.reconcile.model import APPROVED, AUTHORITIES, KINDS, PROPOSED, REJECTED, Decision, Entity
from lynx.reconcile.registry import AuthorityFile, person_registry_ids

LOGGER = logging.getLogger(__name__)
REVIEW_FIELDS = ("uri", "kind", "datasets", "entity", "status", "wikidata", "method", "confidence", "reason", "candidates")
DUPLICATE_FIELDS = ("kind", "name", "uris", "datasets")
SETTING_KEYS = {"kinds", "languages", "max_km", "year_tolerance", "accept_name_only", "include", "llm"}
# Geographic places only: the other E53 are excavation areas (stratigraphic-unit/...), shelves and boxes
# (location/..., .../shelf-location/...), paper mills, which have no Wikidata item.
DEFAULT_INCLUDE = {"person": ["."], "place": [r"^http://www\.lynx\.com/resource/(place|site)/"]}
LLM_KEYS = {"provider", "model", "url", "api_key_env", "timeout"}
# Names that are not names: never searched (fix the source cell instead).
PLACEHOLDERS = {"", "na", "n-a", "nd", "n-d", "none", "null", "test", "sconosciuto", "ignoto", "unknown"}


@dataclass
class Settings:
    kinds: list[str] = field(default_factory=lambda: list(KINDS))
    languages: list[str] = field(default_factory=lambda: ["it", "en"])
    include: dict[str, list[str]] = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_INCLUDE.items()})
    rules: Rules = field(default_factory=Rules)
    llm: LlmSettings = field(default_factory=LlmSettings)


def load_settings(document: dict[str, Any] | None) -> Settings:
    document = document or {}
    check_keys("lynx.yaml reconcile", document, SETTING_KEYS)
    settings = Settings()
    if "kinds" in document:
        settings.kinds = [str(k) for k in document["kinds"]]
        if not set(settings.kinds) <= set(KINDS):
            raise ConfigError(f"lynx.yaml reconcile.kinds: use {', '.join(KINDS)}")
    if "languages" in document:
        settings.languages = [str(l) for l in document["languages"]]
    include = document.get("include") or {}
    check_keys("lynx.yaml reconcile.include", include, set(KINDS))
    for kind, patterns in include.items():
        patterns = [patterns] if isinstance(patterns, str) else [str(p) for p in patterns or []]
        for pattern in patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ConfigError(f"lynx.yaml reconcile.include.{kind}: {pattern!r}: {exc}") from exc
        settings.include[kind] = patterns
    for key in ("max_km", "year_tolerance", "accept_name_only"):
        if key in document:
            setattr(settings.rules, key, type(getattr(settings.rules, key))(document[key]))
    llm = document.get("llm") or {}
    check_keys("lynx.yaml reconcile.llm", llm, LLM_KEYS)
    for key in LLM_KEYS:
        if key in llm and llm[key] is not None:
            setattr(settings.llm, key, type(getattr(settings.llm, key))(llm[key]))
    if settings.llm.provider not in PROVIDERS:
        raise ConfigError(f"lynx.yaml reconcile.llm.provider: use {', '.join(PROVIDERS)}")
    return settings


@dataclass
class Outcome:
    entity: Entity
    decision: Decision | None      # None: taken from the registry, nothing searched


class Reconciler:
    def __init__(self, registry: AuthorityFile, person_registry: dict[str, dict[str, str] | None],
                 lookup: Any, ranker: LlmRanker | None, rules: Rules):
        self.registry = registry
        self.person_registry = person_registry
        self.lookup = lookup
        self.ranker = ranker
        self.rules = rules
        self.counts: Counter[str] = Counter()

    def _ids(self, kind: str, qid: str, known: dict[str, str]) -> dict[str, str]:
        """The ids of the other authorities, from the Wikidata item (known ids win)."""

        candidate = self.lookup.get(qid) if qid and self.lookup is not None else None
        ids = {**(candidate.ids if candidate else {}), **known}
        return {k: v for k, v in ids.items() if k in AUTHORITIES[kind]}

    def reconcile(self, entity: Entity, search: bool = True) -> Outcome:
        entry = self.registry.get(entity.uri)
        if entry and entry.get("status") == REJECTED:
            self.counts["rejected"] += 1
            return Outcome(entity, None)
        if entry and entry.get("status") == APPROVED:
            ids = self.registry.ids(entity.uri)
            self.registry.complete(entity.uri, self._ids(entity.kind, ids.get("wikidata", ""), ids))
            self.counts["approved (registry)"] += 1
            return Outcome(entity, None)
        if entity.uri in self.person_registry:
            known = self.person_registry[entity.uri]
            if known is None:
                self.registry.reject(entity, "person_registry", "escluso in person_authorities.yaml")
                self.counts["rejected"] += 1
                return Outcome(entity, None)
            if known:
                decision = Decision(APPROVED, "person_registry", known.get("wikidata", ""),
                                    self._ids(entity.kind, known.get("wikidata", ""), known),
                                    reason="confermato in person_authorities.yaml")
                self.registry.record(entity, decision)
                self.counts["approved (person registry)"] += 1
                return Outcome(entity, decision)
        if entity.linked:
            decision = Decision(APPROVED, "graph", entity.linked.get("wikidata", ""),
                                self._ids(entity.kind, entity.linked.get("wikidata", ""), entity.linked),
                                reason="identificativo già presente nell'RDF")
            self.registry.record(entity, decision)
            self.counts["approved (already in the RDF)"] += 1
            return Outcome(entity, decision)
        if name_key(entity.name) in PLACEHOLDERS or not any(ch.isalpha() for ch in entity.name):
            self.counts["placeholder name, not searched (fix the source)"] += 1
            return Outcome(entity, Decision("", "placeholder", reason=f"nome segnaposto: {entity.name!r}"))
        if not search or self.lookup is None:
            self.counts["not searched (--limit)"] += 1
            return Outcome(entity, None)
        decision = judge(entity, self.lookup.search(entity.names), self.rules)
        if not decision.status and decision.candidates and self.ranker is not None and self.ranker.enabled:
            ranking = self.ranker.rank(entity, decision.candidates)
            if ranking is not None and ranking.qid:
                chosen = next(c for c in decision.candidates if c.qid == ranking.qid)
                decision = Decision(PROPOSED, "llm", chosen.qid, dict(chosen.ids), ranking.confidence,
                                    ranking.reason, decision.candidates)
            elif ranking is not None:
                decision.reason = f"{decision.reason}; modello: nessuno ({ranking.reason})".strip("; ")
        self.registry.record(entity, decision)
        self.counts[{APPROVED: "approved (new)", PROPOSED: "proposed"}.get(decision.status)
                    or {"none": "no candidate", "ambiguous": "ambiguous (in review.csv)"}.get(decision.method, decision.method)] += 1
        return Outcome(entity, decision)


def review_rows(outcomes: list[Outcome], registry: AuthorityFile) -> list[dict[str, str]]:
    rows = []
    for outcome in outcomes:
        entity, decision = outcome.entity, outcome.decision
        entry = registry.get(entity.uri) or {}
        status = entry.get("status", "")
        if status != PROPOSED and not (decision and decision.method == "ambiguous"):
            continue
        rows.append({
            "uri": entity.uri, "kind": entity.kind, "datasets": " ".join(entity.datasets), "entity": entity.summary(),
            "status": status or "da scegliere", "wikidata": str(entry.get("wikidata", "")),
            "method": str(entry.get("method", decision.method if decision else "")),
            "confidence": str(entry.get("confidence", "")),
            "reason": str(entry.get("reason", decision.reason if decision else "")),
            "candidates": " || ".join(c.summary() for c in (decision.candidates if decision else [])),
        })
    return rows


def duplicate_rows(entities: list[Entity], registry: AuthorityFile) -> list[dict[str, str]]:
    """Entities with the same preferred name and different URIs that share no approved Wikidata item."""

    groups: dict[tuple[str, str], list[Entity]] = {}
    for entity in entities:
        key = name_key(entity.name)
        if key:
            groups.setdefault((entity.kind, key), []).append(entity)
    rows = []
    for (kind, _), members in sorted(groups.items()):
        qids = {registry.ids(e.uri).get("wikidata") for e in members}
        if len(members) > 1 and not (len(qids) == 1 and None not in qids):
            rows.append({"kind": kind, "name": members[0].name, "uris": " ".join(e.uri for e in members),
                         "datasets": " ".join(sorted({d for e in members for d in e.datasets}))})
    return rows


def write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def included(entity: Entity, include: dict[str, list[str]]) -> bool:
    return any(re.search(pattern, entity.uri) for pattern in include.get(entity.kind, []))


def run(project: Project, datasets: list[str], offline: bool = False, no_llm: bool = False,
        limit: int | None = None, kinds: list[str] | None = None, fmt: str = "xml") -> int:
    from lynx.persons.enrich import Http
    from lynx.reconcile.collect import collect, rdf_files
    from lynx.reconcile.output import build, write
    from lynx.reconcile.wikidata import WikidataLookup

    settings = load_settings(project.reconcile)
    kinds = kinds or settings.kinds
    files = rdf_files(project.output_dir, datasets)
    if not files:
        print("No RDF found: run the datasets first (lynx run --all).")
        return 1
    print(f"Reading {len(files)} RDF files of {len({d for d, _ in files})} datasets...")
    entities, _ = collect(files)
    entities = [e for e in entities if e.kind in kinds]
    left_out = Counter(e.kind for e in entities if not included(e, settings.include))
    entities = [e for e in entities if included(e, settings.include)]
    print(f"{sum(e.kind == 'person' for e in entities)} persons, {sum(e.kind == 'place' for e in entities)} places"
          + (f" ({', '.join(f'{n} {k}s' for k, n in sorted(left_out.items()))} left out by reconcile.include)" if left_out else ""))

    root = project.output_dir / "reconcile"
    cache = root / "cache"
    registry = AuthorityFile(project.registry("authorities"))
    http = Http(cache_path=cache / "wikidata.json", offline=offline, contact=project.wikidata_contact)
    lookup = WikidataLookup(http, settings.languages)
    ranker = None if no_llm else LlmRanker(settings.llm, cache / "llm.json")
    reconciler = Reconciler(registry, person_registry_ids(project.registry("person_authorities")),
                            lookup, ranker, settings.rules)
    outcomes, searched = [], 0
    try:
        for number, entity in enumerate(entities, 1):
            needs_search = not (registry.get(entity.uri) or entity.uri in reconciler.person_registry or entity.linked)
            allowed = limit is None or searched < limit
            searched += needs_search and allowed
            outcomes.append(reconciler.reconcile(entity, search=allowed))
            if number % 50 == 0:
                print(f"  {number}/{len(entities)}")
                registry.save()
    finally:                                    # keep what was found if the run is interrupted
        registry.save()
        http.save()
        if ranker is not None:
            ranker.save()

    run_dir = root / datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    graph, groups = build(entities, registry)
    suffix = {"xml": "rdf", "turtle": "ttl"}.get(fmt, fmt)
    triples = write(graph, run_dir / f"reconciliation.{suffix}", fmt)
    review = review_rows(outcomes, registry)
    duplicates = duplicate_rows(entities, registry)
    write_csv(run_dir / "review.csv", REVIEW_FIELDS, review)
    write_csv(run_dir / "duplicates.csv", DUPLICATE_FIELDS, duplicates)
    latest = root / "latest"
    if latest.is_symlink() or latest.exists():
        latest.unlink()
    try:
        latest.symlink_to(run_dir.name, target_is_directory=True)
    except OSError:
        latest.with_suffix(".txt").write_text(run_dir.name + "\n", encoding="utf-8")

    lines = [f"# lynx reconcile {run_dir.name}", "",
             f"Datasets: {', '.join(sorted({d for d, _ in files}))}",
             f"Entities: {len(entities)}"
             + (f" ({', '.join(f'{n} {k}s' for k, n in sorted(left_out.items()))} left out by reconcile.include)"
                if left_out else ""), ""]
    lines += [f"- {name}: {count}" for name, count in sorted(reconciler.counts.items())]
    lines += ["", f"reconciliation.{suffix}: {triples} triples",
              f"Local URIs linked by a shared Wikidata item: {sum(len(u) for u in groups.values())} in {len(groups)} groups",
              f"review.csv: {len(review)} entities to review (proposed or ambiguous)",
              f"duplicates.csv: {len(duplicates)} names with more than one URI and no shared authority",
              f"Wikidata requests: {http.requests} ({http.failed} failed)"]
    if ranker is not None and ranker.enabled:
        lines.append(f"Language model ({settings.llm.provider} {settings.llm.model}): {ranker.calls} calls ({ranker.failed} failed)")
    lines += ["", f"Registry: {registry.path}",
              "Next: review review.csv, set status: approved / rejected in the registry, run lynx reconcile again, "
              "then load reconciliation.rdf into ResearchSpace."]
    (run_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nOutput: {run_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx reconcile", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="*", help="Datasets to read (default: every dataset of lynx.yaml).")
    parser.add_argument("--kind", choices=KINDS, action="append", help="Only persons or only places (repeatable).")
    parser.add_argument("--limit", type=int, help="Search at most this many new entities (a first trial).")
    parser.add_argument("--offline", action="store_true", help="No Wikidata requests: registry and cache only.")
    parser.add_argument("--no-llm", action="store_true", help="Do not ask the language model.")
    parser.add_argument("--format", choices=["xml", "turtle"], default="xml", help="Format of reconciliation.rdf.")
    return parser
