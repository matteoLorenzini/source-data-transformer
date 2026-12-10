"""Reconciliation of every person (E21) and place (E53) of the published graph with Wikidata.

``lynx reconcile`` reads the RDF of the latest run of every dataset, so it works for every
dataset, present or future, without per-dataset configuration:

1. collect (lynx.reconcile.collect): every E21_Person and E53_Place with its names and context
   (life years, birth / death places, coordinates, the place it falls within, the datasets);
2. look up (lynx.reconcile.wikidata): candidates in Wikidata, with the GND, VIAF, ULAN and
   GeoNames ids of each item, so Wikidata is the hub of the other authorities;
3. decide (lynx.reconcile.decide): deterministic rules accept the certain cases; the ambiguous
   ones are ranked by a language model (lynx.reconcile.llm) and only *proposed*;
4. registry (lynx.reconcile.registry): ``authorities.yaml`` in the registries folder, one entry per
   entity URI; approved and rejected entries are never changed by a run;
5. output (lynx.reconcile.output): ``reconciliation.rdf`` with owl:sameAs and E42 identifiers of
   the approved entries, plus owl:sameAs between local URIs that share an approved Wikidata item;
   a review CSV and a report.
"""
