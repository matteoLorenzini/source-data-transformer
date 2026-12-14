"""``lynx matrix``: the Harris Matrix of every excavation, from the stratigraphic sequence of the US.

The stratigraphic units (US) are read from the RDF of the latest runs: their sequence relations
(crm:P120i_occurs_after "posteriore a", crm:P120_occurs_before "anteriore a") and their excavation site
(crmarchaeo:AP5i_was_partially_or_totally_removed_by / crm:P7_took_place_at, the E27 site and the place of
type saggio). One Matrix for each trench (saggio) of a site; relations between trenches are only reported:

- US that appear only in a relation (no record of their own) are kept, marked "senza scheda", and
  given the site of the US they are related to;
- relation cycles (A after B ... after A) are contradictions in the records: the fewest relations that
  break them are set aside as conflicts (drawn dashed, listed in the report to be fixed in the records),
  the rest gives the sequence;
- redundant relations are dropped (transitive reduction: A above C is not drawn when A above B above C),
  as in a Harris Matrix;
- every US gets a level (the most recent at the top, each US below all the US that lie on it) and a
  position in its level that keeps crossings low; with phases (Fase of the record), the US of a phase
  stay in its band, the bands in the order of the sequence;
- the drawing is the one of a Harris Matrix: circles for the positive US, squares for the negative ones
  (a minus in the number, or "negativa" in the definition), orthogonal lines through a bar under every US.

Output: <output_dir>/matrix/<date_time>/ (and matrix/latest) with

- matrix.rdf: for every trench <site>/matrix/<saggio> lynx:matrix-in <site>, -name, -units; for every US
  lynx:matrix-of <matrix>, lynx:matrix-site, -label, -short, -shape, -status, -x, -y; lynx:matrix-above
  for the relations of the Matrix, lynx:matrix-conflict for the relations in conflict, lynx:matrix-related
  for every US above or below it; the drawing: junction points (status "giunzione") linked by
  lynx:matrix-segment, and the phase bands (status "fase-pari"/"fase-dispari", -width, -height).
  the sequence of every US (the US up to FOCUS_DEPTH relations above and below), laid out alone, with
  its own positions: records <US>/matrix/pos/<n> (lynx:matrix-view <US>/matrix, -node, -x, -y) and lines
  <US>/matrix/edge/<n> (-from, -to, -edge lynx:matrix-segment / lynx:matrix-conflict).
  Load it into the graph http://www.lynx.com/graph/matrix of ResearchSpace (drop the graph first);
- report.md: per site the counts, the conflicts, the US without a record, relations between sites.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import quote, unquote

LYNX = "http://www.lynx.com/resource/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"
CRMARCHAEO = "http://www.cidoc-crm.org/extensions/crmarchaeo/"
GRAPH = "http://www.lynx.com/graph/matrix"
X_STEP = 110          # distance between two US of a level
Y_STEP = 80           # distance between two levels
COMPONENT_GAP = 2     # empty columns between separate parts of a matrix
SWEEPS = 12           # barycenter passes to reduce crossings
TRACK_GAP = 8         # vertical distance between two bars of the same level that overlap
BAND_MARGIN = 0.5     # a phase band reaches half a level above and below its US
SHAPE_CIRCLE, SHAPE_SQUARE = "cerchio", "quadrato"
STATUS_JUNCTION = "giunzione"
KEY_SEP = "\t"          # a matrix is one trench (saggio) of a site: "<site>\t<trench>"
FOCUS_DEPTH = 3       # the sequence of a US: the US up to this many relations above and below it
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


def phased_levels(nodes: list[str], succ: dict[str, set[str]], phase_of: dict[str, str]) -> tuple[dict[str, int], list[str]]:
    """Longest-path levels where the US of each phase stay below the US of the phase above.

    Phases are ordered by the mean level of their US (the most recent first). A US without a phase
    is free. Returns the levels and the phases in order."""

    level = levels(nodes, succ)
    present = [p for p in dict.fromkeys(phase_of.get(n) for n in nodes) if p]
    if not present:
        return level, []
    mean = {p: sum(level[n] for n in nodes if phase_of.get(n) == p) / sum(1 for n in nodes if phase_of.get(n) == p)
            for p in present}
    order = sorted(present, key=lambda p: (mean[p], p))
    pred: dict[str, set[str]] = defaultdict(set)
    for a, targets in succ.items():
        for b in targets:
            pred[b].add(a)
    topological = sorted(nodes, key=lambda n: (level[n], sort_key(n)))
    floor = {p: 0 for p in order}
    for _ in range(len(order) + 2):
        new: dict[str, int] = {}
        for n in topological:
            above = [new[m] + 1 for m in pred[n] if m in new]
            new[n] = max([floor.get(phase_of.get(n), 0)] + above)
        bottom = -1
        changed = False
        for p in order:
            if floor[p] < bottom + 1:
                floor[p] = bottom + 1
                changed = True
            bottom = max([bottom] + [new[n] for n in nodes if phase_of.get(n) == p])
        level = new
        if not changed:
            break
    return level, order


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
        for d in range(1, depth):                      # against the nearest level that is not empty
            above = next((rows[k] for k in range(d - 1, -1, -1) if rows[k]), [])
            rows[d] = sweep(rows[d], pred, above)
        for d in range(depth - 2, -1, -1):
            below = next((rows[k] for k in range(d + 1, depth) if rows[k]), [])
            rows[d] = sweep(rows[d], succ, below)
    return rows


def place_in_order(desired: list[float], weight: list[float], gap: list[float]) -> list[float]:
    """Positions closest to the desired ones (weighted least squares) that keep the order and at
    least gap[i] between item i-1 and item i (pool adjacent violators)."""

    offset = [0.0]
    for g in gap[1:]:
        offset.append(offset[-1] + g)
    blocks: list[list[float]] = []                     # [weighted sum, weight, first, last]
    for i, (d, w) in enumerate(zip(desired, weight)):
        blocks.append([(d - offset[i]) * w, w, i, i])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            last = blocks.pop()
            blocks[-1] = [blocks[-1][0] + last[0], blocks[-1][1] + last[1], blocks[-1][2], last[3]]
    result = [0.0] * len(desired)
    for total, w, first, last in blocks:
        for i in range(first, last + 1):
            result[i] = total / w + offset[i]
    return result


def straighten(rows: list[list[str]], succ: dict[str, set[str]], virtual: set[str]) -> dict[str, float]:
    """x of every node of the ordered rows: each node moves towards the median of its neighbours
    above and below, keeping the order of its row; invisible points weigh more and take less room,
    so long lines stay straight and thin."""

    pred: dict[str, set[str]] = defaultdict(set)
    for a, targets in succ.items():
        for b in targets:
            pred[b].add(a)
    size = {n: (X_STEP * 0.35 if n in virtual else X_STEP) for row in rows for n in row}
    x: dict[str, float] = {}
    for row in rows:
        start = -sum(size[n] for n in row) / 2
        for n in row:
            x[n] = start + size[n] / 2
            start += size[n]

    def settle(row: list[str], neighbours) -> None:
        if not row:
            return
        desired = []
        for n in row:
            near = sorted(x[m] for m in neighbours(n) if m in x)
            if near:
                middle = len(near) // 2
                desired.append(near[middle] if len(near) % 2 else (near[middle - 1] + near[middle]) / 2)
            else:
                desired.append(x[n])
        weight = [8.0 if n in virtual else 1.0 for n in row]
        gap = [0.0] + [(size[a] + size[b]) / 2 for a, b in zip(row, row[1:])]
        for n, value in zip(row, place_in_order(desired, weight, gap)):
            x[n] = value

    for _ in range(SWEEPS):
        for row in rows[1:]:
            settle(row, lambda n: pred[n])
        for row in reversed(rows[:-1]):
            settle(row, lambda n: succ.get(n, ()))
    for row in rows:
        settle(row, lambda n: pred[n] | succ.get(n, set()))
    return x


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
    def __init__(self, site: str, units: set[str], edges: set[tuple[str, str]],
                 phase_of: dict[str, str] | None = None, base: str = "", name: str = ""):
        self.site = site
        self.base = base or f"{site}/matrix"                 # IRI of this matrix, prefix of its points
        self.name = name                                     # trench (saggio), "" for the whole site
        self.phase_of = {u: p for u, p in (phase_of or {}).items() if u in units and p}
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
        self.phases: list[str] = []
        self.position = self._layout(dag)
        self.junctions, self.segments = route(self.position, self.links, self.junction_iri)
        for point in self.virtual:                              # invisible points are junctions too
            self.junctions[point] = self.position.pop(point)
        self.bands = self._bands()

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
        level, self.phases = phased_levels(self.units, dag, self.phase_of)
        # A relation that spans several levels gets an invisible point on every level in between:
        # the points take part in the ordering, so the line has its own column and passes no US.
        self.virtual: set[str] = set()
        self.links: set[tuple[str, str]] = set()              # drawn relations, split level by level
        layered = dict(level)
        for a, b in sorted(self.drawn):
            chain = [a]
            for depth in range(level[a] + 1, level[b]):
                point = f"{self.base}/point/{quote(unit_id(a), safe='')}-{quote(unit_id(b), safe='')}-{depth}"
                layered[point] = depth
                self.virtual.add(point)
                chain.append(point)
            chain.append(b)
            self.links.update(zip(chain, chain[1:]))
        owner = {}
        for part_index, part in enumerate(parts):
            for u in part:
                owner[u] = part_index
        for a, b in sorted(self.drawn):                        # points belong to the part of their US
            for point in self.virtual:
                if point.startswith(f"{self.base}/point/{quote(unit_id(a), safe='')}-{quote(unit_id(b), safe='')}-"):
                    owner[point] = owner[a]
        position: dict[str, tuple[int, int]] = {}
        column = 0
        for part_index in range(len(parts)):
            members = {n for n, i in owner.items() if i == part_index}
            sub: dict[str, set[str]] = defaultdict(set)
            for a, b in self.links:
                if a in members:
                    sub[a].add(b)
            rows = order_levels({n: layered[n] for n in members}, sub)
            xs = straighten(rows, sub, self.virtual)
            chains: dict[str, list[str]] = defaultdict(list)   # the points of one relation: one column
            for point in members & self.virtual:
                chains[point.rsplit("-", 1)[0]].append(point)
            for points in chains.values():
                values = sorted(xs[p] for p in points)
                for p in points:
                    xs[p] = values[len(values) // 2]
            shift = column * X_STEP - min(xs.values(), default=0)
            for depth, row in enumerate(rows):
                for u in row:
                    position[u] = (round(xs[u] + shift), depth * Y_STEP)
            column += (max(xs.values(), default=0) - min(xs.values(), default=0)) / X_STEP + 1 + COMPONENT_GAP
        return position

    def junction_iri(self, parent: str, index: int) -> str:
        return f"{self.base}/junction/{quote(unit_id(parent), safe='')}-{index}"

    def _bands(self) -> list[dict]:
        """One band per phase: from half a level above its first US to half a level below its last."""

        if not self.phases:
            return []
        xs = [x for x, _ in self.position.values()]
        left, right = min(xs) - X_STEP * 0.6, max(xs) + X_STEP * 0.6
        bands = []
        for i, phase in enumerate(self.phases):
            ys = [self.position[u][1] for u in self.units if self.phase_of.get(u) == phase]
            top, bottom = min(ys) - Y_STEP * BAND_MARGIN, max(ys) + Y_STEP * BAND_MARGIN
            status = "fase-pari" if i % 2 else "fase-dispari"         # in the IRI: the page styles by IRI
            bands.append({"iri": f"{self.base}/{status}/{i + 1}", "label": phase, "status": status,
                          "x": round((left + right) / 2), "y": round((top + bottom) / 2),
                          "width": round(right - left), "height": round(bottom - top)})
        return bands


def route(position: dict[str, tuple[int, int]], drawn: set[tuple[str, str]], junction_iri) -> tuple[dict[str, tuple[int, int]], set[tuple[str, str]]]:
    """Orthogonal lines of a Harris Matrix: from every US a vertical line goes down to a bar, the bar
    runs over all the US below it, and from the bar a vertical line goes down to each of them.

    Bars of the same level that overlap get different heights (tracks), so they do not merge.
    Returns the junction points and the segments between US and junction points."""

    children: dict[str, list[str]] = defaultdict(list)
    for a, b in drawn:
        children[a].append(b)
    by_level: dict[int, list[str]] = defaultdict(list)
    for parent in children:
        by_level[position[parent][1]].append(parent)
    track: dict[str, int] = {}
    tracks_of_level: dict[int, int] = {}
    for y, parents in by_level.items():
        span = {p: (min([position[p][0]] + [position[c][0] for c in children[p]]),
                    max([position[p][0]] + [position[c][0] for c in children[p]])) for p in parents}
        ends: list[float] = []                               # right end of the last bar of each track
        for p in sorted(parents, key=lambda q: (span[q][0], span[q][1])):
            for t, end in enumerate(ends):
                if span[p][0] > end:
                    ends[t] = span[p][1]
                    track[p] = t
                    break
            else:
                ends.append(span[p][1])
                track[p] = len(ends) - 1
        tracks_of_level[y] = len(ends)
    junctions: dict[str, tuple[int, int]] = {}
    segments: set[tuple[str, str]] = set()
    for parent, kids in children.items():
        x_parent, y_parent = position[parent]
        count = tracks_of_level[y_parent]
        offset = (track[parent] - (count - 1) / 2) * TRACK_GAP
        offset = max(-Y_STEP / 4, min(Y_STEP / 4, offset))
        y_bar = round(y_parent + Y_STEP / 2 + offset)
        xs = sorted({x_parent} | {position[c][0] for c in kids})
        point = {x: junction_iri(parent, i) for i, x in enumerate(xs)}
        for x, iri in point.items():
            junctions[iri] = (x, y_bar)
        segments.add((parent, point[x_parent]))
        for left, right in zip(xs, xs[1:]):
            segments.add((point[left], point[right]))
        for c in kids:
            segments.add((point[position[c][0]], c))
    return junctions, segments


# --- reading and writing ----------------------------------------------------------------------------

def read_units(graph) -> tuple[set[tuple[str, str]], dict[str, set[str]], set[str], dict[str, str], dict[str, str], set[str]]:
    """Sequence edges (later, earlier), sites of the US, US with a record, label of the US, phase of
    the US, negative US."""

    from rdflib import URIRef
    from rdflib.namespace import RDF, RDFS

    after, before = URIRef(CRM + "P120i_occurs_after"), URIRef(CRM + "P120_occurs_before")
    removed_by, took_place_at = URIRef(CRMARCHAEO + "AP5i_was_partially_or_totally_removed_by"), URIRef(CRM + "P7_took_place_at")
    identified_by, has_type = URIRef(CRM + "P1_is_identified_by"), URIRef(CRM + "P2_has_type")
    us_number = URIRef(LYNX + "us-number")
    produced_by, part_of = URIRef(CRMARCHAEO + "AP7i_was_produced_by"), URIRef(CRM + "P9i_forms_part_of")
    referred_by, definition = URIRef(CRM + "P67i_is_referred_to_by"), URIRef(LYNX + "definizione")
    phase_class = URIRef(CRM + "E5_Event")
    site_class = URIRef(CRM + "E27_Site")
    trench_type = URIRef(LYNX + "saggio")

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
    phases: dict[str, str] = {}
    negative: set[str] = set()
    for u in units:
        node = URIRef(u)
        # phase: genesis -P9i-> activity -P9i-> phase (E5), as in a8_a2.yaml
        for genesis in graph.objects(node, produced_by):
            for activity in graph.objects(genesis, part_of):
                for phase in graph.objects(activity, part_of):
                    if (phase, RDF.type, phase_class) in graph:
                        name = str(graph.value(phase, RDFS.label) or "").strip()
                        if name:
                            phases[u] = name
        texts = [str(graph.value(d, RDFS.label) or "") for d in graph.objects(node, referred_by)
                 if (d, has_type, definition) in graph]
        if unit_id(u).startswith("-") or any("negativ" in t.lower() for t in texts):
            negative.add(u)
        for excavation in graph.objects(node, removed_by):
            recorded.add(u)
            places = list(graph.objects(excavation, took_place_at))
            # the site (E27); the area, saggio ... of the US are places of the excavation too
            site_places = [p for p in places if (p, RDF.type, site_class) in graph] or places
            trench = ""
            for place in places:
                if (place, has_type, trench_type) in graph:
                    trench = str(graph.value(place, RDFS.label) or "").strip()
            for site in site_places:
                sites[u].add(f"{site}{KEY_SEP}{trench}")
        number = ""
        for identifier in graph.objects(node, identified_by):
            if (identifier, has_type, us_number) in graph:
                number = str(graph.value(identifier, RDFS.label) or "").strip()
        labels[u] = f"US {number or unit_id(u)}"
    return edges, sites, recorded, labels, phases, negative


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


def matrix_base(site: str, trench: str) -> str:
    return f"{site}/matrix" + (f"/{quote(trench, safe='')}" if trench else "")


def focus(m: SiteMatrix, unit: str, phases: dict[str, str]) -> SiteMatrix:
    """The sequence of one US: the US within FOCUS_DEPTH relations above and below it, laid out alone."""

    down: dict[str, set[str]] = defaultdict(set)
    up: dict[str, set[str]] = defaultdict(set)
    for a, b in m.drawn:
        down[a].add(b)
        up[b].add(a)
    members = {unit}
    for step in (down, up):
        frontier = {unit}
        for _ in range(FOCUS_DEPTH):
            frontier = {n for f in frontier for n in step[f]} - members
            members |= frontier
    edges = {(a, b) for a, b in m.edges if a in members and b in members}
    return SiteMatrix(m.site, members, edges, phases, base=f"{unit}/matrix", name=m.name)


def build(graph) -> tuple[list[SiteMatrix], dict]:
    edges, sites, recorded, labels, phases, negative = read_units(graph)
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
    matrices = []
    for key, site_edges in sorted(by_site.items()):
        site, trench = key.split(KEY_SEP)
        matrices.append(SiteMatrix(site, {u for e in site_edges for u in e}, site_edges, phases,
                                   base=matrix_base(site, trench), name=trench))
    views = {u: focus(m, u, phases) for m in matrices for u in m.units}
    info = {"recorded": recorded, "labels": labels, "negative": negative, "across": across, "unplaced": unplaced,
            "multi_site": {u: s for u, s in sites.items() if len(s) > 1}, "views": views}
    return matrices, info


def to_graph(matrices: list[SiteMatrix], info: dict):
    from rdflib import Graph, Literal, Namespace, URIRef
    from rdflib.namespace import RDF, RDFS, XSD

    PLATFORM = Namespace("http://www.researchspace.org/resource/system/")
    LDP = Namespace("http://www.w3.org/ns/ldp#")
    g = Graph()
    g.bind("lynx", LYNX)
    p = {name: URIRef(LYNX + "matrix-" + name)
         for name in ("site", "label", "short", "shape", "status", "x", "y", "width", "height",
                      "above", "conflict", "related", "segment", "of", "in", "name", "units",
                      "view", "node", "from", "to", "edge",
                      "css-shape", "css-size", "css-border", "css-color", "css-border-width")}

    def css(node, status: str, negative: bool) -> None:
        """How the page draws the US (ResearchSpace styles a node by its values, not by tests on them)."""

        g.add((node, p["css-shape"], Literal("rectangle" if negative else "ellipse")))
        g.add((node, p["css-size"], Literal(40 if negative else 44, datatype=XSD.integer)))
        g.add((node, p["css-border"], Literal("dashed" if status == STATUS_NO_RECORD else "solid")))
        g.add((node, p["css-color"], Literal({STATUS_CONFLICT: "#b3261e", STATUS_NO_RECORD: "#8a8a8a"}.get(status, "#222222"))))
        g.add((node, p["css-border-width"], Literal(2.5 if status == STATUS_CONFLICT else 1.5, datatype=XSD.decimal)))

    def place(node, m: SiteMatrix, x: int, y: int, status: str) -> None:
        g.add((node, p["site"], URIRef(m.site)))
        g.add((node, p["of"], URIRef(m.base)))
        g.add((node, p["status"], Literal(status)))
        g.add((node, p["x"], Literal(x, datatype=XSD.integer)))
        g.add((node, p["y"], Literal(y, datatype=XSD.integer)))

    def view(v: SiteMatrix) -> None:
        """The sequence of one US, laid out alone: positions kept apart from those of the whole matrix
        (records <us>/matrix/pos/<n>), drawn by the page of the US as nodes with lynx:matrix-x/-y."""

        view_iri = URIRef(v.base)
        n = 0

        def record(node: str, x: int, y: int) -> None:
            nonlocal n
            n += 1
            r = URIRef(f"{v.base}/pos/{n}")
            g.add((r, p["view"], view_iri))
            g.add((r, p["node"], URIRef(node)))
            g.add((r, p["x"], Literal(x, datatype=XSD.integer)))
            g.add((r, p["y"], Literal(y, datatype=XSD.integer)))

        for u in v.units:
            record(u, *v.position[u])
        for iri, (x, y) in v.junctions.items():
            record(iri, x, y)
            g.add((URIRef(iri), p["status"], Literal(STATUS_JUNCTION)))
        for band in v.bands:
            record(band["iri"], band["x"], band["y"])
            node = URIRef(band["iri"])
            g.add((node, p["status"], Literal(band["status"])))
            g.add((node, p["label"], Literal(band["label"])))
            g.add((node, p["width"], Literal(band["width"], datatype=XSD.integer)))
            g.add((node, p["height"], Literal(band["height"], datatype=XSD.integer)))
        for k, (a, b, kind) in enumerate(sorted([(a, b, "segment") for a, b in v.segments]
                                                + [(a, b, "conflict") for a, b in v.conflicts]), 1):
            e = URIRef(f"{v.base}/edge/{k}")
            g.add((e, p["view"], view_iri))
            g.add((e, p["from"], URIRef(a)))
            g.add((e, p["to"], URIRef(b)))
            g.add((e, p["edge"], p[kind]))

    conflict_members = {u for m in matrices for e in m.conflicts for u in e}
    for m in matrices:
        matrix = URIRef(m.base)
        g.add((matrix, p["in"], URIRef(m.site)))
        g.add((matrix, p["name"], Literal(m.name or "Scavo")))
        g.add((matrix, p["units"], Literal(len(m.units), datatype=XSD.integer)))
        # the US of the trench as a ResearchSpace set: Thinking Frames opens it as a knowledge map
        # (/resource/Default:ThinkingFrames?view=knowledge-map&resource=<matrix>/set)
        units_set = URIRef(f"{m.base}/set")
        g.add((units_set, RDF.type, PLATFORM.Set))
        g.add((units_set, RDF.type, LDP.Container))
        g.add((units_set, RDFS.label, Literal(f"US {m.name}" if m.name else "US dello scavo", lang="it")))
        for i, u in enumerate(sorted(m.units, key=sort_key), 1):
            item = URIRef(f"{m.base}/set/item/{i}")
            g.add((units_set, LDP.contains, item))
            g.add((item, PLATFORM.setItem, URIRef(u)))
            g.add((item, PLATFORM.setItemIndex, Literal(i, datatype=XSD.integer)))
        for u in m.units:
            node = URIRef(u)
            status = STATUS_CONFLICT if u in conflict_members else STATUS_RECORD if u in info["recorded"] else STATUS_NO_RECORD
            place(node, m, *m.position[u], status)
            css(node, status, u in info.get("negative", ()))
            label = info["labels"][u]
            g.add((node, p["label"], Literal(label)))
            g.add((node, p["short"], Literal(label[3:] if label.startswith("US ") else label)))
            g.add((node, p["shape"], Literal(SHAPE_SQUARE if u in info.get("negative", ()) else SHAPE_CIRCLE)))
            for other in m.related[u]:
                g.add((node, p["related"], URIRef(other)))
        for a, b in m.drawn:
            g.add((URIRef(a), p["above"], URIRef(b)))
        for a, b in m.conflicts:
            g.add((URIRef(a), p["conflict"], URIRef(b)))
        for iri, (x, y) in m.junctions.items():
            place(URIRef(iri), m, x, y, STATUS_JUNCTION)
        for a, b in m.segments:
            g.add((URIRef(a), p["segment"], URIRef(b)))
        for band in m.bands:
            node = URIRef(band["iri"])
            place(node, m, band["x"], band["y"], band["status"])
            g.add((node, p["label"], Literal(band["label"])))
            g.add((node, p["width"], Literal(band["width"], datatype=XSD.integer)))
            g.add((node, p["height"], Literal(band["height"], datatype=XSD.integer)))
    for v in info.get("views", {}).values():
        view(v)
    return g


def report(matrices: list[SiteMatrix], info: dict, site_names: dict[str, str], run_name: str) -> str:
    labels = info["labels"]
    lines = [f"# lynx matrix {run_name}", "",
             "Matrix di Harris per sito dalle relazioni di sequenza delle US (posteriore a / anteriore a).", ""]
    for m in matrices:
        no_record = [u for u in m.units if u not in info["recorded"]]
        depth = max((y for _, y in m.position.values()), default=0) // Y_STEP + 1
        title = site_names.get(m.site) or m.site
        lines += [f"## {title}" + (f" · {m.name}" if m.name else ""), "",
                  f"- {len(m.units)} US ({len(no_record)} senza scheda), {len(m.edges)} relazioni: "
                  f"{len(m.drawn)} disegnate, {m.redundant} implicite in altre catene, {len(m.conflicts)} in conflitto; "
                  f"{depth} livelli",
                  f"- sito: {m.site}" + (f", saggio {m.name} ({m.base})" if m.name else ""),
                  f"- fasi: {', '.join(m.phases)}" if m.phases else "- fasi: nessuna nelle schede (campo Fase)"]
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
        lines += ["## Relazioni tra US di saggi o siti diversi (non disegnate)", ""]
        lines += [f"- {labels[a]} posteriore a {labels[b]} ({a} → {b})" for a, b in sorted(info["across"])] + [""]
    if info["unplaced"]:
        lines += ["## US senza sito (né proprio né delle US collegate; non disegnate)", "",
                  ", ".join(labels[u] for u in sorted(info["unplaced"], key=sort_key)), ""]
    if info["multi_site"]:
        lines += ["## US con più siti (usato il primo)", ""]
        lines += [f"- {labels.get(u, u)}: {', '.join(sorted(k.replace(KEY_SEP, ' ') for k in s))}"
                  for u, s in sorted(info["multi_site"].items())] + [""]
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
        print(f"{site_names.get(m.site) or m.site}" + (f" · {m.name}" if m.name else "") + f": {len(m.units)} US, {len(m.drawn)} relazioni disegnate{conflicts}")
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
