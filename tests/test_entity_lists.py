"""Tests for the person and place lists derived from the extraction timeline."""

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree.ElementTree import fromstring, parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lynx.entities.lists import person_list, place_list, write_lists

TIMELINE = """<persons>
  <person id="bernard-andreae"><unique_id>1000</unique_id><name>Bernard Andreae</name>
    <occupation id="archeologist">Archeologist</occupation>
    <timeline>
      <entry id="e1" category="event"><place id="marburg">Marburg</place>
        <participant id="friedrich-matz" role="teacher">Friedrich Matz</participant></entry>
      <entry id="e2" category="role"><place id="bonn">Bonn</place><place id="marburg">Marburg</place>
        <participant id="friedrich-matz">Friedrich Matz</participant>
        <participant id="bernard-andreae">Bernard Andreae</participant></entry>
    </timeline>
  </person>
  <person id="ernst-langlotz"><name>Ernst Langlotz</name><timeline>
    <entry id="e3" category="birth"><place id="ancona">Ancona</place></entry></timeline></person>
</persons>"""


class ListTests(unittest.TestCase):
    def test_persons_once_subjects_first(self):
        root = person_list(fromstring(TIMELINE))
        ids = [p.get("id") for p in root]
        self.assertEqual(["bernard-andreae", "ernst-langlotz", "friedrich-matz"], ids)
        self.assertEqual("true", root[0].get("subject"))
        self.assertIsNone(root[2].get("subject"))
        self.assertEqual("archeologist", root[0].find("occupation").get("id"))

    def test_places_once_in_order_of_mention(self):
        root = place_list(fromstring(TIMELINE))
        self.assertEqual(["marburg", "bonn", "ancona"], [p.get("id") for p in root])
        self.assertEqual("Marburg", root[0].findtext("name"))

    def test_write_lists(self):
        with tempfile.TemporaryDirectory() as directory:
            timeline = Path(directory) / "timeline.xml"
            timeline.write_text(TIMELINE, encoding="utf-8")
            persons, places, n_persons, n_places = write_lists(timeline, Path(directory) / "out")
            self.assertEqual((3, 3), (n_persons, n_places))
            self.assertEqual("persons", parse(persons).getroot().tag)
            self.assertEqual("places", parse(places).getroot().tag)


if __name__ == "__main__":
    unittest.main()
