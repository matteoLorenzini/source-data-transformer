# Tutorial: from the Excel sheet to RDF

This guide explains how to run the whole Lynx pipeline: from the spreadsheet (Excel, CSV or Google Sheets) to the CIDOC-CRM RDF files, through entity extraction from the texts, reconciliation of persons and places, and enrichment from GND and Wikidata.

Everything goes through a single command, `lynx`. For everyday work three subcommands are enough (section 0); the rest of this guide explains what they do inside and how to run the stages by hand.

## 0. Everyday work: `lynx aggiorna`, `lynx stato`, `lynx pubblica`

```bash
uv run lynx aggiorna      # redo everything that changed, with what follows from it
uv run lynx stato         # what is up to date, what is not, data warnings
uv run lynx pubblica      # the files to load into ResearchSpace, with LEGGIMI.txt
```

`lynx aggiorna` looks at every dataset of `lynx.yaml`, in order, and runs it only if its inputs changed since the last time: its sources (Excel, CSV), stylesheet, mappings and configuration, and the datasets it uses (the places for the person timeline, the persons for the artwork authors). A change upstream re-runs what depends on it. Per dataset it also runs what the dataset configuration asks for:

- `workbook:` the Excel of the Schede US (one sheet per trench), converted into the CSV of the dataset when it changes (Unique_ID kept, new ones generated);
- `after.matrix:` the Harris Matrix after the RDF;
- `after.documentation:` the excavation documentation (photos, records), also when only its folders changed: write the folders once in the dataset file.

If anything ran, the reconciliation and the SHACL check follow, then a summary. `lynx aggiorna person` runs only those datasets, `--tutto` runs everything, `--offline` uses no web services. What ran is kept in `output_data/.lynx-stato.json`: the first time everything runs once.

`lynx pubblica` puts in `output_data/pubblica/` the RDF of the latest runs (datasets, Matrix, documentation, reconciliation) with stable names, and three steps for ResearchSpace (the upload stays by hand), written in `LEGGIMI.txt`:

1. `1-svuota.rq` in the SPARQL editor: removes what the previous upload of these files put there (the graphs `file://<name>.rdf-<date>` of the upload page);
2. upload all the `.rdf` files;
3. `3-dopo-il-caricamento.rq`: the sets of the knowledge maps.

When the documentation changed, `LEGGIMI.txt` also gives the `rsync` commands for images and documents (server paths: `server:` in `lynx.yaml`).

Where things are set: the raw data repository in `paths: lynx_dataset:` and the results folder in `output_dir:` of `config/lynx.yaml`; the sources of each dataset in `config/datasets/<dataset>.yaml`. If `config/local/lynx.yaml` exists (your own copy, see [local configuration](#local-configuration)) it is used without `--config`; `lynx stato` shows which file is in use.

## Contents

0. [Everyday work: `lynx aggiorna`, `lynx stato`, `lynx pubblica`](#0-everyday-work-lynx-aggiorna-lynx-stato-lynx-pubblica)
1. [How the pipeline is built](#1-how-the-pipeline-is-built)
2. [Installation](#2-installation)
3. [First check](#3-first-check)
4. [The full path, step by step (`person` dataset)](#4-the-full-path-step-by-step-person-dataset)
5. [Review: confirming candidates and making corrections](#5-review-confirming-candidates-and-making-corrections)
6. [The other datasets](#6-the-other-datasets)
7. [All together: `lynx run --all`](#7-all-together-lynx-run---all) — [7.1 Authorities and validation of the whole graph](#71-authorities-and-validation-of-the-whole-graph) — [7.2 Harris Matrix](#72-harris-matrix-of-the-excavations-lynx-matrix) — [7.3 Excavation documentation](#73-excavation-documentation-lynx-documentation) — [7.4 WebGIS layers](#74-webgis-layers-lynx-gis)
8. [Publishing a version in `processed_data`](#8-publishing-a-version-in-processed_data)
9. [Adding a dataset or a mapping](#9-adding-a-dataset-or-a-mapping)
10. [Running the stages by hand](#10-running-the-stages-by-hand)
11. [Common problems](#11-common-problems)
12. [Command cheat sheet](#12-command-cheat-sheet)

---

## 1. How the pipeline is built

### The three repositories

```text
work/
├── source-data-transformer/   the code: lynx command, XSLT, YAML mappings, configuration
├── lynx_dataset/              the data: raw_data/, registries/, processed_data/
└── entity-extraction/         entity extraction from the texts (GLiNER)
```

By default, `config/lynx.yaml` looks for the other repositories in `../lynx_dataset` and `../entity-extraction`. They can be elsewhere: use [local configuration](#local-configuration) to set your own paths.

### The stages

```text
 Excel / CSV / Google Sheets                         (lynx_dataset/raw_data)
          │
          │  0. entity extraction (only with --extract)  → JSON cache + timeline XML
          ▼
 1. sources   sheet → CSV + XML (XSLT), entities attached to the rows
          ▼
 2. persons   timeline reconciliation (persons and place URIs) → one persons XML → GND/Wikidata
          ▼
 3. rdf       XML → RDF with the YAML mappings (CIDOC-CRM)
          ▼
 4. places    places of the texts: reconciled with the E53 or added from GeoNames (places dataset only)
          ▼
 5. publish   copy of the RDF to lynx_dataset/processed_data (only on request)
```

Each dataset (`places`, `person`, `artwork`, `artifacts`, `stratigraphic_unit`, `archival_unit`) is described by a file in `config/datasets/`, which says which sources to read, which XSLT to use, which mappings to apply and which stages are needed. Stages a dataset does not use are skipped.

Three datasets depend on one another, and `lynx run --all` runs them in this order:

```text
places ──(URIs of all places, place_uris.yaml)──► person ──(Unique_IDs of the authors, person_uris.yaml)──► artwork
```

- `places` collects all places in a single file, `e53_with_places.rdf`: places and sites, places named in the texts, places of birth and death of the persons and of the artwork authors. It reads them directly from the sources (extraction timeline, persons sheet, artworks sheet), so it does not depend on a previous run of the other datasets.
- `person` decides the Unique_IDs of all persons: sheet rows, persons in the texts and artwork authors. It gets the authors by exporting the artworks sheet itself, with the same XSLT as `artwork`. It produces **a single** timeline (`e21_timeline.rdf`), whose places point to the same `E53_Place` entities as `e53_with_places.rdf`.
- `artwork` gives each author the Unique_ID decided by `person`: in `e22` the author is `person/{Unique_ID}`, the same IRI it has in `e21_persons.rdf`.

### Who writes where

| Folder | Written by | Contents |
| --- | --- | --- |
| `lynx_dataset/raw_data/` | you, by hand | The sources. `lynx` only reads them; with `--extract` it also updates the entity cache and timeline. |
| `lynx_dataset/registries/` | `lynx run`, checked by you | The identity decisions: IDs of persons and places, reconciliations, GND/Wikidata IDs. |
| `lynx_dataset/processed_data/` | only `lynx run --publish` | The released versions of the RDF. |
| `source-data-transformer/output_data/` | `lynx run` | The results of every run. Not committed to the repository. |

---

## 2. Installation

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

### 2.1 Cloning the repositories

```bash
mkdir -p ~/work && cd ~/work
git clone https://github.com/matteoLorenzini/source-data-transformer.git
git clone https://github.com/matteoLorenzini/lynx_dataset.git
git clone https://github.com/matteoLorenzini/entity-extraction.git
```

### 2.2 Installing the dependencies

```bash
cd ~/work/source-data-transformer
uv sync

cd ~/work/entity-extraction
uv sync
# or, CPU only:
# uv sync --extra-index-url https://download.pytorch.org/whl/cpu
```

From here on, all `lynx` commands are run inside `source-data-transformer`, with `uv run lynx ...`.

### Local configuration

The shipped configuration uses paths relative to the repository root, not to a particular user's home folder. To keep machine-specific paths and dataset definitions out of Git, create local copies once:

```bash
mkdir -p config/local
cp config/lynx.yaml config/local/lynx.yaml
cp -R config/datasets config/local/datasets
```

In `config/local/lynx.yaml`, set your own paths and point `datasets_dir` at the local copies:

```yaml
paths:
  lynx_dataset: /path/to/your/data
  entity_extraction: /path/to/your/entity-extraction
datasets_dir: config/local/datasets
```

Keep the remaining settings in the copied file. Edit the desired files in `config/local/datasets/` to change individual sources or define additional datasets; add their names to `datasets` in the local project file to include them in `--all`. Cross-dataset references use these local files too. The whole directory is ignored by Git; do not repeat the copy commands over edited files.

When `config/local/lynx.yaml` exists, every `lynx` command uses it without options (`lynx stato` shows the file in use); `--config` chooses another file:

```bash
uv run lynx stato                                   # uses config/local/lynx.yaml if it exists
uv run lynx --config config/lynx.yaml stato         # the shipped configuration
```

Copy the new settings of `config/lynx.yaml` into your copy when they appear (e.g. `server:` for `lynx pubblica`).

Relative paths in either configuration, including `datasets_dir`, are resolved from the repository root; `--source` paths are relative to the current directory. `lynx list` displays resolved absolute paths for the current machine. A missing `datasets_dir` is an error, not a fallback to the shipped files.

On first use two models are downloaded from Hugging Face; they then stay in the cache:

- `urchade/gliner_multi-v2.1`: entity extraction (only with `--extract`);
- `Helsinki-NLP/opus-mt-en-it`: translation of place names in the places stage.

### 2.3 GeoNames (places stage only)

```bash
mkdir -p ~/.cache/geonames && cd ~/.cache/geonames
wget https://download.geonames.org/export/dump/allCountries.zip
unzip allCountries.zip        # creates allCountries.txt (about 1.5 GB)
```

The path is set in `config/lynx.yaml` under `geonames:`. Without this file the places stage still runs, but the added places have no coordinates (the report says so).

### 2.4 Contact for Wikidata

Wikidata asks clients of the service to identify themselves. In `config/lynx.yaml`:

```yaml
wikidata_contact: "your-contact@example.org"
```

Alternatively, use the `PERSON_ENRICH_CONTACT` environment variable. Without a contact the repository address is used, but with a contact you get fewer 429 errors (too many requests).

### 2.5 Google Sheets (only if the sources are online)

A sheet readable by anyone with the link needs nothing. For a private sheet, before `lynx run`:

```bash
export GOOGLE_ACCESS_TOKEN="<OAuth2 token with access to the sheet>"
```

`uv run lynx export --credentials-help` explains the alternatives, including the service account.

---

## 3. First check

```bash
cd ~/work/source-data-transformer
uv run lynx list
```

It shows the output folder, the registries folder and, for each dataset, the sources, the stages and the mappings. If a path is wrong, this is where you see it.

```bash
uv run lynx registries
```

It tells you where the registries are (normally `../lynx_dataset/registries`) and which ones already exist.

```bash
uv run lynx run person --dry-run
```

It shows every step with the exact commands, **without writing anything**. It is worth running every time you change the configuration.

---

## 4. The full path, step by step (`person` dataset)

The `person` dataset uses every stage, so it is the best case for understanding the pipeline. Its configuration is in `config/datasets/person.yaml`.

Since `person` reads the place URIs from the latest run of `places`, the first time run that first:

```bash
uv run lynx run places
```

### 4.1 The source

In `person.yaml`:

```yaml
sources:
  - ${lynx_dataset}/raw_data/Sperlonga_Project/csv/Person/Person.csv
stylesheet: xslt/person.xsl
```

A source can be:

| Source | Example |
| --- | --- |
| Excel file | `${lynx_dataset}/raw_data/.../Person.xlsx` |
| a single worksheet of an Excel file | `${lynx_dataset}/raw_data/.../Person.xlsx::Foglio1` |
| CSV (UTF-8) | `${lynx_dataset}/raw_data/.../Person.csv` |
| Google Sheets | `https://docs.google.com/spreadsheets/d/<id>/edit` |
| several files | `${lynx_dataset}/raw_data/Sabaudia_Project/csv/US/US_data_SAS*.csv` |

For a single run you can use another source without touching the configuration:

```bash
uv run lynx run person --source ~/Downloads/Person.xlsx
```

### 4.2 Entity extraction (`--extract`)

Extraction reads the free-text columns listed in `entities.fields` (`Biography`, `Role`, `Contribution`) and finds persons, places, organizations, dated roles, events and works. It updates two files in `lynx_dataset`:

```yaml
entities:
  fields: [Biography, Role, Contribution]
  json: ${lynx_dataset}/raw_data/Sperlonga_Project/xml/Person/Person_entities.json
  timeline: ${lynx_dataset}/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml
```

- `Person_entities.json` is the extraction **cache**, with one entry for each text cell.
- `Person_entities_timeline.xml` is the **timeline**: one `<person>` for each sheet row, with the entries of the biography ordered by date (events, roles, works, birth, death) and, inside each entry, the persons (`<participant>`) and places (`<place>`) mentioned.

Extraction **does not start on its own**: it needs `--extract`.

```bash
uv run lynx run person --extract
```

Any source works: Excel, CSV or Google Sheets. The extraction model only reads `.xlsx` files, so `lynx` first copies a CSV into an Excel file inside the run folder (`1_xml/Person/Person_for_extraction.xlsx`). From Google Sheets the whole file is needed: no `gid=` in the URL, and the worksheet is given with `::SheetName`.

Without `--extract` the pipeline uses the cache and the timeline already present. This is the normal case when the texts have not changed.

The cache makes later runs fast: only new or changed cells are analysed. For finer options (redo everything, drop cells that no longer exist, change model or threshold) run the extraction directly in `entity-extraction`:

```bash
cd ~/work/entity-extraction
uv run python extract_entities.py --file ~/Downloads/Person.xlsx \
  --fields Biography Role Contribution \
  --output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities.json \
  --xml-output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml \
  --dry-run          # then without --dry-run; other options: --refresh, --prune, --threshold 0.4
```

After the extraction, read through the timeline and commit the two files in `lynx_dataset`.

### 4.3 Stage 1, sources: from the sheet to XML

For each worksheet of the file, `lynx`:

1. saves the worksheet as CSV;
2. turns it into XML (one `<row>` per row, one `<cell>` per column);
3. applies the dataset's XSLT (`xslt/person.xsl`);
4. attaches the entities of the cache to the rows and writes `Person_entities.xml`, reconciling the persons mentioned with those of the sheet.

Result in `output_data/person/<date_time>/1_xml/Person/`:

```text
Person.csv  Person.xml  Person_relations.xml  Person_entities.xml
Person_entities_person_candidates.csv     # possible matches to check
Person_sample.xml  Person_relations_sample.xml
```

### 4.4 Stage 2, persons: timeline, persons in the texts, one XML

**a) Persons in the texts.** From the timeline, `lynx` derives `persons.xml`: the persons who have a biography (`subject="true"`, with their occupation) and everyone mentioned in the entries, once each, in the order in which they appear. It is written on every run, so it always matches the latest extraction: a new person in the texts reaches the RDF without you having to update anything by hand. (The places of the texts are derived by the places stage, see section 6.)

**b) Timeline reconciliation.** The timeline is the source of `e21_timeline.rdf`, and persons appear in it inside events with the id from the text (`<participant id="friedrich-matz">`). This step gives each of them the same Unique_ID they will have in `persons_merged.xml`; without it, the timeline would create a second node with another URI for the same person. It neither adds nor removes persons. Each `<participant>` is linked to a person of the sheet. In order:

1. the rule written in `registries/person_reconciliation.yaml` (`reconcile:`), if any;
2. an identical name after normalization (case, accents, punctuation, "Surname, Name" order);
3. otherwise no link. Doubtful cases (initials, similar names, homonyms) end up in `timeline_person_candidates.csv` and are **not** linked automatically.

Names listed under `distinct:` are never linked. Anyone not in the sheet gets their Unique_ID from the `person_ids.yaml` registry (point d), the same one used in the merge. In the report the `Timeline` line summarizes: how many participants are linked to the sheet, how many have the ID from the registry, how many have candidates to check.

**Timeline places.** In the same step every `<place>` of the timeline gets the URI given to it by the latest run of `places` (`place_uris.yaml`): `place/5` for Marburg, `site/1` for Tiberius's villa, and so on. `e21_timeline.rdf` uses these URIs directly, so there is a single timeline and its places are the same `E53_Place` entities as `e53_with_places.rdf`. In `person.yaml`:

```yaml
entities:
  place_uris: ${output_dir}/places/latest/4_places/*/place_uris.yaml
```

If `places` has never been run in that output folder, `person` stops and tells you which command to run first. If the timeline contains a place that `places` does not know (for example after an `--extract` run after `places`), that place stays `place/<id>` and the report says so: run `uv run lynx run places person` again. The report summarizes with the line `Places [Person]: N places of the timeline with their E53 URI`.

The same goes for the **places of birth and death** of the persons (`birth_place`, `death_place` in `persons_enriched.xml`): after enrichment they get the URI from `place_uris.yaml`, looked up by the exact text of the field ("Graz (Austria)" → `place/3`), and `e21_persons.rdf` uses them. The report: `Places [Person]: N birth / death places with their E53 URI`. On linked places the mapping adds no labels: names and labels are those of `e53_with_places.rdf`.

**c) Merge.** The persons of all sources become a single list, `persons_merged.xml`. The sources, in order of priority:

| Source | From | Type in the result |
| --- | --- | --- |
| the Person sheet | `1_xml/Person/Person.xml` | `sheet` |
| the persons in the texts | `2_persons/Person/persons.xml` (point a) | `text` |
| the artwork authors | `person.xml` written by `artwork.xsl`: `person` exports the artworks sheet itself into `2_persons/Person/artwork_export/` | `artwork` |

Additional lists are configured in `person.yaml`, under `persons.lists`. A list is a file (wildcards, `*`, are allowed) or a file produced by the export of another dataset:

```yaml
persons:
  lists:
    - dataset: artwork        # exports the sources of artwork.yaml inside this run
      file: person.xml        # and reads the file written by its XSLT
```

This way `person` does not depend on a previous run of `artwork`, and the authors always match the current artworks sheet. If a list is missing, `person` stops with an error: no person disappears from the RDF without you noticing.

In the merge:

- the same person found in several sources becomes a single `<person>`;
- each field records where it comes from (`source="sheet"`, `"text"`, `"artwork"`);
- if two sources give different values, the first in order of priority wins (the sheet above all), and the difference is recorded in `persons_merged_conflicts.csv`.

**The IDs for the other datasets.** After the merge, `person` writes `person_uris.yaml`: for each name (and name variant) the Unique_ID of the person, for example `giovanni-fattori: 'b6fba18eeb63'`. `artwork` uses it for its authors (section 6). A name that belongs to two different persons is left out of the table, and the report says so.

**d) Unique_ID.** Anyone in the sheet keeps their `Unique_ID`. Anyone not in it gets a random 12-character ID (e.g. `88156b803a97`), saved in `registries/person_ids.yaml` and **reused on every run**. The ID is part of the URI (`person/{Unique_ID}`), so it must never be changed or deleted.

**e) GND + Wikidata enrichment.** For each person, `lynx` looks up the GND and Wikidata identifiers and **fills only the empty fields**: dates and places of birth and death, occupation, labels in the languages of `persons.languages` (`it, en, de`).

- A reliable match (compatible name and years, a single candidate) is recorded in `registries/person_authorities.yaml` and from then on used without searching again.
- An uncertain match goes to `persons_authority_candidates.csv`, and the person is not enriched until you decide.
- Values that differ from those already present remain those of the source and are recorded in `persons_enriched_conflicts.csv`.
- GND and Wikidata answers are saved in `output_data/person/cache/authorities.json`, so a second run does not repeat the same requests.

Without a network, or to make no requests:

```bash
uv run lynx run person --offline      # uses only the registry and the cache
```

Result in `2_persons/Person/`:

```text
persons.xml                           persons in the texts
artwork_export/                       export of the artworks sheet (for the authors, person.xml)
timeline_reconciled.xml               timeline with the participants' Unique_IDs and the place URIs
timeline_person_candidates.csv
persons_merged.xml                    all persons, once each
person_uris.yaml                      name → Unique_ID, for the other datasets (artwork)
persons_merged_person_candidates.csv
persons_merged_conflicts.csv
persons_enriched.xml                  persons_merged + GND/Wikidata data  → goes to RDF
persons_authority_candidates.csv
persons_enriched_conflicts.csv
```

### 4.5 Stage 3, rdf: CIDOC-CRM mapping

Each YAML mapping in `mappings/` turns an XML file into RDF. In `person.yaml`:

```yaml
mappings:
  e21_persons.yaml: persons     # persons_enriched.xml → E21_Person, names, birth/death, owl:sameAs GND/Wikidata
  e21_timeline.yaml: timeline   # timeline_reconciled.xml → events, roles, works of the biography, with the E53 places
```

In the timeline, the beginnings and ends of events (`P82a` / `P82b` of the `E52_Time-Span`) are `xsd:date`, like the dating of the artworks: they can be filtered by interval.

The value after the colon says which XML to use:

| Input | File |
| --- | --- |
| `main` | the sheet XML (`1_xml/<sheet>/<sheet>.xml`) |
| `relations` | `<sheet>_relations.xml` |
| `entities` | `<sheet>_entities.xml` |
| `timeline` | `2_persons/.../timeline_reconciled.xml` |
| `persons` | `2_persons/.../persons_enriched.xml` (or `persons_merged.xml` if there is no enrichment) |

The format is chosen with `format:` in the dataset file or, for a single run, with `--format turtle` (or `xml`, `trig`, `nt`, `nquads`).

Result: `3_rdf/Person/e21_persons.rdf` and `e21_timeline.rdf`.

### 4.6 The report and the results folder

```text
output_data/person/
├── 2026-12-01_103354/
│   ├── 1_xml/Person/...
│   ├── 2_persons/Person/...
│   ├── 3_rdf/Person/e21_persons.rdf, e21_timeline.rdf
│   └── report.md
├── latest -> 2026-12-01_103354
└── cache/authorities.json
```

`report.md` summarizes the run: how many persons were found in the texts and how many timeline places have the E53 URI, how many persons there are in total and from which sources, how many GND/Wikidata links, how many triples per file, the warnings, and **which CSV files contain something to check and in which registry to confirm it**. It is the first thing to open after every run. `latest` always points to the most recent one.

To write the results to another folder, see 4.7.

### 4.7 Changing the output folder

By default the results go to `output_data/`, inside `source-data-transformer`. There are two ways to change this.

**Always:** change `output_dir` in `config/lynx.yaml`.

```yaml
output_dir: ~/lynx_output        # instead of output_data
```

**For a single run:** add `--output-dir` to `lynx run`.

```bash
uv run lynx run person --output-dir ~/lynx_output
uv run lynx run --all --output-dir ~/lynx_output
```

Three things to know:

- **Relative paths.** Both `output_dir` and `--output-dir` start from the root folder of `source-data-transformer`, not from the folder you are in: `--output-dir test` writes to `source-data-transformer/test`. To be safe, use an absolute path or one starting with `~`.
- **One folder for places, person and artwork.** `person` looks for the place URIs in the latest run of `places`, and `artwork` looks for the authors' Unique_IDs in the latest run of `person`, always inside the output folder. Run these three datasets with the same folder; if you change it in `lynx.yaml` the problem does not arise. Otherwise the dataset that cannot find the data stops and tells you which one to run first.
- **The GND and Wikidata cache.** It is in `<output folder>/person/cache/authorities.json`. For a new folder, move it there, so requests already made are not repeated:

```bash
mkdir -p ~/lynx_output/person
mv output_data/person/cache ~/lynx_output/person/
```

`uv run lynx list` shows the folder in use on the `Output:` line.

---

## 5. Review: confirming candidates and making corrections

The pipeline never guesses: you decide the doubtful cases, by writing in the registries in `lynx_dataset/registries/`. The cycle is always the same:

```text
lynx run  →  open report.md  →  check the CSV files  →  write in the registry  →  lynx run  →  commit the registries
```

The registries:

| File | What it decides | Written by |
| --- | --- | --- |
| `person_ids.yaml` | the Unique_ID of persons outside the sheet | `lynx run` (do not change the IDs) |
| `person_reconciliation.yaml` | which names are the same person as in the sheet, and which are not | you |
| `person_authorities.yaml` | the GND and Wikidata ID of each person | `lynx run` and you |
| `place_reconciliation.yaml` | which places in the texts are existing places; the GeoNames ID of ambiguous names | you |
| `place_ids.yaml` | the URI of the places added from GeoNames | `lynx run` (do not change the URIs) |

### 5.1 Possible person matches

Files: `timeline_person_candidates.csv`, `persons_merged_person_candidates.csv`, `1_xml/.../Person_entities_person_candidates.csv`.

Columns: `name` (as it appears in the source), `method` and `score` (why it is a candidate), `candidate_unique_id` and `candidate_name` (the proposed person of the sheet).

**It is the same person.** Add a line to `reconcile:` in `registries/person_reconciliation.yaml`. The key can be the name as it appears or the extracted id:

```yaml
reconcile:
  "Rossi, G.": PER_0042
  person-g-rossi: PER_0042
```

**It is not the same person (homonym).** Add it to `distinct:`, so it is never proposed again:

```yaml
distinct:
  - person-mario-bianchi
```

**A person outside the sheet must be linked to a sheet row.** Here too, `reconcile:` is enough. The random ID in `person_ids.yaml` remains, but is no longer used.

### 5.2 GND / Wikidata candidates

File: `persons_authority_candidates.csv`.

Columns: `uri` (the Unique_ID), `name`, `authority` (`gnd` or `wikidata`), `candidate_id`, `candidate_name`, `years`, `description`, `reason` (why it was not accepted automatically).

In `registries/person_authorities.yaml`, the key is the Unique_ID:

```yaml
'1000': {gnd: '117732974', wikidata: 'Q102913'}   # confirm both
'88156b803a97': {wikidata: 'Q1682894'}             # Wikidata only
'101c14dcb2f2': {wikidata: none}                   # do not search Wikidata
'b6fba18eeb63': none                               # never enrich this person
```

Entries added automatically are already in the file: check them, and correct a wrong ID by hand.

### 5.3 Conflicts

Files: `persons_merged_conflicts.csv` and `persons_enriched_conflicts.csv`.

Columns: `field`, `kept_value` and `kept_source` (the value kept), `other_value` and `other_source` (the one discarded).

There is no registry for conflicts: if the kept value is wrong, correct the **source** (the sheet in `raw_data/`) and run again.

### 5.4 Places

Each place (from the texts or from a field such as `Birth_place`) is looked up, in order:

1. in `reconcile:` of `registries/place_reconciliation.yaml`;
2. among the English and Italian names of the places already in the RDF (`Graz` → `place/3`);
3. among the places added in the same run, by name or by GeoNames identifier: "Rome" in the texts and "Roma" for an author are the same place;
4. in `registries/place_ids.yaml`, if it was already added in a previous run;
5. if it is nowhere, it is added as a new `place/N`, with the number following the highest one used, and recorded in `place_ids.yaml`.

This way a place keeps its URI even when new places appear before it in the texts. The name used is the text of the field without the part in parentheses ("Graz (Austria)" → "Graz"). For Italian names (`lang: it`) the GeoNames search prefers places in Italy ("Roma" is Rome, not Roma in Queensland) and the place gets the GeoNames name as its English label ("Firenze" → "Florence"). Among records with the same name the city comes before the administrative divisions named after it: "Firenze" is the city (its point in the centre), not the province or the comune, which have more inhabitants; a region still comes before a hamlet with its name ("Toscana"), and a country is found by any of its names ("Italy"). The final URI of every place, however it was found, is written in `4_places/places_and_sites/place_uris.yaml`, which `person` uses for the timeline (4.4).

```yaml
# place_reconciliation.yaml
reconcile:          # id of the place in the texts → existing RDF entity
  tiberius-s-villa-in-sperlonga: http://www.lynx.com/resource/site/1
geonames:           # ambiguous name → GeoNames id of the right place
  marburg: 2873759
```

```yaml
# place_ids.yaml (written by lynx run)
italy: http://www.lynx.com/resource/place/4
marburg: http://www.lynx.com/resource/place/5
```

If a place got the wrong coordinates (a namesake in another country), pin it with `geonames:`. If an added place is actually an existing site, add it to `reconcile:`. After every change to the place registries, run `places` and then `person` again, so the timeline also gets the new URIs.

### 5.5 Running again and saving

```bash
uv run lynx run places person artwork
cd ../lynx_dataset
git add registries && git commit -m "Reconciliation and authority confirmations" && git push
```

The registries decide the URIs: they always go into the repository, together with the data they refer to.

---

## 6. The other datasets

They work the same way but use fewer stages.

| Dataset | Source | Stages | Mapping → RDF |
| --- | --- | --- | --- |
| `artwork` | `raw_data/artwork_ansaldi/csv/artwork.xlsx` | sources → prepare (authors, dates, images) → rdf | `e22.yaml` (E22 artworks) |
| `places` | `raw_data/Places_and_Sites/xml/places_and_sites.xml` (ready-made XML) + places of the extraction timeline of `person` | sources → rdf → places | `e53.yaml` (E53 places) + added places |
| `artifacts` | `raw_data/Sperlonga_Project/csv/Scheda_Catalogo/Scheda_Catalogo_-_Scheda_Catalogo.csv` | sources → rdf | `e18.yaml` (E18 objects), `e18_relations.yaml` |
| `stratigraphic_unit` | `raw_data/Sabaudia_Project/csv/US/US_data_SAS*.csv` (one run per file) | sources → rdf | `a8_a2.yaml`, `a8_a2_relations.yaml` |
| `archival_unit` | `raw_data/archival_magnani/xlsx/*.xlsx` (one file per archival unit, combined into a single XML) | sources → prepare (IDs, dates) → rdf | `e78_archival_unit.yaml` (E78 units and E22 components, SARI model) |

```bash
uv run lynx run artwork
uv run lynx run places
uv run lynx run artifacts
uv run lynx run stratigraphic_unit
uv run lynx run archival_unit
```

The `artifacts` dataset was previously named `scheda_catalogo`. Its source paths and RDF URIs are unchanged; new runs are written under `<output_dir>/artifacts/`, while earlier runs remain under `<output_dir>/scheda_catalogo/`.

The US records are kept in an Excel file with one sheet per trench (`US_data_SAS1`, `US_data_SAS3`, ...). `lynx us-workbook` writes the CSV files the dataset reads:

```bash
uv run lynx us-workbook ~/Scaricati/US_Digitale_Rilevamento.xlsx --out ../lynx_dataset/raw_data/Sabaudia_Project/csv/US
```

The `Unique_ID` of the US already in those CSV files is kept, new US get the next free numbers; "X" in *Naturale/Artificiale/Positiva/Negativa* becomes the word, as in the CSV; date cells that Excel read as month/day are written back as day/month (`--keep-dates` to keep them). Sheets whose name does not start with `US_` (e.g. `Valori_predefiniti`) are skipped.

The `stratigraphic_unit` dataset was previously named `us_sabaudia`. Its source paths and RDF URIs are unchanged; new runs are written under `<output_dir>/stratigraphic_unit/`, while earlier runs remain under `<output_dir>/us_sabaudia/`.

The `archival_unit` dataset was previously named `archival_magnani`. Its source paths and RDF URIs are unchanged; new runs are written under `<output_dir>/archival_unit/`, while earlier runs remain under `<output_dir>/archival_magnani/`. When multiple workbooks are combined, the combined XML is now named `archival_unit.xml`.

**Artwork and authors.** Next to the artworks XML, `xslt/artwork.xsl` also writes the list of authors (`person.xml`), with place and date of birth and death taken from the `Autore` field. The authors become persons of the `person` dataset, which exports the artworks sheet itself (4.4 c). Then, in `artwork`, each `<Autore>` gets the Unique_ID that `person` gave it (from `person_uris.yaml` of the latest `person` run), and `e22.yaml` maps it as `person/{Unique_ID}`: the same IRI as in `e21_persons.rdf`, so artworks and persons are linked. In `artwork.yaml`:

```yaml
person_links:
  file: ${output_dir}/person/latest/2_persons/*/person_uris.yaml
  elements: [Autore]
```

This is why `person` must run **before** `artwork`. If `person` has never been run in that output folder, `artwork` stops and says so. An author unknown to `person` stays `actor/<name>` and the report says so: this happens if the artworks sheet changed after the latest run of `person`, and running `uv run lynx run person artwork` again is enough. Whenever the artworks file changes, always run `person` and then `artwork`.

**Artwork: dates, measurements and photographs.** Before mapping, `artwork` prepares a copy of the artworks XML in `2_prepared/<sheet>/`, with the authors linked (above) and two more additions configured in `artwork.yaml`:

- **Cronologia → years.** `dates: {elements: [Cronologia]}` adds the `begin` / `end` attributes to `<Cronologia>`, and `e22.yaml` maps them as `E4_Period → P4_has_time-span → E52_Time-Span` with `P82a` / `P82b` in `xsd:date`, which can be filtered by interval. The expressions recognized (`lynx/ingest/dates.py`; they are Italian, as in the source data):

  | Cronologia | Interval |
  | --- | --- |
  | `1912`, `1912 ca.` | 1912 – 1912 |
  | `1850-1875`, `1850-75`, `1850/1875` | 1850 – 1875 |
  | `XIX secolo`, `sec. XIX`, `Ottocento` | 1800 – 1900 |
  | `prima` / `seconda metà del XIX secolo` | 1800 – 1850 / 1850 – 1900 |
  | `primo` / `secondo` / `terzo` / `ultimo quarto del XIX secolo` | 1800 – 1825 / 1825 – 1850 / 1850 – 1875 / 1875 – 1900 |
  | `inizio` / `metà` / `fine del XIX secolo` | 1800 – 1810 / 1840 – 1860 / 1890 – 1900 |
  | `XIX-XX secolo`, `fine XIX - inizio XX secolo` | 1800 – 2000, 1890 – 1910 |

  An unrecognized dating keeps only its label (`E4_Period`), with no time-span, and the report lists it: to handle it, add the format to `dates.py`.
- **Photographs.** `images: {folder, key: N._inv, element: Immagine}` adds to each artwork one `<Immagine>` for each file in the folder whose name starts with the inventory number (`d29-fronte.JPG`, `d29_.JPG`; case does not matter). `e22.yaml` maps them as `P138i_has_representation → E36_Visual_Item → pico:preview → rs:EX_File → rs:PX_has_file_name`, the same shape as `e18_immagini.rdf`, so ResearchSpace shows the image served by digilib. Two things must be done by hand: copy the same files, with the same names, into the digilib image folder; and avoid spaces in file names (`d29-nota manoscritta.JPG` → `d29-nota_manoscritta.JPG`), which must be encoded in the URL. Artworks without images are listed in the report. The `Fotografia opera` column is used only if it contains a file name (today it contains `#VALUE!`).
- **Measurements.** `P90_has_value` is `xsd:decimal`: `35,5` becomes `35.5`, so a range search works without `REPLACE` in the query. The mapping engine does this, with `datatype: xsd:decimal` on the literal (section 9). The label of the dimension keeps the original text.

**Archival_unit.** Each Excel file (`ES._Campione_D119_ASMagnani.xlsx`) is one archival unit: at the top the unit's card (row 1 `Unità archivistica - Nuova segnatura: D/119`, row 2 the description, row 3 `Vecchia segnatura` and `Cronologia`), then the table of its components, one per row (`N° ORDINE`, `SEGNATURA SOTTOUNITÀ`, `CARTIERA`, `DATI CAMPIONE`, `DESCRIZIONE - MOTIVO FILIGRANA`, `NOTE`, `FOTO 1–3`). A unit therefore has 1:n components. `archival.xsl` reads this layout (the table columns by header, not by position) and writes a `<unit>` with its `<component>` elements. `e78_archival_unit.yaml` follows the SARI fields of the *archival unit* (the field number is in the comments):

| Data | SARI field | Path |
| --- | --- | --- |
| unit | — | `E78_Curated_Holding` (`archival-unit/{ID}`) |
| component (row, N° ORDINE) | 25, 26 | unit `P46 → E22_Human-Made_Object` (`archival-component/{ID}`), type `P2 → E55` sample; the component `P46i →` unit |
| number of components | 27 | `P57` (`xsd:integer`) |
| new / old shelfmark (unit), order number, sub-unit shelfmark (component) | 1, 2 | `P1 → E42 → P190`, type `P2 → E55` |
| level (unit) | 273 | `P128 → E33 → P2 → E55` |
| description (unit), sample data, watermark motif, notes (component) | 188, 190 | `P129i → E33 → P190`, type `P2 → E55` |
| dating (unit) | 58, 59 | `P108i → E12 → P4 → E52 → P82a / P82b` (`xsd:dateTime`) |
| paper mill (component) | 60 | `P108i → E12 → P7 → E53` (`paper-mill/s-lorenzo`) |
| keeper (unit) | 138 | `P50 → E39` Archivio Storico Magnani |
| photographs (component) | 195 | `P138i → E36 → pico:preview → rs:EX_File` (`images_to_rdf.py --preset archival`) |

Options of the dataset file used here:

- `ids:` gives each unit and each component a **stable numeric ID**, saved in `registries/archival_ids.yaml` (to be versioned with the data). The URIs are `archival-unit/{ID}` and `archival-component/{ID}`, not built from the shelfmark or the order number, which become identifiers (`E42`): an order number repeats in every unit and a shelfmark may be corrected, while the ID stays and keeps the links of the graph. A component is identified by its unit and its order number (`B/8 | 7`); a new row gets the next number, rows already seen get theirs back. If a shelfmark is corrected in the sheet, the key in the registry must be corrected too, so that the record keeps its ID.
- `combine: true` merges the XML of all the files into one, so the run produces a single `e78_archival_unit.rdf`. Without `combine`, files with worksheets of the same name (`Foglio1`) go into folders also named after the file (`ES._Campione_B8_ASMagnani_Foglio1`).

The photographs are kept in a separate folder and are named `<order number>[.<n>]_<description>_<shelfmark>.jpg` (`07.3_TreLune_B8.jpg` → component 7 of B/8). They are linked by `images_to_rdf.py --preset archival`, which reads the component URIs from `e78_archival_unit.rdf`, makes the copies for digilib and writes `e78_immagini.rdf`.

**Places.** After the RDF of places and sites, stage 4:

1. collects the places in `4_places/places_and_sites/places.xml`, each once:
   - those named in the extraction timeline of the `texts` dataset (`person`, that is `Person_entities_timeline.xml`);
   - the names of the fields listed in `names`: `Birth_place` / `Death_place` of the persons sheet and of the artwork authors (`places` exports the two sheets itself), and the places in `persons_enriched.xml` of the latest `person` run, which include those added by GND/Wikidata (`optional`: on the first run it does not exist);
2. resolves them as described in 5.4;
3. adds the new ones as `E53_Place`, with English and Italian names and GeoNames coordinates;
4. writes `place_uris.yaml`, the URI of every place, which `person` uses for the timeline and for the places of birth and death.

```yaml
places:
  mapping: e53.yaml
  texts: person
  names:
    - dataset: person                 # persons sheet
      elements: [Birth_place, Death_place]
      lang: en
    - dataset: artwork                # artwork authors (person.xml from artwork.xsl)
      file: person.xml
      elements: [Birth_place, Death_place]
      lang: it
    - path: ${output_dir}/person/latest/2_persons/*/persons_enriched.xml
      elements: [birth_place, death_place]
      lang: it
      optional: true
```

The report summarizes where the places come from: `Places to resolve: 11 (7 from the texts of 'person', 1 from person, 3 from artwork, 0 from ...)`. A place that GND/Wikidata add to a person reaches the places file on the next run: the `person` report says so, and `uv run lynx run places person` is enough.

The storage locations of the artworks (`Collocazione`, `N. rastrelliera o scaffale`: "Lato finestra", "23") stay in `e22.rdf` as `location/...`: they are positions in the storeroom, not geographic places, and GeoNames would give wrong results.

This is why `places` must run **before** `person`. Result in `4_places/places_and_sites/`: `e53_with_places.rdf`, `places.xml` and `place_uris.yaml`. The places stage works only in RDF/XML (`format: xml`). To use another list of places, give it with `places_xml:` in the `places` section of `places.yaml`.

**Using the XML already exported.** If the sheet is missing or you do not want to export it again:

```bash
uv run lynx run artwork --from-xml          # uses the dataset's xml_sources
uv run lynx run artifacts --source ../lynx_dataset/raw_data/Sperlonga_Project/xml/Scheda_Catalogo/Scheda_Catalogo_-_Scheda_Catalogo.xml
```

---

## 7. All together: `lynx run --all`

```bash
uv run lynx run --all --dry-run     # check
uv run lynx run --all               # all datasets of config/lynx.yaml, in order
```

The order is that of `datasets:` in `config/lynx.yaml`: `places`, `person`, `artwork`, `artifacts`, `stratigraphic_unit`, `archival_unit`. `places` comes before `person`, which uses the place URIs; `person` comes before `artwork`, which uses the authors' Unique_IDs.

Options can be combined:

```bash
uv run lynx run --all --offline --format turtle
uv run lynx run --all --extract                  # redoes the extraction where configured (entities:)
uv run lynx run places person                    # only these two, in this order
```

If a dataset fails, `lynx` stops there, shows the error and says which datasets it had already completed: fix the problem and run again starting from that one. `LYNX_DEBUG=1` shows the full error:

```bash
LYNX_DEBUG=1 uv run lynx run person
```

### Recommended workflow when the data change

1. Update the sheet in `lynx_dataset/raw_data/` (or the Google Sheet).
2. If the biographical texts have changed: `uv run lynx run --all --extract`, then `uv run lynx run places person artwork`. The extraction happens inside `person`, that is after `places`: the second round gives the URI to the new places too (the `person` report lists them). If the texts have not changed, `uv run lynx run --all` is enough.
3. Open the `report.md` files in `output_data/<dataset>/latest/` and check the CSV files (section 5).
4. Write the decisions in the registries and run the affected datasets again (for places, persons and authors: `uv run lynx run places person artwork`).
5. Reconcile and validate the whole graph (section 7.1): `uv run lynx reconcile`, review, `uv run lynx validate`.
6. When the RDF is right, publish (section 8) and commit `lynx_dataset`: sources, entity cache and timeline, registries, `processed_data`.

### 7.1 Authorities and validation of the whole graph

Two commands work on the RDF of the **latest run of every dataset** together, so they apply to any dataset, present or future, without configuring it.

**`lynx reconcile`** links every person (E21) and every place (E53) to Wikidata, and through the Wikidata item to GND, VIAF, ULAN (persons), TGN and GeoNames (places).

```bash
uv run lynx reconcile --limit 50          # a first trial on 50 new entities
uv run lynx reconcile                     # everything; --kind person / --kind place, --offline, --no-llm
```

For each entity, in this order:

1. `authorities.yaml` (registry, see below): an `approved` entry is used as it is, a `rejected` one is skipped;
2. `person_authorities.yaml` (lynx persons enrich): confirmed ids are taken as approved;
3. an authority already in the RDF (`owl:sameAs`, or an E42 typed `lynx:wikidata` / `lynx:gnd` ...): approved;
4. otherwise a Wikidata search. A candidate is **approved** only when it is the single one of the right kind with the same name *and* a fact confirms it: a birth or death year (persons), coordinates within `max_km` (places). A single same-name candidate without that fact is **proposed**. When several candidates remain, the **language model** ranks them using the context (years, places, works, coordinates) and its choice is only **proposed**, with a confidence and a reason.

The model is set in `config/lynx.yaml` (`reconcile.llm`): by default a local model with [Ollama](https://ollama.com), so the data stay on your machine:

```bash
ollama pull qwen2.5:7b-instruct           # once; then Ollama runs on http://localhost:11434
```

`provider: openai` uses any OpenAI-compatible API (`url`, `model`, and `api_key_env` with the *name* of the environment variable that holds the key); `provider: none` or `--no-llm` leaves the ambiguous cases to the review only. Answers of Wikidata and of the model are cached in `output_data/reconcile/cache/`: a second run asks nothing new.

Output in `output_data/reconcile/latest/`:

| File | Content |
|---|---|
| `reconciliation.rdf` | `owl:sameAs` and E42 identifiers of the **approved** entries (same pattern as `e21_persons.yaml`), plus `owl:sameAs` between local URIs that share a Wikidata item. It also gives every person and place without one a **primary appellation** (E41 typed `primary_appellation`, `P190_has_symbolic_content` = the name, Italian first): it is the first label rule of ResearchSpace, so pages, searches and links show "Firenze" and not the value of an identifier ("6542285", "Q2044"). Load it into ResearchSpace like the other RDF files. |
| `review.csv` | proposed and ambiguous entities, with the candidates and the reason |
| `duplicates.csv` | same name, different URIs, no shared authority: possible duplicates between datasets |
| `report.md` | counts, requests, model calls |

**Review** in `registries/authorities.yaml` (one entry per entity URI): change `status: proposed` to `approved` or `rejected`; to choose another candidate of `review.csv`, write its `wikidata` id and `status: approved`. Run `lynx reconcile` again: the other ids of the chosen item are filled in, and the approved entries go into `reconciliation.rdf`. Approved and rejected entries are never changed by a run. Commit the registry with the data.

**`lynx validate`** checks the same RDF (and the latest `reconciliation.rdf`) with the SHACL shapes of `shapes/`:

```bash
uv add pyshacl                            # once
uv run lynx validate                      # or: uv run lynx validate archival_unit artwork
```

| Shapes | Checks |
|---|---|
| `common.ttl` | persons and places have a name and at most one Wikidata / GND / GeoNames link; identifiers have a value and a valid format (Q…, GND, VIAF…); time-spans: begin ≤ end, valid date types; dimensions: positive numbers with a unit |
| `archival.ttl` | units: signature, level, components, chronology, declared number of components; components: one unit, one order number, no repeated order number, image |
| `artwork.ttl` | title, inventory number (unique), author, dating, image |

Results go to `output_data/validate/latest/` (`validation.csv`, `report.md`) with messages in Italian that name the spreadsheet column. Severity: *errore* (sh:Violation: the command exits with 1, do not publish), *avviso* (sh:Warning), *info*. To check a new dataset, add a `shapes/<dataset>.ttl`: every file of the folder is used.


### 7.2 Harris Matrix of the excavations: `lynx matrix`

```bash
uv run lynx matrix                     # every dataset of lynx.yaml (only the US have sequence relations)
uv run lynx matrix stratigraphic_unit  # or only the stratigraphic units
```

The command reads the sequence relations of the US (*posteriore a* → `crm:P120i_occurs_after`, *anteriore a* → `crm:P120_occurs_before`) and the site of every US (`AP5i_was_partially_or_totally_removed_by` / `P7_took_place_at` an `E27_Site`; area, saggio, settore ... of the US are other places of the same excavation, inside the site), and computes one Harris Matrix per trench (saggio) of every site, plus the sequence of every US (the US up to three relations above and below it, laid out on its own for the US page):

- US that appear only in a relation, without a record of their own, are kept (dashed in the Matrix) and take the site of the US they are related to;
- relations that close a cycle (A after B … after A) contradict the rest of the sequence: the fewest relations that break all the cycles are set aside, drawn dashed in red and listed in `report.md` to be checked in the records;
- relations implied by longer chains are omitted (transitive reduction), as in a Harris Matrix;
- every US gets a level (the most recent at the top) and a position in its level that keeps crossings low; with the phase of the records (field *Fase*), the US of each phase stay in its band, drawn on the right as in a printed Matrix;
- the drawing follows the Harris convention: circles for positive US, squares for negative ones (a minus in the number, or "negativa" in the definition), orthogonal lines through a bar under every US, long lines in a column of their own.

Results go to `output_data/matrix/latest/`: `matrix.rdf` and `report.md`. Load `matrix.rdf` into ResearchSpace by hand, in the graph `http://www.lynx.com/graph/matrix`, after `DROP SILENT GRAPH <http://www.lynx.com/graph/matrix>`. The page `lynx:matrix-scavo?site=<site>` draws the Matrix of an excavation, `lynx:matrix-scavo?us=<US>` the sequence of one US; the WebGIS page, the site page and the US record link to them. Run it again, and load it again, whenever the relations change.

### 7.3 Excavation documentation: `lynx documentation`

```bash
uv run lynx documentation ~/Scavo/Documentazione_SDMZ_2026 "~/Scavo/Documentazione_SDMZ_2026 (1)" "~/Scavo/Documentazione_SDMZ_2026 (2)"
uv run lynx documentation --list elenco_documentazione.txt   # classification only, nothing copied
```

The command reads the documentation folders (photographs, records, diaries, matrix, reports) and links every file to its US by the path: the US folder of a photograph (`Foto UUSS/1041/`, `1081-1082/`, `Intonaci_1041_1043_1044/`), the name of the diary photographs (`3008_25_09_2026.jpg`, which also gives the date) and of the records (`Scheda_US_1041.pdf`, `Scheda_USM_3001.docx`); the finds `Materiali/RPT/<n>/` go to the US whose *Riferimenti materiali* lists `RPT <n>`. What has no US (end of excavation, drone, diaries, US lists, matrix, report) goes to the site (`--site`, default `site/2`). Copies of the folder are merged; RAW files, `.hmcx`, `.xlsx` and a `.docx` with its PDF are skipped.

Results go to `output_data/documentation/latest/`:

- `immagini/`: reduced JPEG copies (2000 px, `--max-size`) with flat unique names, made with vipsthumbnail, ImageMagick or Pillow. Copy them next to the other images served by digilib;
- `documenti/`: the PDF/DOCX documents. Copy them to `runtime-data/images/documenti/` of ResearchSpace, served at `/images/documenti/<file>`;
- `documentazione.rdf`: load it by hand in the graph `http://www.lynx.com/graph/documentation`, after `DROP SILENT GRAPH <http://www.lynx.com/graph/documentation>`;
- `manifest.csv` (every file and what it became) and `report.md` (counts, files not linked to a US, files skipped).

The tab *Foto e documenti* of the US records and of the site pages shows them. The originals stay where they are; only the reduced copies go to the server.

### 7.4 WebGIS layers: `lynx gis`

The WebGIS of an excavation (ResearchSpace page *WebGIS dello scavo*, app `assets/webgis` of lynx-app) draws the
trenches, the US and the points from shapefiles, over the orthophotos. List the files once in the dataset file:

```yaml
after:
  gis:
    site: site/2
    crs: EPSG:3004                 # Monte Mario / Italy zone 2
    layers:
      - name: Saggi
        file: ${lynx_dataset}/raw_data/Sabaudia_Project/gis/saggi.shp
        kind: saggi
        field: SAGGIO              # name of the trench: SAS 1 ...
      - name: Unità stratigrafiche
        file: ${lynx_dataset}/raw_data/Sabaudia_Project/gis/scavo.gpkg
        layer: us                  # GeoPackage with more layers: which one (lynx gis lists them)
        kind: us
        field: US                  # number of the US, as in the Schede US
      - name: Ortofoto
        file: ${lynx_dataset}/raw_data/Sabaudia_Project/gis/ortofoto.gpkg
        kind: raster               # GeoPackage with tiles, GeoTIFF, or JPG/PNG with its world file
```

To know the names of the layers and of the fields, `lynx gis --mostra scavo.gpkg` lists them with an example
value and the reference system.

`lynx aggiorna` runs `lynx gis` when one of these files (or its .dbf, .prj, world file) changes and writes
`output_data/gis/site-2/` (`layers.json` and one GeoJSON per vector layer). `lynx pubblica` prints the command that
copies it to `runtime-data/assets/gis/site-2/` on the server. If `lynx gis` says a field is missing, it lists the
fields of the layer: write the right one in `field:`. Shapefiles and GeoPackages (`.gpkg`, vector layers and
raster tiles) are both read; a GeoPackage carries its own reference system.

In the WebGIS a US polygon is linked to its record by the number; the US without geometry stay in the list on the
left, the shapes without a record are drawn but not linked. A large orthophoto is better as a Cloud Optimized
GeoTIFF (`gdal_translate -of COG ortofoto.tif ortofoto_cog.tif`): the browser reads only the visible part.
If a raster has a white background around the image (drone mosaics, scanned drawings), add
`transparent_white: 240` to its layer: the pixels with red, green and blue all at 240 or more are not drawn.
For a drawing a lower value (e.g. 205) also hides the grey of the paper and leaves only the lines.

---

## 8. Publishing a version in `processed_data`

`processed_data/` contains only released versions, one `vX.Y` folder for each. It is written only with `--publish`:

```bash
uv run lynx run person --publish ../lynx_dataset/processed_data/Sperlonga_Project/E21/v1.2

uv run lynx reconcile --limit 50                   # persons and places -> Wikidata/GND/VIAF/ULAN/GeoNames (trial)
uv run lynx reconcile                              # everything; then review registries/authorities.yaml
uv run lynx validate                               # SHACL checks of the latest runs (exit 1 on errors)
uv run lynx run places --publish ../lynx_dataset/processed_data/Places_and_Sites/E53/v1.3
```

`--publish` applies to one dataset at a time. To avoid writing the path every time, set it in the dataset file:

```yaml
# config/datasets/person.yaml
publish: ${lynx_dataset}/processed_data/Sperlonga_Project/E21/v1.2
```

There is only one timeline: `e21_timeline.rdf` from `person`, already with the place URIs from `places`. Publish `places` and `person` from the same series of runs (first `places`, then `person`), so the timeline places are those of `e53_with_places.rdf`.

Then, in `lynx_dataset`:

```bash
git add processed_data registries
git commit -m "E21 v1.2"
git push
```

Always use a new folder for each version: previous versions are never overwritten.

---

## 9. Adding a dataset or a mapping

### A new dataset

1. Put the sheet in `lynx_dataset/raw_data/<Project>/`.
2. Create `config/datasets/<name>.yaml`:

```yaml
description: What it contains and what it produces.

sources:
  - ${lynx_dataset}/raw_data/<Project>/csv/<file>.xlsx
stylesheet: xslt/<name>.xsl      # optional: without XSLT the XML has one <row> per row

mappings:
  <name>.yaml: main
  # <name>_relations.yaml: relations

format: xml
publish:
```

3. Add `<name>` to `datasets:` in `config/lynx.yaml` if it should run with `--all`, after the datasets it depends on.
4. Check: `uv run lynx list`, then `uv run lynx run <name> --dry-run`, then `uv run lynx run <name>`.

If the dataset has texts to extract entities from, add `entities:`. If it has persons to merge, add `persons:` (copy the sections from `person.yaml`): the persons and places of the texts are derived from the timeline as for `person`. An unknown key or a non-existent `${...}` variable produces an error that names the file and the key.

### A new mapping

1. Write `mappings/<name>.yaml` (examples are in the other files of `mappings/`).
2. Try it on its own on the XML of the latest run:

```bash
uv run lynx map --mapping mappings/<name>.yaml \
  --xml output_data/person/latest/2_persons/Person/persons_enriched.xml \
  --out /tmp/test.ttl --format turtle
```

3. Add it to `mappings:` in the dataset file, with the right input (table in 4.5).

Mappings use XPath 1.0: for example `self::*[@gnd]`, not `.[@gnd]`.

A literal can have a type with `datatype`, for example `xsd:decimal`, `xsd:integer`, `xsd:date`, `xsd:gYear`:

```yaml
- predicate: crm:P90_has_value
  entity:
    types: [rdfs:Literal]
    datatype: xsd:decimal       # "35,5" -> "35.5"^^xsd:decimal
    uri: {generator: Literal, args: {text: text()}}
```

Numbers accept the decimal comma; dates must already be in ISO format (`1850-01-01`). A value that does not fit the type stays a plain literal and is reported in the log.

**Vocabularies.** A value that is a type, a material, a colour, a consistency… must be one term shared by every record, otherwise facets list "Marmo" once per object. Give its generator `normalize: true` and a pattern without the record id:

```yaml
generators:
  material: {prefix: lynx, pattern: "vocabulary/material/{material}", normalize: true}
```

The value goes into the URI in lower case with single spaces ("Marmo", "marmo " → `vocabulary/material/marmo`) and the term keeps one label, the first one met, with a capital first letter ("MARMO" → "Marmo", "Non Integro" → "Non integro"). Things that belong to one record (a dimension, a description, a condition state, a component found in one US) keep the record id in their URI.

**Placeholders.** The values `TEST`, `N/A` and `#VALUE!` (any case) count as empty: no entity, no label, no link. A mapping can set its own list with `skip_values: [...]`.

---

## 10. Running the stages by hand

`lynx run` calls these same stages. Running them by hand is useful to test a mapping or to understand a problem. They all accept `--help`.

```bash
P=../lynx_dataset/raw_data/Sperlonga_Project/xml/Person
R=../lynx_dataset/registries

# 1. Sheet → CSV + XML (+ entities)
uv run lynx export --file ../lynx_dataset/raw_data/Sperlonga_Project/csv/Person/Person.csv \
  --output-dir /tmp/xml --base-name Person --stylesheet-map xslt/person.xsl \
  --entities $P/Person_entities.json --reconcile-persons $R/person_reconciliation.yaml

# 2. Places of the texts (before the persons): E53 + URI of every place
uv run lynx map --mapping mappings/e53.yaml --format xml \
  --xml ../lynx_dataset/raw_data/Places_and_Sites/xml/places_and_sites.xml --out /tmp/e53.rdf
uv run python -c "from pathlib import Path; from lynx.entities.lists import write_lists; \
  write_lists(Path('$P/Person_entities_timeline.xml'), Path('/tmp/lists'))"     # /tmp/lists/places.xml
uv run lynx places --rdf /tmp/e53.rdf --places /tmp/lists/places.xml \
  --geonames ~/.cache/geonames/allCountries.txt \
  --reconcile $R/place_reconciliation.yaml --ids $R/place_ids.yaml \
  --out /tmp/e53_with_places.rdf --uris-out /tmp/place_uris.yaml

# 3a. Reconcile the timeline with the sheet and give the places the URIs of place_uris.yaml
uv run lynx persons reconcile --main /tmp/xml/Person/Person.xml \
  --xml $P/Person_entities_timeline.xml --out /tmp/timeline_reconciled.xml \
  --reconcile $R/person_reconciliation.yaml --ids $R/person_ids.yaml \
  --place-uris /tmp/place_uris.yaml

# 3b. Merge the persons (persons.xml of the texts: /tmp/lists, written in step 2; artwork authors:
#     uv run lynx export --file ../lynx_dataset/raw_data/artwork_ansaldi/csv/artwork.xlsx \
#       --output-dir /tmp/art --base-name artwork --stylesheet-map xslt/artwork.xsl)
uv run lynx persons merge --sheet /tmp/xml/Person/Person.xml \
  --persons /tmp/lists/persons.xml \
  --persons /tmp/art/artwork/person.xml \
  --out /tmp/persons_merged.xml \
  --reconcile $R/person_reconciliation.yaml --ids $R/person_ids.yaml

# 3c. Enrich from GND and Wikidata
uv run lynx persons enrich --xml /tmp/persons_merged.xml --out /tmp/persons_enriched.xml \
  --authorities $R/person_authorities.yaml \
  --cache output_data/person/cache/authorities.json --contact your-contact@example.org

# 4. XML → RDF: a single timeline, with the E53 places
uv run lynx map --mapping mappings/e21_persons.yaml --xml /tmp/persons_enriched.xml --out /tmp/e21_persons.rdf
uv run lynx map --mapping mappings/e21_timeline.yaml --xml /tmp/timeline_reconciled.xml --out /tmp/e21_timeline.rdf
```

The name of the authors folder (`/tmp/art/artwork/`) is the name of the Excel file (or of the worksheet, for a CSV). Linking the `e22` authors to the Unique_IDs (`person_links`) is done only by `lynx run artwork`: by hand, `e22.yaml` uses `person/{Unique_ID}` only for `<Autore>` elements that have the `unique_id` attribute.

Note: even by hand, `--ids` and `--authorities` write to the real registries. For a test that must leave no trace, pass a copy of the registries.

---

## 11. Common problems

| Message or symptom | Cause | What to do |
| --- | --- | --- |
| `lynx: command not found` | command run outside uv | `uv run lynx ...` inside `source-data-transformer`, after `uv sync` |
| files not found, wrong paths in `lynx list` | the repositories are not next to each other | move them, or fix `paths:` in `config/lynx.yaml` |
| `unknown key(s) ...` / `Unknown variable ${...}` | typo in a file in `config/` | the message lists the allowed keys and variables |
| YAML error on `[${...}/...]` | `${` inside a `[ ]` list | quote the value or use a list with one `- ...` item per line |
| `--extract needs the whole workbook: remove gid=` | Google Sheets URL with `gid=` | remove `gid=...` and give the worksheet with `::SheetName` |
| `entity extraction cache not found, entities skipped` | the entity cache is missing | run once with `--extract` |
| `ERROR in person: person list not found: ...` | a file of `persons.lists` does not exist | fix the path in `person.yaml` |
| `ERROR in artwork: person ids: 0 files match .../person/latest/...` | `person` has never been run in this output folder | `uv run lynx run person artwork` (with the same `--output-dir`, if you use one) |
| `N names not among the persons of the latest person run` | artworks sheet changed after `person` | `uv run lynx run person artwork` |
| `ERROR in person: place URIs: 0 files match .../places/latest/...` | `places` has never been run in this output folder | `uv run lynx run places person` |
| `N places of the timeline are not in the latest places run (...)` | new extraction after `places` | `uv run lynx run places person` |
| `places step skipped: no entity timeline of 'person'` | the extraction timeline is missing | `uv run lynx run person --extract`, then `places person` |
| `GeoNames dump not found: the added places get no coordinates` | `allCountries.txt` is missing | section 2.3 |
| `Google denied access` | private sheet | make it readable with the link, or `export GOOGLE_ACCESS_TOKEN=...` |
| `429 Too Many Requests` from Wikidata | too many requests | set `wikidata_contact`, wait and run again: the cache keeps the answers already received |
| `N GND/Wikidata request(s) failed: run again` | network or service unavailable | run again; meanwhile use `--offline` |
| `Registries not found where lynx.yaml says` | registries left in the old place (`script/config`) | `uv run lynx registries --move` |
| a person or a place changes URI on every run | `person_ids.yaml` or `place_ids.yaml` not saved in the repository | commit `registries/` |
| a wrong value stays in the RDF | the value comes from the source with priority | correct the source (section 5.3) |
| a place has wrong coordinates | ambiguous name in GeoNames | add it to `geonames:` in `place_reconciliation.yaml` |

---

## 12. Command cheat sheet

```bash
cd ~/work/source-data-transformer

uv run lynx list                                   # datasets, sources, stages, mappings, output folder
uv run lynx registries                             # where the registries are
uv run lynx run person --dry-run                   # what it would do, without writing

uv run lynx run --all                              # all datasets, in the right order
uv run lynx run --all --extract                    # with a new extraction (then: places person artwork)
uv run lynx run places person artwork              # only the chain of places, persons and artworks
uv run lynx run person --offline                   # no requests to GND/Wikidata
uv run lynx run person --source F.xlsx             # another source, for this run only
uv run lynx run artwork --from-xml                 # from the XML already exported
uv run lynx run person --format turtle             # another RDF format
uv run lynx run --all --output-dir ~/lynx_output   # results in another folder (permanently: output_dir in lynx.yaml)
uv run lynx run person --publish ../lynx_dataset/processed_data/Sperlonga_Project/E21/v1.2

uv run lynx matrix                                 # Harris Matrix of the excavations (then load matrix.rdf)
uv run lynx us-workbook US.xlsx --out ../lynx_dataset/raw_data/Sabaudia_Project/csv/US   # Schede US -> CSV
uv run lynx documentation <folders>                # photos and records of the excavation (then load documentazione.rdf)

uv run python -m unittest discover -s tests        # tests
```

After every run: `<output folder>/<dataset>/latest/report.md` (normally `output_data/`).
