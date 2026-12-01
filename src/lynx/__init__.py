"""lynx: from the Lynx spreadsheets to CIDOC-CRM RDF.

Packages, in the order of the workflow (each one uses only the ones before it):

    ingest/     1  spreadsheets (.xlsx, .csv, Google Sheets) -> XML with the XSLT stylesheets
    entities/   2a entities extracted from free text (entity-extraction project) -> XML
    persons/    2b person reconciliation, Unique_IDs, merge of the person lists, GND/Wikidata enrichment
    rdf/        3  XML -> RDF with the YAML mappings
    places/     4  missing places from GeoNames
    pipeline/   configuration (config/*.yaml) and the stages of `lynx run`
    cli.py      the lynx command
"""
