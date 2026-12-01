"""Tests for the place id registry (place_ids.yaml)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lynx.places.ids import PlaceIds

BASE = "http://www.lynx.com/resource/"


class PlaceIdTests(unittest.TestCase):
    def test_new_places_continue_and_are_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "place_ids.yaml"
            ids = PlaceIds(path, BASE)
            self.assertEqual((BASE + "place/4", 5), ids.uri("italy", 4))
            self.assertEqual((BASE + "place/5", 6), ids.uri("rome", 5))
            ids.save()

            # A new place mentioned first does not move the others.
            ids = PlaceIds(path, BASE)
            self.assertEqual((BASE + "place/6", 7), ids.uri("bonn", 4))
            self.assertEqual(BASE + "place/4", ids.uri("italy", 7)[0])
            self.assertEqual(BASE + "place/5", ids.uri("rome", 7)[0])

    def test_numbers_also_after_the_rdf(self):
        ids = PlaceIds(None, BASE)
        ids.ids["italy"] = BASE + "place/4"
        self.assertEqual(BASE + "place/12", ids.uri("baiae", 12)[0])

    def test_save_quotes_and_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "place_ids.yaml"
            ids = PlaceIds(path, BASE)
            for key in ("no", "tiberius's villa", "marburg"):
                ids.uri(key, 1)
            ids.save()
            self.assertEqual(ids.ids, PlaceIds(path, BASE).ids)
            self.assertIn("# URI of each place", path.read_text(encoding="utf-8"))

    def test_nothing_written_without_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "place_ids.yaml"
            PlaceIds(path, BASE).save()
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
