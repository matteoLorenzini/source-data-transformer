"""Tests for the lynx configuration and pipeline. Run from the repository root:
python -m unittest discover -s tests
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

from lynx.pipeline import run as pipeline
from lynx.cli import main as lynx_main
from lynx.pipeline.run import DatasetRun, Options, StepError, check_registries, run_datasets
from lynx.pipeline.project import ConfigError, load_dataset, load_project

HAS_RDFLIB = __import__("importlib").util.find_spec("rdflib") is not None

SHEET = """<scheda>
  <row index="2"><Unique_ID>1000</Unique_ID><Name_Surname>Bernard Andreae</Name_Surname>
    <Birth_place>Graz</Birth_place></row>
</scheda>"""
TEXT_PERSONS = """<persons>
  <person id="bernard-andreae" subject="true"><name>Bernard Andreae</name></person>
  <person id="friedrich-matz"><name>Friedrich Matz</name></person>
</persons>"""
TIMELINE = """<persons><person><unique_id>1000</unique_id><timeline><entry id="e1" category="event">
  <label>Graduation</label><participant id="friedrich-matz" role="teacher">Friedrich Matz</participant>
  <place id="marburg">Marburg</place><place id="baiae">Baiae</place>
</entry></timeline></person></persons>"""


class Workspace:
    """A temporary project: data folder, lynx.yaml and one dataset file."""

    def __init__(self, directory: Path, dataset: str, registries: str = "${data}/registries"):
        self.root = directory
        self.data = directory / "data"
        self.data.mkdir()
        (self.data / "Person.xml").write_text(SHEET, encoding="utf-8")
        (self.data / "persons.xml").write_text(TEXT_PERSONS, encoding="utf-8")
        (self.data / "timeline.xml").write_text(TIMELINE, encoding="utf-8")
        self.project_file = directory / "lynx.yaml"
        self.project_file.write_text(
            f"paths:\n  data: {self.data}\noutput_dir: {directory / 'out'}\nregistries: {registries}\n"
            "datasets: [people]\n", encoding="utf-8")
        self.dataset_file = directory / "people.yaml"
        self.dataset_file.write_text(dataset, encoding="utf-8")

    def project(self):
        return load_project(self.project_file)


PEOPLE = """description: test persons
xml_sources:
  - ${data}/Person.xml
entities:
  fields: [Biography]
  json: ${data}/none.json
  timeline: ${data}/timeline.xml
persons:
  lists:
    - ${data}/persons.xml
mappings:
  e21_persons.yaml: persons
  e21_timeline.yaml: timeline
"""


class ConfigTests(unittest.TestCase):
    def test_custom_dataset_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            datasets = root / "datasets"
            datasets.mkdir()
            (datasets / "artifacts.yaml").write_text(
                'sources: ["${data}/catalog.csv"]\nmappings: {e18.yaml: main}\n', encoding="utf-8")
            config = root / "local.yaml"
            config.write_text(
                f"paths:\n  data: {root}\ndatasets_dir: datasets\ndatasets: [artifacts]\n",
                encoding="utf-8",
            )
            with mock.patch("lynx.pipeline.project.ROOT", root):
                project = load_project(config)
            dataset = load_dataset(project, "artifacts")
            self.assertEqual(datasets / "artifacts.yaml", dataset.file)
            self.assertEqual([str(root / "catalog.csv")], dataset.sources)
            with self.assertRaisesRegex(ConfigError, "Unknown dataset"):
                load_dataset(project, "person")

    def test_missing_custom_dataset_directory_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "local.yaml"
            config.write_text(f"datasets_dir: {directory}/missing\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "dataset.*directory"):
                load_project(config)

    def test_variables_and_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), PEOPLE)
            project = workspace.project()
            self.assertEqual(workspace.root / "out", project.output_dir)
            self.assertEqual(workspace.data / "registries", project.registries)
            dataset = load_dataset(project, str(workspace.dataset_file))
            self.assertEqual([str(workspace.data / "Person.xml")], dataset.xml_sources)
            self.assertEqual([("e21_persons.yaml", "persons"), ("e21_timeline.yaml", "timeline")], dataset.mappings)
            self.assertEqual([workspace.data / "persons.xml"], dataset.persons.lists)
            self.assertEqual("xml", dataset.format)

    def test_config_errors_are_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            for text, message in (
                ("sourcess: []\n", "unknown key"),
                ("sources:\n  - ${nowhere}/a.csv\n", "Unknown variable"),
                ("sources: [${data}/a.csv]\n", "must be quoted"),
                ("mappings: {missing.yaml: main}\n", "mapping not found"),
                ("mappings: {e18.yaml: rows}\n", "input of e18.yaml"),
                ("persons: {enrich: [viaf]}\n", "gnd and wikidata"),
                ("format: rdfa\n", "format must be"),
            ):
                workspace = Workspace(Path(tempfile.mkdtemp(dir=directory)), text)
                with self.assertRaises(ConfigError) as caught:
                    load_dataset(workspace.project(), str(workspace.dataset_file))
                self.assertIn(message, str(caught.exception))

    def test_shipped_configuration_loads(self):
        project = load_project()
        for name in project.datasets:
            load_dataset(project, name)
        self.assertEqual(["places", "person", "artwork", "artifacts", "stratigraphic_unit", "archival_unit"],
                         project.datasets)


class RegistryTests(unittest.TestCase):
    def test_refuses_to_run_with_registries_left_behind(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), PEOPLE)
            legacy = Path(directory) / "legacy"
            legacy.mkdir()
            (legacy / "person_ids.yaml").write_text("friedrich-matz: 'abc'\n", encoding="utf-8")
            with mock.patch.object(pipeline, "LEGACY_REGISTRIES_DIR", legacy):
                with self.assertRaises(StepError) as caught:
                    check_registries(workspace.project(), {"person_ids"})
                self.assertIn("lynx registries --move", str(caught.exception))
                registries = workspace.data / "registries"
                registries.mkdir()
                (registries / "person_ids.yaml").write_text("friedrich-matz: 'abc'\n", encoding="utf-8")
                check_registries(workspace.project(), {"person_ids"})       # now fine


class PipelineTests(unittest.TestCase):
    def setUp(self):
        # No legacy registries in script/config for these temporary projects.
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        patcher = mock.patch.object(pipeline, "LEGACY_REGISTRIES_DIR", Path(empty.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_people(self, workspace, **options):
        project = workspace.project()
        dataset = load_dataset(project, str(workspace.dataset_file))
        run = DatasetRun(project, dataset, Options(**options))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            ran = run.run()
        return run, ran, out.getvalue()

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), PEOPLE)
            run, ran, out = self.run_people(workspace, dry_run=True)
            self.assertTrue(ran)
            self.assertFalse((workspace.root / "out").exists())
            for stage in ("1 sources", "2 persons", "3 rdf", "dry run"):
                self.assertIn(stage, out)

    def test_no_sources_is_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), "mappings: {e18.yaml: main}\n")
            _, ran, out = self.run_people(workspace)
            self.assertFalse(ran)
            self.assertIn("skipped", out)

    @unittest.skipUnless(HAS_RDFLIB, "rdflib not installed")
    def test_full_run_layout_ids_and_report(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), PEOPLE)
            run, ran, _ = self.run_people(workspace)
            root = run.run_dir
            for path in ("2_persons/Person/timeline_reconciled.xml", "2_persons/Person/persons_merged.xml",
                         "3_rdf/Person/e21_persons.rdf", "3_rdf/Person/e21_timeline.rdf", "report.md"):
                self.assertTrue((root / path).is_file(), path)
            self.assertEqual(root.name, (workspace.root / "out" / "people" / "latest").resolve().name)
            ids = (workspace.data / "registries" / "person_ids.yaml").read_text(encoding="utf-8")
            self.assertIn("friedrich-matz:", ids)
            matz_id = ids.split("friedrich-matz: '")[1].split("'")[0]
            self.assertIn(f'uri="{matz_id}"', (root / "2_persons/Person/persons_merged.xml").read_text(encoding="utf-8"))
            self.assertIn(f'unique_id="{matz_id}"', (root / "2_persons/Person/timeline_reconciled.xml").read_text(encoding="utf-8"))
            report = (root / "report.md").read_text(encoding="utf-8")
            self.assertIn("e21_persons.rdf", report)
            self.assertIn("Persons [Person]", report)

    def test_text_lists_and_list_globs(self):
        dataset = """xml_sources: ["${data}/Person.xml"]
entities:
  fields: [Biography]
  json: ${data}/none.json
  timeline: ${data}/timeline.xml
persons:
  lists:
    - ${output_dir}/artwork/latest/1_xml/*/person.xml
"""
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), dataset)
            authors = workspace.root / "out" / "artwork" / "latest" / "1_xml" / "artwork"
            authors.mkdir(parents=True)
            (authors / "person.xml").write_text(
                "<persons><row><Author>Giovanni Fattori</Author></row></persons>", encoding="utf-8")
            run, ran, out = self.run_people(workspace)
            persons_dir = run.run_dir / "2_persons" / "Person"
            self.assertIn("friedrich-matz", (persons_dir / "persons.xml").read_text(encoding="utf-8"))
            merged = (persons_dir / "persons_merged.xml").read_text(encoding="utf-8")
            self.assertIn("Friedrich Matz", merged)
            self.assertIn("Giovanni Fattori", merged)

    def test_timeline_places_take_the_uris_of_the_places_run(self):
        dataset = """xml_sources: ["${data}/Person.xml"]
entities:
  fields: [Biography]
  json: ${data}/none.json
  timeline: ${data}/timeline.xml
  place_uris: ${output_dir}/places/latest/4_places/*/place_uris.yaml
"""
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), dataset)
            with self.assertRaises(StepError) as raised:
                self.run_people(workspace)
            self.assertIn("run  lynx run places  first", str(raised.exception))

            uris = workspace.root / "out" / "places" / "latest" / "4_places" / "places_and_sites"
            uris.mkdir(parents=True)
            (uris / "place_uris.yaml").write_text("marburg: http://www.lynx.com/resource/place/5\n", encoding="utf-8")
            run, ran, out = self.run_people(workspace)
            timeline = (run.run_dir / "2_persons" / "Person" / "timeline_reconciled.xml").read_text(encoding="utf-8")
            self.assertIn('<place id="marburg" uri="http://www.lynx.com/resource/place/5">', timeline)
            self.assertIn('<place id="baiae">', timeline)
            self.assertIn("not in the latest places run (baiae)", out)

    def test_birth_places_take_the_uris_of_the_places_run(self):
        dataset = """xml_sources: ["${data}/Person.xml"]
entities:
  fields: [Biography]
  json: ${data}/none.json
  timeline: ${data}/timeline.xml
  place_uris: ${output_dir}/places/latest/4_places/*/place_uris.yaml
persons:
  lists: []
"""
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), dataset)
            uris = workspace.root / "out" / "places" / "latest" / "4_places" / "places_and_sites"
            uris.mkdir(parents=True)
            (uris / "place_uris.yaml").write_text("graz: http://www.lynx.com/resource/place/3\n", encoding="utf-8")
            run, ran, out = self.run_people(workspace)
            persons = (run.run_dir / "2_persons" / "Person" / "persons_merged.xml").read_text(encoding="utf-8")
            self.assertIn('uri="http://www.lynx.com/resource/place/3">Graz</birth_place>', persons)
            report = (run.run_dir / "report.md").read_text(encoding="utf-8")
            self.assertIn("1 birth / death places with their E53 URI", report)

    def test_authors_of_another_dataset_share_the_person_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            works = root / "works"
            works.mkdir()
            (works / "Foglio1.xml").write_text(
                "<scheda><row><N._inv>a1</N._inv><Autore>Giovanni Fattori</Autore></row>"
                "<row><N._inv>a2</N._inv><Autore>Anonimo</Autore></row></scheda>", encoding="utf-8")
            (works / "person.xml").write_text(
                "<persons><row><Author>Giovanni Fattori</Author><Birth_date>1825</Birth_date></row></persons>",
                encoding="utf-8")
            artwork = root / "artwork.yaml"
            artwork.write_text(f"""xml_sources: [{works / 'Foglio1.xml'}]
person_links:
  file: ${{output_dir}}/people/latest/2_persons/*/person_uris.yaml
  elements: [Autore]
""", encoding="utf-8")
            workspace = Workspace(root, f"""xml_sources: ["${{data}}/Person.xml"]
persons:
  lists:
    - dataset: {artwork}
      file: person.xml
""")
            project = workspace.project()
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(StepError) as raised:      # no person run yet
                    DatasetRun(project, load_dataset(project, str(artwork)), Options()).run()
            self.assertIn("run  lynx run people  first", str(raised.exception))

            people, _, _ = self.run_people(workspace)
            persons_dir = people.run_dir / "2_persons" / "Person"
            self.assertIn("Giovanni Fattori", (persons_dir / "persons_merged.xml").read_text(encoding="utf-8"))
            uris = (persons_dir / "person_uris.yaml").read_text(encoding="utf-8")
            self.assertIn("giovanni-fattori:", uris)

            run = DatasetRun(project, load_dataset(project, str(artwork)), Options())
            with contextlib.redirect_stdout(io.StringIO()) as out:
                run.run()
            linked = (run.run_dir / "2_prepared" / "Foglio1" / "Foglio1.xml").read_text(encoding="utf-8")
            unique_id = next(line.split("'")[1] for line in uris.splitlines() if line.startswith("giovanni-fattori:"))
            self.assertIn(f'<Autore unique_id="{unique_id}">Giovanni Fattori</Autore>', linked)
            self.assertIn("<Autore>Anonimo</Autore>", linked)
            self.assertIn("names not among the persons", out.getvalue())
            self.assertNotIn("unique_id", (works / "Foglio1.xml").read_text(encoding="utf-8"))

    def test_missing_person_list_stops_the_run(self):
        dataset = """xml_sources: ["${data}/Person.xml"]
persons:
  lists:
    - ${output_dir}/artwork/latest/1_xml/*/person.xml
"""
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), dataset)
            with self.assertRaises(StepError) as raised:
                self.run_people(workspace)
            self.assertIn("run  lynx run artwork  first", str(raised.exception))
            self.assertFalse(list((workspace.root / "out" / "people").glob("*/3_rdf")))

    def test_missing_source_stops_with_message(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Workspace(Path(directory), 'sources: ["${data}/missing.csv"]\nmappings: {e18.yaml: main}\n')
            project = workspace.project()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = run_datasets(project, [str(workspace.dataset_file)], Options())
            self.assertEqual(1, status)
            self.assertIn("Source not found", out.getvalue())


class CliTests(unittest.TestCase):
    def test_local_configuration_lists_and_runs_multiple_datasets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            datasets = root / "datasets"
            datasets.mkdir()
            source = root / "source.csv"
            source.write_text("Unique_ID\n1\n", encoding="utf-8")
            for name in ("first", "second", "extra"):
                (datasets / f"{name}.yaml").write_text(
                    f'sources: ["{source}"]\nmappings: {{e18.yaml: main}}\n', encoding="utf-8")
            config = root / "local.yaml"
            config.write_text(
                f"datasets_dir: {datasets}\noutput_dir: {root / 'out'}\ndatasets: [first, second]\n",
                encoding="utf-8",
            )
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = lynx_main(["--config", str(config), "list"])
            self.assertEqual(0, status)
            self.assertIn("extra", out.getvalue())
            self.assertNotIn("archival_unit", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = lynx_main(["--config", str(config), "run", "--all", "--dry-run"])
            self.assertEqual(0, status)
            self.assertIn("first: dry run", out.getvalue())
            self.assertIn("second: dry run", out.getvalue())
            self.assertNotIn("extra: dry run", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                status = lynx_main(["--config", str(config), "run", "--all"])
            self.assertEqual(0, status)
            for name in ("first", "second"):
                self.assertTrue((root / "out" / name / "latest" / "3_rdf" / "source" / "e18.rdf").is_file())

    def test_stratigraphic_unit_dataset_runs_its_mappings(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "stratigraphy.csv"
            source.write_text("Unique_ID,US_ID\n1,US_1\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = lynx_main(["run", "stratigraphic_unit", "--source", str(source), "--dry-run"])
            self.assertEqual(0, status)
            self.assertIn("stratigraphic_unit: dry run", out.getvalue())
            self.assertIn("map a8_a2.yaml", out.getvalue())
            self.assertIn("map a8_a2_relations.yaml", out.getvalue())

    def test_archival_unit_dataset_runs_its_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "archive.xlsx"
            source.touch()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = lynx_main(["run", "archival_unit", "--source", str(source), "--dry-run"])
            self.assertEqual(0, status)
            self.assertIn("archival_unit: dry run", out.getvalue())
            self.assertIn("map e78_archival_unit.yaml", out.getvalue())

    def test_artifacts_dataset_runs_its_catalog_mappings(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "catalog.csv"
            source.write_text("Unique_ID,Project_ID\n1,SPE_1\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                status = lynx_main(["run", "artifacts", "--source", str(source), "--dry-run"])
            self.assertEqual(0, status)
            self.assertIn("artifacts: dry run", out.getvalue())
            self.assertIn("map e18.yaml", out.getvalue())
            self.assertIn("map e18_relations.yaml", out.getvalue())

    def test_list_and_help(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, lynx_main(["list"]))
        self.assertIn("person", out.getvalue())
        self.assertIn("e21_persons.yaml (persons)", out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, lynx_main([]))
        self.assertIn("lynx run person", out.getvalue())

    def test_single_steps_keep_their_options(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
            lynx_main(["persons", "merge", "--help"])
        self.assertIn("--sheet", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, lynx_main(["persons", "nothing"]))

    def test_run_option_errors(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(2, lynx_main(["run", "--all", "person"]))
            self.assertEqual(2, lynx_main(["run", "person", "places", "--source", "x.csv"]))
            self.assertEqual(2, lynx_main(["run", "person", "--extract", "--from-xml"]))
        self.assertIn("one dataset", err.getvalue())


if __name__ == "__main__":
    unittest.main()
