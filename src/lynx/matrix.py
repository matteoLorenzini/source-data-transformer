"""``lynx matrix``: the Harris Matrix of every excavation, from the stratigraphic sequence of the US.

The stratigraphic units (US) are read from the RDF of the latest runs: their sequence relations
(crm:P120i_occurs_after "posteriore a", crm:P120_occurs_before "anteriore a") and their excavation site
(crmarchaeo:AP5i_was_partially_or_totally_removed_by / crm:P7_took_place_at). For each site:

- US that appear only in a relation (no record of their own) are kept, marked "senza scheda", and
  given the site of the US they are related to;
- relation cycles (A after B ... after A) are contradictions in the records: the fewest relations that
  break them are set aside as conflicts (drawn dashed, listed in the report to be fixed in the records),
  the rest gives the sequence;
- redundant relations are dropped (transitive reduction: A above C is not drawn when A above B above C),
  as in a Harris Matrix;
- every US gets a level (the most recent at the top, each US below all the US that lie on it) and a
  position in its level that keeps crossings low.

Output: <output_dir>/matrix/<date_time>/ (and matrix/latest) with

- matrix.rdf: for every US lynx:matrix-site, -label, -status, -x, -y; lynx:matrix-above for the drawn
  relations, lynx:matrix-conflict for the relations in conflict; lynx:matrix-related for every US above
  or below it (the US page shows that part).
  Load it into the graph http://www.lynx.com/graph/matrix of ResearchSpace (drop the graph first);
- report.md: per site the counts, the cycles, the US without a record, relations between sites.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import unquote

LYNX = "http://www.lynx.com/resource/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"
CRMARCHAEO = "http://www.cidoc-crm.org/extensions/crmarchaeo/"
GRAPH = "http://www.lynx.com/graph/matrix"
X_STEP = 110          # distance between two US of a level
Y_STEP = 80           # distance between two levels
COMPONENT_GAP = 2     # empty columns between separate parts of a matrix
SWEEPS = 8            # barycenter passes to reduce crossings
STATUS_RECORD, STATUS_NO_RECORD, STATUS_CONFLICT = "scheda", "senza scheda", "in conflitto"


# --- graph algorithms (plain Python: a matrix has tens or hundreds of US) ---------------------------

def strongly_connected(nodes: list[str], succ: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan's strongly connected components, iterative (no recursion limit)."""

    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(sorted(succ.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, children = work[-1]
            advanced = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter
                    counter += 1
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(succ.get(child, ())))))
                    advanced = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(sorted(component, key=sort_key))
    return components


def reachable(start: str, succ: dict[str, set[str]], skip_edge: tuple[str, str] | None = None) -> set[str]:
    """Nodes reachable from start (start excluded unless on a cycle), optionally ignoring one edge."""

    seen: set[str] = set()
    todo = [start]
    while todo:
        node = todo.pop()
        for child in succ.get(node, ()):
            if skip_edge == (node, child) or child in seen:
                continue
            seen.add(child)
            todo.append(child)
    return seen


def transitive_reduction(succ: dict[str, set[str]]) -> set[tuple[str, str]]:
    """Edges of a DAG that no longer path implies."""

    return {(a, b) for a, targets in succ.items() for b in targets
            if b not in reachable(a, succ, skip_edge=(a, b))}


def feedback_edges(component: list[str], succ: dict[str, set[str]]) -> set[tuple[str, str]]:
    """Edges to set aside so that a cycle-connected group of nodes gets an order (greedy heuristic of
    Eades, Lin and Smyth: few edges, the ones that most go against the rest)."""

    members = set(component)
    out = {n: {m for m in succ.get(n, ()) if m in members} for n in component}
    inc: dict[str, set[str]] = {n: set() for n in component}
    for n, targets in out.items():
        for m in targets:
            inc[m].add(n)
    left, right = [], []
    remaining = set(component)

    def drop(node: str) -> None:
        remaining.discard(node)
        for m in out[node]:
            inc[m].discard(node)
        for m in inc[node]:
            out[m].discard(node)

    while remaining:
        changed = True
        while changed:
            changed = False
            for node in sorted(remaining, key=sort_key):
                if not out[node]:                  # sink: goes to the bottom
                    right.insert(0, node)
                    drop(node)
                    changed = True
                elif not inc[node]:                # source: goes to the top
                    left.append(node)
                    drop(node)
                    changed = True
        if remaining:
            node = max(sorted(remaining, key=sort_key), key=lambda n: len(out[n]) - len(inc[n]))
            left.append(node)
            drop(node)
    order = {n: i for i, n in enumerate(left + right)}
    return {(a, b) for a in component for b in succ.get(a, ()) if b in members and order[a] > order[b]}


def levels(nodes: list[str], succ: dict[str, set[str]]) -> dict[str, int]:
    """Longest-path level in a DAG: 0 for nodes nothing lies on, else one more than the deepest above."""

    pred: dict[str, set[str]] = defaultdict(set)
    for a, targets in succ.items():
        for b in targets:
            pred[b].add(a)
    level: dict[str, int] = {}
    indegree = {n: len(pred[n]) for n in nodes}
    ready = [n for n in nodes if indegree[n] == 0]
    for n in ready:
        level[n] = 0
    while ready:
        node = ready.pop()
        for child in succ.get(node, ()):
            level[child] = max(level.get(child, 0), level[node] + 1)
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    return level


def order_levels(level: dict[str, int], succ: dict[str, set[str]]) -> list[list[str]]:
    """Nodes of each level, ordered by the barycenter heuristic (fewer crossings)."""

    depth = max(level.values(), default=-1) + 1
    rows = [sorted((n for n in level if level[n] == d), key=sort_key) for d in range(depth)]
    pred: dict[str, set[str]] = defaultdict(set)
    for a, targets in succ.items():
        for b in targets:
            pred[b].add(a)

    def sweep(row: list[str], neighbours: dict[str, set[str]], reference: list[str]) -> list[str]:
        position = {n: i for i, n in enumerate(reference)}
        current = {n: i for i, n in enumerate(row)}

        def barycenter(node: str) -> float:
            near = [position[m] for m in neighbours.get(node, ()) if m in position]
            return sum(near) / len(near) if near else current[node]
        return sorted(row, key=lambda n: (barycenter(n), current[n]))

    for _ in range(SWEEPS):
        for d in range(1, depth):
            rows[d] = sweep(rows[d], pred, rows[d - 1])
        for d in range(depth - 2, -1, -1):
            rows[d] = sweep(rows[d], succ, rows[d + 1])
    return rows


def sort_key(uri: str) -> tuple:
    """US in numeric order where the identifier is a number."""

    tail = unit_id(uri)
    try:
        return (0, float(tail), tail)
    except ValueError:
        return (1, 0.0, tail)


def unit_id(uri: str) -> str:
    return unquote(uri.rstrip("/").rsplit("/", 1)[-1]).strip()


# --- the matrix of one site ------------------------------------------------------------------------

class SiteMatrix:
    def __init__(self, site: str, units: set[str], edges: set[tuple[str, str]]):
        self.site = site
        self.units = sorted(units, key=sort_key)
        self.edges = edges                                  # (later, earlier), both in units
        succ: dict[str, set[str]] = defaultdict(set)
        for a, b in edges:
            succ[a].add(b)
        self.cycles = [c for c in strongly_connected(self.units, succ) if len(c) > 1]
        self.conflicts = set()                              # relations set aside to break the cycles
        for cycle in self.cycles:
            self.conflicts |= feedback_edges(cycle, succ)
        dag: dict[str, set[str]] = defaultdict(set)
        for a, b in edges - self.conflicts:
            dag[a].add(b)
        self.drawn = transitive_reduction(dag)
        self.redundant = len(edges) - len(self.conflicts) - len(self.drawn)
        # US above / below each US (the whole sequence it belongs to)
        below = {u: reachable(u, dag) for u in self.units}
        above: dict[str, set[str]] = defaultdict(set)
        for u, lower in below.items():
            for v in lower:
                above[v].add(u)
        self.related = {u: below[u] | above[u] for u in self.units}
        self.position = self._layout(dag)

    def _layout(self, dag: dict[str, set[str]]) -> dict[str, tuple[int, int]]:
        """x, y of every US: separate parts of the matrix side by side, the largest first."""


        neighbours: dict[str, set[str]] = defaultdict(set)
        for a, targets in dag.items():
            for b in targets:
                neighbours[a].add(b)
                neighbours[b].add(a)
        parts, seen = [], set()
        for n in self.units:
            if n in seen:
                continue
            part, todo = [], [n]
            seen.add(n)
            while todo:
                m = todo.pop()
                part.append(m)
                for k in sorted(neighbours[m] - seen, key=sort_key):
                    seen.add(k)
                    todo.append(k)
            parts.append(part)
        parts.sort(key=lambda p: (-len(p), sort_key(min(p, key=sort_key))))
        position: dict[str, tuple[int, int]] = {}
        column = 0
        for part in parts:
            members = set(part)
            sub = {a: {b for b in dag.get(a, ()) if b in members} for a in part}
            rows = order_levels(levels(part, sub), sub)
            width = max(len(row) for row in rows)
            for depth, row in enumerate(rows):
                start = column + (width - len(row)) / 2
                for i, u in enumerate(row):
                    position[u] = (round((start + i) * X_STEP), depth * Y_STEP)
            column += width + COMPONENT_GAP
        return position


# --- reading and writing ----------------------------------------------------------------------------

def read_units(graph) -> tuple[set[tuple[str, str]], dict[str, set[str]], set[str], dict[str, str]]:
    """Sequence edges (later, earlier), sites of the US, US with a record, label of the US."""

    from rdflib import URIRef
    from rdflib.namespace import RDFS

    after, before = URIRef(CRM + "P120i_occurs_after"), URIRef(CRM + "P120_occurs_before")
    removed_by, took_place_at = URIRef(CRMARCHAEO + "AP5i_was_partially_or_totally_removed_by"), URIRef(CRM + "P7_took_place_at")
    identified_by, has_type = URIRef(CRM + "P1_is_identified_by"), URIRef(CRM + "P2_has_type")
    us_number = URIRef(LYNX + "us-number")

    edges: set[tuple[str, str]] = set()
    for later, earlier in graph.subject_objects(after):
        edges.add((str(later), str(earlier)))
    for earlier, later in graph.subject_objects(before):
        edges.add((str(later), str(earlier)))
    edges = {(a, b) for a, b in edges if a != b}
    units = {u for e in edges for u in e}
    sites: dict[str, set[str]] = defaultdict(set)
    recorded: set[str] = set()
    labels: dict[str, str] = {}
    for u in units:
        node = URIRef(u)
        for excavation in graph.objects(node, removed_by):
            recorded.add(u)
            for site in graph.objects(excavation, took_place_at):
                sites[u].add(str(site))
        number = ""
        for identifier in graph.objects(node, identified_by):
            if (identifier, has_type, us_number) in graph:
                number = str(graph.value(identifier, RDFS.label) or "").strip()
        labels[u] = f"US {number or unit_id(u)}"
    return edges, sites, recorded, labels


def assign_sites(edges: set[tuple[str, str]], sites: dict[str, set[str]]) -> dict[str, str]:
    """One site per US: its own, else the most common one among the US it is related to (repeated
    until nothing changes, so a chain of US without a record follows the site it hangs from)."""

    neighbours: dict[str, set[str]] = defaultdict(set)
    for a, b in edges:
        neighbours[a].add(b)
        neighbours[b].add(a)
    site_of = {u: sorted(s)[0] for u, s in sites.items() if s}
    changed = True
    while changed:
        changed = False
        for u in sorted(neighbours, key=sort_key):
            if u in site_of:
                continue
            votes = Counter(site_of[n] for n in neighbours[u] if n in site_of)
            if votes:
                site_of[u] = sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
                changed = True
    return site_of


def build(graph) -> tuple[list[SiteMatrix], dict]:
    edges, sites, recorded, labels = read_units(graph)
    site_of = assign_sites(edges, sites)
    by_site: dict[str, set[tuple[str, str]]] = defaultdict(set)
    across, unplaced = [], set()
    for a, b in edges:
        sa, sb = site_of.get(a), site_of.get(b)
        if sa is None or sb is None:
            unplaced.update(u for u in (a, b) if site_of.get(u) is None)
        elif sa != sb:
            across.append((a, b))
        else:
            by_site[sa].add((a, b))
    matrices = [SiteMatrix(site, {u for e in site_edges for u in e}, site_edges)
                for site, site_edges in sorted(by_site.items())]
    info = {"recorded": recorded, "labels": labels, "across": across, "unplaced": unplaced,
            "multi_site": {u: s for u, s in sites.items() if len(s) > 1}}
    return matrices, info


def to_graph(matrices: list[SiteMatrix], info: dict):
    from rdflib import Graph, Literal, URIRef
    from rdflib.namespace import XSD

    g = Graph()
    g.bind("lynx", LYNX)
    p = {name: URIRef(LYNX + "matrix-" + name)
         for name in ("site", "label", "status", "x", "y", "above", "conflict", "related")}
    conflict_members = {u for m in matrices for e in m.conflicts for u in e}
    for m in matrices:
        for u in m.units:
            node = URIRef(u)
            x, y = m.position[u]
            status = STATUS_CONFLICT if u in conflict_members else STATUS_RECORD if u in info["recorded"] else STATUS_NO_RECORD
            g.add((node, p["site"], URIRef(m.site)))
            g.add((node, p["label"], Literal(info["labels"][u])))
            g.add((node, p["status"], Literal(status)))
            g.add((node, p["x"], Literal(x, datatype=XSD.integer)))
            g.add((node, p["y"], Literal(y, datatype=XSD.integer)))
            for other in m.related[u]:
                g.add((node, p["related"], URIRef(other)))
        for a, b in m.drawn:
            g.add((URIRef(a), p["above"], URIRef(b)))
        for a, b in m.conflicts:
            g.add((URIRef(a), p["conflict"], URIRef(b)))
    return g


def report(matrices: list[SiteMatrix], info: dict, site_names: dict[str, str], run_name: str) -> str:
    labels = info["labels"]
    lines = [f"# lynx matrix {run_name}", "",
             "Matrix di Harris per sito dalle relazioni di sequenza delle US (posteriore a / anteriore a).", ""]
    for m in matrices:
        no_record = [u for u in m.units if u not in info["recorded"]]
        depth = max((y for _, y in m.position.values()), default=0) // Y_STEP + 1
        lines += [f"## {site_names.get(m.site) or m.site}", "",
                  f"- {len(m.units)} US ({len(no_record)} senza scheda), {len(m.edges)} relazioni: "
                  f"{len(m.drawn)} disegnate, {m.redundant} implicite in altre catene, {len(m.conflicts)} in conflitto; "
                  f"{depth} livelli",
                  f"- sito: {m.site}"]
        if m.conflicts:
            many = len(m.conflicts) > 1
            lines.append(f"- **{len(m.conflicts)} {'relazioni' if many else 'relazione'} in conflitto** con il resto "
                         "della sequenza (formano cicli: "
                         "A posteriore a B … posteriore a A). Messe da parte, tratteggiate in rosso nel Matrix: "
                         "da verificare nelle schede.")
            lines += [f"  - {labels[a]} posteriore a {labels[b]}" for a, b in sorted(m.conflicts, key=lambda e: (sort_key(e[0]), sort_key(e[1])))]
        if no_record:
            lines.append("- US citate nelle relazioni ma senza scheda: " + ", ".join(labels[u] for u in no_record))
        lines.append("")
    if info["across"]:
        lines += ["## Relazioni tra US di siti diversi (non disegnate)", ""]
        lines += [f"- {labels[a]} posteriore a {labels[b]} ({a} → {b})" for a, b in sorted(info["across"])] + [""]
    if info["unplaced"]:
        lines += ["## US senza sito (né proprio né delle US collegate; non disegnate)", "",
                  ", ".join(labels[u] for u in sorted(info["unplaced"], key=sort_key)), ""]
    if info["multi_site"]:
        lines += ["## US con più siti (usato il primo)", ""]
        lines += [f"- {labels.get(u, u)}: {', '.join(sorted(s))}" for u, s in sorted(info["multi_site"].items())] + [""]
    lines += ["## Caricamento in ResearchSpace", "",
              f"Carica matrix.rdf nel grafo `{GRAPH}`, dopo `DROP SILENT GRAPH <{GRAPH}>`.", ""]
    return "\n".join(lines)


def run(project, datasets: list[str], fmt: str = "xml") -> int:
    from rdflib import Graph, URIRef
    from rdflib.namespace import RDFS

    from lynx.reconcile.collect import load, rdf_files

    files = rdf_files(project.output_dir, datasets)
    if not files:
        print("No RDF found: run the datasets first (lynx run --all).")
        return 2
    data = Graph()
    for _, path in files:
        try:
            data += load(path)
        except Exception as exc:                     # report it, use the rest
            print(f"Skipped {path}: {exc}")
    matrices, info = build(data)
    if not matrices:
        print("No stratigraphic sequence (crm:P120_occurs_before / P120i_occurs_after) in the RDF.")
        return 2
    site_names = {m.site: str(data.value(URIRef(m.site), RDFS.label) or "") for m in matrices}

    out = project.output_dir / "matrix" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    suffix = {"xml": "rdf", "turtle": "ttl", "nt": "nt"}[fmt]
    to_graph(matrices, info).serialize(destination=str(out / f"matrix.{suffix}"), format=fmt)
    (out / "report.md").write_text(report(matrices, info, site_names, out.name), encoding="utf-8")
    latest = out.parent / "latest"
    if latest.is_symlink() or latest.exists():
        latest.unlink()
    try:
        latest.symlink_to(out.name, target_is_directory=True)
    except OSError:
        latest.with_suffix(".txt").write_text(out.name + "\n", encoding="utf-8")

    for m in matrices:
        conflicts = f", {len(m.conflicts)} in conflitto (report.md)" if m.conflicts else ""
        print(f"{site_names.get(m.site) or m.site}: {len(m.units)} US, {len(m.drawn)} relazioni disegnate{conflicts}")
    print(f"\n{out / ('matrix.' + suffix)}\n{out / 'report.md'}\n"
          f"Load it into ResearchSpace in the graph {GRAPH} (DROP SILENT GRAPH <{GRAPH}> first).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx matrix", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="*", help="Datasets to read (default: all those of lynx.yaml).")
    parser.add_argument("--format", choices=["xml", "turtle", "nt"], default="xml",
                        help="RDF format of the output (default xml: matrix.rdf).")
    return parser


def main(argv: list[str] | None = None) -> int:
    from lynx.pipeline.project import load_project

    args = build_parser().parse_args(argv)
    project = load_project()
    return run(project, args.datasets or project.datasets, args.format)
