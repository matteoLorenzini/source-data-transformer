"""Tests for merging person lists. Run from the repository root: python -m unittest discover -s tests"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree.ElementTree import fromstring

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

from lynx.persons.ids import IdRegistry
from lynx.persons.merge import PersonMerger, detect_kind, merge_files
from lynx.persons.reconciliation import PersonIndex, PersonMatcher, Reconciliation, reconcile_tree

SHEET = """<scheda>
  <row index="2">
    <Unique_ID>1000</Unique_ID>
    <Name_Surname>Bernard Andreae</Name_Surname>
    <Birth_place>Graz</Birth_place>
    <Birth_date>27/07/1930</Birth_date>
    <Death_place/>
    <Biography>Graduated under Friedrich Matz.</Biography>
    <Role>Archeologist</Role>
  </row>
  <row index="3">
    <Unique_ID>1001</Unique_ID>
    <Name_Surname>Giovanni Fattori</Name_Surname>
    <Birth_place>Livorno</Birth_place>
  </row>
</scheda>"""

TEXT_PERSONS = """<persons>
  <person id="bernard-andreae" subject="true">
    <name>Bernard Andreae</name>
    <occupation ref="occupation-scientific-director" />
  </person>
  <person id="friedrich-matz"><name>Friedrich Matz</name></person>
  <person id="g-fattori"><name>G. Fattori</name></person>
</persons>"""

ARTWORK_PERSONS = """<persons>
  <row>
    <Author>Giovanni Fattori</Author>
    <Birth_place>Livorno</Birth_place>
    <Birth_date>1825</Birth_date>
    <Death_place>Firenze</Death_place>
    <Death_date>1908</Death_date>
  </row>
  <row>
    <Author>Friedrich Matz</Author>
    <Birth_date>1890</Birth_date>
  </row>
  <row>
    <Author>Giulio Aristide Sartorio</Author>
    <Birth_place>Roma</Birth_place>
    <Death_place/>
  </row>
</persons>"""


def merged(reconciliation=None):
    merger = PersonMerger(reconciliation)
    merger.add_sheet(fromstring(SHEET), "Person.xml")
    merger.add_text_persons(fromstring(TEXT_PERSONS), "persons.xml")
    merger.add_person_rows(fromstring(ARTWORK_PERSONS), "person.xml")
    root = merger.to_xml().getroot()
    return merger.result, {person.get("uri"): person for person in root.findall("person")}


class MergeTests(unittest.TestCase):
    def test_detect_kind(self):
        self.assertEqual("sheet", detect_kind(fromstring(SHEET)))
        self.assertEqual("text", detect_kind(fromstring(TEXT_PERSONS)))
        self.assertEqual("rows", detect_kind(fromstring(ARTWORK_PERSONS)))

    def test_one_person_per_identity(self):
        result, persons = merged()
        self.assertEqual(
            ["1000", "1001", "by-name/friedrich-matz", "by-name/g-fattori", "by-name/giulio-aristide-sartorio"],
            sorted(persons),
        )
        self.assertEqual(5, len(result.persons))

    def test_sheet_person_keeps_unique_id_and_gets_text_data(self):
        _, persons = merged()
        andreae = persons["1000"]
        self.assertEqual("1000", andreae.findtext("unique_id"))
        self.assertEqual("Graz", andreae.findtext("birth_place"))
        self.assertIsNone(andreae.find("death_place"))
        self.assertEqual("scientific-director", andreae.find("occupation").get("id"))
        sources = [(s.get("type"), s.get("ref")) for s in andreae.findall("source")]
        self.assertEqual([("sheet", "1000"), ("text", "bernard-andreae")], sources)
        self.assertEqual("true", andreae.find("source[@type='text']").get("subject"))

    def test_artwork_author_merged_with_sheet_person(self):
        result, persons = merged()
        fattori = persons["1001"]
        self.assertEqual("Livorno", fattori.findtext("birth_place"))
        self.assertEqual(("1825", "artwork"), (fattori.findtext("birth_date"), fattori.find("birth_date").get("source")))
        self.assertEqual("1908", fattori.findtext("death_date"))
        self.assertEqual({"sheet", "artwork"}, {s.get("type") for s in fattori.findall("source")})
        self.assertEqual([], result.conflicts)

    def test_artwork_author_merged_with_text_person(self):
        _, persons = merged()
        matz = persons["by-name/friedrich-matz"]
        self.assertEqual("text", matz.get("match"))
        self.assertEqual("1890", matz.findtext("birth_date"))
        self.assertEqual({"text", "artwork"}, {s.get("type") for s in matz.findall("source")})

    def test_initials_are_candidates_not_merged(self):
        result, persons = merged()
        self.assertIn("by-name/g-fattori", persons)
        self.assertEqual([("g-fattori", "1001", "initials")],
                         [(c["element_id"], c["candidate_unique_id"], c["method"]) for c in result.candidates])

    def test_config_merges_initials(self):
        _, persons = merged(Reconciliation(links={"g-fattori": "1001"}))
        self.assertNotIn("by-name/g-fattori", persons)
        variants = [v.text for v in persons["1001"].findall("name_variant")]
        self.assertEqual(["G. Fattori"], variants)

    def test_conflicts_keep_first_source(self):
        merger = PersonMerger()
        merger.add_sheet(fromstring(SHEET), "Person.xml")
        merger.add_person_rows(fromstring("<persons><row><Author>Bernard Andreae</Author>"
                                          "<Birth_place>Wien</Birth_place></row></persons>"), "person.xml")
        andreae = merger.to_xml().getroot().find("person[@uri='1000']")
        self.assertEqual("Graz", andreae.findtext("birth_place"))
        self.assertEqual([("birth_place", "Graz", "Wien")],
                         [(c["field"], c["kept_value"], c["other_value"]) for c in merger.result.conflicts])

    def test_sheet_must_come_first(self):
        merger = PersonMerger()
        merger.add_text_persons(fromstring(TEXT_PERSONS), "persons.xml")
        with self.assertRaises(ValueError):
            merger.add_sheet(fromstring(SHEET), "Person.xml")

    def test_merge_files(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name, text in (("Person.xml", SHEET), ("persons.xml", TEXT_PERSONS), ("person.xml", ARTWORK_PERSONS)):
                (folder / name).write_text(text, encoding="utf-8")
            out = folder / "out" / "persons_merged.xml"
            result = merge_files([folder / "Person.xml"], [folder / "persons.xml", folder / "person.xml"], out,
                                 candidates_path=folder / "c.csv", conflicts_path=folder / "x.csv")
            self.assertEqual({"sheet": 2, "text": 3, "artwork": 3}, result.counts)
            self.assertIn('uri="by-name/giulio-aristide-sartorio"', out.read_text(encoding="utf-8"))
            with (folder / "c.csv").open(encoding="utf-8", newline="") as handle:
                self.assertEqual(1, len(list(csv.DictReader(handle))))


class AssignedIdTests(unittest.TestCase):
    def test_registry_is_random_once_then_stable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "person_ids.yaml"
            registry = IdRegistry(path)
            first = registry.assign("friedrich-matz", {"1000"})
            self.assertEqual(12, len(first))
            self.assertEqual(first, registry.assign("friedrich-matz"))
            self.assertNotEqual(first, registry.assign("ernst-langlotz"))
            self.assertTrue(registry.save())
            self.assertFalse(registry.save())
            again = IdRegistry(path)
            self.assertEqual(first, again.assign("friedrich-matz"))
            self.assertFalse(again.changed)

    def test_merge_gives_every_person_a_unique_id(self):
        registry = IdRegistry()
        merger = PersonMerger(ids=registry)
        merger.add_sheet(fromstring(SHEET), "Person.xml")
        merger.add_text_persons(fromstring(TEXT_PERSONS), "persons.xml")
        merger.add_person_rows(fromstring(ARTWORK_PERSONS), "person.xml")
        persons = merger.to_xml().getroot().findall("person")
        for person in persons:
            self.assertEqual(person.get("uri"), person.findtext("unique_id"))
        assigned = {p.findtext("name"): p.find("unique_id") for p in persons if p.find("unique_id").get("assigned")}
        self.assertEqual({"Friedrich Matz", "G. Fattori", "Giulio Aristide Sartorio"}, set(assigned))
        self.assertEqual(registry.ids["friedrich-matz"], assigned["Friedrich Matz"].text)
        self.assertIsNone(next(p for p in persons if p.get("uri") == "1000").find("unique_id").get("assigned"))

    def test_timeline_and_merge_share_the_ids(self):
        registry = IdRegistry()
        timeline = fromstring("""<persons><person><unique_id>1000</unique_id><timeline><entry id="e1">
            <participant id="friedrich-matz" role="teacher">Friedrich Matz</participant>
            <participant id="bernard-andreae">Bernard Andreae</participant></entry></timeline></person></persons>""")
        sheet = PersonIndex.from_main_xml(fromstring(SHEET))
        reconcile_tree(timeline, PersonMatcher(sheet, Reconciliation()), "timeline.xml", registry)
        participants = {p.get("id"): p for p in timeline.iter("participant")}
        self.assertEqual(("true", "none"), (participants["friedrich-matz"].get("assigned"), participants["friedrich-matz"].get("match")))
        self.assertEqual(("1000", None), (participants["bernard-andreae"].get("unique_id"), participants["bernard-andreae"].get("assigned")))
        merger = PersonMerger(ids=registry)
        merger.add_sheet(fromstring(SHEET), "Person.xml")
        merger.add_text_persons(fromstring(TEXT_PERSONS), "persons.xml")
        matz = merger.to_xml().getroot().find("person[name='Friedrich Matz']")
        self.assertEqual(participants["friedrich-matz"].get("unique_id"), matz.get("uri"))


@unittest.skipUnless(__import__("importlib").util.find_spec("rdflib"), "rdflib not installed")
class MergedMappingTests(unittest.TestCase):
    def test_e21_persons_uris(self):
        from lxml import etree
        from rdflib import URIRef
        from xml.etree.ElementTree import tostring

        from lynx.rdf.mapper import load_mapping, transform_tree

        merger = PersonMerger()
        merger.add_sheet(fromstring(SHEET), "Person.xml")
        merger.add_text_persons(fromstring(TEXT_PERSONS), "persons.xml")
        merger.add_person_rows(fromstring(ARTWORK_PERSONS), "person.xml")
        tree = etree.ElementTree(etree.fromstring(tostring(merger.to_xml().getroot())))
        graph = transform_tree(load_mapping(Path(__file__).resolve().parent.parent / "mappings" / "e21_persons.yaml"), tree)
        lynx = "http://www.lynx.com/resource/"
        crm = "http://www.cidoc-crm.org/cidoc-crm/"
        subjects = {str(s) for s, p, o in graph.triples((None, None, URIRef(crm + "E21_Person")))}
        self.assertEqual({lynx + "person/1000", lynx + "person/1001", lynx + "person/by-name/friedrich-matz",
                          lynx + "person/by-name/g-fattori", lynx + "person/by-name/giulio-aristide-sartorio"}, subjects)
        self.assertIn((URIRef(lynx + "person/1000"), URIRef(crm + "P2_has_type"),
                       URIRef(lynx + "type/occupation/scientific-director")), graph)
        self.assertIn((URIRef(lynx + "person/1001/death-event"), URIRef(crm + "P7_took_place_at"),
                       URIRef(lynx + "place/Firenze")), graph)


if __name__ == "__main__":
    unittest.main()
