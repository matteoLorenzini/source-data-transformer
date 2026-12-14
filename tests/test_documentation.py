"""lynx documentation: classification of the excavation files, merge of the copies, RDF, web images."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from rdflib import URIRef

from lynx.documentation import classify, collect, finds_of, inside, run, to_graph

US = "http://www.lynx.com/resource/stratigraphic-unit/"
CRM = "http://www.cidoc-crm.org/cidoc-crm/"


def item(path: str):
    return classify(PurePosixPath(path))


class ClassifyTest(unittest.TestCase):
    def test_us_folder(self):
        i = item("SAS 1/Foto UUSS/1041/DSC_0003.JPG")
        self.assertEqual((i.kind, i.type, i.units, i.trench), ("image", "foto-us", ["1041"], "SAS 1"))
        self.assertEqual(item("SAS 1/Foto UUSS/1081-1082/DSC_0326.JPG").units, ["1081", "1082"])
        self.assertEqual(item("SAS 1/Foto UUSS/1041/1/DSC_0004.JPG").units, ["1041"])
        self.assertEqual(item("Materiali/Intonaci/Intonaci_1041_1043_1044/DSC_0075.JPG").units,
                         ["1041", "1043", "1044"])

    def test_diary_photo(self):
        i = item("SAS 3/Immagini_diario/3008-3012_18_09_2026.jpg")
        self.assertEqual((i.type, i.units, i.date), ("foto-diario", ["3008", "3012"], "18/09/2026"))
        self.assertEqual(item("SAS 3/Immagini_diario/3008_25_09_2026_1.jpg").units, ["3008"])
        i = item("SAS 1/Immagini_diario/SistemaColonneSpallette_10_09_2026.jpg")
        self.assertEqual((i.units, i.date), ([], "10/09/2026"))
        self.assertEqual(item("SAS 3/Immagini_diario/3014_17_0972026.jpg").units, ["3014"])

    def test_photo_without_us(self):
        i = item("SAS 3/Foto_UUSS/Fine scavo/Drone/DJI_0660.JPG")
        self.assertEqual((i.type, i.units, i.trench), ("foto-scavo", [], "SAS 3"))

    def test_materials(self):
        self.assertEqual(item("Materiali/Marmi/5. Foto Validazione/US_3008_1.heif").units, ["3008"])
        self.assertEqual(item("Materiali/Marmi/5. Foto Validazione/3008_validazione.JPG").units, ["3008"])
        i = item("Materiali/RPT/17/DSC_0059.JPG")
        self.assertEqual((i.type, i.find, i.units), ("foto-reperto", "17", []))

    def test_documents(self):
        i = item("SAS 3/Schede US/Scheda_US_-3007.docx")
        self.assertEqual((i.kind, i.type, i.units), ("document", "scheda-us", ["-3007"]))
        self.assertEqual(item("SAS 1/_PDF/Schede US/Scheda_USM_1053.pdf").type, "scheda-usm")
        self.assertEqual(item("SAS 1/_PDF/Schede US/Aggiornamenti 2026/Scheda_US_1019_AGGIORNATA2026.pdf").units,
                         ["1019"])
        self.assertEqual(item("SAS 1/_PDF/Diario_scavo_SAS1_SDMZ26.pdf").type, "diario")
        self.assertEqual(item("SAS 1/SAS1_matrix_completo.pdf").type, "matrix")
        self.assertEqual(item("relazione_archeologica_SDMZ26.pdf").type, "relazione")

    def test_skipped(self):
        for path in ("SAS 1/Foto UUSS/1041/DSC_0003.NEF", "SAS 1/SAS1_matrix_2026.hmcx", "Materiali/a.xlsx"):
            self.assertEqual(item(path).kind, "skipped")


class CollectTest(unittest.TestCase):
    def test_copies_finds_and_pdf(self):
        roots = {"documentazione_sdmz_2026"}
        paths = ["Documentazione_SDMZ_2026/SAS 1/Foto UUSS/1041/DSC_0003.JPG",
                 "Documentazione_SDMZ_2026 (1)/Documentazione_SDMZ_2026/SAS 1/Foto UUSS/1041/DSC_0003.JPG",
                 "Documentazione_SDMZ_2026 (2)/Materiali/RPT/17/DSC_0059.JPG",
                 "Documentazione_SDMZ_2026/SAS 1/Schede US/Scheda_US_1042.docx",
                 "Documentazione_SDMZ_2026/SAS 1/_PDF/Schede US/Scheda_US_1042.pdf"]
        entries = [(inside(PurePosixPath(p), roots), "") for p in paths]
        self.assertEqual(str(entries[1][0]), "SAS 1/Foto UUSS/1041/DSC_0003.JPG")
        items = collect(entries, {"17": ["3000"]})
        self.assertEqual(len(items), 4)
        self.assertEqual(items[1].units, ["3000"])
        self.assertEqual(items[2].kind, "skipped")
        self.assertEqual(items[3].file, "SAS_1_PDF_Schede_US_Scheda_US_1042.pdf")

    def test_unique_names(self):
        entries = [(PurePosixPath("A/x y.jpg"), ""), (PurePosixPath("A/x_y.jpg"), "")]
        self.assertEqual([i.file for i in collect(entries, {})], ["A_x_y.jpg", "A_x_y_2.jpg"])

    def test_finds_of(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "US_data_SAS3.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["Unique_ID", "US_ID", "Riferimenti materiali"])
                writer.writerow(["1", "3008", "RPT 14, RPT 19"])
                writer.writerow(["2", "3009", "RPT 19"])
            self.assertEqual(finds_of([path]), {"14": ["3008"], "19": ["3008", "3009"]})


class GraphTest(unittest.TestCase):
    def test_links(self):
        items = collect([(PurePosixPath("SAS 1/Foto UUSS/1041/DSC_0003.JPG"), ""),
                         (PurePosixPath("SAS 1/_PDF/Diario_scavo_SAS1.pdf"), "")], {})
        g = to_graph(items, "site/2")
        image = URIRef("http://www.lynx.com/resource/documentation/image/SAS_1_Foto_UUSS_1041_DSC_0003")
        self.assertIn((URIRef(US + "1041"), URIRef(CRM + "P138i_has_representation"), image), g)
        document = URIRef("http://www.lynx.com/resource/documentation/document/SAS_1_PDF_Diario_scavo_SAS1")
        self.assertIn((document, URIRef(CRM + "P70_documents"), URIRef("http://www.lynx.com/resource/site/2")), g)
        self.assertEqual(g.value(URIRef(US + "1041"), URIRef("http://www.researchspace.org/ontology/PX_has_main_representation")), image)


class RunTest(unittest.TestCase):
    def test_images_and_documents(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Documentazione"
            (root / "SAS 1" / "Foto UUSS" / "1041").mkdir(parents=True)
            Image.new("RGB", (3000, 1500), "red").save(root / "SAS 1" / "Foto UUSS" / "1041" / "DSC_0001.JPG")
            (root / "SAS 1" / "Foto UUSS" / "1041" / "DSC_0001.NEF").write_bytes(b"raw")
            (root / "SAS 1" / "Scheda_US_1041.pdf").write_bytes(b"%PDF")
            project = SimpleNamespace(output_dir=Path(tmp) / "out", expand=lambda v: v)
            self.assertEqual(run(project, [root], None, "site/2", "", 1000), 0)
            out = project.output_dir / "documentation" / "latest"
            with Image.open(out / "immagini" / "SAS_1_Foto_UUSS_1041_DSC_0001.jpg") as image:
                self.assertEqual(image.size, (1000, 500))
            self.assertTrue((out / "documenti" / "SAS_1_Scheda_US_1041.pdf").is_file())
            self.assertTrue((out / "documentazione.rdf").is_file())
            self.assertIn("non pubblicato", (out / "manifest.csv").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
