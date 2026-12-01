"""Tests for the dating spans and the image files of the records."""

import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree.ElementTree import fromstring

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lynx.ingest.dates import parse_period, set_dates
from lynx.ingest.images import add_images, files_of


class DateTests(unittest.TestCase):
    def test_expressions(self):
        cases = {
            "Terzo quarto del XIX secolo": (1850, 1875),
            "1912": (1912, 1912),
            "1912 ca.": (1912, 1912),
            "1850-75": (1850, 1875),
            "1850 – 1875": (1850, 1875),
            "sec. XIX": (1800, 1900),
            "prima metà del XX secolo": (1900, 1950),
            "ultimo quarto XIX sec.": (1875, 1900),
            "fine del XIX secolo": (1890, 1900),
            "metà del XVIII secolo": (1740, 1760),
            "XIX-XX secolo": (1800, 2000),
            "fine XIX - inizio XX secolo": (1890, 1910),
            "terzo quarto dell’Ottocento": (1850, 1875),
        }
        for text, span in cases.items():
            self.assertEqual(span, parse_period(text), text)
        for text in ("", "#VALUE!", "post 1900", "1900-1850"):
            self.assertIsNone(parse_period(text), text)

    def test_set_dates(self):
        root = fromstring("<scheda><row><Cronologia>Terzo quarto del XIX secolo</Cronologia></row>"
                          "<row><Cronologia>post 1900</Cronologia></row><row><Cronologia/></row></scheda>")
        self.assertEqual((1, ["post 1900"]), set_dates(root, ["Cronologia"]))
        first = root.find("row/Cronologia")
        self.assertEqual(("1850-01-01", "1875-12-31"), (first.get("begin"), first.get("end")))


class ImageTests(unittest.TestCase):
    def test_files_of_a_key(self):
        files = ["d29-fronte.JPG", "d29_.JPG", "d29.jpg", "d290-x.jpg", "D29 retro.png", "b48.txt"]
        self.assertEqual(["d29-fronte.JPG", "d29_.JPG", "d29.jpg", "D29 retro.png"], files_of("d29", files))
        self.assertEqual([], files_of("", files))

    def test_add_images(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name in ("d29-fronte.JPG", "d29-retro.JPG", "notes.txt"):
                (folder / name).write_bytes(b"")
            root = fromstring("<scheda><row><N._inv>d29</N._inv><Immagine>old.jpg</Immagine></row>"
                              "<row><N._inv>b48</N._inv></row></scheda>")
            self.assertEqual((1, 2, ["b48"]), add_images(root, folder, "row", "N._inv", "Immagine"))
            self.assertEqual(["d29-fronte.JPG", "d29-retro.JPG"], [e.text for e in root.find("row").findall("Immagine")])


if __name__ == "__main__":
    unittest.main()
