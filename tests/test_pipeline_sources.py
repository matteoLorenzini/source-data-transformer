import csv
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from openpyxl import Workbook
from rdflib import Graph, RDF, URIRef

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

ROOT = Path(__file__).resolve().parents[1]
LYNX = [sys.executable, "-m", "lynx"]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")}


class PipelineSourceTests(unittest.TestCase):
    def test_csv_and_excel_are_exported_before_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            csv_path = root / "people.csv"
            with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["Unique_ID", "Name_Surname", "Biography"])
                writer.writerow(["P1", "Ada Lovelace", "First line,\nsecond line"])

            workbook_path = root / "people.xlsx"
            workbook = Workbook()
            workbook.active.title = "People"
            workbook.active.append(["Unique_ID", "Name_Surname", "Biography"])
            workbook.active.append(["P2", "Grace Hopper", "An account"])
            workbook.save(workbook_path)
            workbook.close()

            dataset = root / "people.yaml"
            dataset.write_text(
                f"stylesheet: {ROOT / 'xslt/person.xsl'}\n"
                "mappings:\n  e21.yaml: main\nformat: xml\n",
                encoding="utf-8",
            )
            for source, sheet, person_id in (
                (csv_path, "people", "P1"),
                (workbook_path, "People", "P2"),
            ):
                with self.subTest(source=source.name):
                    out = root / f"out-{source.suffix[1:]}"
                    subprocess.run(
                        [*LYNX, "run", str(dataset),
                         "--source", str(source), "--output-dir", str(out)],
                        check=True, capture_output=True, text=True, env=ENV,
                    )
                    run_dir = out / "people" / "latest"
                    main_xml = run_dir / "1_xml" / "people" / f"{sheet}.xml"
                    document = ElementTree.parse(main_xml)
                    self.assertEqual(person_id, document.findtext("row/Unique_ID"))
                    if source == csv_path:
                        self.assertEqual("First line,\nsecond line", document.findtext("row/Biography"))
                    graph = Graph().parse(run_dir / "3_rdf" / sheet / "e21.rdf")
                    self.assertIn(
                        (URIRef(f"http://www.lynx.com/resource/person/{person_id}"),
                         RDF.type, URIRef("http://www.cidoc-crm.org/cidoc-crm/E21_Person")),
                        graph,
                    )
                    self.assertTrue((run_dir / "report.md").is_file())

    def test_csv_input_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "export" / "people.csv"
            source.parent.mkdir()
            source.write_text("Unique_ID,Name_Surname\nP1,Ada Lovelace\n", encoding="utf-8")
            result = subprocess.run(
                [*LYNX, "export",
                 "--file", str(source), "--output-dir", str(root), "--base-name", "export"],
                capture_output=True, text=True, env=ENV,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("would overwrite the input", result.stderr)
            self.assertEqual("Unique_ID,Name_Surname\nP1,Ada Lovelace\n", source.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
