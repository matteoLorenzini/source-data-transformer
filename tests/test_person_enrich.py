"""Tests for person enrichment with fake GND / Wikidata answers (no network).

Run from the repository root: python -m unittest discover -s tests
"""

import io
import json
import sys
import urllib.error
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from xml.etree.ElementTree import fromstring, tostring

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))   # lynx without installation

from lynx.persons.enrich import (
    AuthorityRegistry,
    Enricher,
    Gnd,
    Http,
    Wikidata,
    choose,
    enrich_file,
    parse_gnd,
    wikidata_time,
)

# Fictitious records in the shape of the real APIs.
GND_MATZ = {
    "gndIdentifier": "T-100", "id": "https://d-nb.info/gnd/T-100",
    "type": ["DifferentiatedPerson", "Person", "AuthorityResource"],
    "preferredName": "Matz, Friedrich", "variantName": ["Matz, F."],
    "dateOfBirth": ["1890-08-15"], "dateOfDeath": ["1974-08-03"],
    "placeOfBirth": [{"id": "https://d-nb.info/gnd/T-LUEBECK", "label": "Lübeck"}],
    "placeOfDeath": [{"id": "https://d-nb.info/gnd/T-MARBURG", "label": "Marburg"}],
    "professionOrOccupation": [{"id": "https://d-nb.info/gnd/T-ARCH", "label": "Klassischer Archäologe"}],
    "sameAs": [{"id": "http://www.wikidata.org/entity/Q900"}],
}
GND_HOMONYM = {
    "gndIdentifier": "T-101", "type": ["DifferentiatedPerson", "Person"], "preferredName": "Matz, Friedrich",
    "dateOfBirth": ["1950"], "sameAs": [],
}
GND_UNDIFFERENTIATED = {"gndIdentifier": "T-102", "type": ["UndifferentiatedPerson", "Person"], "preferredName": "Matz, Friedrich"}


def wd_time(value, precision=11):
    return {"mainsnak": {"snaktype": "value", "datavalue": {"value": {"time": value, "precision": precision}}}, "rank": "normal"}


def wd_item(qid):
    return {"mainsnak": {"snaktype": "value", "datavalue": {"value": {"id": qid}}}, "rank": "normal"}


WD_MATZ = {
    "id": "Q900",
    "labels": {"it": {"value": "Friedrich Matz"}, "de": {"value": "Friedrich Matz"}},
    "aliases": {"de": [{"value": "Friedrich Matz der Jüngere"}]},
    "descriptions": {"it": {"value": "archeologo tedesco"}},
    "claims": {
        "P31": [wd_item("Q5")],
        "P569": [wd_time("+1890-08-15T00:00:00Z")],
        "P570": [wd_time("+1974-08-03T00:00:00Z")],
        "P19": [wd_item("Q2090")], "P20": [wd_item("Q3869")],
        "P106": [wd_item("Q3621491")],
        "P227": [{"mainsnak": {"snaktype": "value", "datavalue": {"value": "T-100"}}, "rank": "normal"}],
    },
}
WD_SARTORIO = {
    "id": "Q700", "labels": {"it": {"value": "Giulio Aristide Sartorio"}}, "descriptions": {},
    "claims": {"P31": [wd_item("Q5")], "P569": [wd_time("+1860-00-00T00:00:00Z", 9)],
               "P570": [wd_time("+1932-00-00T00:00:00Z", 9)], "P20": [wd_item("Q220")], "P106": [wd_item("Q1028181")]},
}
WD_LABELS = {
    "Q2090": {"it": {"value": "Lubecca"}, "en": {"value": "Lübeck"}},  # P227 below
    "Q3869": {"it": {"value": "Marburgo"}, "en": {"value": "Marburg"}},
    "Q220": {"it": {"value": "Roma"}, "en": {"value": "Rome"}},
    "Q3621491": {"it": {"value": "archeologo"}, "en": {"value": "archaeologist"}},
    "Q1028181": {"it": {"value": "pittore"}, "en": {"value": "painter"}},
}


class FakeApis:
    """opener for Http: answers from the dictionaries above and records the URLs."""

    def __init__(self, gnd_members=None, wikidata_hits=None):
        self.urls = []
        self.wikidata_hits = wikidata_hits if wikidata_hits is not None else {
            "Giulio Aristide Sartorio": ["Q700"], "Friedrich Matz": ["Q900"]}
        self.gnd_members = gnd_members if gnd_members is not None else {"Friedrich Matz": [GND_MATZ, GND_HOMONYM, GND_UNDIFFERENTIATED]}

    def __call__(self, url):
        self.urls.append(url)
        parsed = urllib.parse.urlparse(url)
        query = dict(urllib.parse.parse_qsl(parsed.query))
        if parsed.netloc == "lobid.org" and parsed.path == "/gnd/search":
            return {"member": self.gnd_members.get(query["q"].strip('"'), [])}
        if parsed.netloc == "lobid.org":
            identifier = parsed.path.rsplit("/", 1)[-1].removesuffix(".json")
            return next(r for r in (GND_MATZ, GND_HOMONYM) if r["gndIdentifier"] == identifier)
        if query.get("action") == "wbsearchentities":
            hits = self.wikidata_hits.get(query["search"], [])
            return {"search": [{"id": qid} for qid in hits]}
        if query.get("action") == "wbgetentities":
            entities = {}
            for qid in query["ids"].split("|"):
                if query["props"].startswith("labels|claims"):
                    claims = {"P227": [{"mainsnak": {"snaktype": "value", "datavalue": {"value": "T-LUEBECK"}},
                                        "rank": "normal"}]} if qid == "Q2090" else {}
                    entities[qid] = {"labels": WD_LABELS.get(qid, {}), "claims": claims}
                else:
                    entities[qid] = {"Q900": WD_MATZ, "Q700": WD_SARTORIO}[qid]
            return {"entities": entities}
        raise AssertionError(url)


PERSONS = """<persons>
  <person uri="e2dd" match="text">
    <unique_id assigned="true">e2dd</unique_id>
    <name>Friedrich Matz</name>
    <source type="text" file="persons.xml" ref="friedrich-matz"/>
  </person>
  <person uri="fdb5" match="artwork">
    <unique_id assigned="true">fdb5</unique_id>
    <name>Giulio Aristide Sartorio</name>
    <birth_place source="artwork">Roma</birth_place>
    <birth_date source="artwork">1860</birth_date>
    <death_place source="artwork"/>
    <death_date source="artwork">1932</death_date>
  </person>
  <person uri="1000" match="sheet">
    <unique_id>1000</unique_id>
    <name>Nobody Known</name>
  </person>
</persons>"""


def enricher(registry=None, apis=None):
    http = Http(opener=apis or FakeApis(), pause=0, sleep=lambda seconds: None)
    return Enricher({"gnd": Gnd(http), "wikidata": Wikidata(http, ["it", "en", "de"])}, registry or AuthorityRegistry(None))


class ParsingTests(unittest.TestCase):
    def test_wikidata_time_precision(self):
        self.assertEqual("1930-07-27", wikidata_time({"time": "+1930-07-27T00:00:00Z", "precision": 11}))
        self.assertEqual("1930-07", wikidata_time({"time": "+1930-07-00T00:00:00Z", "precision": 10}))
        self.assertEqual("1860", wikidata_time({"time": "+1860-00-00T00:00:00Z", "precision": 9}))
        self.assertEqual("", wikidata_time({"time": "+1800-00-00T00:00:00Z", "precision": 7}))

    def test_parse_gnd(self):
        record = parse_gnd(GND_MATZ)
        self.assertEqual(("T-100", "Lübeck", "T-LUEBECK", "Q900"),
                         (record.id, record.birth_place.label, record.birth_place.gnd, record.links["wikidata"]))
        self.assertFalse(parse_gnd(GND_UNDIFFERENTIATED).is_person)

    def test_choose_uses_years_against_homonyms(self):
        records = [parse_gnd(GND_MATZ), parse_gnd(GND_HOMONYM)]
        chosen, candidates = choose(records, "Friedrich Matz", None, None)
        self.assertIsNone(chosen)
        self.assertEqual(2, len(candidates))
        chosen, _ = choose(records, "Friedrich Matz", 1890, None)
        self.assertEqual("T-100", chosen.id)


class EnrichTests(unittest.TestCase):
    def run_enrich(self, registry=None, apis=None):
        root = fromstring(PERSONS)
        engine = enricher(registry, apis)
        result = engine.enrich(root)
        return root, result, engine

    def test_homonyms_are_not_linked_without_years(self):
        root, result, _ = self.run_enrich(apis=FakeApis(wikidata_hits={}))
        matz = root.find("person[@uri='e2dd']")
        self.assertIsNone(matz.find("authority[@type='gnd']"))
        self.assertTrue(any(c["candidate_id"] == "T-101" for c in result.candidates))

    def test_gnd_homonyms_resolved_through_wikidata(self):
        root, _, _ = self.run_enrich()
        matz = root.find("person[@uri='e2dd']")
        self.assertEqual({"gnd": "T-100", "wikidata": "Q900"}, {a.get("type"): a.get("id") for a in matz.findall("authority")})

    def test_registry_id_fills_data_and_follows_same_as(self):
        registry = AuthorityRegistry(None)
        registry.entries["e2dd"] = {"gnd": "T-100"}
        root, result, _ = self.run_enrich(registry)
        matz = root.find("person[@uri='e2dd']")
        self.assertEqual({"gnd": "T-100", "wikidata": "Q900"}, {a.get("type"): a.get("id") for a in matz.findall("authority")})
        self.assertEqual(("Lubecca", "wikidata", "Q2090", "T-LUEBECK"),
                         (matz.findtext("birth_place"), matz.find("birth_place").get("source"),
                          matz.find("birth_place").get("wikidata"), matz.find("birth_place").get("gnd")))
        self.assertEqual("1890-08-15", matz.findtext("birth_date"))
        self.assertEqual(["archaeologist"], [o.get("label") for o in matz.findall("occupation")])
        self.assertIn("Friedrich Matz der Jüngere", [v.text for v in matz.findall("name_variant")])
        self.assertEqual("Q900", registry.entries["e2dd"]["wikidata"])

    def test_fills_only_empty_fields_and_reports_conflicts(self):
        root, result, _ = self.run_enrich()
        sartorio = root.find("person[@uri='fdb5']")
        self.assertEqual("Q700", sartorio.find("authority[@type='wikidata']").get("id"))
        self.assertEqual(("Roma", "artwork"), (sartorio.findtext("birth_place"), sartorio.find("birth_place").get("source")))
        self.assertEqual(("Roma", "wikidata", "Q220"),
                         (sartorio.findtext("death_place"), sartorio.find("death_place").get("source"),
                          sartorio.find("death_place").get("wikidata")))
        self.assertEqual(1, len(sartorio.findall("death_place")))
        self.assertEqual("1932", sartorio.findtext("death_date"))
        self.assertEqual([], [c for c in result.conflicts if c["uri"] == "fdb5"])
        self.assertEqual(["unique_id", "name", "birth_place", "birth_date", "death_place", "death_date",
                          "occupation", "authority", "source"], list(dict.fromkeys(c.tag for c in sartorio)))

    def test_none_in_registry_skips_person(self):
        registry = AuthorityRegistry(None)
        registry.entries["fdb5"] = None
        apis = FakeApis()
        root, _, _ = self.run_enrich(registry, apis)
        self.assertIsNone(root.find("person[@uri='fdb5']/authority"))
        self.assertFalse(any("Sartorio" in urllib.parse.unquote_plus(url) for url in apis.urls))

    def test_confirmed_candidate_and_blocked_source(self):
        registry = AuthorityRegistry(None)
        registry.entries["e2dd"] = {"gnd": "T-100", "wikidata": "none"}
        apis = FakeApis()
        root, _, _ = self.run_enrich(registry, apis)
        matz = root.find("person[@uri='e2dd']")
        self.assertEqual({"gnd": "T-100"}, {a.get("type"): a.get("id") for a in matz.findall("authority")})
        self.assertEqual("Lübeck", matz.findtext("birth_place"))
        self.assertFalse(any("Q900" in url or "Friedrich" in urllib.parse.unquote_plus(url) for url in apis.urls
                             if "wikidata" in url))

    def test_registry_file_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "a.yaml"
            path.write_text("'e2dd': {gnd: 'T-100', wikidata: none}\n'fdb5': none\n", encoding="utf-8")
            registry = AuthorityRegistry(path)
            self.assertEqual({"gnd": "T-100", "wikidata": "none"}, registry.get("e2dd"))
            self.assertIsNone(registry.get("fdb5"))
            registry.add("x", "gnd", "T-9")
            registry.save()
            again = AuthorityRegistry(path)
            self.assertEqual(({"gnd": "T-100", "wikidata": "none"}, None, {"gnd": "T-9"}),
                             (again.get("e2dd"), again.get("fdb5"), again.get("x")))

    def test_conflict_when_years_differ(self):
        root = fromstring('<persons><person uri="x"><unique_id>x</unique_id><name>Giulio Aristide Sartorio</name>'
                          '<death_date source="sheet">1933</death_date></person></persons>')
        result = enricher().enrich(root)
        self.assertEqual([("death_date", "1933", "1932")],
                         [(c["field"], c["kept_value"], c["other_value"]) for c in result.conflicts])
        self.assertEqual("1933", root.findtext("person/death_date"))


class HttpTests(unittest.TestCase):
    def test_429_waits_as_asked_and_retries(self):
        calls, waits = [], []

        def opener(url):
            calls.append(url)
            if len(calls) < 3:
                raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"Retry-After": "7"}, io.BytesIO())
            return {"ok": True}

        http = Http(opener=opener, pause=0, sleep=waits.append)
        self.assertEqual({"ok": True}, http.get("https://www.wikidata.org/w/api.php", {"a": "1"}))
        self.assertEqual(3, len(calls))
        self.assertEqual([7.0, 7.0], [w for w in waits if w > 0])
        self.assertEqual({"ok": True}, http.get("https://www.wikidata.org/w/api.php", {"a": "1"}))
        self.assertEqual(3, len(calls))         # cached

    def test_gives_up_and_does_not_cache_failures(self):
        def opener(url):
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO())

        waits = []
        http = Http(opener=opener, pause=0, sleep=waits.append)
        self.assertIsNone(http.get("https://www.wikidata.org/w/api.php", {"a": "1"}))
        self.assertEqual((1, {}), (http.failed, http.cache))
        self.assertEqual([5, 10, 20, 40, 80], [w for w in waits if w > 0])

    def test_user_agent_has_contact(self):
        self.assertIn("mailto:me@example.org", Http(contact="mailto:me@example.org").user_agent)
        self.assertIn("github.com", Http().user_agent)

    def test_pause_per_host(self):
        waits = []
        http = Http(opener=lambda url: {}, sleep=waits.append)
        http.get("https://www.wikidata.org/w/api.php", {"a": "1"})
        http.get("https://www.wikidata.org/w/api.php", {"a": "2"})
        self.assertTrue(waits and 0.9 < waits[-1] <= 1.0)


class FileTests(unittest.TestCase):
    def test_cache_registry_and_offline_rerun(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "persons.xml").write_text(PERSONS, encoding="utf-8")
            apis = FakeApis()
            http = Http(folder / "cache.json", opener=apis, pause=0, sleep=lambda seconds: None)
            result = enrich_file(folder / "persons.xml", folder / "out.xml", folder / "authorities.yaml",
                                 ["gnd", "wikidata"], ["it", "en", "de"], http=http,
                                 candidates_path=folder / "c.csv", conflicts_path=folder / "x.csv")
            self.assertEqual((2, 1), (result.accepted.get("wikidata"), result.accepted.get("gnd")))
            self.assertIn("'fdb5': {wikidata: 'Q700'}", (folder / "authorities.yaml").read_text(encoding="utf-8"))
            self.assertTrue(json.loads((folder / "cache.json").read_text(encoding="utf-8")))
            # second run, offline: same output from the cache and the registry
            offline = Http(folder / "cache.json", offline=True, opener=lambda url: self.fail(url))
            enrich_file(folder / "persons.xml", folder / "out2.xml", folder / "authorities.yaml",
                        ["gnd", "wikidata"], ["it", "en", "de"], http=offline)
            self.assertEqual((folder / "out.xml").read_text(encoding="utf-8"), (folder / "out2.xml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
