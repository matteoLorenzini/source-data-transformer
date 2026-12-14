"""lynx matrix: reduction, cycles, levels, sites of US without a record, RDF output."""

from __future__ import annotations

import unittest

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, RDFS

from lynx.matrix import (STATUS_CONFLICT, STATUS_NO_RECORD, STATUS_RECORD, Y_STEP, build, feedback_edges, levels,
                         strongly_connected, to_graph, transitive_reduction)

CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
ARCHAEO = Namespace("http://www.cidoc-crm.org/extensions/crmarchaeo/")
LYNX = Namespace("http://www.lynx.com/resource/")
SITE = LYNX["site/2"]
OTHER_SITE = LYNX["site/9"]


def us(n) -> str:
    return f"http://www.lynx.com/resource/stratigraphic-unit/{n}"


def graph(after=(), before=(), recorded=(), other_site=()) -> Graph:
    """after: (later, earlier) as P120i; before: (earlier, later) as P120; recorded: US with an excavation."""

    g = Graph()
    for a, b in after:
        g.add((URIRef(us(a)), CRM.P120i_occurs_after, URIRef(us(b))))
    for a, b in before:
        g.add((URIRef(us(a)), CRM.P120_occurs_before, URIRef(us(b))))
    for n in recorded:
        excavation = LYNX[f"excavation/{n}"]
        g.add((URIRef(us(n)), ARCHAEO.AP5i_was_partially_or_totally_removed_by, excavation))
        g.add((excavation, CRM.P7_took_place_at, OTHER_SITE if n in other_site else SITE))
    g.add((SITE, RDFS.label, Literal("Villa di Domiziano")))
    return g


class AlgorithmTests(unittest.TestCase):
    def test_reduction_drops_implied_edges(self):
        succ = {"a": {"b", "c"}, "b": {"c"}}
        self.assertEqual(transitive_reduction(succ), {("a", "b"), ("b", "c")})

    def test_cycle_is_one_component(self):
        succ = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}}
        components = strongly_connected(["a", "b", "c", "d"], succ)
        self.assertIn(sorted(["a", "b", "c"]), [sorted(c) for c in components])
        self.assertIn(["d"], components)

    def test_levels_use_longest_path(self):
        # a above b above c, and a above c directly: c is on level 2, not 1
        self.assertEqual(levels(["a", "b", "c"], {"a": {"b", "c"}, "b": {"c"}}), {"a": 0, "b": 1, "c": 2})


class SiteMatrixTests(unittest.TestCase):
    def test_both_directions_and_reduction(self):
        # 1 after 2 and 1 after 3 (P120i); 3 before 2 (P120): 2 after 3, so "1 after 3" is implied
        g = graph(after=[(1, 2), (1, 3)], before=[(3, 2)], recorded=[1, 2, 3])
        [m], info = build(g)
        self.assertEqual(m.drawn, {(us(1), us(2)), (us(2), us(3))})
        self.assertEqual(m.redundant, 1)
        self.assertEqual([m.position[us(n)][1] for n in (1, 2, 3)], [0, Y_STEP, 2 * Y_STEP])

    def test_unit_without_record_takes_the_site_of_its_neighbours(self):
        g = graph(after=[(1, 2), (2, 1000)], recorded=[1, 2])
        [m], info = build(g)
        self.assertEqual(m.site, str(SITE))
        self.assertIn(us(1000), m.units)
        out = to_graph([m], info)
        status = out.value(URIRef(us(1000)), LYNX["matrix-status"])
        self.assertEqual(str(status), STATUS_NO_RECORD)
        self.assertEqual(str(out.value(URIRef(us(1)), LYNX["matrix-status"])), STATUS_RECORD)

    def test_one_wrong_relation_is_set_aside(self):
        # 1 > 2 > 3 > 4 > 5, and a wrong "5 after 1" closes a cycle through all of them
        g = graph(after=[(1, 2), (2, 3), (3, 4), (4, 5), (5, 1)], recorded=[1, 2, 3, 4, 5])
        [m], info = build(g)
        self.assertEqual(m.conflicts, {(us(5), us(1))})
        self.assertEqual([m.position[us(n)][1] for n in (1, 2, 3, 4, 5)], [i * Y_STEP for i in range(5)])
        out = to_graph([m], info)
        self.assertEqual(str(out.value(URIRef(us(5)), LYNX["matrix-status"])), STATUS_CONFLICT)
        self.assertEqual(out.value(URIRef(us(5)), LYNX["matrix-conflict"]), URIRef(us(1)))
        self.assertIsNone(out.value(URIRef(us(5)), LYNX["matrix-above"]))

    def test_feedback_edges_break_every_cycle(self):
        succ = {"a": {"b"}, "b": {"c", "a"}, "c": {"a", "d"}, "d": {"b"}}
        cut = feedback_edges(["a", "b", "c", "d"], succ)
        rest = {n: {m for m in t if (n, m) not in cut} for n, t in succ.items()}
        self.assertTrue(all(len(c) == 1 for c in strongly_connected(list(succ), rest)))
        self.assertLessEqual(len(cut), 2)

    def test_relations_between_sites_are_not_drawn(self):
        g = graph(after=[(1, 2), (2, 3)], recorded=[1, 2, 3], other_site=[3])
        matrices, info = build(g)
        self.assertEqual(info["across"], [(us(2), us(3))])
        self.assertEqual({m.site for m in matrices}, {str(SITE)})

    def test_places_of_the_excavation_are_not_sites(self):
        g = graph(after=[(2, 1)], recorded=[1, 2])
        for n in (1, 2):
            excavation = LYNX[f"excavation/{n}"]
            saggio = URIRef(us(n) + "/saggio/SAS%201")
            g.add((excavation, CRM.P7_took_place_at, saggio))
            g.add((saggio, RDF.type, CRM.E53_Place))
        g.add((SITE, RDF.type, CRM.E27_Site))
        matrices, _ = build(g)
        self.assertEqual([m.site for m in matrices], [str(SITE)])

    def test_related_is_the_whole_sequence_of_a_unit(self):
        g = graph(after=[(1, 2), (2, 3), (4, 3)], recorded=[1, 2, 3, 4])
        [m], _ = build(g)
        self.assertEqual(m.related[us(2)], {us(1), us(3)})       # 4 is a sibling, not above or below
        self.assertEqual(m.related[us(3)], {us(1), us(2), us(4)})

    def test_separate_parts_do_not_overlap(self):
        g = graph(after=[(1, 2), (5, 6)], recorded=[1, 2, 5, 6])
        [m], _ = build(g)
        self.assertEqual(len(set(m.position.values())), 4)

    def test_drawing_is_orthogonal_and_lines_pass_no_unit(self):
        # 1 above 2, 3, 4; 2 above 5; 1 above 5 through 2 is implied; 3 above 6 two levels down via 7
        g = graph(after=[(1, 2), (1, 3), (1, 4), (2, 5), (1, 5), (3, 7), (7, 6), (4, 6)], recorded=range(1, 8))
        [m], info = build(g)
        position = dict(m.position)
        position.update(m.junctions)
        for a, b in m.segments:
            (xa, ya), (xb, yb) = position[a], position[b]
            self.assertTrue(xa == xb or ya == yb, (a, b))          # only vertical or horizontal
            if xa == xb:                                            # a vertical line touches no other US
                low, high = sorted((ya, yb))
                for u, (x, y) in m.position.items():
                    if u not in (a, b) and x == xa:
                        self.assertFalse(low < y < high, (a, b, u))

    def test_phases_keep_their_bands_in_order(self):
        g = graph(after=[(1, 2), (2, 3), (1, 4)], recorded=[1, 2, 3, 4])
        phases = {us(1): "Fase 3", us(4): "Fase 3", us(2): "Fase 2", us(3): "Fase 1"}
        [m], _ = build(g)
        from lynx.matrix import SiteMatrix
        m = SiteMatrix(m.site, set(m.units), m.edges, phases)
        self.assertEqual(m.phases, ["Fase 3", "Fase 2", "Fase 1"])
        bands = {b["label"]: b for b in m.bands}
        self.assertLess(bands["Fase 3"]["y"], bands["Fase 2"]["y"])
        self.assertLess(bands["Fase 2"]["y"], bands["Fase 1"]["y"])
        for u, phase in phases.items():
            band = bands[phase]
            self.assertLessEqual(abs(m.position[u][1] - band["y"]), band["height"] / 2)

    def test_negative_units_are_squares(self):
        g = graph(after=[(1, "-2")], recorded=[1, "-2"])
        [m], info = build(g)
        out = to_graph([m], info)
        self.assertEqual(str(out.value(URIRef(us("-2")), LYNX["matrix-shape"])), "quadrato")
        self.assertEqual(str(out.value(URIRef(us(1)), LYNX["matrix-shape"])), "cerchio")
        self.assertEqual(str(out.value(URIRef(us(1)), LYNX["matrix-short"])), "1")

    def test_label_from_us_number_identifier(self):
        g = graph(after=[(1, 2)], recorded=[1, 2])
        identifier = URIRef(us(1) + "/us-number")
        g.add((URIRef(us(1)), CRM.P1_is_identified_by, identifier))
        g.add((identifier, CRM.P2_has_type, LYNX["us-number"]))
        g.add((identifier, RDFS.label, Literal("1")))
        _, info = build(g)
        self.assertEqual(info["labels"][us(1)], "US 1")
        self.assertEqual(info["labels"][us(2)], "US 2")

    def test_one_matrix_per_trench(self):
        g = graph(after=[(11, 12), (12, 13), (31, 32), (13, 31)], recorded=[11, 12, 13, 31, 32])
        for n in (11, 12, 13, 31, 32):
            saggio = URIRef(us(n) + "/saggio")
            g.add((LYNX[f"excavation/{n}"], CRM.P7_took_place_at, saggio))
            g.add((saggio, CRM.P2_has_type, LYNX["saggio"]))
            g.add((saggio, RDFS.label, Literal("SAS 1" if n < 30 else "SAS 3")))
        g.add((SITE, RDF.type, CRM.E27_Site))
        matrices, info = build(g)
        self.assertEqual([(m.name, len(m.units)) for m in matrices], [("SAS 1", 3), ("SAS 3", 2)])
        self.assertEqual(matrices[0].base, str(SITE) + "/matrix/SAS%201")
        self.assertEqual(info["across"], [(us(13), us(31))])
        out = to_graph(matrices, info)
        self.assertEqual(out.value(URIRef(us(11)), LYNX["matrix-of"]), URIRef(matrices[0].base))
        self.assertEqual(str(out.value(URIRef(matrices[1].base), LYNX["matrix-name"])), "SAS 3")
        self.assertEqual(str(out.value(URIRef(us(11)), LYNX["matrix-css-shape"])), "ellipse")
        items = set(out.objects(URIRef(matrices[0].base + "/set"), URIRef("http://www.w3.org/ns/ldp#contains")))
        members = {out.value(i, URIRef("http://www.researchspace.org/resource/system/setItem")) for i in items}
        self.assertEqual(members, {URIRef(us(n)) for n in (11, 12, 13)})
        self.assertEqual(str(out.value(URIRef(us(11)), LYNX["matrix-css-border"])), "solid")

    def test_sequence_of_a_unit(self):
        chain = [(n, n + 1) for n in range(1, 10)]                  # 1 above 2 above ... 10
        matrices, info = build(graph(after=chain, recorded=range(1, 11)))
        view = info["views"][us(5)]
        self.assertEqual(sorted(view.units, key=lambda u: int(u.rsplit("/", 1)[1])), [us(n) for n in range(2, 9)])
        self.assertEqual(view.base, us(5) + "/matrix")
        out = to_graph(matrices, info)
        records = set(out.subjects(LYNX["matrix-view"], URIRef(us(5) + "/matrix")))
        nodes = {out.value(r, LYNX["matrix-node"]) for r in records} - {None}
        self.assertEqual({URIRef(us(n)) for n in range(2, 9)} <= nodes, True)
        self.assertNotIn(URIRef(us(1)), nodes)
        self.assertTrue(any(out.value(r, LYNX["matrix-edge"]) == LYNX["matrix-segment"] for r in records))


if __name__ == "__main__":
    unittest.main()
