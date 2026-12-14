import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import RDF, RDFS, SKOS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

from lynx.places.missing import (
    CRM,
    LYNX,
    Reconciliation,
    SourcePlace,
    add_places,
    find_geonames,
    italian_name,
    main,
    normalize_timeline,
)

GEONAMES_ROWS = [
    # id, name, asciiname, alternatenames, lat, lon, class, code, country, admin1, admin2, admin3, admin4, pop(14)
    "1\tRome\tRome\t\t43.2\t-75.4\tP\tPPL\tUS\t\t\t\t\t\t36",
    "2\tRome\tRome\t\t41.89193\t12.51133\tP\tPPLC\tIT\t\t\t\t\t\t2870000",
    "3\tItalian Republic\tItalian Republic\tItaly,Italia\t42.83\t12.83\tA\tPCLI\tIT\t\t\t\t\t\t58000000",
    "4\tItaly\tItaly\t\t32.18\t-96.88\tP\tPPL\tUS\t\t\t\t\t\t1897",
]


def write_geonames(directory: str) -> Path:
    path = Path(directory) / "geonames.txt"
    rows = [row.split("\t") for row in GEONAMES_ROWS]
    lines = ["\t".join(cols + ["0"] * (15 - len(cols))) for cols in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def fake_translate(text: str) -> str:
    return {"Rome": "Roma", "Italy": "Italia"}.get(text, text + "City name (optional)")


class PlacesTests(unittest.TestCase):
    def test_italian_name_falls_back_when_model_output_is_boilerplate(self):
        self.assertEqual(italian_name(fake_translate, "Marburg"), "Marburg")
        self.assertEqual(italian_name(fake_translate, "Rome"), "Roma")

    def test_geonames_prefers_primary_name_then_population(self):
        with tempfile.TemporaryDirectory() as tmp:
            by_name, by_id = find_geonames(write_geonames(tmp), {"Rome", "Italy"}, {"3"})
        self.assertEqual(by_name["Rome"].geonames_id, "2")
        self.assertEqual(by_name["Rome"].point, "POINT(12.51133 41.89193)")
        self.assertEqual(by_id["3"].point, "POINT(12.83 42.83)")
        self.assertEqual(by_name["Italy"].geonames_id, "3")    # the country, not Italy, Texas

    def test_geonames_prefers_the_city_to_its_province_and_comune(self):
        rows = [
            "20\tFlorence\tFlorence\tFirenze,Florenz\t43.77925\t11.24626\tP\tPPLA\tIT\t\t\t\t\t\t349296",
            "21\tProvince of Florence\tProvince of Florence\tFirenze,Provincia di Firenze\t43.83333\t11.33333\tA\tADM2\tIT\t\t\t\t\t\t973145",
            "22\tFirenze\tFirenze\t\t43.77\t11.25\tA\tADM3\tIT\t\t\t\t\t\t358079",
            "23\tToscana\tToscana\t\t42.0\t12.0\tP\tPPL\tIT\t\t\t\t\t\t0",
            "24\tTuscany\tTuscany\tToscana\t43.41667\t11.0\tA\tADM1\tIT\t\t\t\t\t\t3729641",
            "25\tMadrid\tMadrid\t\t40.4165\t-3.70256\tP\tPPLC\tES\t\t\t\t\t\t3255944",
            "26\tMadrid\tMadrid\t\t40.5\t-3.66667\tA\tADM1\tES\t\t\t\t\t\t6641649",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "geonames.txt"
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
            by_name, _ = find_geonames(path, {"Firenze", "Florence", "Toscana", "Madrid"}, set(),
                                       {"Firenze", "Toscana"})
        self.assertEqual(by_name["Firenze"].geonames_id, "20")
        self.assertEqual(by_name["Florence"].geonames_id, "20")
        self.assertEqual(by_name["Toscana"].geonames_id, "24")
        self.assertEqual(by_name["Madrid"].geonames_id, "25")

    def test_add_places_adds_new_place_and_is_idempotent(self):
        graph = Graph()
        graph.bind("crm", CRM)
        graph.add((LYNX["place/3"], RDF.type, CRM.E53_Place))
        places = [SourcePlace("rome", "Rome")]
        with tempfile.TemporaryDirectory() as tmp:
            geonames = write_geonames(tmp)
            add_places(graph, places, Reconciliation({}, {}), geonames, fake_translate)
            first = len(graph)
            add_places(graph, places, Reconciliation({}, {}), geonames, fake_translate)
        entity = LYNX["place/4"]
        self.assertEqual(len(graph), first)
        self.assertIn((entity, RDF.type, CRM.E53_Place), graph)
        self.assertNotIn((LYNX["place/rome"], RDF.type, CRM.E53_Place), graph)
        self.assertEqual(len(list(graph.objects(entity, CRM.P168_place_is_defined_by))), 1)

    def test_registry_keeps_place_uris_when_the_order_changes(self):
        from lynx.places.ids import PlaceIds

        def fresh_graph():
            graph = Graph()
            graph.add((LYNX["place/3"], RDF.type, CRM.E53_Place))
            return graph

        with tempfile.TemporaryDirectory() as tmp:
            geonames, registry = write_geonames(tmp), Path(tmp) / "place_ids.yaml"
            ids = PlaceIds(registry, str(LYNX))
            add_places(fresh_graph(), [SourcePlace("rome", "Rome"), SourcePlace("italy", "Italy")],
                       Reconciliation({}, {}), geonames, fake_translate, ids)
            ids.save()
            ids = PlaceIds(registry, str(LYNX))
            results = add_places(fresh_graph(), [SourcePlace("bonn", "Bonn"), SourcePlace("italy", "Italy"),
                                                 SourcePlace("rome", "Rome")],
                                 Reconciliation({}, {}), geonames, fake_translate, ids)
        uris = {place.place_id: entity for place, _, _, entity in results}
        self.assertEqual(LYNX["place/4"], uris["rome"])
        self.assertEqual(LYNX["place/5"], uris["italy"])
        self.assertEqual(LYNX["place/6"], uris["bonn"])

    def test_reconciled_place_gets_names_but_no_new_entity(self):
        site = URIRef("http://www.lynx.com/resource/site/1")
        graph = Graph()
        graph.add((site, RDF.type, CRM.E53_Place))
        target = {"tiberius": site}
        with tempfile.TemporaryDirectory() as tmp:
            add_places(graph, [SourcePlace("tiberius", "Tiberius's Villa")], Reconciliation(target, {}),
                       write_geonames(tmp), lambda text: "Villa di Tiberio")
        self.assertNotIn((LYNX["place/tiberius"], RDF.type, CRM.E53_Place), graph)
        labels = {
            str(label)
            for appellation in graph.objects(site, CRM.P1_is_identified_by)
            for label in graph.objects(appellation, SKOS.prefLabel)
        }
        self.assertIn("Tiberius's Villa", labels)
        self.assertIn("Villa di Tiberio", labels)

    def test_timeline_rewrites_encoded_ids_in_all_references(self):
        source = LYNX["place/s%C3%A3o%20paulo"]
        target = LYNX["place/7"]
        event = LYNX["person/1/activity/1"]
        graph = Graph()
        graph.add((event, CRM.P7_took_place_at, source))
        graph.add((event, CRM.P67_refers_to, source))
        graph.add((source, RDFS.label, Literal("São Paulo")))
        results = [(SourcePlace("são paulo", "São Paulo"), "added", None, target)]
        normalize_timeline(graph, results)
        self.assertIn((event, CRM.P7_took_place_at, target), graph)
        self.assertIn((event, CRM.P67_refers_to, target), graph)
        self.assertIn((target, RDFS.label, Literal("São Paulo")), graph)
        self.assertNotIn((source, None, None), graph)

    def test_pipeline_normalizes_timeline_with_actual_resolutions(self):
        site = LYNX["site/1"]
        event = LYNX["person/1/activity/1"]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / "places.rdf"
            places = directory / "places.xml"
            timeline = directory / "timeline.rdf"
            output = directory / "places_out.rdf"
            timeline_output = directory / "timeline_out.rdf"
            graph = Graph()
            graph.add((LYNX["place/6"], RDF.type, CRM.E53_Place))
            graph.add((LYNX["place/6"], CRM.P1_is_identified_by, LYNX["place/6/Rome"]))
            graph.add((LYNX["place/6/Rome"], SKOS.prefLabel, Literal("Rome", lang="en")))
            graph.add((site, RDF.type, CRM.E53_Place))
            graph.serialize(destination=source, format="xml")
            places.write_text(
                '<places><place id="bochum"><name>Bochum</name></place>'
                '<place id="villa"><name>Villa</name></place>'
                '<place id="rome"><name>Rome</name></place></places>', encoding="utf-8"
            )
            config = directory / "reconcile.yaml"
            config.write_text(f"reconcile:\n  villa: {site}\n", encoding="utf-8")
            graph = Graph()
            for place_id, label in (("bochum", "Bochum"), ("villa", "Villa"),
                                    ("rome", "Rome"), ("unknown", "Unknown")):
                place = LYNX[f"place/{place_id}"]
                graph.add((event, CRM.P7_took_place_at, place))
                graph.add((place, RDF.type, CRM.E53_Place))
                graph.add((place, RDFS.label, Literal(label)))
            graph.serialize(destination=timeline, format="xml")
            original = timeline.read_bytes()
            args = [
                "--rdf", str(source), "--places", str(places), "--geonames", str(write_geonames(tmp)),
                "--reconcile", str(config), "--out", str(output),
                "--timeline", str(timeline), "--timeline-out", str(timeline_output),
            ]
            with patch("lynx.places.missing.Translator", return_value=lambda text: text):
                with self.assertLogs("lynx.places.missing", level="WARNING") as logs:
                    self.assertEqual(main(args), 0)
            self.assertTrue(any("timeline place http://www.lynx.com/resource/place/unknown" in msg
                                for msg in logs.output))
            self.assertEqual(timeline.read_bytes(), original)
            result = Graph().parse(timeline_output, format="xml")
            place_graph = Graph().parse(output, format="xml")
            self.assertIn((LYNX["place/7"], RDF.type, CRM.E53_Place), place_graph)
            for entity, label in ((LYNX["place/7"], "Bochum"), (site, "Villa"), (LYNX["place/6"], "Rome"),
                                  (LYNX["place/unknown"], "Unknown")):
                self.assertIn((event, CRM.P7_took_place_at, entity), result)
                self.assertIn((entity, RDFS.label, Literal(label)), result)
            self.assertNotIn((None, None, LYNX["place/bochum"]), result)
            self.assertNotIn((LYNX["place/bochum"], None, None), result)

            second_timeline = directory / "timeline_again.rdf"
            args = [
                "--rdf", str(output), "--places", str(places), "--geonames", str(write_geonames(tmp)),
                "--reconcile", str(config), "--out", str(directory / "places_again.rdf"),
                "--timeline", str(timeline_output), "--timeline-out", str(second_timeline),
            ]
            with patch("lynx.places.missing.Translator", return_value=lambda text: text):
                self.assertEqual(main(args), 0)
            self.assertTrue(isomorphic(result, Graph().parse(second_timeline, format="xml")))


    def test_uris_out_lists_every_place_without_geonames(self):
        from lynx.places.ids import read_place_uris

        site = LYNX["site/1"]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source, places = directory / "places.rdf", directory / "places.xml"
            graph = Graph()
            graph.add((LYNX["place/6"], RDF.type, CRM.E53_Place))
            graph.add((LYNX["place/6"], CRM.P1_is_identified_by, LYNX["place/6/Rome"]))
            graph.add((LYNX["place/6/Rome"], SKOS.prefLabel, Literal("Rome", lang="en")))
            graph.add((site, RDF.type, CRM.E53_Place))
            graph.serialize(destination=source, format="xml")
            places.write_text('<places><place id="bochum"><name>Bochum</name></place>'
                              '<place id="villa"><name>Villa</name></place>'
                              '<place id="rome"><name>Rome</name></place></places>', encoding="utf-8")
            config = directory / "reconcile.yaml"
            config.write_text(f"reconcile:\n  villa: {site}\n", encoding="utf-8")
            uris = directory / "place_uris.yaml"
            args = ["--rdf", str(source), "--places", str(places), "--reconcile", str(config),
                    "--out", str(directory / "out.rdf"), "--uris-out", str(uris)]
            with patch("lynx.places.missing.Translator", return_value=lambda text: text):
                self.assertEqual(main(args), 0)
            self.assertEqual({"bochum": str(LYNX["place/7"]), "villa": str(site), "rome": str(LYNX["place/6"])},
                             read_place_uris(uris))

    def test_same_place_named_twice_gets_one_uri(self):
        from lynx.places.ids import PlaceIds

        rows = [
            "10\tRome\tRome\tRoma,Rom\t41.89193\t12.51133\tP\tPPLC\tIT\t\t\t\t\t\t2870000",
            "11\tRoma\tRoma\t\t-26.57\t148.78\tP\tPPL\tAU\t\t\t\t\t\t6848",
            "12\tFlorence\tFlorence\tFirenze\t43.77\t11.25\tP\tPPLA\tIT\t\t\t\t\t\t371517",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            geonames = Path(tmp) / "geonames.txt"
            geonames.write_text("\n".join(rows) + "\n", encoding="utf-8")
            registry = Path(tmp) / "place_ids.yaml"
            graph = Graph()
            graph.add((LYNX["place/3"], RDF.type, CRM.E53_Place))
            ids = PlaceIds(registry, str(LYNX))
            places = [SourcePlace("rome", "Rome"), SourcePlace("firenze", "Firenze", "it"),
                      SourcePlace("roma", "Roma", "it")]
            # the translation does not help here: only GeoNames tells that Roma is Rome
            results = add_places(graph, places, Reconciliation({}, {}), geonames, lambda text: text, ids)
            uris = {place.place_id: entity for place, _, _, entity in results}
            self.assertEqual(uris["rome"], uris["roma"])
            self.assertEqual(LYNX["place/4"], uris["rome"])
            self.assertEqual(LYNX["place/5"], uris["firenze"])
            geo = {place.place_id: match for place, _, match, _ in results}
            self.assertEqual("10", geo["roma"].geonames_id)          # Rome, Italy, not Roma, Queensland
            labels = {str(o) for o in graph.objects(None, SKOS.prefLabel)}
            self.assertTrue({"Firenze", "Florence"} <= labels)        # Italian name + GeoNames name
            self.assertEqual(str(LYNX["place/4"]), ids.ids["roma"])   # kept for later runs


if __name__ == "__main__":
    unittest.main()
