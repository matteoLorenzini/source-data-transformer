"""Tests for the YAML XML-to-RDF mapping engine. Run from the repository root: python -m unittest discover -s tests"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

from lxml import etree
from rdflib import RDF, RDFS, SKOS, Literal, URIRef

from lynx.rdf.mapper import MappingError, load_mapping, new_graph, transform_tree

LYNX = "http://www.lynx.com/resource/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"

MAPPING = """
name: test
namespaces: {lynx: "http://www.lynx.com/resource/", crm: "http://www.cidoc-crm.org/cidoc-crm/"}
generators:
  person: {prefix: lynx, pattern: "person/{id}"}
  name: {prefix: lynx, pattern: "person/{id}/{name}"}
  birth: {prefix: lynx, pattern: "person/{id}/birth"}
  place: {prefix: lynx, pattern: "place/{id}"}
  UUID: {kind: uuid}
  URIorUUID: {kind: uri_or_uuid}
rules:
  - domain: /rows/row
    entity:
      types: [crm:E21_Person]
      uri: {generator: person, args: {id: id/text()}}
    links:
      - range: name
        predicate: crm:P1_is_identified_by
        when: {exists: text()}
        entity:
          types: [crm:E41_Appellation]
          uri: {generator: name, args: {id: ../id/text(), name: text()}}
          label: text()
          pref_label: text()
      - range: birth_place
        through:
          - predicate: crm:P98i_was_born
            entity: {types: [crm:E67_Birth], uri: {generator: birth, args: {id: ../id/text()}}}
        predicate: crm:P7_took_place_at
        entity:
          types: [crm:E53_Place]
          uri: {generator: place, args: {id: text()}}
      - range: bio
        predicate: crm:P67i_is_referred_to_by
        entity: {types: [crm:E73_Information_Object], uri: {generator: UUID}}
      - range: same_as
        predicate: crm:P130_shows_features_of
        entity: {types: [crm:E21_Person], uri: {generator: URIorUUID, args: {text: text()}}}
"""

XML = """<rows>
  <row><id>1</id><name>Ada Lovelace</name><birth_place>7</birth_place><bio>Text</bio>
       <same_as>http://example.org/p/9</same_as></row>
  <row><id>2</id><name/><bio>Other</bio></row>
</rows>"""


class RdfMapperTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.mapping = self.load(MAPPING)
        self.tree = etree.ElementTree(etree.fromstring(XML))

    def load(self, text):
        path = Path(self.directory.name) / "mapping.yaml"
        path.write_text(text, encoding="utf-8")
        return load_mapping(path)

    def run_mapping(self, salt=""):
        return transform_tree(self.mapping, self.tree, new_graph([self.mapping]), salt)

    def test_entities_labels_and_encoding(self):
        graph = self.run_mapping()
        person = URIRef(LYNX + "person/1")
        appellation = URIRef(LYNX + "person/1/Ada%20Lovelace")
        self.assertIn((person, RDF.type, URIRef(CRM + "E21_Person")), graph)
        self.assertIn((person, URIRef(CRM + "P1_is_identified_by"), appellation), graph)
        self.assertIn((appellation, RDFS.label, Literal("Ada Lovelace")), graph)
        self.assertIn((appellation, SKOS.prefLabel, Literal("Ada Lovelace")), graph)

    def test_condition_and_missing_range_skip_links(self):
        graph = self.run_mapping()
        person_two = URIRef(LYNX + "person/2")
        self.assertEqual([], list(graph.objects(person_two, URIRef(CRM + "P1_is_identified_by"))))
        self.assertEqual([], list(graph.objects(person_two, URIRef(CRM + "P7_took_place_at"))))

    def test_intermediate_entity_chain(self):
        graph = self.run_mapping()
        birth = URIRef(LYNX + "person/1/birth")
        self.assertIn((URIRef(LYNX + "person/1"), URIRef(CRM + "P98i_was_born"), birth), graph)
        self.assertIn((birth, URIRef(CRM + "P7_took_place_at"), URIRef(LYNX + "place/7")), graph)

    def test_uri_or_uuid_keeps_absolute_uris(self):
        graph = self.run_mapping()
        self.assertIn(
            (URIRef(LYNX + "person/1"), URIRef(CRM + "P130_shows_features_of"), URIRef("http://example.org/p/9")),
            graph,
        )

    def test_uuids_are_deterministic_and_salted_per_source(self):
        first = set(self.run_mapping("a").objects(None, URIRef(CRM + "P67i_is_referred_to_by")))
        again = set(self.run_mapping("a").objects(None, URIRef(CRM + "P67i_is_referred_to_by")))
        other = set(self.run_mapping("b").objects(None, URIRef(CRM + "P67i_is_referred_to_by")))
        self.assertEqual(2, len(first))
        self.assertTrue(all(str(uri).startswith("urn:uuid:") for uri in first))
        self.assertEqual(first, again)
        self.assertTrue(first.isdisjoint(other))

    def test_vocabulary_terms_are_shared_and_placeholders_skipped(self):
        mapping = self.load("""
name: vocab
namespaces: {lynx: "http://www.lynx.com/resource/", crm: "http://www.cidoc-crm.org/cidoc-crm/"}
generators:
  object: {prefix: lynx, pattern: "object/{id}"}
  material: {prefix: lynx, pattern: "vocabulary/material/{text}", normalize: true}
rules:
  - domain: /rows/row
    entity: {types: [crm:E22_Human-Made_Object], uri: {generator: object, args: {id: id/text()}}}
    links:
      - range: material
        predicate: crm:P45_consists_of
        entity:
          types: [crm:E57_Material]
          uri: {generator: material, args: {text: text()}}
          label: text()
""")
        tree = etree.ElementTree(etree.fromstring("""<rows>
  <row><id>1</id><material>marmo</material></row>
  <row><id>2</id><material>Marmo </material></row>
  <row><id>3</id><material>MARMO  BIANCO</material></row>
  <row><id>4</id><material>TEST</material></row>
  <row><id>5</id><material>n/a</material></row>
  <row><id>6</id><material>Pietra Calcarea</material></row>
</rows>"""))
        graph = transform_tree(mapping, tree, new_graph([mapping]))
        consists = URIRef(CRM + "P45_consists_of")
        marble = URIRef(LYNX + "vocabulary/material/marmo")
        self.assertEqual({o for _, _, o in graph.triples((None, consists, None))},
                         {marble, URIRef(LYNX + "vocabulary/material/marmo%20bianco"),
                          URIRef(LYNX + "vocabulary/material/pietra%20calcarea")})
        self.assertEqual(list(graph.objects(URIRef(LYNX + "vocabulary/material/pietra%20calcarea"), RDFS.label)),
                         [Literal("Pietra calcarea")])
        self.assertEqual(list(graph.objects(marble, RDFS.label)), [Literal("Marmo")])
        self.assertEqual(list(graph.objects(URIRef(LYNX + "vocabulary/material/marmo%20bianco"), RDFS.label)),
                         [Literal("Marmo bianco")])
        for placeholder_row in ("4", "5"):
            self.assertEqual([], list(graph.objects(URIRef(LYNX + "object/" + placeholder_row), consists)))

    def test_invalid_mapping_is_rejected(self):
        with self.assertRaises(MappingError):
            self.load(MAPPING.replace("generator: person,", "generator: missing,"))
        with self.assertRaises(MappingError):
            self.load(MAPPING.replace("crm:E41_Appellation", "nope:E41_Appellation"))

    def test_literal_datatype(self):
        from rdflib import XSD

        mapping = self.load("""
namespaces: {crm: "http://www.cidoc-crm.org/cidoc-crm/", lynx: "http://example.org/lynx/"}
generators:
  dim: {prefix: lynx, pattern: "dim/{id}"}
  value: {pattern: "{text}"}
rules:
  - domain: /rows/row
    entity:
      types: [crm:E54_Dimension]
      uri: {generator: dim, args: {id: "@id"}}
      additional:
        - predicate: crm:P90_has_value
          entity: {types: [rdfs:Literal], datatype: xsd:decimal, uri: {generator: value, args: {text: v/text()}}}
        - predicate: crm:P82a_begin_of_the_begin
          entity: {types: [rdfs:Literal], datatype: xsd:date, uri: {generator: value, args: {text: d/text()}}}
""")
        tree = etree.ElementTree(etree.fromstring(
            "<rows><row id='1'><v>35,5</v><d>1850-01-01</d></row><row id='2'><v>circa 3</v><d>1850</d></row></rows>"))
        graph = transform_tree(mapping, tree, new_graph([mapping]))
        value, begin = URIRef(CRM + "P90_has_value"), URIRef(CRM + "P82a_begin_of_the_begin")
        one, two = URIRef("http://example.org/lynx/dim/1"), URIRef("http://example.org/lynx/dim/2")
        self.assertIn((one, value, Literal("35.5", datatype=XSD.decimal)), graph)
        self.assertIn((one, begin, Literal("1850-01-01", datatype=XSD.date)), graph)
        self.assertIn((two, value, Literal("circa 3")), graph)          # not a number: plain literal
        self.assertIn((two, begin, Literal("1850")), graph)
        with self.assertRaises(MappingError):
            self.load(MAPPING.replace("types: [crm:E21_Person]", "types: [crm:E21_Person]\n      datatype: xsd:date", 1))


class ShippedMappingsTests(unittest.TestCase):
    def test_all_shipped_mappings_load(self):
        mappings = sorted((Path(__file__).resolve().parent.parent / "mappings").glob("*.yaml"))
        self.assertTrue(mappings)
        for path in mappings:
            with self.subTest(path.name):
                load_mapping(path)


if __name__ == "__main__":
    unittest.main()
