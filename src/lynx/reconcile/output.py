"""reconciliation.rdf: the approved authority links, written apart from the RDF of the datasets.

For every approved entity of the graph and every authority id of its registry entry:

    <entity> owl:sameAs <authority URI> ;
             crm:P1_is_identified_by <entity>/identifier/<authority> .
    <entity>/identifier/<authority> a crm:E42_Identifier ;
             rdfs:label "<id>" ; crm:P2_has_type lynx:<authority> .

the same pattern as the authority identifiers of e21_persons.yaml. Local URIs that share an
approved Wikidata item (the same person in two datasets) are linked with owl:sameAs.
"""

from __future__ import annotations

from pathlib import Path

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS

from lynx.reconcile.model import AUTHORITIES, AUTHORITY_URIS, Entity
from lynx.reconcile.registry import AuthorityFile

CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
LYNX = Namespace("http://www.lynx.com/resource/")
# Labels of the identifier types: the values of the Authority facet in ResearchSpace (lynx-app).
AUTHORITY_LABELS = {"wikidata": "Wikidata", "gnd": "GND", "viaf": "VIAF", "ulan": "ULAN (Getty)",
                    "tgn": "TGN (Getty)", "geonames": "GeoNames"}
NO_AUTHORITY = LYNX["authority/none"]   # facet value of the entities without any link


def build(entities: list[Entity], registry: AuthorityFile) -> tuple[Graph, dict[str, list[str]]]:
    """The reconciliation graph and the groups of local URIs sharing a Wikidata item."""

    graph = Graph()
    graph.bind("crm", CRM)
    graph.bind("lynx", LYNX)
    graph.bind("owl", OWL)
    for authority, label in AUTHORITY_LABELS.items():
        graph.add((LYNX[authority], RDF.type, CRM.E55_Type))
        graph.add((LYNX[authority], RDFS.label, Literal(label)))
    graph.add((NO_AUTHORITY, RDF.type, CRM.E55_Type))
    graph.add((NO_AUTHORITY, RDFS.label, Literal("Nessuna authority", lang="it")))
    by_qid: dict[str, list[str]] = {}
    for entity in entities:
        entry = registry.get(entity.uri)
        if not entry or entry.get("status") != "approved":
            continue
        ids = registry.ids(entity.uri)
        subject = URIRef(entity.uri)
        for authority in AUTHORITIES[entity.kind]:
            if authority not in ids:
                continue
            identifier = URIRef(f"{entity.uri}/identifier/{authority}")
            kind = LYNX[authority]
            graph.add((subject, OWL.sameAs, URIRef(AUTHORITY_URIS[authority].format(id=ids[authority]))))
            graph.add((subject, CRM.P1_is_identified_by, identifier))
            graph.add((identifier, RDF.type, CRM.E42_Identifier))
            graph.add((identifier, RDFS.label, Literal(ids[authority])))
            graph.add((identifier, CRM.P2_has_type, kind))
        if "wikidata" in ids:
            by_qid.setdefault(ids["wikidata"], []).append(entity.uri)
    groups = {qid: sorted(uris) for qid, uris in by_qid.items() if len(uris) > 1}
    for uris in groups.values():
        for other in uris[1:]:
            graph.add((URIRef(uris[0]), OWL.sameAs, URIRef(other)))
            graph.add((URIRef(other), OWL.sameAs, URIRef(uris[0])))
    return graph, groups


def write(graph: Graph, path: Path, fmt: str = "xml") -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    graph.serialize(destination=str(path), format=fmt)
    return len(graph)
