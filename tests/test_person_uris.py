"""Tests for the person ids shared with other datasets (person_uris.yaml)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lynx.persons.reconciliation import name_key
from lynx.persons.uris import person_ids, read_person_uris, set_person_ids, write_person_uris

MERGED = """<persons>
  <person uri="1000"><unique_id>1000</unique_id><name>Bernard Andreae</name>
    <name_variant source="text">Andreae, B.</name_variant></person>
  <person uri="b6fba18eeb63"><unique_id assigned="true">b6fba18eeb63</unique_id><name>Giovanni Fattori</name></person>
  <person uri="aaa"><unique_id>aaa</unique_id><name>Mario Rossi</name></person>
  <person uri="bbb"><unique_id>bbb</unique_id><name>Rossi, Mario</name></person>
</persons>"""


class PersonUriTests(unittest.TestCase):
    def test_names_variants_and_ambiguous_names(self):
        with tempfile.TemporaryDirectory() as directory:
            merged = Path(directory) / "merged.xml"
            merged.write_text(MERGED, encoding="utf-8")
            table, ambiguous = person_ids(merged)
            self.assertEqual("1000", table["bernard-andreae"])
            self.assertEqual("1000", table[name_key("Andreae, B.")])
            self.assertEqual("b6fba18eeb63", table["giovanni-fattori"])
            self.assertEqual(["mario-rossi"], ambiguous)
            self.assertNotIn("mario-rossi", table)

            target = Path(directory) / "person_uris.yaml"
            self.assertEqual((3, ["mario-rossi"]), write_person_uris(merged, target))
            self.assertEqual(table, read_person_uris(target))

    def test_set_person_ids_on_a_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / "works.xml", Path(directory) / "out" / "works.xml"
            source.write_text("<scheda><row><Autore>Fattori, Giovanni</Autore></row>"
                              "<row><Autore>Anonimo</Autore></row><row><Autore/></row></scheda>", encoding="utf-8")
            linked, missing = set_person_ids(source, target, ["Autore"], {"giovanni-fattori": "b6fba18eeb63"})
            self.assertEqual((1, ["Anonimo"]), (linked, missing))
            self.assertIn('<Autore unique_id="b6fba18eeb63">Fattori, Giovanni</Autore>', target.read_text(encoding="utf-8"))
            self.assertNotIn("unique_id", source.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
