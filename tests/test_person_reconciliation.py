"""Tests for person reconciliation. Run from the repository root: python -m unittest discover -s tests"""

import csv
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree.ElementTree import fromstring

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

from lynx.persons.reconciliation import (
    PersonIndex,
    PersonMatcher,
    Reconciliation,
    SpreadsheetPerson,
    initials_compatible,
    name_key,
    name_tokens,
    reconcile_file,
    reconcile_tree,
)

MAIN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<scheda>
  <row index="2"><Unique_ID>PER_0001</Unique_ID><Name_Surname>Ada Lovelace</Name_Surname></row>
  <row index="3"><Unique_ID>PER_0042</Unique_ID><Name_Surname>Giovanni Rossi</Name_Surname></row>
  <row index="4"><Unique_ID>PER_0050</Unique_ID><Name_Surname>Friedrich Matz</Name_Surname></row>
  <row index="5"><Unique_ID>PER_0060</Unique_ID><Name_Surname>Mario Bianchi</Name_Surname></row>
  <row index="6"><Unique_ID>PER_0061</Unique_ID><Name_Surname>Maria Bianchi</Name_Surname></row>
  <row index="7"><Unique_ID>PER_0070</Unique_ID><Name_Surname>Luca Verdi</Name_Surname></row>
  <row index="8"><Unique_ID>PER_0071</Unique_ID><Name_Surname>Luca Verdi</Name_Surname></row>
</scheda>
"""

ENTITIES_XML = """<?xml version="1.0" encoding="UTF-8"?>
<scheda>
  <row index="2">
    <Unique_ID>PER_0001</Unique_ID>
    <Persons>
      <!-- kept on rewrite -->
      <Person id="person-giovanni-rossi"><Name>Giovanni Rossi</Name></Person>
      <Person id="person-g-rossi"><Name>G. Rossi</Name></Person>
      <Person id="person-ada-lovelace"><Name>Ada Lovelace</Name></Person>
      <Person id="person-luca-verdi"><Name>Luca Verdi</Name></Person>
      <Person id="person-nobody-known"><Name>Nobody Known</Name></Person>
    </Persons>
  </row>
</scheda>
"""

TIMELINE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<persons>
  <person>
    <unique_id>PER_0001</unique_id>
    <name>Ada Lovelace</name>
    <timeline>
      <entry id="e1" category="event">
        <label>Excavation</label>
        <participant id="person-friedrich-matz" role="teacher">Matz, Friedrich</participant>
        <participant id="person-x-unknown">X Unknown</participant>
      </entry>
    </timeline>
  </person>
</persons>
"""

PERSONS_XML = """<?xml version='1.0' encoding='utf-8'?>
<persons>
  <person id="ada-lovelace" subject="true">
    <name>Ada Lovelace</name>
    <occupation ref="occupation-scientific-director" />
  </person>
  <person id="friedrich-matz">
    <name>Friedrich Matz</name>
  </person>
  <person id="g-rossi">
    <name>G. Rossi</name>
  </person>
  <person id="ernst-langlotz">
    <name>Ernst Langlotz</name>
  </person>
</persons>
"""


def matcher(**config) -> PersonMatcher:
    index = PersonIndex.from_main_xml(fromstring(MAIN_XML))
    return PersonMatcher(index, Reconciliation(**config))


class NameTests(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual("giovanni-rossi", name_key("  Giovanni   ROSSI "))
        self.assertEqual("giovanni-rossi", name_key("Rossi, Giovanni"))
        self.assertEqual("nicolo-della-valle", name_key("Nicolò della Valle"))
        self.assertEqual(["g", "rossi"], name_tokens("G. Rossi"))

    def test_initials(self):
        self.assertTrue(initials_compatible(["g", "rossi"], ["giovanni", "rossi"]))
        self.assertTrue(initials_compatible(["g", "b", "rossi"], ["giovanni", "battista", "rossi"]))
        self.assertFalse(initials_compatible(["m", "rossi"], ["giovanni", "rossi"]))
        self.assertFalse(initials_compatible(["giovanni", "rossi"], ["giovanni", "rossi"]))
        self.assertFalse(initials_compatible(["rossi"], ["giovanni", "rossi"]))

    def test_swapped_two_token_names_are_indexed(self):
        index = PersonIndex([SpreadsheetPerson("P1", "Giovanni Rossi")])
        self.assertIn("rossi-giovanni", index.by_key)


class MatcherTests(unittest.TestCase):
    def test_exact_match(self):
        result = matcher().match("Giovanni Rossi", "person-giovanni-rossi")
        self.assertEqual(("exact", "PER_0042"), (result.method, result.unique_id))
        self.assertEqual("PER_0042", matcher().match("Rossi Giovanni").unique_id)

    def test_initials_are_only_candidates(self):
        result = matcher().match("G. Rossi", "person-g-rossi")
        self.assertEqual("candidate", result.method)
        self.assertEqual("", result.unique_id)
        self.assertEqual(("PER_0042", "initials"), (result.candidates[0][0].unique_id, result.candidates[0][1]))

    def test_initials_in_spreadsheet_name(self):
        index = PersonIndex([SpreadsheetPerson("1002", "R. Herbig")])
        result = PersonMatcher(index, Reconciliation()).match("Reinhard Herbig", "reinhard-herbig")
        self.assertEqual(("candidate", "1002", "initials"), (result.method, result.candidates[0][0].unique_id, result.candidates[0][1]))

    def test_config_by_id_or_name(self):
        by_id = matcher(links={"g-rossi": "PER_0042"}).match("G. Rossi", "person-g-rossi")
        self.assertEqual(("config", "PER_0042"), (by_id.method, by_id.unique_id))
        reconciliation = Reconciliation(links={name_key("Rossi, G."): "PER_0042"})
        by_name = PersonMatcher(PersonIndex.from_main_xml(fromstring(MAIN_XML)), reconciliation).match("G. Rossi")
        self.assertEqual("PER_0042", by_name.unique_id)

    def test_config_to_unknown_id_is_ignored(self):
        result = matcher(links={"g-rossi": "PER_9999"}).match("G. Rossi", "person-g-rossi")
        self.assertEqual("candidate", result.method)

    def test_distinct_blocks_automatic_links(self):
        result = matcher(distinct={"mario-bianchi"}).match("Mario Bianchi", "person-mario-bianchi")
        self.assertEqual(("none", ""), (result.method, result.unique_id))

    def test_homonyms_in_spreadsheet_are_candidates(self):
        result = matcher().match("Luca Verdi")
        self.assertEqual("candidate", result.method)
        self.assertEqual({"PER_0070", "PER_0071"}, {person.unique_id for person, _, _ in result.candidates})
        self.assertEqual({"exact-ambiguous"}, {method for _, method, _ in result.candidates})

    def test_fuzzy_candidate(self):
        result = matcher().match("Giovani Rossi")
        self.assertEqual("candidate", result.method)
        self.assertEqual(("PER_0042", "fuzzy"), (result.candidates[0][0].unique_id, result.candidates[0][1]))

    def test_no_match(self):
        self.assertEqual("none", matcher().match("Nobody Known").method)


class ReconcileTreeTests(unittest.TestCase):
    def test_entities_xml(self):
        root = fromstring(ENTITIES_XML)
        summary = reconcile_tree(root, matcher(), "Person_entities.xml")
        persons = {person.get("id"): person for person in root.iter("Person")}
        self.assertEqual("PER_0042", persons["person-giovanni-rossi"].get("unique_id"))
        self.assertEqual("exact", persons["person-giovanni-rossi"].get("match"))
        self.assertIsNone(persons["person-g-rossi"].get("unique_id"))
        self.assertEqual("candidate", persons["person-g-rossi"].get("match"))
        self.assertEqual(("self", "PER_0001"), (persons["person-ada-lovelace"].get("match"),
                                                persons["person-ada-lovelace"].get("unique_id")))
        self.assertEqual("none", persons["person-nobody-known"].get("match"))
        self.assertEqual({"exact": 1, "candidate": 2, "self": 1, "none": 1}, summary.counts)
        self.assertEqual(3, len(summary.candidates))

    def test_timeline_xml(self):
        root = fromstring(TIMELINE_XML)
        reconcile_tree(root, matcher())
        participants = {p.get("id"): p for p in root.iter("participant")}
        self.assertEqual("PER_0050", participants["person-friedrich-matz"].get("unique_id"))
        self.assertEqual("teacher", participants["person-friedrich-matz"].get("role"))
        self.assertIsNone(participants["person-x-unknown"].get("unique_id"))

    def test_persons_xml(self):
        root = fromstring(PERSONS_XML)
        summary = reconcile_tree(root, matcher(), "persons.xml")
        persons = {person.get("id"): person for person in root.iter("person")}
        self.assertEqual(("PER_0001", "exact", "true"), (persons["ada-lovelace"].get("unique_id"),
                         persons["ada-lovelace"].get("match"), persons["ada-lovelace"].get("subject")))
        self.assertEqual("PER_0050", persons["friedrich-matz"].get("unique_id"))
        self.assertEqual(("candidate", None), (persons["g-rossi"].get("match"), persons["g-rossi"].get("unique_id")))
        self.assertEqual("none", persons["ernst-langlotz"].get("match"))
        self.assertEqual({"exact": 2, "candidate": 1, "none": 1}, summary.counts)
        self.assertIsNotNone(root.find("person/occupation"))

    def test_persons_xml_config_by_id(self):
        root = fromstring(PERSONS_XML)
        reconcile_tree(root, matcher(links={"g-rossi": "PER_0042"}))
        person = next(p for p in root.iter("person") if p.get("id") == "g-rossi")
        self.assertEqual(("config", "PER_0042"), (person.get("match"), person.get("unique_id")))

    def test_rerun_clears_stale_links(self):
        root = fromstring(ENTITIES_XML)
        reconcile_tree(root, matcher(links={"g-rossi": "PER_0042"}))
        reconcile_tree(root, matcher())
        person = next(p for p in root.iter("Person") if p.get("id") == "person-g-rossi")
        self.assertIsNone(person.get("unique_id"))
        self.assertEqual("candidate", person.get("match"))


class ReconcileFileTests(unittest.TestCase):
    def test_files_config_and_candidates(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "Person.xml").write_text(MAIN_XML, encoding="utf-8")
            (folder / "Person_entities.xml").write_text(ENTITIES_XML, encoding="utf-8")
            (folder / "reconcile.yaml").write_text(
                "reconcile:\n  person-g-rossi: PER_0042\ndistinct:\n  - Luca Verdi\n", encoding="utf-8"
            )
            output = folder / "Person_entities.xml"
            candidates = folder / "candidates.csv"
            summary = reconcile_file(
                folder / "Person.xml", output, output, folder / "reconcile.yaml", candidates
            )
            self.assertEqual({"exact": 1, "config": 1, "self": 1, "none": 2}, summary.counts)
            text = output.read_text(encoding="utf-8")
            self.assertIn("kept on rewrite", text)
            self.assertIn('unique_id="PER_0042" match="config"', text)
            with candidates.open(encoding="utf-8", newline="") as handle:
                self.assertEqual([], list(csv.DictReader(handle)))

    def test_empty_config_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.yaml"
            path.write_text("reconcile:\n  # nothing yet\ndistinct:\n", encoding="utf-8")
            reconciliation = Reconciliation.load(path)
            self.assertEqual(({}, set()), (reconciliation.links, reconciliation.distinct))

    def test_default_config_loads(self):
        from lynx.pipeline.project import load_project

        path = load_project().registry("person_reconciliation")
        if not path.is_file():
            self.skipTest(f"registry not found: {path}")
        Reconciliation.load(path)


@unittest.skipUnless(__import__("importlib").util.find_spec("rdflib"), "rdflib not installed")
class TimelineMappingTests(unittest.TestCase):
    def test_reconciled_participant_uses_spreadsheet_uri(self):
        from lxml import etree
        from rdflib import URIRef

        from lynx.rdf.mapper import load_mapping, transform_tree

        root = fromstring(TIMELINE_XML)
        reconcile_tree(root, matcher())
        from xml.etree.ElementTree import tostring

        tree = etree.ElementTree(etree.fromstring(tostring(root)))
        mapping = load_mapping(Path(__file__).resolve().parent.parent / "mappings" / "e21_timeline.yaml")
        graph = transform_tree(mapping, tree)
        lynx = "http://www.lynx.com/resource/"
        crm = "http://www.cidoc-crm.org/cidoc-crm/"
        activity = URIRef(lynx + "person/PER_0001/activity/e1")
        participants = set(graph.objects(activity, URIRef(crm + "P11_had_participant")))
        self.assertIn(URIRef(lynx + "person/PER_0050"), participants)
        self.assertIn(URIRef(lynx + "person/by-name/person-x-unknown"), participants)
        self.assertNotIn(URIRef(lynx + "person/by-name/person-friedrich-matz"), participants)
        ranges = set(graph.objects(None, URIRef(crm + "P02_has_range")))
        self.assertIn(URIRef(lynx + "person/PER_0050"), ranges)


if __name__ == "__main__":
    unittest.main()
