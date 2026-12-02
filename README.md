# source-data-transformer

## Project scope

This repository supports a data harmonization workflow for cultural heritage records curated by the Lynx Research Unit at IMT.

The source data are maintained in Google Sheets. The goal of this project is to transform and normalize those tabular records into structured export files that can be used as a preparation step before semantic modeling in CIDOC-CRM.

## Why this exists

Before CIDOC-CRM modeling, source data usually need to be:

- consolidated from spreadsheet structures;
- cleaned and normalized into consistent values;
- exported in machine-readable formats that are easier to validate and map.

This repository covers that pre-modeling stage.

## Workflows

Everything runs through one command, `lynx` (see [Quick start](#quick-start-lynx)): `lynx run <dataset>` runs all the stages of a dataset in a fixed order, and each stage is also available on its own (`lynx export`, `lynx persons ...`, `lynx map`, `lynx places`). The stages:

1. **Spreadsheet export**: download a Google Sheet (or read a local `.xlsx`) and export each worksheet to CSV and XML, normalizing multi-value fields into repeated sub-elements. See [Workflow 1](#workflow-1-spreadsheet-export).
2. **Entity extraction** (optional): add the entities found in free text, produced by the separate [entity-extraction project](https://github.com/matteoLorenzini/entity-extraction). See [Workflow 2](#workflow-2-entity-extraction-optional).
3. **XML to CIDOC-CRM RDF**: map the XML exports to RDF with YAML mapping files. See [Workflow 3](#workflow-3-xml-to-cidoc-crm-rdf).
4. **Places**: reconcile the places of the texts with the RDF or add them, with English/Italian names and GeoNames coordinates; the person timeline uses the resulting URIs. See [Workflow 4](#workflow-4-places).

Input is read from Google Sheets (public or authenticated access), local `.xlsx` workbooks, or UTF-8 `.csv` files. Default output directory: `output_data/` (git-ignored; `output_dir` in `config/lynx.yaml`).

## Repository layout

The work is split across three repositories, each with one role:

```text
lynx_dataset (data)              source-data-transformer (code, this one)    entity-extraction (NLP)
  raw_data/  ──────────────────►  1 ingest ──► 2a entities ◄────────────────  GLiNER: JSON cache, timeline
  registries/ ◄────────────────►  2b persons (Unique_IDs, GND/Wikidata links)
  processed_data/ ◄─────────────  3 rdf ──► 4 places ──► 5 publish
```

`entity-extraction` is separate because of its heavy dependencies (GLiNER, PyTorch) and long runs; `lynx_dataset` holds data, not code. This repository holds all the transformation code, organized by stage:

```text
src/lynx/                   the lynx package (installed as the `lynx` command by `uv sync`)
  cli.py                    the lynx command
  paths.py                  the folders below, in one place
  pipeline/                 configuration (project.py) and the stages of `lynx run` (run.py)
  ingest/                   1  spreadsheets (.xlsx, .csv, Google Sheets) -> XML: export, google_drive,
                               source_xml, xslt_runner
  entities/                 2a entities extracted from free text -> XML: integration, tables
  persons/                  2b reconciliation, ids (Unique_IDs), merge, enrich (GND / Wikidata)
  rdf/                      3  the mapping engine (mapper)
  places/                   4  missing places from GeoNames (missing)
config/                     lynx.yaml (project) and datasets/*.yaml (one per dataset)
mappings/                   YAML XML -> CIDOC-CRM mappings
xslt/                       XSLT stylesheets of the export
tests/                      unit tests, one file per area
tools/                      one-time maintenance tools (3M/X3ML migration)
output_data/                default output folder (git-ignored)
```

Each package uses only the ones before it in the workflow; `pipeline/` coordinates them. A package that becomes useful to other projects (for example `persons/`) can then be moved to a library of its own without changes.

## Quick start: lynx

A step-by-step tutorial (in Italian), from the spreadsheet to the RDF with entity extraction and reconciliation, is in [docs/tutorial.md](docs/tutorial.md).

```bash
uv sync                                 # once: environment and the lynx command
uv run lynx list                        # datasets, sources, stages, mappings
uv run lynx run person                  # one dataset end to end
uv run lynx run --all                   # every dataset, in the order of lynx.yaml
uv run lynx run person --extract        # re-run the entity extraction first (.xlsx, .csv or Google Sheets)
uv run lynx run person --offline        # no GND/Wikidata requests (registry and cache only)
uv run lynx run us_sabaudia --source "~/lynx/US.xlsx::US_data_SAS2"   # another source, one worksheet
uv run lynx run --all --dry-run         # show the stages without running them
```

Without installing, `PYTHONPATH=src python -m lynx ...` works the same.

### Stages and results

`lynx run` takes each dataset through fixed stages; a stage runs when the dataset file configures it:

| Stage | What | Configured by |
|---|---|---|
| 1 sources | spreadsheet (`.xlsx`, `.csv`, Google Sheets URL) -> XML with the stylesheet; optional entity extraction first (`--extract`) | `sources`, `stylesheet`, `entities` |
| 2 persons | timeline reconciliation with the place URIs of the places run, persons of the texts, merge of the person lists with a Unique_ID for every person (`person_uris.yaml`), GND/Wikidata enrichment; in other datasets, person elements linked to those Unique_IDs | `entities`, `persons`, `person_links` |
| 3 rdf | the mappings | `mappings` |
| 4 places | all places in one E53 file: places of the texts (entity timeline of `person`) and place names of other records (`places.names`: birth / death places of the person sheet, of the artwork authors, of the latest person run) reconciled with the E53 or added from GeoNames (stable URIs in `place_ids.yaml`, one URI for one place named twice); `place_uris.yaml`, used by the person timeline and birth / death places | `places` |
| 5 publish | copy of the RDF to a folder (e.g. a new `lynx_dataset/processed_data/.../vX.Y`) | `publish` or `--publish` |

Each run writes `<output_dir>/<dataset>/<date_time>/` with `1_xml/`, `2_persons/`, `3_rdf/`, `4_places/` (one sub-folder per worksheet) and a `report.md` with the results, the files, what to review (candidates, conflicts) and the warnings; `<output_dir>/<dataset>/latest` points to the last run. `--output-dir DIR` changes the output folder for one run. A failing stage stops the dataset with the error; `--all` stops at the first failing dataset.

### Configuration

`config/lynx.yaml` holds the settings shared by all the datasets: `paths` (the other repositories, usable as `${lynx_dataset}` and `${entity_extraction}`), `output_dir`, `registries`, `geonames`, `wikidata_contact` and `datasets` (the order of `--all`). Each `config/datasets/<name>.yaml` describes a dataset; [person.yaml](config/datasets/person.yaml) shows every section:

```yaml
sources:                        # spreadsheets; xml_sources: already exported XML (--from-xml)
  - ${lynx_dataset}/raw_data/Sperlonga_Project/csv/Person/Person.csv
stylesheet: xslt/person.xsl
entities: {fields: [...], json: ..., timeline: ...}           # entity extraction cache and timeline
persons: {lists: [...], enrich: [gnd, wikidata], languages: [it, en, de]}
mappings:                       # <file in mappings/>: main | relations | entities | timeline | persons
  e21_persons.yaml: persons
  e21_timeline.yaml: timeline
format: xml
publish:
```

Relative paths are relative to the repository root; `~` is the home directory. Unknown keys and unknown `${...}` variables are errors, so a typo does not silently skip a stage. Inside `[ ]` a value with `${...}` must be quoted, or the list written one item per line. To add a dataset, copy a dataset file and add its name to `datasets` in `lynx.yaml`; to add a mapping, add a line under `mappings`.

### Registries

The files that decide identities and links are data, versioned in `lynx_dataset/registries/` (`registries` in `lynx.yaml`): `person_ids.yaml` (Unique_IDs given to persons outside the spreadsheet), `person_authorities.yaml` (GND / Wikidata ids), `person_reconciliation.yaml` and `place_reconciliation.yaml` (manual matches), `place_ids.yaml` (URIs of the places added from GeoNames). `lynx registries` shows where they are. `lynx run` refuses to start while a registry is only at its former place (`script/config/`, before the move), since running would create new ids; `lynx registries --move` copies it without overwriting anything.

In `lynx_dataset` each folder has one writer: `raw_data/` is edited by people, `registries/` is updated by `lynx run` and checked by people (candidates, conflicts), `processed_data/` is written only by `lynx run --publish`.

### Single stages

| Command | Package | Section |
|---|---|---|
| `lynx export ...` | `lynx.ingest` | [Workflow 1](#workflow-1-spreadsheet-export) |
| `lynx persons reconcile ...` | `lynx.persons` | [Person reconciliation](#person-reconciliation) |
| `lynx persons merge ...` | `lynx.persons` | [Merging the person lists](#merging-the-person-lists) |
| `lynx persons enrich ...` | `lynx.persons` | [GND and Wikidata](#filling-missing-person-data-from-the-gnd-and-wikidata) |
| `lynx map ...` | `lynx.rdf` | [Workflow 3](#workflow-3-xml-to-cidoc-crm-rdf) |
| `lynx places ...` | `lynx.places` | [Workflow 4](#workflow-4-places) |

`lynx <stage> --help` lists the options of a stage. They replace the former scripts of `script/` (`download_drive_excel.py`, `reconcile_persons.py`, `merge_persons.py`, `enrich_persons.py`, `xml_to_rdf.py`, `add_missing_places.py`, `run_pipeline.sh`) with the same options.

## Authentication options

For private Google Sheets, the script supports:

- OAuth access token;
- service account JSON key;
- environment variable GOOGLE_ACCESS_TOKEN.

For public Google Sheets, no authentication argument is required.

## Workflow 1: Spreadsheet export

Run from the repository root. Use `uv run lynx export --help` for all options.

Download a Google Sheet by share URL or file id:

```bash
uv run lynx export --url <GOOGLE_SHEETS_SHARE_URL>
uv run lynx export --file-id <GOOGLE_DRIVE_FILE_ID>
```

Process a downloaded `.xlsx` workbook without Google credentials or a network request:

```bash
uv run lynx export --file /path/to/US_Digitale_Rilevamento.xlsx --sheet-name US_data_SAS1 --output-dir /path/to/output --base-name Schede-Catalogo --stylesheet-map xslt/schede_us.xsl
```

Use `--file /path/to/data.csv` to process a local UTF-8 CSV through the same stylesheet exports.

Worksheet exports, including the sample XML and sample relations XML, are written under `<output-dir>/<base-name>/`. Omit `--sheet-name` to export every worksheet in the workbook.

### Stylesheet selection

For the US workbook, pass its stylesheet directly:

```bash
uv run lynx export --url <US_GOOGLE_SHEETS_SHARE_URL> --stylesheet-map xslt/schede_us.xsl
```

For automatic stylesheet selection by Google Drive file ID, save a JSON mapping such as `stylesheet-map.json`:

```json
{
	"CATALOG_FILE_ID": "xslt/default.xsl",
	"US_FILE_ID": "xslt/schede_us.xsl"
}
```

For the artwork inventory workbook, select `xslt/artwork.xsl`:

```bash
uv run lynx export --file /path/to/Artwork.xlsx --stylesheet-map xslt/artwork.xsl
```

The artwork stylesheet preserves the source columns as XML elements, skips wholly empty rows, and splits values in `Misure hxl` and `Misure con cornice` such as `8 x 23 cm` into `h`, `l`, and `unit` child elements. Values in those columns that do not contain a dimension separator are retained as text. It also writes a `person.xml` next to the main XML with one `<row>` per distinct `Autore`: the name before the parenthesis becomes `<Author>`, and a life span such as `(Livorno 1825 – Firenze 1908)` is split into `<Birth_place>`, `<Birth_date>`, `<Death_place>`, and `<Death_date>`. A segment holding only a year (for example `(Roma 1860 – 1932)`) leaves the place empty, and the `Autore` element of the main XML keeps only the author name. A stylesheet opts into this export by producing a `<persons>` root for the `persons` output mode.

In `lynx run artwork` a prepare step writes a copy of the main XML to `2_prepared/<sheet>/` before mapping it: `<Autore>` gets the person Unique_ID (`person_links`), `<Cronologia>` gets `begin` / `end` from the Italian dating (`dates`, module `lynx.ingest.dates`: "Terzo quarto del XIX secolo" → 1850-01-01 / 1875-12-31; unrecognized datings are reported), and each row gets one `<Immagine>` per file of the image folder whose name starts with `N._inv` (`images`, module `lynx.ingest.images`). `e22.yaml` maps them as `E52_Time-Span` P82a / P82b (`xsd:date`) and as `E36_Visual_Item` with `pico:preview` → `rs:EX_File` → `rs:PX_has_file_name` (as in `e18_immagini.rdf`; the files must be in the digilib image folder with the same names). Measurement values are `xsd:decimal` (`35,5` → `35.5`).

Paths in the JSON file are relative to the mapping file. The US stylesheet requires a `Unique_ID` column and resolves relation references against `US_ID`. Main XML fields follow the workbook column order; `Tipologia`, `excavation-event`, and `periodizzazione` group their corresponding fields at the position of the first source column in each group. Main and relation XML keep bare `Unique_ID` and `US_ID` values; relation references also use bare IDs. It removes trailing `.0` from integer-valued fields such as `Anno`, groups the category flags under `Tipologia`, splits the four multi-value fields, and processes relation columns by header name. Relation XML includes each source row and relation column; values in a relation column are emitted as nested `<value>` elements, split on commas, semicolons, or line breaks. Repeated relation headers are processed independently, and relation references are retained even if their target row is not in the workbook. Empty relation fields in the sample relations XML receive a `<value>0000</value>` placeholder; the full relations XML leaves them empty. Empty fields in the main XML and CSV exports are populated with `TEST`; the four dating fields are grouped under `periodizzazione`. Without `--stylesheet-map`, the script uses [xslt/default.xsl](xslt/default.xsl).

The stylesheet input is raw source XML. A custom stylesheet accepts `output_mode` values `csv`, `main`, and `relations` to produce the corresponding exports. Relation XML uses `*_Project_ID` elements and target `Project_ID` values for catalog relations, and `*_US_ID` elements and target `US_ID` values for US relations. Empty relation identifiers remain empty. Install `lxml` with the other dependencies to enable XSLT processing.

## Workflow 2: Entity extraction (optional)

Free-text entities are extracted by the separate [entity-extraction project](https://github.com/matteoLorenzini/entity-extraction). `lynx run person --extract` runs it on the source spreadsheet (a CSV source is first copied into a one-sheet workbook of the run, `1_xml/<name>/<name>_for_extraction.xlsx`) and updates the two files of `entities` in `person.yaml`: the JSON cache (`Person_entities.json`, one entry per text cell, so later runs only extract new or changed cells) and the timeline XML (`Person_entities_timeline.xml`). Without `--extract` both files are only read. By hand, with the same workbook and headers for both steps:

```bash
# In entity-extraction:
uv run python extract_entities.py --file /path/to/Person.xlsx --fields Biography Role Contribution \
  --output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities.json \
  --xml-output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml

# In source-data-transformer:
uv run lynx export --file /path/to/Person.xlsx --stylesheet-map xslt/person.xsl \
  --entities ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities.json
```

From the timeline, `lynx run` lists in each run the persons and the places found in the texts, once each (module `lynx.entities.lists`): `2_persons/<sheet>/persons.xml` is an input of the person merge, `4_places/<unit>/places.xml` the input of the places step, so both always match the extraction. The README of entity-extraction describes installation, options, the JSON contract, and the timeline XML. The timeline is mapped in [Workflow 3](#workflow-3-xml-to-cidoc-crm-rdf) with `e21_timeline.yaml`.
- With `--entities`, `<name>.xml` keeps only the spreadsheet fields and the entities are written to `<name>_entities.xml`, grouped by spreadsheet row: each `<row index="...">` holds the row's `<Unique_ID>` followed by `<Persons>` (other people mentioned), `<Places>`, `<Organizations>`, `<Roles>`, `<Events>`, and `<Works>`; empty groups are skipped. Each `<Person>`, `<Place>`, `<Organization>` and `<Work>` has a `<Relation>` (for example `teacher`, `place of study`, `employer`, or `author`) when the text states how it relates to the row's subject. Records have an `id` such as `place-sperlonga` (the same place gets the same id in every row) or `role-3` (numbered across the file). Places and organizations appear once per row with all their `<Source>` mentions (the verbatim sentence, its `row`, and its `field`) and list the roles and events that refer to them (`<Role ref="role-4">` with its `<Title>`, `<From>`, and `<To>`). Roles and events have a `<Title>` or `<Label>`, optional `<From>` / `<To>`, and `<Organization ref="..."/>` / `<Place ref="..."/>` references; events also have a `<Person ref="..."/>` for each other person involved, and those persons list the event back (`<Event ref="event-1">`). Identical roles found in several columns of a row are merged into one record with several sources. This is the input for the later RDF step. The CSV export is unchanged.

### Person reconciliation

Persons mentioned in free text are separate from the spreadsheet persons: without reconciliation the timeline mapping gives them `person/by-name/{id}` URIs, so a person who is both a spreadsheet row and a mention in another biography becomes two nodes. `lynx persons reconcile` links each mentioned person to a spreadsheet `Unique_ID` (matched on `Name_Surname`) by adding `unique_id` and `match` attributes; `e21_timeline.yaml` then uses `person/{unique_id}`, the same URI as `e21.yaml`.

Run it on the timeline XML before mapping it:

```bash
uv run lynx persons reconcile --main /path/to/Person.xml --xml /path/to/Person_entities_timeline.xml \
  --reconcile ../lynx_dataset/registries/person_reconciliation.yaml --out /path/to/Person_entities_timeline_reconciled.xml
uv run lynx map --mapping mappings/e21_timeline.yaml --xml /path/to/Person_entities_timeline_reconciled.xml --out person_timeline.ttl
```

Places of the timeline: a `<place id="...">` with a `uri` attribute is mapped to that URI, otherwise to `place/{id}`. `lynx run person` sets `uri` from `place_uris.yaml` of the latest places run (`entities.place_uris` in `person.yaml`), so `e21_timeline.rdf` uses the same E53 places as `e53_with_places.rdf` and there is a single timeline file. Places missing from that table (a new extraction after the places run) keep `place/{id}` and are reported: run `lynx run places person` again.

To reconcile `<name>_entities.xml` within workflow 1, add `--reconcile-persons` (optionally followed by a YAML path) to the `lynx export --entities` command; the file is updated in place.

- `match` is `config` (listed in the reconciliation file), `exact` (normalized name equals exactly one spreadsheet name; case, accents, punctuation and `Surname, Name` order are ignored, and two-token names also match in swapped order), `self` (the row's own subject), `candidate`, or `none`. Only `config`, `exact` and `self` set `unique_id`.
- Candidates (initials such as `G. Rossi`, fuzzy matches above `--fuzzy-threshold`, default 0.88, and names shared by several spreadsheet rows) are never linked automatically. They are written to `<out>_person_candidates.csv`; confirm them by adding the extracted id or name to the `reconcile:` section of `person_reconciliation.yaml` in the registries folder, and list homonyms that must stay separate under `distinct:`.
- The step is deterministic and can be re-run: previous `unique_id` / `match` attributes are replaced.

### Merging the person lists

Persons come from several lists: the spreadsheet rows (`Person.xml`), every person the entity extraction finds in the texts (`persons.xml`, written from the timeline: `<person id="..."><name>`, `subject="true"` for the subject of a biography) and other lists such as the artwork authors written by `xslt/artwork.xsl` (`person.xml`: `<persons><row><Author>`). `lynx persons merge` merges them into one XML, mapped by `mappings/e21_persons.yaml`:

```bash
uv run lynx persons merge --sheet /path/to/Person.xml \
  --persons /path/to/persons.xml --persons /path/to/artwork/person.xml \
  --reconcile ../lynx_dataset/registries/person_reconciliation.yaml --ids ../lynx_dataset/registries/person_ids.yaml --out persons_merged.xml
uv run lynx map --mapping mappings/e21_persons.yaml --xml persons_merged.xml --out persons.rdf
```

- The same person in several lists becomes one `<person>`, matched with the person reconciliation rules above (the `reconcile:` and `distinct:` sections apply; initials and similar names only go to `<out>_person_candidates.csv`). Names that match no spreadsheet row are merged with each other when their normalized names are equal.
- Every person gets a `<unique_id>` and the URI `person/{Unique_ID}`: the spreadsheet Unique_ID, or, for persons that are not in the spreadsheet, a random id (`<unique_id assigned="true">`) generated the first time the person is seen and stored in the id registry `person_ids.yaml` in the registries folder (`--ids`), keyed by the normalized name. Later runs reuse it, so the URIs do not change: commit the registry with the data. `lynx persons reconcile --ids` gives the timeline participants the same ids, so `e21_persons.yaml` and `e21_timeline.yaml` describe the same nodes. When a person is later added to the spreadsheet, its sheet Unique_ID is used instead. Without `--ids` the persons outside the spreadsheet keep `person/by-name/{id}`.
- Each field keeps the value of the first list that has it (spreadsheet, then the `--persons` files in order) and records it in `@source`; differing values go to `<out>_conflicts.csv`. Every input is listed as a `<source type="sheet|text|artwork|list" file="..." ref="..."/>`.
- `e21_persons.yaml` maps the person, identifier, appellations, birth and death (date and place, when either is known), biography and contribution (`E73`), role and occupations (`type/occupation/{id}`, as in the timeline). It gives the spreadsheet persons the same URIs as `e21.yaml`, which it replaces in the person pipeline.

In `lynx run person` the merge runs on each exported sheet with the persons of the texts, then the `persons.lists` of `person.yaml` (a file, globs allowed, or `{dataset: artwork, file: person.xml}`: the sources of that dataset are exported into the person run and the file written by its stylesheet is read, so the artwork authors always match the artwork workbook), and the `person_ids.yaml` registry (the timeline reconciliation uses it too); mappings read the result with the input `persons`.

The person run also writes `2_persons/<sheet>/person_uris.yaml` (module `lynx.persons.uris`): the Unique_ID of every person by normalized name and name variant (names shared by two persons are left out). A dataset with `person_links` (`artwork.yaml`: `file` = that table of the latest person run, `elements: [Autore]`) copies its main XML into `2_persons/` with `unique_id` set on those elements, and `e22.yaml` maps a linked `<Autore>` to `person/{Unique_ID}`, the same IRI as `e21_persons.yaml` (unlinked authors stay `actor/{name}` and are reported). `person` therefore runs before `artwork` in `lynx.yaml`.

### Filling missing person data from the GND and Wikidata

`lynx persons enrich` looks up the merged persons in the GND (lobid-gnd API) and in Wikidata and fills their empty fields: birth and death dates and places, name variants and occupations. It never replaces a value: different values go to `<out>_conflicts.csv`.

```bash
uv run lynx persons enrich --xml persons_merged.xml --out persons_enriched.xml \
  --authorities ../lynx_dataset/registries/person_authorities.yaml --cache authority_cache.json
```

- A person is looked up by name; a record is accepted automatically only when it is the single one with the same name (preferred name or a variant) and compatible life years. GND undifferentiated names are ignored. The GND record leads to its Wikidata item (sameAs) and a Wikidata item to its GND record (P227), so a match in one resolves homonyms in the other. Every other candidate goes to `<out>_authority_candidates.csv`.
- Accepted ids are stored in `person_authorities.yaml` in the registries folder, keyed by Unique_ID (`'1000': {gnd: '...', wikidata: 'Q...'}`): later runs use them without searching. To review: open `<out>_authority_candidates.csv` (`uri` is the person's Unique_ID, `candidate_id` the GND id or Wikidata QID, with name, years, description and the reason it was not accepted; check it at `https://d-nb.info/gnd/<id>` or `https://www.wikidata.org/wiki/<QID>`), then write the right id in the registry, e.g. `'88156b803a97': {gnd: '118579061'}`, and run again: the other source follows through the links, and the candidates of that person disappear. Correct a wrong automatic match the same way, write `{wikidata: none}` to exclude one source, or `'<Unique_ID>': none` to never enrich a person. Commit the file with the data.
- Filled values have `source="wikidata"` or `source="gnd"`; places also keep their ids (`wikidata="Q..."`, `gnd="..."`). Wikidata labels follow `--languages` (default `it,en,de`, occupations in English first, as the extracted ones); GND labels are German, so Wikidata is used first. Each accepted id is written as `<authority type="gnd|wikidata" id="..."/>`, which `e21_persons.yaml` maps to an `E42_Identifier` and `owl:sameAs`; places with ids also get `owl:sameAs`.
- HTTP answers are cached (`--cache`, saved every 20 answers too); `--offline` makes no requests and uses only the registry and the cache. Requests to the same host are spaced (Wikidata 1 s, lobid 0.3 s); on HTTP 429 or 5xx the step waits as the server asks (`Retry-After`) or 5, 10, 20, 40, 80 s, then skips the request with a warning. Failed requests are not cached: run again to retry only those. The User-Agent carries a contact, as the Wikimedia policy asks: `--contact` (or `wikidata_contact` in `lynx.yaml`, or `$PERSON_ENRICH_CONTACT`), by default this repository's URL.

In `lynx run person` the step runs after the merge when `persons.enrich` is set in `person.yaml` (`[gnd, wikidata]`); the registry is `person_authorities.yaml` in the registries folder, the cache is `<output_dir>/person/cache/authorities.json`, and `lynx run person --offline` skips the network.

## Workflow 3: XML to CIDOC-CRM RDF

The XML to CIDOC-CRM step runs in Python (`rdflib`) from YAML mapping files, replacing the 3M/X3ML tool and its generator policy. A mapping file bundles the namespaces, the URI generators (the former generator policy), and the rules (the former X3ML). The mappings migrated from 3M are in `mappings/`: `e18.yaml` (catalog objects), `e21.yaml` (persons), `e53.yaml` (places and sites), `a8_a2.yaml` (stratigraphic units), and the `*_relations.yaml` files for the relation exports. `e22.yaml` maps the artwork export of `xslt/artwork.xsl` to `crm:E22_Human-Made_Object` records following the artwork reference template paths (identifiers with types, title as `E33_E41`, production with creator/technique/period, `E16` measurements with typed `E54` dimensions, locations, and `E33` descriptions for inscriptions, exhibitions, inventories, conservation, and bibliography); text values are kept as `rdfs:label`, and empty fields and `#VALUE!` placeholders are skipped. The key `source` (`main`, `relations`, or `entities`) selects which export a mapping reads. The header of `src/lynx/rdf/mapper.py` documents the format.

Run a mapping as a pipeline step; the RDF is written next to the XML as `<export>_<mapping>.ttl`:

```powershell
uv run lynx export --file \path\to\Person.xlsx --stylesheet-map xslt\person.xsl --rdf-mapping mappings\e21.yaml
```

`--rdf-mapping` can be repeated, and `--rdf-format` selects `turtle` (default), `xml` (also `rdf` or `rdfxml`: nested RDF/XML with typed nodes and all mapping namespaces declared, written as `.rdf`, like the 3M output), `nt`, `nquads`, or `trig`. To transform an existing XML file on its own:

```powershell
uv run lynx map --mapping mappings\e53.yaml --xml places_and_sites.xml --out places.ttl
```

- URIs follow the generator patterns; arguments are trimmed and percent-encoded (a space becomes `%20`, `/` is kept). `uuid` generators give deterministic `urn:uuid:` URIs (derived from the source file name and node position), so re-running gives the same URIs. `uri_or_uuid` keeps an absolute URI as is and otherwise derives a `urn:uuid:` from the text.
- Labels: `label` writes `rdfs:label` (3M `Literal` label generator) and `pref_label` writes `skos:prefLabel` (3M `prefLabel`).
- Typed literals: a literal entity (`types: [rdfs:Literal]`) can set `datatype` (`xsd:decimal`, `xsd:integer`, `xsd:date`, `xsd:gYear`, ...). Numbers accept a decimal comma (`35,5` → `"35.5"^^xsd:decimal`); dates must already be ISO. A value that does not fit stays a plain literal and is logged.
- An entity (and the link that needs it) is skipped when one of its generator arguments is empty.
- `tools/x3ml_to_yaml.py <mapping.x3ml> <generator-policy.xml> <out.yaml> [--source relations]` migrates further 3M mappings. Review the result: the engine rejects unknown generators and namespace prefixes when loading.
- Tests: `uv run python -m unittest discover -s tests` checks the engine (conditions, intermediate entities, deterministic UUIDs, validation) and that every mapping in `mappings/` loads.

## Workflow 4: Places

Places are built in two steps. First map the places and sites XML to CIDOC-CRM with `e53.yaml`, then add the places from the source XML that the RDF does not yet contain. For each missing place, `lynx places` adds English and Italian appellations (translated with `Helsinki-NLP/opus-mt-en-it`) and coordinates from a local GeoNames dump, written as `POINT(lon lat)`.

1. Map the places and sites to RDF/XML (the same format as the 3M output):

```bash
uv run lynx map --mapping mappings/e53.yaml --xml /path/to/places_and_sites.xml \
  --format xml --out /path/to/E53_new.rdf
```

2. Download the GeoNames dump once and keep it outside the repository. `allCountries.zip` is about 400 MB and unzips to a 1.8 GB `allCountries.txt`:

```bash
mkdir -p ~/.cache/geonames && cd ~/.cache/geonames
curl -O https://download.geonames.org/export/dump/allCountries.zip
unzip allCountries.zip
```

3. Make sure the translation dependencies are installed. `transformers`, `torch` and `sentencepiece` are declared in `pyproject.toml`, so `uv sync` (see Dependencies) installs them. The first run downloads the translation model (cached in `~/.cache/huggingface`).

4. Add the missing places:

```bash
uv run lynx places \
  --rdf /path/to/e53.rdf \
  --places /path/to/places.xml \
  --geonames ~/.cache/geonames/allCountries.txt \
  --reconcile ../lynx_dataset/registries/place_reconciliation.yaml \
  --ids ../lynx_dataset/registries/place_ids.yaml \
  --out /path/to/e53_with_places.rdf --uris-out /path/to/place_uris.yaml
```

The input RDF is not modified; the result is written to `--out`. Add `-v` for detailed logging.

- `--uris-out` writes the URI of every source place (`place id: URI`): the person timeline takes its place URIs from it (see Person reconciliation), so the timeline needs no second, normalized file.
- `--geonames` is optional: without it the added places get no coordinates (a warning says so).
- `--timeline /path/to/timeline.rdf --timeline-out /path/to/timeline_normalized.rdf` still rewrites the place IRIs of an existing timeline RDF (for a timeline mapped without `place_uris.yaml`). Both options are required together.
- `--reconcile` points to `place_reconciliation.yaml` in the registries folder. Its `reconcile:` section maps a source place id to an existing entity URI, so that place adds its missing names to that entity instead of creating a new one (for example, `tiberius-s-villa-in-sperlonga` → `site/1`). Places that are not listed are also matched by their English or Italian label against existing labels.
- Its `geonames:` section pins a source place to a GeoNames id when the name is ambiguous (for example, `italy` → `3175395` and `marburg` → `2873759`). Add an entry there when a place resolves to the wrong location.
- New places get `place/N`, continuing after the highest number. With `--ids` the URI is stored in `place_ids.yaml` under the source place id and reused on later runs, so a place keeps its URI when places are added before it in the texts; commit the registry with the data.
- In `lynx run places` the places are those of the entity timeline of the dataset `texts` in `places.yaml` (`person`) and the values of the fields of `places.names` (`dataset` exported into the run, its main XML or `file`; or a `path`, globs allowed, `optional`), written once each to `4_places/<unit>/places.xml` (or `places_xml` in `places.yaml`). A field value is keyed in `place_uris.yaml` by `place_key` (`"Graz (Austria)"` → `graz-austria`) and resolved by its name without the parenthesis; `lang: it` names keep their Italian label, get the GeoNames name as English label and prefer places in Italy. A place matching a place added earlier in the same run, by label or GeoNames id, gets the same URI (also recorded in `place_ids.yaml`). The registries are those of `lynx.yaml`. `places` runs before `person` in `lynx.yaml`.
- `lynx run person` sets `uri` on the timeline places and on `birth_place` / `death_place` of the persons from that table; `e21_timeline.yaml` and `e21_persons.yaml` map them to the E53 URI without adding labels.
- The script is idempotent: running it again on its own output adds nothing new.
- `--translation-model` selects another Hugging Face translation model.

Tests for this step: `uv run python -m unittest discover -s tests`.

## Code layout

See [Repository layout](#repository-layout). `lynx.cli` parses the command; `lynx.pipeline.project` reads `config/lynx.yaml` and the dataset files, and `lynx.pipeline.run` runs the stages by calling the functions of the stage packages directly: `lynx.ingest` (`export`: options and orchestration of the export, `google_drive`: downloads and authentication, `source_xml`: worksheet to source XML, `xslt_runner`: stylesheets and exports), `lynx.entities` (`integration`: entity JSON, `tables`: per-domain entity files, `lists`: persons and places of the timeline), `lynx.persons` (`reconciliation`, `ids`, `merge`, `enrich`), `lynx.rdf` (`mapper`: the mapping engine) and `lynx.places` (`missing`, `ids`). `lynx.paths` holds the repository folders.

## Tests

From the repository root:

```bash
uv run python -m unittest discover -s tests
```

## Dependencies

The project is managed with [uv](https://docs.astral.sh/uv/) and Python 3.12 (see `.python-version`). From the repository root, create the environment and install the locked dependencies from `pyproject.toml` and `uv.lock`:

```bash
uv sync
```

`uv sync` also installs the `lynx` command into the environment: run it with `uv run lynx ...` (or `PYTHONPATH=src python -m lynx ...`).

Entity extraction has separate dependencies; see the [entity-extraction project](https://github.com/matteoLorenzini/entity-extraction).