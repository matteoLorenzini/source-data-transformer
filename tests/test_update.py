"""lynx aggiorna / stato / pubblica: what changed, what follows from it, what to load."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from lynx.pipeline.project import load_project
from lynx.publish import clear_query, collect
from lynx.update import State, fingerprint, plan


class FingerprintTest(unittest.TestCase):
    def test_upstream_changes_the_fingerprint(self):
        files = {"a.csv": "1", "b.yaml": "2"}
        self.assertEqual(fingerprint(files, ["p"]), fingerprint(dict(reversed(files.items())), ["p"]))
        self.assertNotEqual(fingerprint(files, ["p"]), fingerprint(files, ["q"]))
        self.assertNotEqual(fingerprint(files, []), fingerprint({"a.csv": "1", "b.yaml": "3"}, []))


class PlanTest(unittest.TestCase):
    def test_changed_sources_and_upstream(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = load_project(output_dir=tmp)
            state = State(project)
            first = {s["name"]: s for s in plan(project, project.datasets, state)}
            ran = [n for n, s in first.items() if not s["skip"]]
            self.assertTrue(ran)
            self.assertTrue(all(first[n]["reasons"] == ["mai eseguito"] for n in ran if "sempre" not in str(first[n]["reasons"])))
            for name in ran:
                step = first[name]
                state.set(name, fingerprint=step["fingerprint"], files=step["files"], upstream=step["upstream"])
            state.save()

            again = {s["name"]: s for s in plan(project, project.datasets, State(project))}
            self.assertEqual([n for n in ran if again[n]["reasons"]], [])

            # a source of a dataset changed since its run
            name = next(n for n in ran if first[n]["files"])
            source = next(iter(first[name]["files"]))
            state.data["datasets"][name]["files"][source] = "old"
            state.data["datasets"][name]["fingerprint"] = "old"
            changed = {s["name"]: s for s in plan(project, [name], state)}[name]
            self.assertIn(f"cambiati: {Path(source).name}", changed["reasons"][0])

            # what a dataset uses was updated after it: person uses the places of the places run
            if "person" in ran and "places" in first["person"]["upstream"]:
                state.data["datasets"]["person"]["upstream"]["places"] = "old"
                state.data["datasets"]["person"]["fingerprint"] = "old"
                person = {s["name"]: s for s in plan(project, ["person"], state)}["person"]
                self.assertIn("aggiornati prima: places", "; ".join(person["reasons"]))


class PublishTest(unittest.TestCase):
    def test_clear_query_matches_the_upload_graphs(self):
        query = clear_query(["a8_a2_SAS1.rdf", "matrix.rdf"])
        pattern = re.search(r'REGEX\(STR\(\?g\), "(.*)"\)', query).group(1).replace("\\\\", "\\")
        self.assertTrue(re.match(pattern, "file://a8_a2_SAS1.rdf-14-12-2026-09-44-19"))
        self.assertTrue(re.match(pattern, "file://matrix.rdf-14-12-2026-09-46-27"))
        self.assertFalse(re.match(pattern, "file://a8_a2_SAS10.rdf-14-12-2026-09-44-19"))
        self.assertFalse(re.match(pattern, "file://e18_immagini.rdf-03-12-2026-03-16-36"))
        self.assertIn("DROP SILENT GRAPH <http://www.lynx.com/graph/matrix>", query)

    def test_collect_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for dataset, unit, file in (("a", "x", "e18.rdf"), ("b", "y", "e18.rdf"), ("b", "y", "e21.rdf")):
                folder = out / dataset / "run1" / "3_rdf" / unit
                folder.mkdir(parents=True, exist_ok=True)
                (folder / file).write_text("<rdf/>")
                (out / dataset / "latest.txt").write_text("run1")
            (out / "matrix" / "run1").mkdir(parents=True)
            (out / "matrix" / "run1" / "matrix.rdf").write_text("<rdf/>")
            (out / "matrix" / "latest.txt").write_text("run1")
            project = SimpleNamespace(output_dir=out, datasets=["a", "b"])
            names = [name for _, _, name in collect(project)]
            self.assertEqual(names, ["e18.rdf", "b_y_e18.rdf", "e21.rdf", "matrix.rdf"])


if __name__ == "__main__":
    unittest.main()
