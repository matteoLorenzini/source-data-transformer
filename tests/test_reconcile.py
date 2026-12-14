"""lynx reconcile: rules, language model, registry, Wikidata parsing, orchestration (no network)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lynx.pipeline.project import ConfigError
from lynx.reconcile.decide import Rules, judge
from lynx.reconcile.llm import LlmRanker, LlmSettings, build_prompt, parse_answer
from lynx.reconcile.main import Reconciler, duplicate_rows, load_settings, review_rows
from lynx.reconcile.model import (APPROVED, PERSON, PLACE, PROPOSED, REJECTED, Candidate, Entity, authority_of,
                                  distance_km, parse_point)
from lynx.reconcile.registry import AuthorityFile, person_registry_ids
from lynx.reconcile.wikidata import parse_candidate

LUCCA = (43.8429, 10.5027)
FATTORI = Candidate("Q370711", "Giovanni Fattori", ["Giovanni Fattori"], "pittore italiano", is_person=True,
                    birth=1825, death=1908, ids={"gnd": "118532308", "ulan": "500016224"})
HOMONYM = Candidate("Q999", "Giovanni Fattori", [], "calciatore", is_person=True, birth=1960)
LUCCA_ITEM = Candidate("Q13373", "Lucca", ["Lucca"], "città italiana", is_place=True, point=LUCCA,
                       ids={"geonames": "3174530"})


def person(**kw) -> Entity:
    return Entity("http://www.lynx.com/resource/person/1", PERSON, names=["Giovanni Fattori"], **kw)


def place(**kw) -> Entity:
    return Entity("http://www.lynx.com/resource/place/7", PLACE, names=["Lucca"], **kw)


# --- helpers ---------------------------------------------------------------------------------------

def check_points_and_authority_uris():
    assert parse_point("POINT(10.5027 43.8429)") == LUCCA
    assert parse_point("43.8429, 10.5027") == LUCCA
    assert parse_point("vicino a Lucca") is None
    assert abs(distance_km(LUCCA, (43.7696, 11.2558)) - 61) < 2   # Firenze
    assert authority_of("http://www.wikidata.org/entity/Q42") == ("wikidata", "Q42")
    assert authority_of("https://sws.geonames.org/3174530/") == ("geonames", "3174530")
    assert authority_of("http://www.lynx.com/resource/person/1") is None


# --- rules -------------------------------------------------------------------------------------

def check_person_accepted_only_when_years_confirm():
    decision = judge(person(birth=1825), [FATTORI, HOMONYM], Rules())
    assert (decision.status, decision.qid, decision.method) == (APPROVED, "Q370711", "exact")
    assert decision.ids["ulan"] == "500016224"


def check_person_without_years_is_only_proposed_or_ambiguous():
    single = judge(person(), [FATTORI], Rules())
    assert (single.status, single.qid, single.method) == (PROPOSED, "Q370711", "name_only")
    assert judge(person(), [FATTORI], Rules(accept_name_only=True)).status == APPROVED
    several = judge(person(), [FATTORI, HOMONYM], Rules())
    assert (several.status, several.method) == ("", "ambiguous")
    assert {c.qid for c in several.candidates} == {"Q370711", "Q999"}


def check_contradicting_years_and_wrong_kind_are_dropped():
    decision = judge(person(birth=1825), [HOMONYM, LUCCA_ITEM], Rules())
    assert decision.method == "none" and not decision.candidates


def check_place_confirmed_by_distance():
    assert judge(place(point=(43.84, 10.50)), [LUCCA_ITEM], Rules()).status == APPROVED
    far = judge(place(point=(45.0, 7.0)), [LUCCA_ITEM], Rules())
    assert far.method == "none"
    assert judge(place(), [LUCCA_ITEM], Rules()).status == PROPOSED
    # 46 km: neither confirmed nor excluded (proposed); a country: the distance says nothing
    middle = judge(place(point=(44.25, 10.65)), [LUCCA_ITEM], Rules())
    assert (middle.status, middle.qid) == (PROPOSED, "Q13373")
    italy = Candidate("Q38", "Italia", ["Italy"], "stato", is_place=True, point=(42.5, 12.5), is_area=True)
    entity = Entity("http://www.lynx.com/resource/place/4", PLACE, names=["Italy", "Italia"], point=(42.83, 12.83))
    assert judge(entity, [italy], Rules()).qid == "Q38"


# --- language model ----------------------------------------------------------------------------

def check_parse_answer_accepts_only_listed_candidates():
    candidates = [FATTORI, HOMONYM]
    assert parse_answer('{"scelta": "Q370711", "confidenza": 0.9, "motivo": "pittore"}', candidates).qid == "Q370711"
    assert parse_answer('```json\n{"scelta": "nessuno", "confidenza": 0.7}\n```', candidates).qid == ""
    invented = parse_answer('{"scelta": "Q1", "confidenza": 1}', candidates)
    assert invented.qid == "" and invented.confidence == 0.0 and "non valida" in invented.reason
    assert parse_answer("non so", candidates).qid == ""


def check_ranker_calls_ollama_once_and_caches(tmp_path: Path):
    calls = []

    def poster(url, payload, headers, timeout):
        calls.append((url, payload))
        return {"message": {"content": '{"scelta": "Q370711", "confidenza": 0.8, "motivo": "date e mestiere"}'}}

    cache = tmp_path / "llm.json"
    ranker = LlmRanker(LlmSettings(), cache, poster=poster)
    first = ranker.rank(person(context=["opera: In vedetta"]), [FATTORI, HOMONYM])
    second = ranker.rank(person(context=["opera: In vedetta"]), [FATTORI, HOMONYM])
    assert first.qid == second.qid == "Q370711" and len(calls) == 1
    assert calls[0][0] == "http://localhost:11434/api/chat" and calls[0][1]["format"] == "json"
    ranker.save()
    again = LlmRanker(LlmSettings(), cache, poster=lambda *a: (_ for _ in ()).throw(AssertionError("not cached")))
    assert again.rank(person(context=["opera: In vedetta"]), [FATTORI, HOMONYM]).qid == "Q370711"


def check_ranker_openai_compatible():
    seen = {}

    def poster(url, payload, headers, timeout):
        seen.update(url=url, headers=headers)
        return {"choices": [{"message": {"content": '{"scelta": "nessuno", "confidenza": 0.6, "motivo": "dubbio"}'}}]}

    ranker = LlmRanker(LlmSettings(provider="openai", url="https://api.example.org/v1", model="m", api_key_env="MY_KEY"),
                       poster=poster)
    with mock.patch.dict(os.environ, {"MY_KEY": "secret"}):
        assert ranker.rank(person(), [FATTORI]).qid == ""
    assert seen["url"] == "https://api.example.org/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer secret"


def check_prompt_shows_entity_and_candidates():
    prompt = build_prompt(person(birth=1825, places=["Livorno"]), [FATTORI])
    assert "Giovanni Fattori | 1825-?" in prompt and "luoghi: Livorno" in prompt and "Q370711" in prompt


# --- registry ----------------------------------------------------------------------------------

def check_registry_round_trip_and_fixed_entries(tmp_path: Path):
    path = tmp_path / "authorities.yaml"
    registry = AuthorityFile(path)
    registry.record(person(birth=1825), judge(person(birth=1825), [FATTORI], Rules()))
    registry.save()
    text = path.read_text(encoding="utf-8")
    assert "status: approved" in text and "gnd: '118532308'" in text
    reloaded = AuthorityFile(path)
    assert reloaded.ids(person().uri) == {"wikidata": "Q370711", "gnd": "118532308", "ulan": "500016224"}
    # an approved entry is never replaced by a later run
    reloaded.record(person(), judge(person(), [HOMONYM], Rules()))
    assert reloaded.ids(person().uri)["wikidata"] == "Q370711"


def check_registry_rejects_bad_status(tmp_path: Path):
    path = tmp_path / "authorities.yaml"
    path.write_text("http://x/1: {status: maybe}\n", encoding="utf-8")
    try:
        AuthorityFile(path)
    except ValueError:
        pass
    else:
        raise AssertionError("bad status accepted")
    path.write_text("http://x/1: none\n", encoding="utf-8")
    assert AuthorityFile(path).get("http://x/1")["status"] == REJECTED


def check_person_registry_ids(tmp_path: Path):
    path = tmp_path / "person_authorities.yaml"
    path.write_text("'1': {gnd: '118532308', wikidata: Q370711}\n'2': none\n'3': {wikidata: none, gnd: '1'}\n",
                    encoding="utf-8")
    ids = person_registry_ids(path)
    base = "http://www.lynx.com/resource/person/"
    assert ids[base + "1"] == {"gnd": "118532308", "wikidata": "Q370711"}
    assert ids[base + "2"] is None and ids[base + "3"] == {"gnd": "1"}


# --- Wikidata --------------------------------------------------------------------------------

def claim(value, kind="string"):
    return {"rank": "normal", "mainsnak": {"snaktype": "value", "datavalue": {"value": value, "type": kind}}}


def check_parse_candidate_reads_hub_ids():
    entity = {
        "id": "Q370711",
        "labels": {"it": {"value": "Giovanni Fattori"}},
        "aliases": {"en": [{"value": "G. Fattori"}]},
        "descriptions": {"it": {"value": "pittore italiano"}},
        "claims": {
            "P31": [claim({"id": "Q5"}, "wikibase-entityid")],
            "P569": [claim({"time": "+1825-09-06T00:00:00Z", "precision": 11}, "time")],
            "P570": [claim({"time": "+1908-08-30T00:00:00Z", "precision": 11}, "time")],
            "P227": [claim("118532308")], "P214": [claim("15561307")], "P245": [claim("500016224")],
            "P17": [claim({"id": "Q38"}, "wikibase-entityid")],
        },
    }
    candidate = parse_candidate(entity, ["it", "en"], {"Q38": "Italia"})
    assert candidate.is_person and not candidate.is_place
    assert (candidate.birth, candidate.death, candidate.country) == (1825, 1908, "Italia")
    assert candidate.ids == {"gnd": "118532308", "viaf": "15561307", "ulan": "500016224"}
    assert "G. Fattori" in candidate.names

    language = {"id": "Q652", "labels": {"it": {"value": "italiano"}}, "claims": {
        "P31": [claim({"id": "Q34770"}, "wikibase-entityid")], "P17": [claim({"id": "Q38"}, "wikibase-entityid")],
        "P625": [claim({"latitude": 43.0, "longitude": 13.0}, "globecoordinate")]}}
    assert not parse_candidate(language, ["it"], {}).is_place          # coordinates alone are not a place
    country = {"id": "Q38", "labels": {"it": {"value": "Italia"}}, "claims": {
        "P31": [claim({"id": "Q6256"}, "wikibase-entityid")], "P1566": [claim("3175395")],
        "P625": [claim({"latitude": 42.5, "longitude": 12.5}, "globecoordinate")]}}
    parsed = parse_candidate(country, ["it"], {})
    assert parsed.is_place and parsed.is_area


# --- orchestration --------------------------------------------------------------------------

class FakeLookup:
    def __init__(self, found):
        self.found = found
        self.searched = []

    def search(self, names):
        self.searched.append(names[0])
        return self.found

    def get(self, qid):
        return next((c for c in self.found if c.qid == qid), None)


def check_reconciler_order_of_sources(tmp_path: Path):
    registry = AuthorityFile(tmp_path / "authorities.yaml")
    lookup = FakeLookup([FATTORI, HOMONYM])
    answers = iter(['{"scelta": "Q370711", "confidenza": 0.7, "motivo": "pittore"}'])
    ranker = LlmRanker(LlmSettings(), poster=lambda *a: {"message": {"content": next(answers)}})
    base = "http://www.lynx.com/resource/person/"
    reconciler = Reconciler(registry, {base + "9": {"wikidata": "Q370711"}, base + "8": None}, lookup, ranker, Rules())

    from_registry = reconciler.reconcile(Entity(base + "9", PERSON, names=["X"]))
    assert from_registry.decision.method == "person_registry" and registry.ids(base + "9")["ulan"] == "500016224"
    reconciler.reconcile(Entity(base + "8", PERSON, names=["Y"]))
    assert registry.get(base + "8")["status"] == REJECTED
    linked = reconciler.reconcile(Entity(base + "7", PERSON, names=["Z"], linked={"wikidata": "Q370711"}))
    assert linked.decision.method == "graph"
    ambiguous = reconciler.reconcile(person())
    assert (ambiguous.decision.status, ambiguous.decision.method) == (PROPOSED, "llm")
    assert lookup.searched == ["Giovanni Fattori"]          # only the entity without any known id
    placeholder = reconciler.reconcile(Entity("http://www.lynx.com/resource/site/N/A", PLACE, names=["N/A"]))
    assert placeholder.decision.method == "placeholder" and lookup.searched == ["Giovanni Fattori"]
    not_searched = reconciler.reconcile(Entity(base + "6", PERSON, names=["W"]), search=False)
    assert not_searched.decision is None

    rows = review_rows([ambiguous], registry)
    assert rows[0]["status"] == PROPOSED and "Q999" in rows[0]["candidates"]


def check_duplicates_without_shared_authority(tmp_path: Path):
    registry = AuthorityFile(tmp_path / "authorities.yaml")
    a = Entity("http://x/person/1", PERSON, names=["Rossi, Mario"], datasets=["person"])
    b = Entity("http://x/actor/2", PERSON, names=["Mario Rossi"], datasets=["archival_unit"])
    c = Entity("http://x/person/3", PERSON, names=["Anna Bianchi"])
    rows = duplicate_rows([a, b, c], registry)
    assert len(rows) == 1 and rows[0]["datasets"] == "archival_unit person"


def check_include_keeps_geographic_places():
    from lynx.reconcile.main import included

    include = load_settings({}).include
    base = "http://www.lynx.com/resource/"
    assert included(Entity(base + "place/rome", PLACE), include)
    assert included(Entity(base + "site/villa-di-tiberio", PLACE), include)
    for local in ("stratigraphic-unit/12/saggio/A", "location/rack/3", "paper-mill/s-lorenzo",
                  "cultural-heritage-object/SPE_1/shelf-location/4"):
        assert not included(Entity(base + local, PLACE), include), local
    assert included(Entity(base + "person/1", PERSON), include)
    custom = load_settings({"include": {"place": "paper-mill/"}}).include
    assert included(Entity(base + "paper-mill/s-lorenzo", PLACE), custom)


def check_rdf_files_skip_plain_xml(tmp_path: Path):
    from lynx.reconcile.collect import rdf_files

    stage = tmp_path / "places" / "run" / "4_places" / "unit"
    stage.mkdir(parents=True)
    for name in ("e53_with_places.rdf", "places.xml", "e53.ttl"):
        (stage / name).write_text("", encoding="utf-8")
    (tmp_path / "places" / "latest").symlink_to("run", target_is_directory=True)
    assert sorted(p.name for _, p in rdf_files(tmp_path, ["places"])) == ["e53.ttl", "e53_with_places.rdf"]


def check_settings():
    settings = load_settings({"max_km": 10, "llm": {"provider": "none"}, "kinds": ["place"]})
    assert settings.rules.max_km == 10.0 and settings.llm.provider == "none" and settings.kinds == ["place"]
    for bad in ({"llm": {"provider": "magic"}}, {"unknown": 1}):
        try:
            load_settings(bad)
        except ConfigError:
            continue
        raise AssertionError(f"accepted {bad}")


# --- RDF (needs rdflib; pyshacl for the shapes) -------------------------------------------------

def write_run(output: Path, dataset: str, name: str, turtle: str) -> None:
    run = output / dataset / "20260101_000000" / "3_rdf" / "unit"
    run.mkdir(parents=True)
    (run / name).write_text(turtle, encoding="utf-8")
    (output / dataset / "latest").symlink_to("20260101_000000", target_is_directory=True)


PREFIXES = """@prefix crm: <http://www.cidoc-crm.org/cidoc-crm/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix lynx: <http://www.lynx.com/resource/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
"""


def check_collect_and_output(tmp_path: Path):
    from lynx.reconcile.collect import collect, rdf_files
    from lynx.reconcile.output import build

    write_run(tmp_path, "person", "e21.ttl", PREFIXES + """
lynx:person\\/1 a crm:E21_Person ; rdfs:label "Giovanni Fattori" ;
    crm:P98i_was_born lynx:b1 .
lynx:b1 crm:P4_has_time-span lynx:t1 ; crm:P7_took_place_at lynx:place\\/7 .
lynx:t1 rdfs:label "1825-09-06" .
lynx:place\\/7 a crm:E53_Place ; rdfs:label "Livorno" ; crm:P168_place_is_defined_by "POINT(10.31 43.55)" ;
    owl:sameAs <http://www.wikidata.org/entity/Q6761> .
lynx:place\\/11 a crm:E53_Place ; crm:P1_is_identified_by lynx:a1, lynx:a2, lynx:i1 .
lynx:a1 a crm:E41_Appellation ; skos:prefLabel "Province of Florence"@en .
lynx:a2 a crm:E41_Appellation ; skos:prefLabel "Firenze"@it .
lynx:i1 a crm:E42_Identifier ; rdfs:label "6542285" .
lynx:place\\/12 a crm:E53_Place ; crm:P1_is_identified_by lynx:a3 .
lynx:a3 a crm:E41_Appellation ; crm:P190_has_symbolic_content "Graz" ;
    crm:P2_has_type <http://www.researchspace.org/resource/system/vocab/resource_type/primary_appellation> .
""")
    write_run(tmp_path, "artwork", "e22.ttl", PREFIXES + """
lynx:work a crm:E22_Human-Made_Object ; rdfs:label "In vedetta" ; crm:P108i_was_produced_by lynx:prod .
lynx:prod crm:P14_carried_out_by lynx:person\\/1 .
""")
    entities, _ = collect(rdf_files(tmp_path, ["person", "artwork", "missing"]))
    by_uri = {e.uri.rsplit("/", 1)[-1]: e for e in entities}
    fattori, livorno = by_uri["1"], by_uri["7"]
    assert (fattori.birth, fattori.places, fattori.context) == (1825, ["Livorno"], ["opera: In vedetta"])
    assert livorno.point == (43.55, 10.31) and livorno.linked == {"wikidata": "Q6761"}

    registry = AuthorityFile(tmp_path / "authorities.yaml")
    registry.record(fattori, judge(fattori, [FATTORI], Rules()))
    graph, groups = build(entities, registry)
    triples = {(str(s), str(p).rsplit("#", 1)[-1], str(o)) for s, p, o in graph}
    assert (fattori.uri, "sameAs", "http://vocab.getty.edu/ulan/500016224") in triples
    assert (fattori.uri + "/identifier/gnd", "http://www.w3.org/2000/01/rdf-schema#label".rsplit("#", 1)[-1],
            "118532308") in triples
    assert groups == {}
    # name to show: Italian first; the primary appellation is the first label rule of ResearchSpace
    primary = "http://www.researchspace.org/resource/system/vocab/resource_type/primary_appellation"
    symbolic = "http://www.cidoc-crm.org/cidoc-crm/P190_has_symbolic_content"
    florence, graz = by_uri["11"], by_uri["12"]
    assert (florence.label, florence.has_primary, graz.has_primary) == ("Firenze", False, True)
    assert (florence.uri + "/appellation/primary", symbolic, "Firenze") in triples
    assert (florence.uri + "/appellation/primary", "http://www.cidoc-crm.org/cidoc-crm/P2_has_type", primary) in triples
    assert (fattori.uri + "/appellation/primary", symbolic, "Giovanni Fattori") in triples
    assert not any(s == graz.uri + "/appellation/primary" for s, _, _ in triples)   # it has one already


def check_shapes(tmp_path: Path):
    from pyshacl import validate
    from rdflib import Graph
    from rdflib.namespace import RDF, SH

    shapes = Graph()
    for path in sorted((Path(__file__).resolve().parents[1] / "shapes").glob("*.ttl")):
        shapes.parse(path, format="turtle")
    data = Graph().parse(data=PREFIXES + """
lynx:p1 a crm:E21_Person ; owl:sameAs <http://www.wikidata.org/entity/Q1>, <http://www.wikidata.org/entity/Q2> .
lynx:t a crm:E52_Time-Span ; crm:P82a_begin_of_the_begin "1900-01-01T00:00:00"^^xsd:dateTime ;
    crm:P82b_end_of_the_end "1800-01-01T00:00:00"^^xsd:dateTime .
lynx:u a crm:E78_Curated_Holding ; rdfs:label "B/8" ; crm:P46_is_composed_of lynx:c .
lynx:c a crm:E22_Human-Made_Object .
lynx:id a crm:E42_Identifier ; rdfs:label "not-a-qid" ; crm:P2_has_type lynx:wikidata .
""", format="turtle")
    conforms, report, text = validate(data, shacl_graph=shapes, inference="none")
    assert not conforms
    for expected in ("più di un elemento Wikidata", "Data iniziale", "nuova segnatura", "una e una sola unità",
                     "Componente senza numero d’ordine", "Valore non valido per un identificativo wikidata", "Persona senza nome"):
        assert expected in text, expected
    # severities: a missing chronology is only a warning, a missing image only an info
    severities = {str(report.value(r, SH.resultMessage)): str(report.value(r, SH.resultSeverity)).rsplit("#", 1)[-1]
                  for r in report.subjects(RDF.type, SH.ValidationResult)}
    def severity(fragment: str) -> str:
        return next(level for message, level in severities.items() if fragment in message)

    assert severity("Cronologia mancante") == "Warning"
    assert severity("senza immagine") == "Info"
    assert severity("senza numero d’ordine") == "Violation"
    # parts of other datasets (P46 between artifacts) are not archival components
    other = Graph().parse(data=PREFIXES + """
lynx:a a crm:E22_Human-Made_Object ; crm:P46_is_composed_of lynx:b .
lynx:b a crm:E22_Human-Made_Object .
lynx:loc a crm:E53_Place ; rdfs:label "Scaffale 3" .
""", format="turtle")
    conforms, _, text = validate(other, shacl_graph=shapes, inference="none")
    assert conforms and "coordinate" not in text, text


def has(module: str) -> bool:
    try:
        __import__(module)
        return True
    except ImportError:
        return False


class ReconcileTests(unittest.TestCase):
    def test_include_keeps_geographic_places(self):
        check_include_keeps_geographic_places()

    @unittest.skipUnless(has("rdflib"), "rdflib not installed")
    def test_rdf_files_skip_plain_xml(self):
        with tempfile.TemporaryDirectory() as folder:
            check_rdf_files_skip_plain_xml(Path(folder))

    def test_points_and_authority_uris(self):
        check_points_and_authority_uris()

    def test_person_accepted_only_when_years_confirm(self):
        check_person_accepted_only_when_years_confirm()

    def test_person_without_years_is_only_proposed_or_ambiguous(self):
        check_person_without_years_is_only_proposed_or_ambiguous()

    def test_contradicting_years_and_wrong_kind_are_dropped(self):
        check_contradicting_years_and_wrong_kind_are_dropped()

    def test_place_confirmed_by_distance(self):
        check_place_confirmed_by_distance()

    def test_parse_answer_accepts_only_listed_candidates(self):
        check_parse_answer_accepts_only_listed_candidates()

    def test_ranker_calls_ollama_once_and_caches(self):
        with tempfile.TemporaryDirectory() as folder:
            check_ranker_calls_ollama_once_and_caches(Path(folder))

    def test_ranker_openai_compatible(self):
        check_ranker_openai_compatible()

    def test_prompt_shows_entity_and_candidates(self):
        check_prompt_shows_entity_and_candidates()

    def test_registry_round_trip_and_fixed_entries(self):
        with tempfile.TemporaryDirectory() as folder:
            check_registry_round_trip_and_fixed_entries(Path(folder))

    def test_registry_rejects_bad_status(self):
        with tempfile.TemporaryDirectory() as folder:
            check_registry_rejects_bad_status(Path(folder))

    def test_person_registry_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            check_person_registry_ids(Path(folder))

    def test_parse_candidate_reads_hub_ids(self):
        check_parse_candidate_reads_hub_ids()

    def test_reconciler_order_of_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            check_reconciler_order_of_sources(Path(folder))

    def test_duplicates_without_shared_authority(self):
        with tempfile.TemporaryDirectory() as folder:
            check_duplicates_without_shared_authority(Path(folder))

    def test_settings(self):
        check_settings()

    @unittest.skipUnless(has("rdflib"), "rdflib not installed")
    def test_collect_and_output(self):
        with tempfile.TemporaryDirectory() as folder:
            check_collect_and_output(Path(folder))

    @unittest.skipUnless(has("pyshacl"), "pyshacl not installed")
    def test_shapes(self):
        with tempfile.TemporaryDirectory() as folder:
            check_shapes(Path(folder))


if __name__ == "__main__":
    unittest.main()
