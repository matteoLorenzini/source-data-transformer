import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

from lynx.ingest.source_xml import rows_to_source_xml
from lynx.ingest.xslt_runner import apply_stylesheet, load_stylesheet, write_source_exports


class ArtworkStylesheetTests(unittest.TestCase):
    def setUp(self):
        stylesheet_path = Path(__file__).resolve().parent.parent / "xslt" / "artwork.xsl"
        self.stylesheet = load_stylesheet(stylesheet_path)
        self.source = rows_to_source_xml([
            ["N. inv", "Fotografia opera", "Misure hxl", "Misure con cornice", "Autore"],
            ["d29", "#VALUE!", "8 x 23 cm", "21 x 35,5 cm", "Giovanni Fattori \n(Livorno 1825 – Firenze 1908)"],
            ["", "", "", "", ""],
            ["b48", "  photo  ", "non disponibile", "", "Anonimo"],
        ])

    def test_preserves_fields_splits_measurements_and_skips_empty_rows(self):
        result = apply_stylesheet(self.source, self.stylesheet, "main")
        rows = result.getroot().findall("row")

        self.assertEqual(2, len(rows))
        self.assertEqual("d29", rows[0].findtext("N._inv"))
        self.assertEqual("#VALUE!", rows[0].findtext("Fotografia_opera"))
        self.assertEqual("8", rows[0].findtext("Misure_hxl/h"))
        self.assertEqual("23", rows[0].findtext("Misure_hxl/l"))
        self.assertEqual("cm", rows[0].findtext("Misure_hxl/unit"))
        self.assertEqual("21", rows[0].findtext("Misure_con_cornice/h"))
        self.assertEqual("35,5", rows[0].findtext("Misure_con_cornice/l"))
        self.assertEqual("cm", rows[0].findtext("Misure_con_cornice/unit"))
        self.assertEqual("Giovanni Fattori", rows[0].findtext("Autore"))
        self.assertEqual("Anonimo", rows[1].findtext("Autore"))
        self.assertEqual("  photo  ", rows[1].findtext("Fotografia_opera"))
        self.assertEqual("non disponibile", rows[1].findtext("Misure_hxl"))

    def test_csv_keeps_source_columns_and_omits_empty_rows(self):
        result = apply_stylesheet(self.source, self.stylesheet, "csv")
        rows = result.getroot().findall("row")

        self.assertEqual(3, len(rows))
        self.assertEqual("Misure hxl", rows[0].findall("cell")[2].text)
        self.assertEqual("8 x 23 cm", rows[1].findall("cell")[2].text)
        self.assertEqual("  photo  ", rows[2].findall("cell")[1].text)

    def test_persons_export_splits_author_into_life_data(self):
        source = rows_to_source_xml([
            ["N. inv", "Autore"],
            ["d29", "Giovanni Fattori \n(Livorno 1825 – Firenze 1908)"],
            ["d30", "Giovanni Fattori (Livorno 1825 – Firenze 1908)"],
            ["b48", "Giulio Aristide Sartorio (Roma 1860 – 1932)"],
            ["c12", "Anonimo"],
            ["c13", ""],
        ])
        result = apply_stylesheet(source, self.stylesheet, "persons")
        root = result.getroot()
        rows = root.findall("row")

        self.assertEqual("persons", root.tag)
        self.assertEqual(3, len(rows))
        self.assertEqual("Giovanni Fattori", rows[0].findtext("Author"))
        self.assertEqual("Livorno", rows[0].findtext("Birth_place"))
        self.assertEqual("1825", rows[0].findtext("Birth_date"))
        self.assertEqual("Firenze", rows[0].findtext("Death_place"))
        self.assertEqual("1908", rows[0].findtext("Death_date"))
        self.assertEqual("Giulio Aristide Sartorio", rows[1].findtext("Author"))
        self.assertEqual("Roma", rows[1].findtext("Birth_place"))
        self.assertEqual("", rows[1].findtext("Death_place"))
        self.assertEqual("1932", rows[1].findtext("Death_date"))
        self.assertEqual("Anonimo", rows[2].findtext("Author"))
        self.assertEqual("", rows[2].findtext("Birth_place"))
        self.assertEqual("", rows[2].findtext("Birth_date"))

    def test_exports_write_person_xml(self):
        source = rows_to_source_xml([
            ["N. inv", "Autore"],
            ["d29", "Giovanni Fattori (Livorno 1825 – Firenze 1908)"],
        ])
        with tempfile.TemporaryDirectory() as directory:
            xml_path = Path(directory) / "artwork.xml"
            write_source_exports(source, Path(directory) / "artwork.csv", xml_path, self.stylesheet)
            person_path = xml_path.with_name("person.xml")

            self.assertTrue(person_path.is_file())
            self.assertIn("<Birth_place>Livorno</Birth_place>", person_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
