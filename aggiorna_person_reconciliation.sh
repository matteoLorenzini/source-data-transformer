#!/usr/bin/env bash
# aggiorna_person_reconciliation.sh
#
# Script da usare UNA volta: aggiunge a source-data-transformer due commit
#   - la riconciliazione delle persone (persone estratte dal testo -> Unique_ID dell'Excel);
#   - script/run_pipeline.sh e config/pipelines/, per rilanciare le pipeline di tutti i dataset.
# Rimuove anche dal repo la vecchia copia di questo script.
#
# Cosa fa, in ordine:
#   1. controlla che la cartella sia il repo source-data-transformer e che non ci siano modifiche non salvate;
#   2. crea il branch "person-reconciliation" a partire dal branch su cui sei (di solito main);
#   3. applica i commit contenuti in fondo a questo file (file nuovi + file modificati);
#   4. esegue i test con uv;
#   5. (opzionale, con --dataset) prova script/run_pipeline.sh sui dati Person di lynx_dataset.
#
# Uso:
#   bash aggiorna_person_reconciliation.sh [--repo PERCORSO] [--dataset PERCORSO_LYNX_DATASET] [--force] [--push]
#
#   --repo      cartella di source-data-transformer (default: cartella corrente)
#   --dataset   cartella di lynx_dataset: prova la pipeline su raw_data/Sperlonga_Project/raw/person/xml
#   --force     se il branch person-reconciliation esiste già, lo cancella e lo ricrea
#   --push      alla fine fa git push del branch su origin (poi apri la PR su GitHub)

set -euo pipefail

BRANCH="person-reconciliation"
REPO="$PWD"
DATASET=""
FORCE=0
PUSH=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo) REPO="$2"; shift 2 ;;
    --dataset) DATASET="$2"; shift 2 ;;
    --force) FORCE=1; shift ;;
    --push) PUSH=1; shift ;;
    -h|--help) sed -n 2,24p "$0"; exit 0 ;;
    *) echo "Opzione sconosciuta: $1 (usa --help)" >&2; exit 1 ;;
  esac
done

SCRIPT_PATH="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
info() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mERRORE: %s\033[0m\n' "$*" >&2; exit 1; }

# --- 1. controlli -------------------------------------------------------------
info "Controllo il repository in $REPO"
cd "$REPO"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail "$REPO non è un repository git."
cd "$(git rev-parse --show-toplevel)"
[[ -f script/transformer/rdf_mapper.py && -f script/mappings/e21_timeline.yaml ]] \
  || fail "Questa non sembra la cartella di source-data-transformer."
[[ -z "$(git status --porcelain)" ]] \
  || fail "Ci sono modifiche non salvate. Fai commit o 'git stash' e rilancia."

# --- 2. branch ----------------------------------------------------------------
BASE="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$BASE" == "$BRANCH" ]]; then
  [[ $FORCE -eq 1 ]] || fail "Sei già sul branch $BRANCH. Rilancia con --force per ricrearlo da main."
  BASE="$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's#^origin/##' || true)"
  BASE="${BASE:-main}"
  git switch -q "$BASE"
fi
if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
  [[ $FORCE -eq 1 ]] || fail "Il branch $BRANCH esiste già (da un tentativo precedente). Rilancia con --force per ricrearlo da zero."
  info "Cancello il vecchio branch $BRANCH"
  git branch -D "$BRANCH"
fi
info "Creo il branch $BRANCH da $BASE"
git switch -q -c "$BRANCH"

# --- 3. applico il commit -----------------------------------------------------
info "Applico le modifiche"
if ! sed -n '/^__LYNX_PATCH_BEGIN__$/,/^__LYNX_PATCH_END__$/{//!p}' "$SCRIPT_PATH" | git am --3way --quiet; then
  git am --abort || true
  git switch -q "$BASE"
  git branch -D "$BRANCH" || true
  fail "La patch non si applica: probabilmente i file sono cambiati su GitHub da stamattina. Nessuna modifica è stata fatta."
fi
git --no-pager show --stat --format='Commit %h: %s' HEAD

# --- 4. test ------------------------------------------------------------------
if command -v uv >/dev/null 2>&1; then
  info "Installo le dipendenze ed eseguo i test"
  if uv sync --quiet && (cd script && uv run python -m unittest discover -s tests); then
    echo "Test superati."
  else
    echo "ATTENZIONE: installazione dipendenze o test falliti (vedi sopra). Le modifiche sono comunque applicate sul branch $BRANCH."
  fi
else
  echo "uv non trovato: salto i test. Installalo (https://docs.astral.sh/uv/) e lancia:"
  echo "  cd script && uv run python -m unittest discover -s tests"
fi

# --- 5. prova della pipeline sui dati di lynx_dataset (opzionale) ------------
if [[ -n "$DATASET" ]]; then
  XML_DIR="$(cd "$DATASET" && pwd)/raw_data/Sperlonga_Project/raw/person/xml"
  [[ -f "$XML_DIR/Person.xml" && -f "$XML_DIR/Person_entities_timeline_timeline.xml" ]] \
    || fail "Non trovo Person.xml e Person_entities_timeline_timeline.xml in $XML_DIR"
  info "Provo la pipeline Person (i file di lynx_dataset non vengono modificati)"
  script/run_pipeline.sh person --source "$XML_DIR/Person.xml"
fi

# --- 6. push (opzionale) ------------------------------------------------------
if [[ $PUSH -eq 1 ]]; then
  info "Push del branch su origin"
  git push -u origin "$BRANCH"
  echo "Ora apri la pull request: https://github.com/matteoLorenzini/source-data-transformer/compare/$BRANCH"
else
  info "Fatto. Sei sul branch $BRANCH."
  echo "Per pubblicarlo:  git push -u origin $BRANCH   (poi apri la PR su GitHub)"
  echo "Per annullare:    git switch $BASE && git branch -D $BRANCH"
fi
exit 0

# Sotto questa riga ci sono i commit da applicare: non modificarli.
: <<'__LYNX_PATCH_END__'
__LYNX_PATCH_BEGIN__
From d10cb757c41a844d3aa91292bc1420f0b40d2cca Mon Sep 17 00:00:00 2001
From: matteoLorenzini <matteo-lorenzini@outlook.it>
Date: Mon, 30 Nov 2026 07:13:22 +0100
Subject: [PATCH 1/2] Reconcile extracted persons with spreadsheet persons

Mentioned persons from entity extraction got person/by-name/{id} URIs and
were never linked to the spreadsheet persons (person/{Unique_ID}). Add a
reconciliation step (exact/config matches, candidates CSV for initials,
fuzzy and ambiguous names), wire it into the CLI, and make e21_timeline.yaml
use person/{unique_id} for reconciled participants.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01KfxCYZjwN9QjQUbiHuuPx3
---
 README.md                                   |  23 +-
 script/config/person_reconciliation.yaml    |  14 +
 script/mappings/e21_timeline.yaml           | 114 ++++++
 script/reconcile_persons.py                 |  11 +
 script/tests/test_person_reconciliation.py  | 231 ++++++++++++
 script/transformer/cli.py                   |  22 ++
 script/transformer/person_reconciliation.py | 367 ++++++++++++++++++++
 7 files changed, 780 insertions(+), 2 deletions(-)
 create mode 100644 script/config/person_reconciliation.yaml
 create mode 100644 script/reconcile_persons.py
 create mode 100644 script/tests/test_person_reconciliation.py
 create mode 100644 script/transformer/person_reconciliation.py

diff --git a/README.md b/README.md
index ba56fa3..510d801 100755
--- a/README.md
+++ b/README.md
@@ -34,10 +34,11 @@ script/
   download_drive_excel.py   Entry point, workflow 1 (spreadsheet export)
   xml_to_rdf.py             Entry point, workflow 3 (XML to RDF)
   add_missing_places.py     Entry point, workflow 4 (places)
+  reconcile_persons.py      Entry point, person reconciliation (workflow 2)
   transformer/              Implementation package (see Code layout)
   xslt/                     XSLT stylesheets used by workflow 1
   mappings/                 YAML XML-to-CIDOC-CRM mappings used by workflow 3
-  config/                   Place reconciliation and GeoNames pins used by workflow 4
+  config/                   Place and person reconciliation, GeoNames pins
   tools/                    One-time maintenance tools (3M/X3ML migration)
   tests/                    Unit tests
 ```
@@ -116,6 +117,24 @@ uv run python download_drive_excel.py --file /path/to/Person.xlsx --stylesheet-m
 Existing extraction caches remain usable: pass their path to `--output` in the extraction project. See its README for installation, options, the JSON contract, and timeline XML. The timeline is mapped in [Workflow 3](#workflow-3-xml-to-cidoc-crm-rdf) with `e21_timeline.yaml`.
 - With `--entities`, `<name>.xml` keeps only the spreadsheet fields and the entities are written to `<name>_entities.xml`, grouped by spreadsheet row: each `<row index="...">` holds the row's `<Unique_ID>` followed by `<Persons>` (other people mentioned), `<Places>`, `<Organizations>`, `<Roles>`, `<Events>`, and `<Works>`; empty groups are skipped. Each `<Person>`, `<Place>`, `<Organization>` and `<Work>` has a `<Relation>` (for example `teacher`, `place of study`, `employer`, or `author`) when the text states how it relates to the row's subject. Records have an `id` such as `place-sperlonga` (the same place gets the same id in every row) or `role-3` (numbered across the file). Places and organizations appear once per row with all their `<Source>` mentions (the verbatim sentence, its `row`, and its `field`) and list the roles and events that refer to them (`<Role ref="role-4">` with its `<Title>`, `<From>`, and `<To>`). Roles and events have a `<Title>` or `<Label>`, optional `<From>` / `<To>`, and `<Organization ref="..."/>` / `<Place ref="..."/>` references; events also have a `<Person ref="..."/>` for each other person involved, and those persons list the event back (`<Event ref="event-1">`). Identical roles found in several columns of a row are merged into one record with several sources. This is the input for the later RDF step. The CSV export is unchanged.
 
+### Person reconciliation
+
+Persons mentioned in free text are separate from the spreadsheet persons: without reconciliation the timeline mapping gives them `person/by-name/{id}` URIs, so a person who is both a spreadsheet row and a mention in another biography becomes two nodes. `reconcile_persons.py` links each mentioned person to a spreadsheet `Unique_ID` (matched on `Name_Surname`) by adding `unique_id` and `match` attributes; `e21_timeline.yaml` then uses `person/{unique_id}`, the same URI as `e21.yaml`.
+
+Run it on the timeline XML before mapping it, from the `script` directory:
+
+```bash
+uv run python reconcile_persons.py --main /path/to/Person.xml --xml /path/to/Person_entities_timeline.xml \
+  --reconcile config/person_reconciliation.yaml --out /path/to/Person_entities_timeline_reconciled.xml
+uv run python xml_to_rdf.py --mapping mappings/e21_timeline.yaml --xml /path/to/Person_entities_timeline_reconciled.xml --out person_timeline.ttl
+```
+
+To reconcile `<name>_entities.xml` within workflow 1, add `--reconcile-persons` (optionally followed by a YAML path) to the `download_drive_excel.py --entities` command; the file is updated in place.
+
+- `match` is `config` (listed in the reconciliation file), `exact` (normalized name equals exactly one spreadsheet name; case, accents, punctuation and `Surname, Name` order are ignored, and two-token names also match in swapped order), `self` (the row's own subject), `candidate`, or `none`. Only `config`, `exact` and `self` set `unique_id`.
+- Candidates (initials such as `G. Rossi`, fuzzy matches above `--fuzzy-threshold`, default 0.88, and names shared by several spreadsheet rows) are never linked automatically. They are written to `<out>_person_candidates.csv`; confirm them by adding the extracted id or name to the `reconcile:` section of [script/config/person_reconciliation.yaml](script/config/person_reconciliation.yaml), and list homonyms that must stay separate under `distinct:`.
+- The step is deterministic and can be re-run: previous `unique_id` / `match` attributes are replaced.
+
 ## Workflow 3: XML to CIDOC-CRM RDF
 
 The XML to CIDOC-CRM step runs in Python (`rdflib`) from YAML mapping files, replacing the 3M/X3ML tool and its generator policy. A mapping file bundles the namespaces, the URI generators (the former generator policy), and the rules (the former X3ML). The mappings migrated from 3M are in `script/mappings/`: `e18.yaml` (catalog objects), `e21.yaml` (persons), `e53.yaml` (places and sites), `a8_a2.yaml` (stratigraphic units), and the `*_relations.yaml` files for the relation exports. `e22.yaml` maps the artwork export of `xslt/artwork.xsl` to `crm:E22_Human-Made_Object` records following the artwork reference template paths (identifiers with types, title as `E33_E41`, production with creator/technique/period, `E16` measurements with typed `E54` dimensions, locations, and `E33` descriptions for inscriptions, exhibitions, inventories, conservation, and bibliography); text values are kept as `rdfs:label`, and empty fields and `#VALUE!` placeholders are skipped. The key `source` (`main`, `relations`, or `entities`) selects which export a mapping reads. The header of `script/transformer/rdf_mapper.py` documents the format.
@@ -184,7 +203,7 @@ Tests for this step: `cd script; uv run python -m unittest discover -s tests`.
 
 ## Code layout
 
-`script/download_drive_excel.py` is a thin entry point. The implementation is in `script/transformer/`: `google_drive.py` (downloads and authentication), `source_xml.py` (worksheet to source XML), `xslt_runner.py` (stylesheet loading and exports), `entities.py` (entity JSON integration), `entity_tables.py` (per-domain entity files), `rdf_mapper.py` (XML to RDF mapping engine), and `cli.py` (argument parsing and orchestration). `script/xml_to_rdf.py` and `script/add_missing_places.py` are thin entry points for workflows 3 and 4.
+`script/download_drive_excel.py` is a thin entry point. The implementation is in `script/transformer/`: `google_drive.py` (downloads and authentication), `source_xml.py` (worksheet to source XML), `xslt_runner.py` (stylesheet loading and exports), `entities.py` (entity JSON integration), `entity_tables.py` (per-domain entity files), `person_reconciliation.py` (links extracted persons to spreadsheet persons), `rdf_mapper.py` (XML to RDF mapping engine), and `cli.py` (argument parsing and orchestration). `script/xml_to_rdf.py` and `script/add_missing_places.py` are thin entry points for workflows 3 and 4.
 
 ## Tests
 
diff --git a/script/config/person_reconciliation.yaml b/script/config/person_reconciliation.yaml
new file mode 100644
index 0000000..278d18e
--- /dev/null
+++ b/script/config/person_reconciliation.yaml
@@ -0,0 +1,14 @@
+# Person reconciliation for reconcile_persons.py and download_drive_excel.py --reconcile-persons.
+#
+# Keys can be an extracted id (person-g-rossi) or a name as written in the text (G. Rossi):
+# both are normalized the same way (case, accents, punctuation, "Surname, Name" order).
+# Review <out>_person_candidates.csv after each run and move confirmed rows here.
+
+# Extracted person -> spreadsheet Unique_ID.
+reconcile:
+  # person-g-rossi: PER_0042
+  # "Rossi, G.": PER_0042
+
+# Extracted persons that must never be linked automatically (homonyms of a spreadsheet person).
+distinct:
+  # - person-mario-bianchi
diff --git a/script/mappings/e21_timeline.yaml b/script/mappings/e21_timeline.yaml
index 829d041..b8b553b 100755
--- a/script/mappings/e21_timeline.yaml
+++ b/script/mappings/e21_timeline.yaml
@@ -10,6 +10,10 @@
 #   birth  E67_Birth / death E69_Death
 #   all    P2_has_type E55_Type, P4_has_time-span E52_Time-Span (P82a / P82b), P7_took_place_at E53_Place,
 #          P67i_is_referred_to_by E33_Linguistic_Object (the source sentence)
+#
+# Participants: run reconcile_persons.py on the timeline XML first. A participant with @unique_id
+# (linked to a spreadsheet row) becomes person/{unique_id}, the same node as the e21.yaml person, and
+# gets no extra label; a participant without it stays person/by-name/{id}, labelled with its text.
 name: Person_timeline
 source: main
 namespaces:
@@ -222,6 +226,22 @@ rules:
           id: '@id'
       label: text()
   - range: participant
+    when:
+      exists: '@unique_id'
+    predicate: crm:P11_had_participant
+    entity:
+      types:
+      - crm:E21_Person
+      uri:
+        generator: URIwithTypeAndId
+        args:
+          type:
+            const: person
+          id: '@unique_id'
+  - range: participant
+    when:
+      not:
+        exists: '@unique_id'
     predicate: crm:P11_had_participant
     entity:
       types:
@@ -232,6 +252,45 @@ rules:
           id: '@id'
       label: text()
   - range: participant
+    when:
+      exists: '@unique_id'
+    through:
+    - predicate: crm:P01i_is_domain_of
+      entity:
+        types:
+        - crm:PC14_carried_out_by
+        uri:
+          generator: participation
+          args:
+            person: ../../../unique_id/text()
+            entry: ../@id
+            participant: '@id'
+        additional:
+        - predicate: crm:P14.1_in_the_role_of
+          entity:
+            types:
+            - crm:E55_Type
+            uri:
+              generator: lynxType
+              args:
+                kind:
+                  const: participant-role
+                id: '@role'
+            label: '@role'
+    predicate: crm:P02_has_range
+    entity:
+      types:
+      - crm:E21_Person
+      uri:
+        generator: URIwithTypeAndId
+        args:
+          type:
+            const: person
+          id: '@unique_id'
+  - range: participant
+    when:
+      not:
+        exists: '@unique_id'
     through:
     - predicate: crm:P01i_is_domain_of
       entity:
@@ -453,6 +512,22 @@ rules:
           id: '@id'
       label: text()
   - range: participant
+    when:
+      exists: '@unique_id'
+    predicate: crm:P11_had_participant
+    entity:
+      types:
+      - crm:E21_Person
+      uri:
+        generator: URIwithTypeAndId
+        args:
+          type:
+            const: person
+          id: '@unique_id'
+  - range: participant
+    when:
+      not:
+        exists: '@unique_id'
     predicate: crm:P11_had_participant
     entity:
       types:
@@ -463,6 +538,45 @@ rules:
           id: '@id'
       label: text()
   - range: participant
+    when:
+      exists: '@unique_id'
+    through:
+    - predicate: crm:P01i_is_domain_of
+      entity:
+        types:
+        - crm:PC14_carried_out_by
+        uri:
+          generator: participation
+          args:
+            person: ../../../unique_id/text()
+            entry: ../@id
+            participant: '@id'
+        additional:
+        - predicate: crm:P14.1_in_the_role_of
+          entity:
+            types:
+            - crm:E55_Type
+            uri:
+              generator: lynxType
+              args:
+                kind:
+                  const: participant-role
+                id: '@role'
+            label: '@role'
+    predicate: crm:P02_has_range
+    entity:
+      types:
+      - crm:E21_Person
+      uri:
+        generator: URIwithTypeAndId
+        args:
+          type:
+            const: person
+          id: '@unique_id'
+  - range: participant
+    when:
+      not:
+        exists: '@unique_id'
     through:
     - predicate: crm:P01i_is_domain_of
       entity:
diff --git a/script/reconcile_persons.py b/script/reconcile_persons.py
new file mode 100644
index 0000000..d64353c
--- /dev/null
+++ b/script/reconcile_persons.py
@@ -0,0 +1,11 @@
+"""Link persons extracted from free text to the spreadsheet persons. See transformer/person_reconciliation.py."""
+
+import sys
+from pathlib import Path
+
+sys.path.insert(0, str(Path(__file__).resolve().parent))
+
+from transformer.person_reconciliation import main
+
+if __name__ == "__main__":
+    raise SystemExit(main())
diff --git a/script/tests/test_person_reconciliation.py b/script/tests/test_person_reconciliation.py
new file mode 100644
index 0000000..4fcf6c2
--- /dev/null
+++ b/script/tests/test_person_reconciliation.py
@@ -0,0 +1,231 @@
+"""Tests for person reconciliation. Run from the script directory: python -m unittest discover -s tests"""
+
+import csv
+import sys
+import tempfile
+import unittest
+from pathlib import Path
+from xml.etree.ElementTree import fromstring
+
+sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
+
+from transformer.person_reconciliation import (
+    PersonIndex,
+    PersonMatcher,
+    Reconciliation,
+    SpreadsheetPerson,
+    initials_compatible,
+    name_key,
+    name_tokens,
+    reconcile_file,
+    reconcile_tree,
+)
+
+MAIN_XML = """<?xml version="1.0" encoding="UTF-8"?>
+<scheda>
+  <row index="2"><Unique_ID>PER_0001</Unique_ID><Name_Surname>Ada Lovelace</Name_Surname></row>
+  <row index="3"><Unique_ID>PER_0042</Unique_ID><Name_Surname>Giovanni Rossi</Name_Surname></row>
+  <row index="4"><Unique_ID>PER_0050</Unique_ID><Name_Surname>Friedrich Matz</Name_Surname></row>
+  <row index="5"><Unique_ID>PER_0060</Unique_ID><Name_Surname>Mario Bianchi</Name_Surname></row>
+  <row index="6"><Unique_ID>PER_0061</Unique_ID><Name_Surname>Maria Bianchi</Name_Surname></row>
+  <row index="7"><Unique_ID>PER_0070</Unique_ID><Name_Surname>Luca Verdi</Name_Surname></row>
+  <row index="8"><Unique_ID>PER_0071</Unique_ID><Name_Surname>Luca Verdi</Name_Surname></row>
+</scheda>
+"""
+
+ENTITIES_XML = """<?xml version="1.0" encoding="UTF-8"?>
+<scheda>
+  <row index="2">
+    <Unique_ID>PER_0001</Unique_ID>
+    <Persons>
+      <!-- kept on rewrite -->
+      <Person id="person-giovanni-rossi"><Name>Giovanni Rossi</Name></Person>
+      <Person id="person-g-rossi"><Name>G. Rossi</Name></Person>
+      <Person id="person-ada-lovelace"><Name>Ada Lovelace</Name></Person>
+      <Person id="person-luca-verdi"><Name>Luca Verdi</Name></Person>
+      <Person id="person-nobody-known"><Name>Nobody Known</Name></Person>
+    </Persons>
+  </row>
+</scheda>
+"""
+
+TIMELINE_XML = """<?xml version="1.0" encoding="UTF-8"?>
+<persons>
+  <person>
+    <unique_id>PER_0001</unique_id>
+    <name>Ada Lovelace</name>
+    <timeline>
+      <entry id="e1" category="event">
+        <label>Excavation</label>
+        <participant id="person-friedrich-matz" role="teacher">Matz, Friedrich</participant>
+        <participant id="person-x-unknown">X Unknown</participant>
+      </entry>
+    </timeline>
+  </person>
+</persons>
+"""
+
+
+def matcher(**config) -> PersonMatcher:
+    index = PersonIndex.from_main_xml(fromstring(MAIN_XML))
+    return PersonMatcher(index, Reconciliation(**config))
+
+
+class NameTests(unittest.TestCase):
+    def test_normalization(self):
+        self.assertEqual("giovanni-rossi", name_key("  Giovanni   ROSSI "))
+        self.assertEqual("giovanni-rossi", name_key("Rossi, Giovanni"))
+        self.assertEqual("nicolo-della-valle", name_key("Nicolò della Valle"))
+        self.assertEqual(["g", "rossi"], name_tokens("G. Rossi"))
+
+    def test_initials(self):
+        self.assertTrue(initials_compatible(["g", "rossi"], ["giovanni", "rossi"]))
+        self.assertTrue(initials_compatible(["g", "b", "rossi"], ["giovanni", "battista", "rossi"]))
+        self.assertFalse(initials_compatible(["m", "rossi"], ["giovanni", "rossi"]))
+        self.assertFalse(initials_compatible(["giovanni", "rossi"], ["giovanni", "rossi"]))
+        self.assertFalse(initials_compatible(["rossi"], ["giovanni", "rossi"]))
+
+    def test_swapped_two_token_names_are_indexed(self):
+        index = PersonIndex([SpreadsheetPerson("P1", "Giovanni Rossi")])
+        self.assertIn("rossi-giovanni", index.by_key)
+
+
+class MatcherTests(unittest.TestCase):
+    def test_exact_match(self):
+        result = matcher().match("Giovanni Rossi", "person-giovanni-rossi")
+        self.assertEqual(("exact", "PER_0042"), (result.method, result.unique_id))
+        self.assertEqual("PER_0042", matcher().match("Rossi Giovanni").unique_id)
+
+    def test_initials_are_only_candidates(self):
+        result = matcher().match("G. Rossi", "person-g-rossi")
+        self.assertEqual("candidate", result.method)
+        self.assertEqual("", result.unique_id)
+        self.assertEqual(("PER_0042", "initials"), (result.candidates[0][0].unique_id, result.candidates[0][1]))
+
+    def test_initials_in_spreadsheet_name(self):
+        index = PersonIndex([SpreadsheetPerson("1002", "R. Herbig")])
+        result = PersonMatcher(index, Reconciliation()).match("Reinhard Herbig", "reinhard-herbig")
+        self.assertEqual(("candidate", "1002", "initials"), (result.method, result.candidates[0][0].unique_id, result.candidates[0][1]))
+
+    def test_config_by_id_or_name(self):
+        by_id = matcher(links={"g-rossi": "PER_0042"}).match("G. Rossi", "person-g-rossi")
+        self.assertEqual(("config", "PER_0042"), (by_id.method, by_id.unique_id))
+        reconciliation = Reconciliation(links={name_key("Rossi, G."): "PER_0042"})
+        by_name = PersonMatcher(PersonIndex.from_main_xml(fromstring(MAIN_XML)), reconciliation).match("G. Rossi")
+        self.assertEqual("PER_0042", by_name.unique_id)
+
+    def test_config_to_unknown_id_is_ignored(self):
+        result = matcher(links={"g-rossi": "PER_9999"}).match("G. Rossi", "person-g-rossi")
+        self.assertEqual("candidate", result.method)
+
+    def test_distinct_blocks_automatic_links(self):
+        result = matcher(distinct={"mario-bianchi"}).match("Mario Bianchi", "person-mario-bianchi")
+        self.assertEqual(("none", ""), (result.method, result.unique_id))
+
+    def test_homonyms_in_spreadsheet_are_candidates(self):
+        result = matcher().match("Luca Verdi")
+        self.assertEqual("candidate", result.method)
+        self.assertEqual({"PER_0070", "PER_0071"}, {person.unique_id for person, _, _ in result.candidates})
+        self.assertEqual({"exact-ambiguous"}, {method for _, method, _ in result.candidates})
+
+    def test_fuzzy_candidate(self):
+        result = matcher().match("Giovani Rossi")
+        self.assertEqual("candidate", result.method)
+        self.assertEqual(("PER_0042", "fuzzy"), (result.candidates[0][0].unique_id, result.candidates[0][1]))
+
+    def test_no_match(self):
+        self.assertEqual("none", matcher().match("Nobody Known").method)
+
+
+class ReconcileTreeTests(unittest.TestCase):
+    def test_entities_xml(self):
+        root = fromstring(ENTITIES_XML)
+        summary = reconcile_tree(root, matcher(), "Person_entities.xml")
+        persons = {person.get("id"): person for person in root.iter("Person")}
+        self.assertEqual("PER_0042", persons["person-giovanni-rossi"].get("unique_id"))
+        self.assertEqual("exact", persons["person-giovanni-rossi"].get("match"))
+        self.assertIsNone(persons["person-g-rossi"].get("unique_id"))
+        self.assertEqual("candidate", persons["person-g-rossi"].get("match"))
+        self.assertEqual(("self", "PER_0001"), (persons["person-ada-lovelace"].get("match"),
+                                                persons["person-ada-lovelace"].get("unique_id")))
+        self.assertEqual("none", persons["person-nobody-known"].get("match"))
+        self.assertEqual({"exact": 1, "candidate": 2, "self": 1, "none": 1}, summary.counts)
+        self.assertEqual(3, len(summary.candidates))
+
+    def test_timeline_xml(self):
+        root = fromstring(TIMELINE_XML)
+        reconcile_tree(root, matcher())
+        participants = {p.get("id"): p for p in root.iter("participant")}
+        self.assertEqual("PER_0050", participants["person-friedrich-matz"].get("unique_id"))
+        self.assertEqual("teacher", participants["person-friedrich-matz"].get("role"))
+        self.assertIsNone(participants["person-x-unknown"].get("unique_id"))
+
+    def test_rerun_clears_stale_links(self):
+        root = fromstring(ENTITIES_XML)
+        reconcile_tree(root, matcher(links={"g-rossi": "PER_0042"}))
+        reconcile_tree(root, matcher())
+        person = next(p for p in root.iter("Person") if p.get("id") == "person-g-rossi")
+        self.assertIsNone(person.get("unique_id"))
+        self.assertEqual("candidate", person.get("match"))
+
+
+class ReconcileFileTests(unittest.TestCase):
+    def test_files_config_and_candidates(self):
+        with tempfile.TemporaryDirectory() as directory:
+            folder = Path(directory)
+            (folder / "Person.xml").write_text(MAIN_XML, encoding="utf-8")
+            (folder / "Person_entities.xml").write_text(ENTITIES_XML, encoding="utf-8")
+            (folder / "reconcile.yaml").write_text(
+                "reconcile:\n  person-g-rossi: PER_0042\ndistinct:\n  - Luca Verdi\n", encoding="utf-8"
+            )
+            output = folder / "Person_entities.xml"
+            candidates = folder / "candidates.csv"
+            summary = reconcile_file(
+                folder / "Person.xml", output, output, folder / "reconcile.yaml", candidates
+            )
+            self.assertEqual({"exact": 1, "config": 1, "self": 1, "none": 2}, summary.counts)
+            text = output.read_text(encoding="utf-8")
+            self.assertIn("kept on rewrite", text)
+            self.assertIn('unique_id="PER_0042" match="config"', text)
+            with candidates.open(encoding="utf-8", newline="") as handle:
+                self.assertEqual([], list(csv.DictReader(handle)))
+
+    def test_empty_config_file(self):
+        with tempfile.TemporaryDirectory() as directory:
+            path = Path(directory) / "empty.yaml"
+            path.write_text("reconcile:\n  # nothing yet\ndistinct:\n", encoding="utf-8")
+            reconciliation = Reconciliation.load(path)
+            self.assertEqual(({}, set()), (reconciliation.links, reconciliation.distinct))
+
+    def test_default_config_loads(self):
+        Reconciliation.load(Path(__file__).resolve().parent.parent / "config" / "person_reconciliation.yaml")
+
+
+@unittest.skipUnless(__import__("importlib").util.find_spec("rdflib"), "rdflib not installed")
+class TimelineMappingTests(unittest.TestCase):
+    def test_reconciled_participant_uses_spreadsheet_uri(self):
+        from lxml import etree
+        from rdflib import URIRef
+
+        from transformer.rdf_mapper import load_mapping, transform_tree
+
+        root = fromstring(TIMELINE_XML)
+        reconcile_tree(root, matcher())
+        from xml.etree.ElementTree import tostring
+
+        tree = etree.ElementTree(etree.fromstring(tostring(root)))
+        mapping = load_mapping(Path(__file__).resolve().parent.parent / "mappings" / "e21_timeline.yaml")
+        graph = transform_tree(mapping, tree)
+        lynx = "http://www.lynx.com/resource/"
+        crm = "http://www.cidoc-crm.org/cidoc-crm/"
+        activity = URIRef(lynx + "person/PER_0001/activity/e1")
+        participants = set(graph.objects(activity, URIRef(crm + "P11_had_participant")))
+        self.assertIn(URIRef(lynx + "person/PER_0050"), participants)
+        self.assertIn(URIRef(lynx + "person/by-name/person-x-unknown"), participants)
+        self.assertNotIn(URIRef(lynx + "person/by-name/person-friedrich-matz"), participants)
+        ranges = set(graph.objects(None, URIRef(crm + "P02_has_range")))
+        self.assertIn(URIRef(lynx + "person/PER_0050"), ranges)
+
+
+if __name__ == "__main__":
+    unittest.main()
diff --git a/script/transformer/cli.py b/script/transformer/cli.py
index ecda020..13067a4 100755
--- a/script/transformer/cli.py
+++ b/script/transformer/cli.py
@@ -20,6 +20,7 @@ from .google_drive import (
     print_credentials_help,
     resolve_access_token,
 )
+from .person_reconciliation import default_candidates_path, reconcile_file
 from .source_xml import rows_to_source_xml, sanitize_filename, worksheet_to_source_xml
 from .xslt_runner import load_stylesheet, load_stylesheet_mapping, write_source_exports
 
@@ -88,6 +89,15 @@ def build_parser() -> argparse.ArgumentParser:
         type=Path,
         help="JSON from the entity-extraction project; writes <name>_entities.xml with the entities of each row.",
     )
+    parser.add_argument(
+        "--reconcile-persons",
+        type=Path,
+        nargs="?",
+        const=SCRIPT_DIR / "config" / "person_reconciliation.yaml",
+        help="With --entities: link the persons of <name>_entities.xml to the spreadsheet persons (Unique_ID). "
+        "Optional reconciliation YAML; defaults to config/person_reconciliation.yaml. "
+        "Possible matches are written to <name>_entities_person_candidates.csv.",
+    )
     parser.add_argument(
         "--rdf-mapping",
         type=Path,
@@ -172,6 +182,12 @@ def main(argv: Iterable[str] | None = None) -> int:
         except (OSError, ValueError) as exc:
             parser.error(str(exc))
 
+    if args.reconcile_persons is not None:
+        if entity_store is None:
+            parser.error("--reconcile-persons requires --entities")
+        if not args.reconcile_persons.is_file():
+            parser.error(f"Person reconciliation file does not exist: {args.reconcile_persons}")
+
     rdf_mappings = []
     if args.rdf_mapping:
         from .rdf_mapper import export_rdf, load_mapping, serialization_format
@@ -189,6 +205,12 @@ def main(argv: Iterable[str] | None = None) -> int:
             entities_path = xml_path.with_name(f"{xml_path.stem}_entities{xml_path.suffix}")
             if write_entity_tables(source_root, entities_path):
                 print(f"Writing entities to {entities_path}...")
+                if args.reconcile_persons is not None:
+                    candidates_path = default_candidates_path(entities_path)
+                    summary = reconcile_file(
+                        xml_path, entities_path, entities_path, args.reconcile_persons, candidates_path
+                    )
+                    print(f"Reconciled persons in {entities_path} ({summary}); candidates in {candidates_path}")
         for rdf_mapping in rdf_mappings:
             export_rdf(rdf_mapping, xml_path, args.rdf_format)
 
diff --git a/script/transformer/person_reconciliation.py b/script/transformer/person_reconciliation.py
new file mode 100644
index 0000000..98deb68
--- /dev/null
+++ b/script/transformer/person_reconciliation.py
@@ -0,0 +1,367 @@
+"""Link the persons found by entity extraction to the persons of the spreadsheet.
+
+The spreadsheet (main XML, one ``<row>`` per person with ``Unique_ID`` and
+``Name_Surname``) is the authority. Persons mentioned in free text appear in
+
+- the entities XML (``<name>_entities.xml``): ``/scheda/row/Persons/Person`` with a ``<Name>``;
+- the timeline XML of the entity-extraction project: ``/persons/person//participant``
+  with the name as text.
+
+Each of those elements gets a ``match`` attribute and, when it is linked, a
+``unique_id`` attribute that the RDF mappings use to mint ``person/{Unique_ID}``
+instead of ``person/by-name/{id}``:
+
+- ``config``: listed in the reconciliation file (``reconcile:`` section);
+- ``exact``: the normalized name equals exactly one spreadsheet name;
+- ``self``: an exact or config match on the subject of the same row (kept, but flagged);
+- ``candidate``: a possible match (initials, fuzzy, or an ambiguous exact name). Not
+  linked; written to the candidates CSV for review, then promoted via ``reconcile:``;
+- ``none``: no match; the person stays a text-only ``by-name`` person.
+
+Ids or names listed under ``distinct:`` are never linked automatically (homonyms).
+Matching is deterministic, so re-running on the same input gives the same output.
+"""
+
+from __future__ import annotations
+
+import argparse
+import csv
+import logging
+import re
+import unicodedata
+from dataclasses import dataclass, field
+from difflib import SequenceMatcher
+from pathlib import Path
+from typing import Iterable, Iterator
+from xml.etree.ElementTree import Element, ElementTree, TreeBuilder, XMLParser
+
+LOGGER = logging.getLogger(__name__)
+
+DEFAULT_FUZZY_THRESHOLD = 0.88
+MATCH_ATTRIBUTES = ("unique_id", "match")
+CANDIDATE_FIELDS = ("file", "subject", "element_id", "name", "method", "score", "candidate_unique_id", "candidate_name")
+PARTICLES = {"de", "di", "da", "del", "della", "dei", "degli", "van", "von", "der", "den", "le", "la"}
+
+
+def name_tokens(name: str) -> list[str]:
+    """Lower-case ASCII tokens of a name; 'Rossi, Giovanni' becomes ['giovanni', 'rossi']."""
+
+    if "," in name:
+        surname, _, given = name.partition(",")
+        name = f"{given} {surname}"
+    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
+    return [token for token in re.split(r"[^a-z0-9]+", ascii_name.lower()) if token]
+
+
+def name_key(name: str) -> str:
+    """Normalized key of a name, independent of case, accents, punctuation and 'Surname, Name' order."""
+
+    return "-".join(name_tokens(name))
+
+
+def reference_key(reference: str) -> str:
+    """Key of a config entry: an extracted id ('person-g-rossi') or a name ('G. Rossi')."""
+
+    reference = reference.strip()
+    if reference.startswith("person-"):
+        reference = reference[len("person-"):]
+    return name_key(reference)
+
+
+@dataclass
+class SpreadsheetPerson:
+    unique_id: str
+    name: str
+
+
+@dataclass
+class Match:
+    method: str
+    unique_id: str = ""
+    score: float = 1.0
+    candidates: list[tuple[SpreadsheetPerson, str, float]] = field(default_factory=list)
+
+
+@dataclass
+class Reconciliation:
+    """Manual decisions from the reconciliation YAML file."""
+
+    links: dict[str, str] = field(default_factory=dict)
+    distinct: set[str] = field(default_factory=set)
+
+    @classmethod
+    def load(cls, path: Path | None) -> "Reconciliation":
+        if path is None:
+            return cls()
+        import yaml
+
+        try:
+            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
+        except yaml.YAMLError as exc:
+            raise ValueError(f"Invalid YAML in {path}: {exc}") from exc
+        if not isinstance(document, dict):
+            raise ValueError(f"{path} must be a YAML object with 'reconcile' and/or 'distinct'.")
+        links = document.get("reconcile") or {}
+        distinct = document.get("distinct") or []
+        if not isinstance(links, dict) or not isinstance(distinct, list):
+            raise ValueError(f"{path}: 'reconcile' must be a mapping and 'distinct' a list.")
+        return cls(
+            links={reference_key(str(key)): str(value).strip() for key, value in links.items() if str(value).strip()},
+            distinct={reference_key(str(item)) for item in distinct},
+        )
+
+
+class PersonIndex:
+    """Spreadsheet persons indexed by normalized name."""
+
+    def __init__(self, persons: Iterable[SpreadsheetPerson]):
+        self.persons: dict[str, SpreadsheetPerson] = {}
+        self.by_key: dict[str, list[SpreadsheetPerson]] = {}
+        for person in persons:
+            if person.unique_id in self.persons:
+                LOGGER.warning("Duplicate Unique_ID %s in the spreadsheet; keeping the first row.", person.unique_id)
+                continue
+            self.persons[person.unique_id] = person
+            for key in self.keys(person.name):
+                bucket = self.by_key.setdefault(key, [])
+                if person not in bucket:
+                    bucket.append(person)
+
+    @staticmethod
+    def keys(name: str) -> list[str]:
+        """The name as written and, for two-token names, the swapped order ('Rossi Giovanni')."""
+
+        tokens = name_tokens(name)
+        if not tokens:
+            return []
+        keys = ["-".join(tokens)]
+        if len(tokens) == 2:
+            keys.append("-".join(reversed(tokens)))
+        return keys
+
+    @classmethod
+    def from_main_xml(cls, root: Element) -> "PersonIndex":
+        persons = []
+        for row in root.iter("row"):
+            unique_id = (row.findtext("Unique_ID") or "").strip()
+            name = (row.findtext("Name_Surname") or "").strip()
+            if unique_id and name:
+                persons.append(SpreadsheetPerson(unique_id, name))
+        return cls(persons)
+
+    def __len__(self) -> int:
+        return len(self.persons)
+
+
+class PersonMatcher:
+    def __init__(self, index: PersonIndex, reconciliation: Reconciliation, fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD):
+        self.index = index
+        self.reconciliation = reconciliation
+        self.fuzzy_threshold = fuzzy_threshold
+        for key, unique_id in reconciliation.links.items():
+            if unique_id not in index.persons:
+                LOGGER.warning("Reconciliation entry %r points to unknown Unique_ID %s.", key, unique_id)
+
+    def match(self, name: str, element_id: str = "") -> Match:
+        keys = [key for key in (reference_key(element_id) if element_id else "", name_key(name)) if key]
+        for key in keys:
+            unique_id = self.reconciliation.links.get(key)
+            if unique_id and unique_id in self.index.persons:
+                return Match("config", unique_id)
+        if not keys:
+            return Match("none", score=0.0)
+
+        if any(key in self.reconciliation.distinct for key in keys):
+            return Match("none", score=0.0)
+        exact = self.index.by_key.get(name_key(name), [])
+        if len(exact) == 1:
+            return Match("exact", exact[0].unique_id)
+        candidates: list[tuple[SpreadsheetPerson, str, float]] = [(person, "exact-ambiguous", 1.0) for person in exact]
+
+        seen = {person.unique_id for person, _, _ in candidates}
+        for person, method, score in self.similar(name):
+            if person.unique_id not in seen:
+                seen.add(person.unique_id)
+                candidates.append((person, method, score))
+        if candidates:
+            candidates.sort(key=lambda item: (-item[2], item[0].unique_id))
+            return Match("candidate", score=candidates[0][2], candidates=candidates)
+        return Match("none", score=0.0)
+
+    def similar(self, name: str) -> Iterator[tuple[SpreadsheetPerson, str, float]]:
+        """Initials-compatible names in either direction ('G. Rossi' ~ 'Giovanni Rossi') and fuzzy matches."""
+
+        tokens = name_tokens(name)
+        key = "-".join(tokens)
+        for person in self.index.persons.values():
+            other = name_tokens(person.name)
+            if initials_compatible(tokens, other) or initials_compatible(other, tokens):
+                yield person, "initials", 0.9
+                continue
+            score = max(SequenceMatcher(None, key, other_key).ratio() for other_key in PersonIndex.keys(person.name))
+            if score >= self.fuzzy_threshold:
+                yield person, "fuzzy", round(score, 3)
+
+
+def initials_compatible(tokens: list[str], other: list[str]) -> bool:
+    """Same surname (last token) and every other token is the full word or its initial, in order."""
+
+    tokens = [token for token in tokens if token not in PARTICLES]
+    other = [token for token in other if token not in PARTICLES]
+    if len(tokens) < 2 or len(other) < 2 or tokens[-1] != other[-1] or tokens == other:
+        return False
+    given, other_given = tokens[:-1], other[:-1]
+    if len(given) > len(other_given):
+        return False
+    if not any(len(token) == 1 for token in given):
+        return False
+    return all(token == word or (len(token) == 1 and word.startswith(token)) for token, word in zip(given, other_given))
+
+
+@dataclass
+class Target:
+    """One mentioned-person element in an extraction XML, with the subject of its row or person."""
+
+    element: Element
+    name: str
+    element_id: str
+    subject: str
+
+
+def iter_targets(root: Element) -> Iterator[Target]:
+    """Mentioned persons in the entities XML (<row>/<Persons>/<Person>) and the timeline XML (<person>//<participant>)."""
+
+    for row in root.iter("row"):
+        subject = (row.findtext("Unique_ID") or "").strip()
+        for persons in row.findall("Persons"):
+            for person in persons.findall("Person"):
+                yield Target(person, (person.findtext("Name") or "").strip(), person.get("id", ""), subject)
+    for person in root.iter("person"):
+        subject = (person.findtext("unique_id") or "").strip()
+        for participant in person.iter("participant"):
+            yield Target(participant, "".join(participant.itertext()).strip(), participant.get("id", ""), subject)
+
+
+@dataclass
+class Summary:
+    counts: dict[str, int] = field(default_factory=dict)
+    candidates: list[dict[str, str]] = field(default_factory=list)
+
+    def add(self, method: str) -> None:
+        self.counts[method] = self.counts.get(method, 0) + 1
+
+    def __str__(self) -> str:
+        order = ("config", "exact", "self", "candidate", "none")
+        return ", ".join(f"{method}: {self.counts.get(method, 0)}" for method in order)
+
+
+def reconcile_tree(root: Element, matcher: PersonMatcher, file_label: str = "") -> Summary:
+    """Set unique_id/match on every mentioned person of an extraction XML tree, in place."""
+
+    summary = Summary()
+    for target in iter_targets(root):
+        for attribute in MATCH_ATTRIBUTES:
+            target.element.attrib.pop(attribute, None)
+        result = matcher.match(target.name, target.element_id)
+        method = result.method
+        if result.unique_id:
+            if result.unique_id == target.subject:
+                method = "self"
+            target.element.set("unique_id", result.unique_id)
+        target.element.set("match", method)
+        summary.add(method)
+        for person, candidate_method, score in result.candidates:
+            summary.candidates.append({
+                "file": file_label,
+                "subject": target.subject,
+                "element_id": target.element_id,
+                "name": target.name,
+                "method": candidate_method,
+                "score": f"{score:.3f}",
+                "candidate_unique_id": person.unique_id,
+                "candidate_name": person.name,
+            })
+    return summary
+
+
+def parse(path: Path) -> ElementTree:
+    """Parse XML keeping comments, so rewriting a file does not drop them."""
+
+    parser = XMLParser(target=TreeBuilder(insert_comments=True))
+    try:
+        with path.open("rb") as handle:
+            parser.feed(handle.read())
+        return ElementTree(parser.close())
+    except (OSError, SyntaxError) as exc:
+        raise ValueError(f"Could not read XML {path}: {exc}") from exc
+
+
+def write_candidates(path: Path, candidates: list[dict[str, str]]) -> None:
+    path.parent.mkdir(parents=True, exist_ok=True)
+    with path.open("w", encoding="utf-8", newline="") as handle:
+        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_FIELDS)
+        writer.writeheader()
+        writer.writerows(candidates)
+
+
+def reconcile_file(
+    main_xml: Path,
+    xml_path: Path,
+    output_path: Path,
+    reconciliation_path: Path | None = None,
+    candidates_path: Path | None = None,
+    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
+) -> Summary:
+    """Reconcile one extraction XML against the spreadsheet main XML and write the result."""
+
+    index = PersonIndex.from_main_xml(parse(main_xml).getroot())
+    if not len(index):
+        raise ValueError(f"{main_xml} has no rows with Unique_ID and Name_Surname.")
+    matcher = PersonMatcher(index, Reconciliation.load(reconciliation_path), fuzzy_threshold)
+    tree = parse(xml_path)
+    summary = reconcile_tree(tree.getroot(), matcher, xml_path.name)
+    output_path.parent.mkdir(parents=True, exist_ok=True)
+    tree.write(output_path, encoding="utf-8", xml_declaration=True)
+    if candidates_path is not None:
+        write_candidates(candidates_path, summary.candidates)
+    return summary
+
+
+def default_candidates_path(output_path: Path) -> Path:
+    return output_path.with_name(f"{output_path.stem}_person_candidates.csv")
+
+
+def build_parser() -> argparse.ArgumentParser:
+    parser = argparse.ArgumentParser(
+        description="Link persons mentioned in an entities or timeline XML to the spreadsheet persons (Unique_ID)."
+    )
+    parser.add_argument("--main", type=Path, required=True, help="Main person XML from workflow 1 (Unique_ID, Name_Surname).")
+    parser.add_argument("--xml", type=Path, required=True, help="Entities XML (<name>_entities.xml) or timeline XML to reconcile.")
+    parser.add_argument("--out", type=Path, help="Output XML; defaults to <xml>_reconciled.xml. May equal --xml.")
+    parser.add_argument("--reconcile", type=Path, help="Reconciliation YAML (see config/person_reconciliation.yaml).")
+    parser.add_argument("--candidates", type=Path, help="CSV of possible matches to review; defaults to <out>_person_candidates.csv.")
+    parser.add_argument(
+        "--fuzzy-threshold",
+        type=float,
+        default=DEFAULT_FUZZY_THRESHOLD,
+        help=f"Minimum similarity (0-1) for fuzzy candidates; default {DEFAULT_FUZZY_THRESHOLD}.",
+    )
+    parser.add_argument("-v", "--verbose", action="store_true", help="Detailed logging.")
+    return parser
+
+
+def main(argv: Iterable[str] | None = None) -> int:
+    parser = build_parser()
+    args = parser.parse_args(argv)
+    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
+    if not 0 < args.fuzzy_threshold <= 1:
+        parser.error("--fuzzy-threshold must be in (0, 1].")
+    output_path = args.out or args.xml.with_name(f"{args.xml.stem}_reconciled{args.xml.suffix}")
+    candidates_path = args.candidates or default_candidates_path(output_path)
+    try:
+        summary = reconcile_file(args.main, args.xml, output_path, args.reconcile, candidates_path, args.fuzzy_threshold)
+    except (OSError, ValueError) as exc:
+        parser.error(str(exc))
+    print(f"Wrote {output_path} ({summary})")
+    print(f"Wrote {len(summary.candidates)} candidate match(es) to {candidates_path}")
+    return 0
-- 
2.43.0


From cf9cc3429a643452ea1c3d312f1b4929b2ef9a0c Mon Sep 17 00:00:00 2001
From: matteoLorenzini <matteo-lorenzini@outlook.it>
Date: Mon, 30 Nov 2026 13:40:47 +0100
Subject: [PATCH 2/2] Add run_pipeline.sh to re-run the dataset pipelines from
 config files

run_pipeline.sh runs, for each dataset configured in config/pipelines/, the
optional entity extraction, the export of one or more workbooks (every
worksheet, or one), person reconciliation of the timeline, the listed
mappings and optional extra steps (after_mappings), writing each run to a
dated folder with a latest link. --all runs the datasets in all.txt.
Configs are provided for person, scheda_catalogo, us_sabaudia, places
(with add_missing_places.py) and artwork. Remove the one-off
aggiorna_person_reconciliation.sh.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01KfxCYZjwN9QjQUbiHuuPx3
---
 README.md                                    |   23 +
 aggiorna_person_reconciliation.sh            | 1069 ------------------
 script/config/pipelines/all.txt              |    6 +
 script/config/pipelines/artwork.conf         |   12 +
 script/config/pipelines/person.conf          |   31 +
 script/config/pipelines/places.conf          |   44 +
 script/config/pipelines/scheda_catalogo.conf |   15 +
 script/config/pipelines/us_sabaudia.conf     |   17 +
 script/run_pipeline.sh                       |  310 +++++
 9 files changed, 458 insertions(+), 1069 deletions(-)
 delete mode 100755 aggiorna_person_reconciliation.sh
 create mode 100644 script/config/pipelines/all.txt
 create mode 100644 script/config/pipelines/artwork.conf
 create mode 100644 script/config/pipelines/person.conf
 create mode 100644 script/config/pipelines/places.conf
 create mode 100644 script/config/pipelines/scheda_catalogo.conf
 create mode 100644 script/config/pipelines/us_sabaudia.conf
 create mode 100755 script/run_pipeline.sh

diff --git a/README.md b/README.md
index 510d801..42c6214 100755
--- a/README.md
+++ b/README.md
@@ -35,6 +35,7 @@ script/
   xml_to_rdf.py             Entry point, workflow 3 (XML to RDF)
   add_missing_places.py     Entry point, workflow 4 (places)
   reconcile_persons.py      Entry point, person reconciliation (workflow 2)
+  run_pipeline.sh           Runs the dataset pipelines configured in config/pipelines/
   transformer/              Implementation package (see Code layout)
   xslt/                     XSLT stylesheets used by workflow 1
   mappings/                 YAML XML-to-CIDOC-CRM mappings used by workflow 3
@@ -43,6 +44,28 @@ script/
   tests/                    Unit tests
 ```
 
+## Running the dataset pipelines
+
+`script/run_pipeline.sh` runs every step of a dataset and can be re-run whenever a spreadsheet, the entities, a reconciliation file or a mapping changes. Each dataset has a config file in `script/config/pipelines/` (bash syntax; relative paths are relative to the config file); `all.txt` lists the datasets run by `--all`, in order. The provided configs (`person`, `scheda_catalogo`, `us_sabaudia`, `places`, `artwork`) assume `source-data-transformer`, `lynx_dataset` and `entity-extraction` are cloned side by side.
+
+```bash
+script/run_pipeline.sh --list                                   # datasets, sources and mappings
+script/run_pipeline.sh --all                                    # every dataset in all.txt
+script/run_pipeline.sh person us_sabaudia                       # some datasets
+script/run_pipeline.sh person --source ~/lynx/Person.xlsx --extract   # new spreadsheet, re-run entity extraction
+script/run_pipeline.sh us_sabaudia --source "~/lynx/US.xlsx::US_data_SAS2"   # one worksheet
+script/run_pipeline.sh --all --dry-run                          # only print the commands
+```
+
+A config sets:
+
+- `SOURCES`: one or more `.xlsx` workbooks (exported with `STYLESHEET`; every worksheet is processed, or one with `file.xlsx::Sheet`) or already exported `.xml` files. Globs are allowed; they skip the `_relations`, `_sample`, `_entities` and timeline files next to a main XML. `--source` replaces them for one run.
+- `MAPPINGS`: `<file in mappings/>:<input>` pairs, where the input is `main`, `relations` (`<name>_relations.xml`), `entities` (`<name>_entities.xml`), `timeline` (the reconciled timeline) or a path. To add a mapping, add a line.
+- Optionally `ENTITIES_JSON`, `TIMELINE_XML` (patterns with `{dir}` and `{stem}` of the source), `ENTITY_EXTRACTION_DIR` and `EXTRACT_FIELDS` for entity extraction (`--extract`) and person reconciliation, `RECONCILE_PERSONS`, `RDF_FORMAT`, `PUBLISH_DIR` (or `--publish DIR`: copy the RDF to e.g. a new `lynx_dataset/processed_data/.../vX.Y` folder).
+- Optionally an `after_mappings` bash function for extra steps; `places.conf` uses it to run `add_missing_places.py` on the E53 output and normalize the latest person timeline.
+
+Each run writes `script/output_data/<dataset>/<date_time>/<source>/` and points `script/output_data/<dataset>/latest` to it; it ends by listing any person candidates to review. For a new dataset, copy a config file and add its name to `all.txt`.
+
 ## Authentication options
 
 For private Google Sheets, the script supports:
diff --git a/aggiorna_person_reconciliation.sh b/aggiorna_person_reconciliation.sh
deleted file mode 100755
index 9a9cd09..0000000
--- a/aggiorna_person_reconciliation.sh
+++ /dev/null
@@ -1,1069 +0,0 @@
-#!/usr/bin/env bash
-# aggiorna_person_reconciliation.sh
-#
-# Aggiunge a source-data-transformer la riconciliazione delle persone
-# (persone estratte dal testo -> Unique_ID dell'Excel).
-#
-# Cosa fa, in ordine:
-#   1. controlla che la cartella sia il repo source-data-transformer e che non ci siano modifiche non salvate;
-#   2. crea il branch "person-reconciliation" a partire dal branch su cui sei (di solito main);
-#   3. applica il commit contenuto in fondo a questo file (file nuovi + file modificati);
-#   4. esegue i test con uv;
-#   5. (opzionale, con --dataset) lancia la riconciliazione e il mapping timeline sui dati di lynx_dataset.
-#
-# Uso:
-#   bash aggiorna_person_reconciliation.sh [--repo PERCORSO] [--dataset PERCORSO_LYNX_DATASET] [--force] [--push]
-#
-#   --repo      cartella di source-data-transformer (default: cartella corrente)
-#   --dataset   cartella di lynx_dataset: prova la pipeline su raw_data/Sperlonga_Project/raw/person/xml
-#   --force     se il branch person-reconciliation esiste già, lo cancella e lo ricrea
-#   --push      alla fine fa git push del branch su origin (poi apri la PR su GitHub)
-
-set -euo pipefail
-
-BRANCH="person-reconciliation"
-REPO="$PWD"
-DATASET=""
-FORCE=0
-PUSH=0
-
-while [[ $# -gt 0 ]]; do
-  case "$1" in
-    --repo) REPO="$2"; shift 2 ;;
-    --dataset) DATASET="$2"; shift 2 ;;
-    --force) FORCE=1; shift ;;
-    --push) PUSH=1; shift ;;
-    -h|--help) sed -n 2,22p "$0"; exit 0 ;;
-    *) echo "Opzione sconosciuta: $1 (usa --help)" >&2; exit 1 ;;
-  esac
-done
-
-SCRIPT_PATH="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
-info() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
-fail() { printf '\n\033[1;31mERRORE: %s\033[0m\n' "$*" >&2; exit 1; }
-
-# --- 1. controlli -------------------------------------------------------------
-info "Controllo il repository in $REPO"
-cd "$REPO"
-git rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail "$REPO non è un repository git."
-cd "$(git rev-parse --show-toplevel)"
-[[ -f script/transformer/rdf_mapper.py && -f script/mappings/e21_timeline.yaml ]] \
-  || fail "Questa non sembra la cartella di source-data-transformer."
-[[ -z "$(git status --porcelain)" ]] \
-  || fail "Ci sono modifiche non salvate. Fai commit o 'git stash' e rilancia."
-
-# --- 2. branch ----------------------------------------------------------------
-BASE="$(git rev-parse --abbrev-ref HEAD)"
-if [[ "$BASE" == "$BRANCH" ]]; then
-  [[ $FORCE -eq 1 ]] || fail "Sei già sul branch $BRANCH. Rilancia con --force per ricrearlo da main."
-  BASE="$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's#^origin/##' || true)"
-  BASE="${BASE:-main}"
-  git switch -q "$BASE"
-fi
-if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
-  [[ $FORCE -eq 1 ]] || fail "Il branch $BRANCH esiste già (forse da un tentativo precedente). Rilancia con --force per ricrearlo."
-  info "Cancello il vecchio branch $BRANCH"
-  git branch -D "$BRANCH"
-fi
-info "Creo il branch $BRANCH da $BASE"
-git switch -q -c "$BRANCH"
-
-# --- 3. applico il commit -----------------------------------------------------
-info "Applico le modifiche"
-if ! sed -n '/^__LYNX_PATCH_BEGIN__$/,/^__LYNX_PATCH_END__$/{//!p}' "$SCRIPT_PATH" | git am --3way --quiet; then
-  git am --abort || true
-  git switch -q "$BASE"
-  git branch -D "$BRANCH" || true
-  fail "La patch non si applica: probabilmente i file sono cambiati su GitHub da stamattina. Nessuna modifica è stata fatta."
-fi
-git --no-pager show --stat --format='Commit %h: %s' HEAD
-
-# --- 4. test ------------------------------------------------------------------
-if command -v uv >/dev/null 2>&1; then
-  info "Installo le dipendenze ed eseguo i test"
-  if uv sync --quiet && (cd script && uv run python -m unittest discover -s tests); then
-    echo "Test superati."
-  else
-    echo "ATTENZIONE: installazione dipendenze o test falliti (vedi sopra). Le modifiche sono comunque applicate sul branch $BRANCH."
-  fi
-else
-  echo "uv non trovato: salto i test. Installalo (https://docs.astral.sh/uv/) e lancia:"
-  echo "  cd script && uv run python -m unittest discover -s tests"
-fi
-
-# --- 5. prova sui dati di lynx_dataset (opzionale) -----------------------------
-if [[ -n "$DATASET" ]]; then
-  XML_DIR="$(cd "$DATASET" && pwd)/raw_data/Sperlonga_Project/raw/person/xml"
-  [[ -f "$XML_DIR/Person.xml" && -f "$XML_DIR/Person_entities_timeline_timeline.xml" ]] \
-    || fail "Non trovo Person.xml e Person_entities_timeline_timeline.xml in $XML_DIR"
-  OUT_DIR="$(pwd)/script/output_data/person_reconciliation"
-  mkdir -p "$OUT_DIR"
-  command -v uv >/dev/null 2>&1 || fail "Per --dataset serve uv."
-  info "Riconcilio le persone della timeline (i file di lynx_dataset non vengono modificati)"
-  (cd script && uv run python reconcile_persons.py \
-      --main "$XML_DIR/Person.xml" \
-      --xml "$XML_DIR/Person_entities_timeline_timeline.xml" \
-      --reconcile config/person_reconciliation.yaml \
-      --out "$OUT_DIR/Person_timeline_reconciled.xml" \
-      --candidates "$OUT_DIR/person_candidates.csv")
-  info "Genero l'RDF della timeline"
-  (cd script && uv run python xml_to_rdf.py --mapping mappings/e21_timeline.yaml \
-      --xml "$OUT_DIR/Person_timeline_reconciled.xml" --format xml \
-      --out "$OUT_DIR/E21_timeline_reconciled.rdf")
-  echo "Risultati in $OUT_DIR:"
-  echo "  Person_timeline_reconciled.xml  timeline con unique_id/match sui partecipanti"
-  echo "  person_candidates.csv           possibili corrispondenze da verificare"
-  echo "  E21_timeline_reconciled.rdf     RDF da caricare in ResearchSpace"
-fi
-
-# --- 6. push (opzionale) ------------------------------------------------------
-if [[ $PUSH -eq 1 ]]; then
-  info "Push del branch su origin"
-  git push -u origin "$BRANCH"
-  echo "Ora apri la pull request: https://github.com/matteoLorenzini/source-data-transformer/compare/$BRANCH"
-else
-  info "Fatto. Sei sul branch $BRANCH."
-  echo "Per pubblicarlo:  git push -u origin $BRANCH   (poi apri la PR su GitHub)"
-  echo "Per annullare:    git switch $BASE && git branch -D $BRANCH"
-fi
-exit 0
-
-# Sotto questa riga c'è il commit da applicare: non modificarlo.
-: <<'__LYNX_PATCH_END__'
-__LYNX_PATCH_BEGIN__
-From 742789c9737b9e6f02615fd17432983775f90228 Mon Sep 17 00:00:00 2001
-From: matteoLorenzini <matteo-lorenzini@outlook.it>
-Date: Mon, 30 Nov 2026 07:13:22 +0100
-Subject: [PATCH] Reconcile extracted persons with spreadsheet persons
-
-Mentioned persons from entity extraction got person/by-name/{id} URIs and
-were never linked to the spreadsheet persons (person/{Unique_ID}). Add a
-reconciliation step (exact/config matches, candidates CSV for initials,
-fuzzy and ambiguous names), wire it into the CLI, and make e21_timeline.yaml
-use person/{unique_id} for reconciled participants.
-
-Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
-Claude-Session: https://claude.ai/code/session_01KfxCYZjwN9QjQUbiHuuPx3
----
- README.md                                   |  23 +-
- script/config/person_reconciliation.yaml    |  14 +
- script/mappings/e21_timeline.yaml           | 114 ++++++
- script/reconcile_persons.py                 |  11 +
- script/tests/test_person_reconciliation.py  | 231 ++++++++++++
- script/transformer/cli.py                   |  22 ++
- script/transformer/person_reconciliation.py | 367 ++++++++++++++++++++
- 7 files changed, 780 insertions(+), 2 deletions(-)
- create mode 100644 script/config/person_reconciliation.yaml
- create mode 100644 script/reconcile_persons.py
- create mode 100644 script/tests/test_person_reconciliation.py
- create mode 100644 script/transformer/person_reconciliation.py
-
-diff --git a/README.md b/README.md
-index 8ebe771..e9a46d9 100755
---- a/README.md
-+++ b/README.md
-@@ -34,10 +34,11 @@ script/
-   download_drive_excel.py   Entry point, workflow 1 (spreadsheet export)
-   xml_to_rdf.py             Entry point, workflow 3 (XML to RDF)
-   add_missing_places.py     Entry point, workflow 4 (places)
-+  reconcile_persons.py      Entry point, person reconciliation (workflow 2)
-   transformer/              Implementation package (see Code layout)
-   xslt/                     XSLT stylesheets used by workflow 1
-   mappings/                 YAML XML-to-CIDOC-CRM mappings used by workflow 3
--  config/                   Place reconciliation and GeoNames pins used by workflow 4
-+  config/                   Place and person reconciliation, GeoNames pins
-   tools/                    One-time maintenance tools (3M/X3ML migration)
-   tests/                    Unit tests
- ```
-@@ -108,6 +109,24 @@ uv run python download_drive_excel.py --file /path/to/Person.xlsx --stylesheet-m
- Existing extraction caches remain usable: pass their path to `--output` in the extraction project. See its README for installation, options, the JSON contract, and timeline XML. The timeline is mapped in [Workflow 3](#workflow-3-xml-to-cidoc-crm-rdf) with `e21_timeline.yaml`.
- - With `--entities`, `<name>.xml` keeps only the spreadsheet fields and the entities are written to `<name>_entities.xml`, grouped by spreadsheet row: each `<row index="...">` holds the row's `<Unique_ID>` followed by `<Persons>` (other people mentioned), `<Places>`, `<Organizations>`, `<Roles>`, `<Events>`, and `<Works>`; empty groups are skipped. Each `<Person>`, `<Place>`, `<Organization>` and `<Work>` has a `<Relation>` (for example `teacher`, `place of study`, `employer`, or `author`) when the text states how it relates to the row's subject. Records have an `id` such as `place-sperlonga` (the same place gets the same id in every row) or `role-3` (numbered across the file). Places and organizations appear once per row with all their `<Source>` mentions (the verbatim sentence, its `row`, and its `field`) and list the roles and events that refer to them (`<Role ref="role-4">` with its `<Title>`, `<From>`, and `<To>`). Roles and events have a `<Title>` or `<Label>`, optional `<From>` / `<To>`, and `<Organization ref="..."/>` / `<Place ref="..."/>` references; events also have a `<Person ref="..."/>` for each other person involved, and those persons list the event back (`<Event ref="event-1">`). Identical roles found in several columns of a row are merged into one record with several sources. This is the input for the later RDF step. The CSV export is unchanged.
- 
-+### Person reconciliation
-+
-+Persons mentioned in free text are separate from the spreadsheet persons: without reconciliation the timeline mapping gives them `person/by-name/{id}` URIs, so a person who is both a spreadsheet row and a mention in another biography becomes two nodes. `reconcile_persons.py` links each mentioned person to a spreadsheet `Unique_ID` (matched on `Name_Surname`) by adding `unique_id` and `match` attributes; `e21_timeline.yaml` then uses `person/{unique_id}`, the same URI as `e21.yaml`.
-+
-+Run it on the timeline XML before mapping it, from the `script` directory:
-+
-+```bash
-+uv run python reconcile_persons.py --main /path/to/Person.xml --xml /path/to/Person_entities_timeline.xml \
-+  --reconcile config/person_reconciliation.yaml --out /path/to/Person_entities_timeline_reconciled.xml
-+uv run python xml_to_rdf.py --mapping mappings/e21_timeline.yaml --xml /path/to/Person_entities_timeline_reconciled.xml --out person_timeline.ttl
-+```
-+
-+To reconcile `<name>_entities.xml` within workflow 1, add `--reconcile-persons` (optionally followed by a YAML path) to the `download_drive_excel.py --entities` command; the file is updated in place.
-+
-+- `match` is `config` (listed in the reconciliation file), `exact` (normalized name equals exactly one spreadsheet name; case, accents, punctuation and `Surname, Name` order are ignored, and two-token names also match in swapped order), `self` (the row's own subject), `candidate`, or `none`. Only `config`, `exact` and `self` set `unique_id`.
-+- Candidates (initials such as `G. Rossi`, fuzzy matches above `--fuzzy-threshold`, default 0.88, and names shared by several spreadsheet rows) are never linked automatically. They are written to `<out>_person_candidates.csv`; confirm them by adding the extracted id or name to the `reconcile:` section of [script/config/person_reconciliation.yaml](script/config/person_reconciliation.yaml), and list homonyms that must stay separate under `distinct:`.
-+- The step is deterministic and can be re-run: previous `unique_id` / `match` attributes are replaced.
-+
- ## Workflow 3: XML to CIDOC-CRM RDF
- 
- The XML to CIDOC-CRM step runs in Python (`rdflib`) from YAML mapping files, replacing the 3M/X3ML tool and its generator policy. A mapping file bundles the namespaces, the URI generators (the former generator policy), and the rules (the former X3ML). The mappings migrated from 3M are in `script/mappings/`: `e18.yaml` (catalog objects), `e21.yaml` (persons), `e53.yaml` (places and sites), `a8_a2.yaml` (stratigraphic units), and the `*_relations.yaml` files for the relation exports. The key `source` (`main`, `relations`, or `entities`) selects which export a mapping reads. The header of `script/transformer/rdf_mapper.py` documents the format.
-@@ -176,7 +195,7 @@ Tests for this step: `cd script; uv run python -m unittest discover -s tests`.
- 
- ## Code layout
- 
--`script/download_drive_excel.py` is a thin entry point. The implementation is in `script/transformer/`: `google_drive.py` (downloads and authentication), `source_xml.py` (worksheet to source XML), `xslt_runner.py` (stylesheet loading and exports), `entities.py` (entity JSON integration), `entity_tables.py` (per-domain entity files), `rdf_mapper.py` (XML to RDF mapping engine), and `cli.py` (argument parsing and orchestration). `script/xml_to_rdf.py` and `script/add_missing_places.py` are thin entry points for workflows 3 and 4.
-+`script/download_drive_excel.py` is a thin entry point. The implementation is in `script/transformer/`: `google_drive.py` (downloads and authentication), `source_xml.py` (worksheet to source XML), `xslt_runner.py` (stylesheet loading and exports), `entities.py` (entity JSON integration), `entity_tables.py` (per-domain entity files), `person_reconciliation.py` (links extracted persons to spreadsheet persons), `rdf_mapper.py` (XML to RDF mapping engine), and `cli.py` (argument parsing and orchestration). `script/xml_to_rdf.py` and `script/add_missing_places.py` are thin entry points for workflows 3 and 4.
- 
- ## Tests
- 
-diff --git a/script/config/person_reconciliation.yaml b/script/config/person_reconciliation.yaml
-new file mode 100644
-index 0000000..278d18e
---- /dev/null
-+++ b/script/config/person_reconciliation.yaml
-@@ -0,0 +1,14 @@
-+# Person reconciliation for reconcile_persons.py and download_drive_excel.py --reconcile-persons.
-+#
-+# Keys can be an extracted id (person-g-rossi) or a name as written in the text (G. Rossi):
-+# both are normalized the same way (case, accents, punctuation, "Surname, Name" order).
-+# Review <out>_person_candidates.csv after each run and move confirmed rows here.
-+
-+# Extracted person -> spreadsheet Unique_ID.
-+reconcile:
-+  # person-g-rossi: PER_0042
-+  # "Rossi, G.": PER_0042
-+
-+# Extracted persons that must never be linked automatically (homonyms of a spreadsheet person).
-+distinct:
-+  # - person-mario-bianchi
-diff --git a/script/mappings/e21_timeline.yaml b/script/mappings/e21_timeline.yaml
-index 829d041..b8b553b 100755
---- a/script/mappings/e21_timeline.yaml
-+++ b/script/mappings/e21_timeline.yaml
-@@ -10,6 +10,10 @@
- #   birth  E67_Birth / death E69_Death
- #   all    P2_has_type E55_Type, P4_has_time-span E52_Time-Span (P82a / P82b), P7_took_place_at E53_Place,
- #          P67i_is_referred_to_by E33_Linguistic_Object (the source sentence)
-+#
-+# Participants: run reconcile_persons.py on the timeline XML first. A participant with @unique_id
-+# (linked to a spreadsheet row) becomes person/{unique_id}, the same node as the e21.yaml person, and
-+# gets no extra label; a participant without it stays person/by-name/{id}, labelled with its text.
- name: Person_timeline
- source: main
- namespaces:
-@@ -222,6 +226,22 @@ rules:
-           id: '@id'
-       label: text()
-   - range: participant
-+    when:
-+      exists: '@unique_id'
-+    predicate: crm:P11_had_participant
-+    entity:
-+      types:
-+      - crm:E21_Person
-+      uri:
-+        generator: URIwithTypeAndId
-+        args:
-+          type:
-+            const: person
-+          id: '@unique_id'
-+  - range: participant
-+    when:
-+      not:
-+        exists: '@unique_id'
-     predicate: crm:P11_had_participant
-     entity:
-       types:
-@@ -232,6 +252,45 @@ rules:
-           id: '@id'
-       label: text()
-   - range: participant
-+    when:
-+      exists: '@unique_id'
-+    through:
-+    - predicate: crm:P01i_is_domain_of
-+      entity:
-+        types:
-+        - crm:PC14_carried_out_by
-+        uri:
-+          generator: participation
-+          args:
-+            person: ../../../unique_id/text()
-+            entry: ../@id
-+            participant: '@id'
-+        additional:
-+        - predicate: crm:P14.1_in_the_role_of
-+          entity:
-+            types:
-+            - crm:E55_Type
-+            uri:
-+              generator: lynxType
-+              args:
-+                kind:
-+                  const: participant-role
-+                id: '@role'
-+            label: '@role'
-+    predicate: crm:P02_has_range
-+    entity:
-+      types:
-+      - crm:E21_Person
-+      uri:
-+        generator: URIwithTypeAndId
-+        args:
-+          type:
-+            const: person
-+          id: '@unique_id'
-+  - range: participant
-+    when:
-+      not:
-+        exists: '@unique_id'
-     through:
-     - predicate: crm:P01i_is_domain_of
-       entity:
-@@ -453,6 +512,22 @@ rules:
-           id: '@id'
-       label: text()
-   - range: participant
-+    when:
-+      exists: '@unique_id'
-+    predicate: crm:P11_had_participant
-+    entity:
-+      types:
-+      - crm:E21_Person
-+      uri:
-+        generator: URIwithTypeAndId
-+        args:
-+          type:
-+            const: person
-+          id: '@unique_id'
-+  - range: participant
-+    when:
-+      not:
-+        exists: '@unique_id'
-     predicate: crm:P11_had_participant
-     entity:
-       types:
-@@ -463,6 +538,45 @@ rules:
-           id: '@id'
-       label: text()
-   - range: participant
-+    when:
-+      exists: '@unique_id'
-+    through:
-+    - predicate: crm:P01i_is_domain_of
-+      entity:
-+        types:
-+        - crm:PC14_carried_out_by
-+        uri:
-+          generator: participation
-+          args:
-+            person: ../../../unique_id/text()
-+            entry: ../@id
-+            participant: '@id'
-+        additional:
-+        - predicate: crm:P14.1_in_the_role_of
-+          entity:
-+            types:
-+            - crm:E55_Type
-+            uri:
-+              generator: lynxType
-+              args:
-+                kind:
-+                  const: participant-role
-+                id: '@role'
-+            label: '@role'
-+    predicate: crm:P02_has_range
-+    entity:
-+      types:
-+      - crm:E21_Person
-+      uri:
-+        generator: URIwithTypeAndId
-+        args:
-+          type:
-+            const: person
-+          id: '@unique_id'
-+  - range: participant
-+    when:
-+      not:
-+        exists: '@unique_id'
-     through:
-     - predicate: crm:P01i_is_domain_of
-       entity:
-diff --git a/script/reconcile_persons.py b/script/reconcile_persons.py
-new file mode 100644
-index 0000000..d64353c
---- /dev/null
-+++ b/script/reconcile_persons.py
-@@ -0,0 +1,11 @@
-+"""Link persons extracted from free text to the spreadsheet persons. See transformer/person_reconciliation.py."""
-+
-+import sys
-+from pathlib import Path
-+
-+sys.path.insert(0, str(Path(__file__).resolve().parent))
-+
-+from transformer.person_reconciliation import main
-+
-+if __name__ == "__main__":
-+    raise SystemExit(main())
-diff --git a/script/tests/test_person_reconciliation.py b/script/tests/test_person_reconciliation.py
-new file mode 100644
-index 0000000..4fcf6c2
---- /dev/null
-+++ b/script/tests/test_person_reconciliation.py
-@@ -0,0 +1,231 @@
-+"""Tests for person reconciliation. Run from the script directory: python -m unittest discover -s tests"""
-+
-+import csv
-+import sys
-+import tempfile
-+import unittest
-+from pathlib import Path
-+from xml.etree.ElementTree import fromstring
-+
-+sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
-+
-+from transformer.person_reconciliation import (
-+    PersonIndex,
-+    PersonMatcher,
-+    Reconciliation,
-+    SpreadsheetPerson,
-+    initials_compatible,
-+    name_key,
-+    name_tokens,
-+    reconcile_file,
-+    reconcile_tree,
-+)
-+
-+MAIN_XML = """<?xml version="1.0" encoding="UTF-8"?>
-+<scheda>
-+  <row index="2"><Unique_ID>PER_0001</Unique_ID><Name_Surname>Ada Lovelace</Name_Surname></row>
-+  <row index="3"><Unique_ID>PER_0042</Unique_ID><Name_Surname>Giovanni Rossi</Name_Surname></row>
-+  <row index="4"><Unique_ID>PER_0050</Unique_ID><Name_Surname>Friedrich Matz</Name_Surname></row>
-+  <row index="5"><Unique_ID>PER_0060</Unique_ID><Name_Surname>Mario Bianchi</Name_Surname></row>
-+  <row index="6"><Unique_ID>PER_0061</Unique_ID><Name_Surname>Maria Bianchi</Name_Surname></row>
-+  <row index="7"><Unique_ID>PER_0070</Unique_ID><Name_Surname>Luca Verdi</Name_Surname></row>
-+  <row index="8"><Unique_ID>PER_0071</Unique_ID><Name_Surname>Luca Verdi</Name_Surname></row>
-+</scheda>
-+"""
-+
-+ENTITIES_XML = """<?xml version="1.0" encoding="UTF-8"?>
-+<scheda>
-+  <row index="2">
-+    <Unique_ID>PER_0001</Unique_ID>
-+    <Persons>
-+      <!-- kept on rewrite -->
-+      <Person id="person-giovanni-rossi"><Name>Giovanni Rossi</Name></Person>
-+      <Person id="person-g-rossi"><Name>G. Rossi</Name></Person>
-+      <Person id="person-ada-lovelace"><Name>Ada Lovelace</Name></Person>
-+      <Person id="person-luca-verdi"><Name>Luca Verdi</Name></Person>
-+      <Person id="person-nobody-known"><Name>Nobody Known</Name></Person>
-+    </Persons>
-+  </row>
-+</scheda>
-+"""
-+
-+TIMELINE_XML = """<?xml version="1.0" encoding="UTF-8"?>
-+<persons>
-+  <person>
-+    <unique_id>PER_0001</unique_id>
-+    <name>Ada Lovelace</name>
-+    <timeline>
-+      <entry id="e1" category="event">
-+        <label>Excavation</label>
-+        <participant id="person-friedrich-matz" role="teacher">Matz, Friedrich</participant>
-+        <participant id="person-x-unknown">X Unknown</participant>
-+      </entry>
-+    </timeline>
-+  </person>
-+</persons>
-+"""
-+
-+
-+def matcher(**config) -> PersonMatcher:
-+    index = PersonIndex.from_main_xml(fromstring(MAIN_XML))
-+    return PersonMatcher(index, Reconciliation(**config))
-+
-+
-+class NameTests(unittest.TestCase):
-+    def test_normalization(self):
-+        self.assertEqual("giovanni-rossi", name_key("  Giovanni   ROSSI "))
-+        self.assertEqual("giovanni-rossi", name_key("Rossi, Giovanni"))
-+        self.assertEqual("nicolo-della-valle", name_key("Nicolò della Valle"))
-+        self.assertEqual(["g", "rossi"], name_tokens("G. Rossi"))
-+
-+    def test_initials(self):
-+        self.assertTrue(initials_compatible(["g", "rossi"], ["giovanni", "rossi"]))
-+        self.assertTrue(initials_compatible(["g", "b", "rossi"], ["giovanni", "battista", "rossi"]))
-+        self.assertFalse(initials_compatible(["m", "rossi"], ["giovanni", "rossi"]))
-+        self.assertFalse(initials_compatible(["giovanni", "rossi"], ["giovanni", "rossi"]))
-+        self.assertFalse(initials_compatible(["rossi"], ["giovanni", "rossi"]))
-+
-+    def test_swapped_two_token_names_are_indexed(self):
-+        index = PersonIndex([SpreadsheetPerson("P1", "Giovanni Rossi")])
-+        self.assertIn("rossi-giovanni", index.by_key)
-+
-+
-+class MatcherTests(unittest.TestCase):
-+    def test_exact_match(self):
-+        result = matcher().match("Giovanni Rossi", "person-giovanni-rossi")
-+        self.assertEqual(("exact", "PER_0042"), (result.method, result.unique_id))
-+        self.assertEqual("PER_0042", matcher().match("Rossi Giovanni").unique_id)
-+
-+    def test_initials_are_only_candidates(self):
-+        result = matcher().match("G. Rossi", "person-g-rossi")
-+        self.assertEqual("candidate", result.method)
-+        self.assertEqual("", result.unique_id)
-+        self.assertEqual(("PER_0042", "initials"), (result.candidates[0][0].unique_id, result.candidates[0][1]))
-+
-+    def test_initials_in_spreadsheet_name(self):
-+        index = PersonIndex([SpreadsheetPerson("1002", "R. Herbig")])
-+        result = PersonMatcher(index, Reconciliation()).match("Reinhard Herbig", "reinhard-herbig")
-+        self.assertEqual(("candidate", "1002", "initials"), (result.method, result.candidates[0][0].unique_id, result.candidates[0][1]))
-+
-+    def test_config_by_id_or_name(self):
-+        by_id = matcher(links={"g-rossi": "PER_0042"}).match("G. Rossi", "person-g-rossi")
-+        self.assertEqual(("config", "PER_0042"), (by_id.method, by_id.unique_id))
-+        reconciliation = Reconciliation(links={name_key("Rossi, G."): "PER_0042"})
-+        by_name = PersonMatcher(PersonIndex.from_main_xml(fromstring(MAIN_XML)), reconciliation).match("G. Rossi")
-+        self.assertEqual("PER_0042", by_name.unique_id)
-+
-+    def test_config_to_unknown_id_is_ignored(self):
-+        result = matcher(links={"g-rossi": "PER_9999"}).match("G. Rossi", "person-g-rossi")
-+        self.assertEqual("candidate", result.method)
-+
-+    def test_distinct_blocks_automatic_links(self):
-+        result = matcher(distinct={"mario-bianchi"}).match("Mario Bianchi", "person-mario-bianchi")
-+        self.assertEqual(("none", ""), (result.method, result.unique_id))
-+
-+    def test_homonyms_in_spreadsheet_are_candidates(self):
-+        result = matcher().match("Luca Verdi")
-+        self.assertEqual("candidate", result.method)
-+        self.assertEqual({"PER_0070", "PER_0071"}, {person.unique_id for person, _, _ in result.candidates})
-+        self.assertEqual({"exact-ambiguous"}, {method for _, method, _ in result.candidates})
-+
-+    def test_fuzzy_candidate(self):
-+        result = matcher().match("Giovani Rossi")
-+        self.assertEqual("candidate", result.method)
-+        self.assertEqual(("PER_0042", "fuzzy"), (result.candidates[0][0].unique_id, result.candidates[0][1]))
-+
-+    def test_no_match(self):
-+        self.assertEqual("none", matcher().match("Nobody Known").method)
-+
-+
-+class ReconcileTreeTests(unittest.TestCase):
-+    def test_entities_xml(self):
-+        root = fromstring(ENTITIES_XML)
-+        summary = reconcile_tree(root, matcher(), "Person_entities.xml")
-+        persons = {person.get("id"): person for person in root.iter("Person")}
-+        self.assertEqual("PER_0042", persons["person-giovanni-rossi"].get("unique_id"))
-+        self.assertEqual("exact", persons["person-giovanni-rossi"].get("match"))
-+        self.assertIsNone(persons["person-g-rossi"].get("unique_id"))
-+        self.assertEqual("candidate", persons["person-g-rossi"].get("match"))
-+        self.assertEqual(("self", "PER_0001"), (persons["person-ada-lovelace"].get("match"),
-+                                                persons["person-ada-lovelace"].get("unique_id")))
-+        self.assertEqual("none", persons["person-nobody-known"].get("match"))
-+        self.assertEqual({"exact": 1, "candidate": 2, "self": 1, "none": 1}, summary.counts)
-+        self.assertEqual(3, len(summary.candidates))
-+
-+    def test_timeline_xml(self):
-+        root = fromstring(TIMELINE_XML)
-+        reconcile_tree(root, matcher())
-+        participants = {p.get("id"): p for p in root.iter("participant")}
-+        self.assertEqual("PER_0050", participants["person-friedrich-matz"].get("unique_id"))
-+        self.assertEqual("teacher", participants["person-friedrich-matz"].get("role"))
-+        self.assertIsNone(participants["person-x-unknown"].get("unique_id"))
-+
-+    def test_rerun_clears_stale_links(self):
-+        root = fromstring(ENTITIES_XML)
-+        reconcile_tree(root, matcher(links={"g-rossi": "PER_0042"}))
-+        reconcile_tree(root, matcher())
-+        person = next(p for p in root.iter("Person") if p.get("id") == "person-g-rossi")
-+        self.assertIsNone(person.get("unique_id"))
-+        self.assertEqual("candidate", person.get("match"))
-+
-+
-+class ReconcileFileTests(unittest.TestCase):
-+    def test_files_config_and_candidates(self):
-+        with tempfile.TemporaryDirectory() as directory:
-+            folder = Path(directory)
-+            (folder / "Person.xml").write_text(MAIN_XML, encoding="utf-8")
-+            (folder / "Person_entities.xml").write_text(ENTITIES_XML, encoding="utf-8")
-+            (folder / "reconcile.yaml").write_text(
-+                "reconcile:\n  person-g-rossi: PER_0042\ndistinct:\n  - Luca Verdi\n", encoding="utf-8"
-+            )
-+            output = folder / "Person_entities.xml"
-+            candidates = folder / "candidates.csv"
-+            summary = reconcile_file(
-+                folder / "Person.xml", output, output, folder / "reconcile.yaml", candidates
-+            )
-+            self.assertEqual({"exact": 1, "config": 1, "self": 1, "none": 2}, summary.counts)
-+            text = output.read_text(encoding="utf-8")
-+            self.assertIn("kept on rewrite", text)
-+            self.assertIn('unique_id="PER_0042" match="config"', text)
-+            with candidates.open(encoding="utf-8", newline="") as handle:
-+                self.assertEqual([], list(csv.DictReader(handle)))
-+
-+    def test_empty_config_file(self):
-+        with tempfile.TemporaryDirectory() as directory:
-+            path = Path(directory) / "empty.yaml"
-+            path.write_text("reconcile:\n  # nothing yet\ndistinct:\n", encoding="utf-8")
-+            reconciliation = Reconciliation.load(path)
-+            self.assertEqual(({}, set()), (reconciliation.links, reconciliation.distinct))
-+
-+    def test_default_config_loads(self):
-+        Reconciliation.load(Path(__file__).resolve().parent.parent / "config" / "person_reconciliation.yaml")
-+
-+
-+@unittest.skipUnless(__import__("importlib").util.find_spec("rdflib"), "rdflib not installed")
-+class TimelineMappingTests(unittest.TestCase):
-+    def test_reconciled_participant_uses_spreadsheet_uri(self):
-+        from lxml import etree
-+        from rdflib import URIRef
-+
-+        from transformer.rdf_mapper import load_mapping, transform_tree
-+
-+        root = fromstring(TIMELINE_XML)
-+        reconcile_tree(root, matcher())
-+        from xml.etree.ElementTree import tostring
-+
-+        tree = etree.ElementTree(etree.fromstring(tostring(root)))
-+        mapping = load_mapping(Path(__file__).resolve().parent.parent / "mappings" / "e21_timeline.yaml")
-+        graph = transform_tree(mapping, tree)
-+        lynx = "http://www.lynx.com/resource/"
-+        crm = "http://www.cidoc-crm.org/cidoc-crm/"
-+        activity = URIRef(lynx + "person/PER_0001/activity/e1")
-+        participants = set(graph.objects(activity, URIRef(crm + "P11_had_participant")))
-+        self.assertIn(URIRef(lynx + "person/PER_0050"), participants)
-+        self.assertIn(URIRef(lynx + "person/by-name/person-x-unknown"), participants)
-+        self.assertNotIn(URIRef(lynx + "person/by-name/person-friedrich-matz"), participants)
-+        ranges = set(graph.objects(None, URIRef(crm + "P02_has_range")))
-+        self.assertIn(URIRef(lynx + "person/PER_0050"), ranges)
-+
-+
-+if __name__ == "__main__":
-+    unittest.main()
-diff --git a/script/transformer/cli.py b/script/transformer/cli.py
-index ecda020..13067a4 100755
---- a/script/transformer/cli.py
-+++ b/script/transformer/cli.py
-@@ -20,6 +20,7 @@ from .google_drive import (
-     print_credentials_help,
-     resolve_access_token,
- )
-+from .person_reconciliation import default_candidates_path, reconcile_file
- from .source_xml import rows_to_source_xml, sanitize_filename, worksheet_to_source_xml
- from .xslt_runner import load_stylesheet, load_stylesheet_mapping, write_source_exports
- 
-@@ -88,6 +89,15 @@ def build_parser() -> argparse.ArgumentParser:
-         type=Path,
-         help="JSON from the entity-extraction project; writes <name>_entities.xml with the entities of each row.",
-     )
-+    parser.add_argument(
-+        "--reconcile-persons",
-+        type=Path,
-+        nargs="?",
-+        const=SCRIPT_DIR / "config" / "person_reconciliation.yaml",
-+        help="With --entities: link the persons of <name>_entities.xml to the spreadsheet persons (Unique_ID). "
-+        "Optional reconciliation YAML; defaults to config/person_reconciliation.yaml. "
-+        "Possible matches are written to <name>_entities_person_candidates.csv.",
-+    )
-     parser.add_argument(
-         "--rdf-mapping",
-         type=Path,
-@@ -172,6 +182,12 @@ def main(argv: Iterable[str] | None = None) -> int:
-         except (OSError, ValueError) as exc:
-             parser.error(str(exc))
- 
-+    if args.reconcile_persons is not None:
-+        if entity_store is None:
-+            parser.error("--reconcile-persons requires --entities")
-+        if not args.reconcile_persons.is_file():
-+            parser.error(f"Person reconciliation file does not exist: {args.reconcile_persons}")
-+
-     rdf_mappings = []
-     if args.rdf_mapping:
-         from .rdf_mapper import export_rdf, load_mapping, serialization_format
-@@ -189,6 +205,12 @@ def main(argv: Iterable[str] | None = None) -> int:
-             entities_path = xml_path.with_name(f"{xml_path.stem}_entities{xml_path.suffix}")
-             if write_entity_tables(source_root, entities_path):
-                 print(f"Writing entities to {entities_path}...")
-+                if args.reconcile_persons is not None:
-+                    candidates_path = default_candidates_path(entities_path)
-+                    summary = reconcile_file(
-+                        xml_path, entities_path, entities_path, args.reconcile_persons, candidates_path
-+                    )
-+                    print(f"Reconciled persons in {entities_path} ({summary}); candidates in {candidates_path}")
-         for rdf_mapping in rdf_mappings:
-             export_rdf(rdf_mapping, xml_path, args.rdf_format)
- 
-diff --git a/script/transformer/person_reconciliation.py b/script/transformer/person_reconciliation.py
-new file mode 100644
-index 0000000..98deb68
---- /dev/null
-+++ b/script/transformer/person_reconciliation.py
-@@ -0,0 +1,367 @@
-+"""Link the persons found by entity extraction to the persons of the spreadsheet.
-+
-+The spreadsheet (main XML, one ``<row>`` per person with ``Unique_ID`` and
-+``Name_Surname``) is the authority. Persons mentioned in free text appear in
-+
-+- the entities XML (``<name>_entities.xml``): ``/scheda/row/Persons/Person`` with a ``<Name>``;
-+- the timeline XML of the entity-extraction project: ``/persons/person//participant``
-+  with the name as text.
-+
-+Each of those elements gets a ``match`` attribute and, when it is linked, a
-+``unique_id`` attribute that the RDF mappings use to mint ``person/{Unique_ID}``
-+instead of ``person/by-name/{id}``:
-+
-+- ``config``: listed in the reconciliation file (``reconcile:`` section);
-+- ``exact``: the normalized name equals exactly one spreadsheet name;
-+- ``self``: an exact or config match on the subject of the same row (kept, but flagged);
-+- ``candidate``: a possible match (initials, fuzzy, or an ambiguous exact name). Not
-+  linked; written to the candidates CSV for review, then promoted via ``reconcile:``;
-+- ``none``: no match; the person stays a text-only ``by-name`` person.
-+
-+Ids or names listed under ``distinct:`` are never linked automatically (homonyms).
-+Matching is deterministic, so re-running on the same input gives the same output.
-+"""
-+
-+from __future__ import annotations
-+
-+import argparse
-+import csv
-+import logging
-+import re
-+import unicodedata
-+from dataclasses import dataclass, field
-+from difflib import SequenceMatcher
-+from pathlib import Path
-+from typing import Iterable, Iterator
-+from xml.etree.ElementTree import Element, ElementTree, TreeBuilder, XMLParser
-+
-+LOGGER = logging.getLogger(__name__)
-+
-+DEFAULT_FUZZY_THRESHOLD = 0.88
-+MATCH_ATTRIBUTES = ("unique_id", "match")
-+CANDIDATE_FIELDS = ("file", "subject", "element_id", "name", "method", "score", "candidate_unique_id", "candidate_name")
-+PARTICLES = {"de", "di", "da", "del", "della", "dei", "degli", "van", "von", "der", "den", "le", "la"}
-+
-+
-+def name_tokens(name: str) -> list[str]:
-+    """Lower-case ASCII tokens of a name; 'Rossi, Giovanni' becomes ['giovanni', 'rossi']."""
-+
-+    if "," in name:
-+        surname, _, given = name.partition(",")
-+        name = f"{given} {surname}"
-+    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
-+    return [token for token in re.split(r"[^a-z0-9]+", ascii_name.lower()) if token]
-+
-+
-+def name_key(name: str) -> str:
-+    """Normalized key of a name, independent of case, accents, punctuation and 'Surname, Name' order."""
-+
-+    return "-".join(name_tokens(name))
-+
-+
-+def reference_key(reference: str) -> str:
-+    """Key of a config entry: an extracted id ('person-g-rossi') or a name ('G. Rossi')."""
-+
-+    reference = reference.strip()
-+    if reference.startswith("person-"):
-+        reference = reference[len("person-"):]
-+    return name_key(reference)
-+
-+
-+@dataclass
-+class SpreadsheetPerson:
-+    unique_id: str
-+    name: str
-+
-+
-+@dataclass
-+class Match:
-+    method: str
-+    unique_id: str = ""
-+    score: float = 1.0
-+    candidates: list[tuple[SpreadsheetPerson, str, float]] = field(default_factory=list)
-+
-+
-+@dataclass
-+class Reconciliation:
-+    """Manual decisions from the reconciliation YAML file."""
-+
-+    links: dict[str, str] = field(default_factory=dict)
-+    distinct: set[str] = field(default_factory=set)
-+
-+    @classmethod
-+    def load(cls, path: Path | None) -> "Reconciliation":
-+        if path is None:
-+            return cls()
-+        import yaml
-+
-+        try:
-+            document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
-+        except yaml.YAMLError as exc:
-+            raise ValueError(f"Invalid YAML in {path}: {exc}") from exc
-+        if not isinstance(document, dict):
-+            raise ValueError(f"{path} must be a YAML object with 'reconcile' and/or 'distinct'.")
-+        links = document.get("reconcile") or {}
-+        distinct = document.get("distinct") or []
-+        if not isinstance(links, dict) or not isinstance(distinct, list):
-+            raise ValueError(f"{path}: 'reconcile' must be a mapping and 'distinct' a list.")
-+        return cls(
-+            links={reference_key(str(key)): str(value).strip() for key, value in links.items() if str(value).strip()},
-+            distinct={reference_key(str(item)) for item in distinct},
-+        )
-+
-+
-+class PersonIndex:
-+    """Spreadsheet persons indexed by normalized name."""
-+
-+    def __init__(self, persons: Iterable[SpreadsheetPerson]):
-+        self.persons: dict[str, SpreadsheetPerson] = {}
-+        self.by_key: dict[str, list[SpreadsheetPerson]] = {}
-+        for person in persons:
-+            if person.unique_id in self.persons:
-+                LOGGER.warning("Duplicate Unique_ID %s in the spreadsheet; keeping the first row.", person.unique_id)
-+                continue
-+            self.persons[person.unique_id] = person
-+            for key in self.keys(person.name):
-+                bucket = self.by_key.setdefault(key, [])
-+                if person not in bucket:
-+                    bucket.append(person)
-+
-+    @staticmethod
-+    def keys(name: str) -> list[str]:
-+        """The name as written and, for two-token names, the swapped order ('Rossi Giovanni')."""
-+
-+        tokens = name_tokens(name)
-+        if not tokens:
-+            return []
-+        keys = ["-".join(tokens)]
-+        if len(tokens) == 2:
-+            keys.append("-".join(reversed(tokens)))
-+        return keys
-+
-+    @classmethod
-+    def from_main_xml(cls, root: Element) -> "PersonIndex":
-+        persons = []
-+        for row in root.iter("row"):
-+            unique_id = (row.findtext("Unique_ID") or "").strip()
-+            name = (row.findtext("Name_Surname") or "").strip()
-+            if unique_id and name:
-+                persons.append(SpreadsheetPerson(unique_id, name))
-+        return cls(persons)
-+
-+    def __len__(self) -> int:
-+        return len(self.persons)
-+
-+
-+class PersonMatcher:
-+    def __init__(self, index: PersonIndex, reconciliation: Reconciliation, fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD):
-+        self.index = index
-+        self.reconciliation = reconciliation
-+        self.fuzzy_threshold = fuzzy_threshold
-+        for key, unique_id in reconciliation.links.items():
-+            if unique_id not in index.persons:
-+                LOGGER.warning("Reconciliation entry %r points to unknown Unique_ID %s.", key, unique_id)
-+
-+    def match(self, name: str, element_id: str = "") -> Match:
-+        keys = [key for key in (reference_key(element_id) if element_id else "", name_key(name)) if key]
-+        for key in keys:
-+            unique_id = self.reconciliation.links.get(key)
-+            if unique_id and unique_id in self.index.persons:
-+                return Match("config", unique_id)
-+        if not keys:
-+            return Match("none", score=0.0)
-+
-+        if any(key in self.reconciliation.distinct for key in keys):
-+            return Match("none", score=0.0)
-+        exact = self.index.by_key.get(name_key(name), [])
-+        if len(exact) == 1:
-+            return Match("exact", exact[0].unique_id)
-+        candidates: list[tuple[SpreadsheetPerson, str, float]] = [(person, "exact-ambiguous", 1.0) for person in exact]
-+
-+        seen = {person.unique_id for person, _, _ in candidates}
-+        for person, method, score in self.similar(name):
-+            if person.unique_id not in seen:
-+                seen.add(person.unique_id)
-+                candidates.append((person, method, score))
-+        if candidates:
-+            candidates.sort(key=lambda item: (-item[2], item[0].unique_id))
-+            return Match("candidate", score=candidates[0][2], candidates=candidates)
-+        return Match("none", score=0.0)
-+
-+    def similar(self, name: str) -> Iterator[tuple[SpreadsheetPerson, str, float]]:
-+        """Initials-compatible names in either direction ('G. Rossi' ~ 'Giovanni Rossi') and fuzzy matches."""
-+
-+        tokens = name_tokens(name)
-+        key = "-".join(tokens)
-+        for person in self.index.persons.values():
-+            other = name_tokens(person.name)
-+            if initials_compatible(tokens, other) or initials_compatible(other, tokens):
-+                yield person, "initials", 0.9
-+                continue
-+            score = max(SequenceMatcher(None, key, other_key).ratio() for other_key in PersonIndex.keys(person.name))
-+            if score >= self.fuzzy_threshold:
-+                yield person, "fuzzy", round(score, 3)
-+
-+
-+def initials_compatible(tokens: list[str], other: list[str]) -> bool:
-+    """Same surname (last token) and every other token is the full word or its initial, in order."""
-+
-+    tokens = [token for token in tokens if token not in PARTICLES]
-+    other = [token for token in other if token not in PARTICLES]
-+    if len(tokens) < 2 or len(other) < 2 or tokens[-1] != other[-1] or tokens == other:
-+        return False
-+    given, other_given = tokens[:-1], other[:-1]
-+    if len(given) > len(other_given):
-+        return False
-+    if not any(len(token) == 1 for token in given):
-+        return False
-+    return all(token == word or (len(token) == 1 and word.startswith(token)) for token, word in zip(given, other_given))
-+
-+
-+@dataclass
-+class Target:
-+    """One mentioned-person element in an extraction XML, with the subject of its row or person."""
-+
-+    element: Element
-+    name: str
-+    element_id: str
-+    subject: str
-+
-+
-+def iter_targets(root: Element) -> Iterator[Target]:
-+    """Mentioned persons in the entities XML (<row>/<Persons>/<Person>) and the timeline XML (<person>//<participant>)."""
-+
-+    for row in root.iter("row"):
-+        subject = (row.findtext("Unique_ID") or "").strip()
-+        for persons in row.findall("Persons"):
-+            for person in persons.findall("Person"):
-+                yield Target(person, (person.findtext("Name") or "").strip(), person.get("id", ""), subject)
-+    for person in root.iter("person"):
-+        subject = (person.findtext("unique_id") or "").strip()
-+        for participant in person.iter("participant"):
-+            yield Target(participant, "".join(participant.itertext()).strip(), participant.get("id", ""), subject)
-+
-+
-+@dataclass
-+class Summary:
-+    counts: dict[str, int] = field(default_factory=dict)
-+    candidates: list[dict[str, str]] = field(default_factory=list)
-+
-+    def add(self, method: str) -> None:
-+        self.counts[method] = self.counts.get(method, 0) + 1
-+
-+    def __str__(self) -> str:
-+        order = ("config", "exact", "self", "candidate", "none")
-+        return ", ".join(f"{method}: {self.counts.get(method, 0)}" for method in order)
-+
-+
-+def reconcile_tree(root: Element, matcher: PersonMatcher, file_label: str = "") -> Summary:
-+    """Set unique_id/match on every mentioned person of an extraction XML tree, in place."""
-+
-+    summary = Summary()
-+    for target in iter_targets(root):
-+        for attribute in MATCH_ATTRIBUTES:
-+            target.element.attrib.pop(attribute, None)
-+        result = matcher.match(target.name, target.element_id)
-+        method = result.method
-+        if result.unique_id:
-+            if result.unique_id == target.subject:
-+                method = "self"
-+            target.element.set("unique_id", result.unique_id)
-+        target.element.set("match", method)
-+        summary.add(method)
-+        for person, candidate_method, score in result.candidates:
-+            summary.candidates.append({
-+                "file": file_label,
-+                "subject": target.subject,
-+                "element_id": target.element_id,
-+                "name": target.name,
-+                "method": candidate_method,
-+                "score": f"{score:.3f}",
-+                "candidate_unique_id": person.unique_id,
-+                "candidate_name": person.name,
-+            })
-+    return summary
-+
-+
-+def parse(path: Path) -> ElementTree:
-+    """Parse XML keeping comments, so rewriting a file does not drop them."""
-+
-+    parser = XMLParser(target=TreeBuilder(insert_comments=True))
-+    try:
-+        with path.open("rb") as handle:
-+            parser.feed(handle.read())
-+        return ElementTree(parser.close())
-+    except (OSError, SyntaxError) as exc:
-+        raise ValueError(f"Could not read XML {path}: {exc}") from exc
-+
-+
-+def write_candidates(path: Path, candidates: list[dict[str, str]]) -> None:
-+    path.parent.mkdir(parents=True, exist_ok=True)
-+    with path.open("w", encoding="utf-8", newline="") as handle:
-+        writer = csv.DictWriter(handle, fieldnames=CANDIDATE_FIELDS)
-+        writer.writeheader()
-+        writer.writerows(candidates)
-+
-+
-+def reconcile_file(
-+    main_xml: Path,
-+    xml_path: Path,
-+    output_path: Path,
-+    reconciliation_path: Path | None = None,
-+    candidates_path: Path | None = None,
-+    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
-+) -> Summary:
-+    """Reconcile one extraction XML against the spreadsheet main XML and write the result."""
-+
-+    index = PersonIndex.from_main_xml(parse(main_xml).getroot())
-+    if not len(index):
-+        raise ValueError(f"{main_xml} has no rows with Unique_ID and Name_Surname.")
-+    matcher = PersonMatcher(index, Reconciliation.load(reconciliation_path), fuzzy_threshold)
-+    tree = parse(xml_path)
-+    summary = reconcile_tree(tree.getroot(), matcher, xml_path.name)
-+    output_path.parent.mkdir(parents=True, exist_ok=True)
-+    tree.write(output_path, encoding="utf-8", xml_declaration=True)
-+    if candidates_path is not None:
-+        write_candidates(candidates_path, summary.candidates)
-+    return summary
-+
-+
-+def default_candidates_path(output_path: Path) -> Path:
-+    return output_path.with_name(f"{output_path.stem}_person_candidates.csv")
-+
-+
-+def build_parser() -> argparse.ArgumentParser:
-+    parser = argparse.ArgumentParser(
-+        description="Link persons mentioned in an entities or timeline XML to the spreadsheet persons (Unique_ID)."
-+    )
-+    parser.add_argument("--main", type=Path, required=True, help="Main person XML from workflow 1 (Unique_ID, Name_Surname).")
-+    parser.add_argument("--xml", type=Path, required=True, help="Entities XML (<name>_entities.xml) or timeline XML to reconcile.")
-+    parser.add_argument("--out", type=Path, help="Output XML; defaults to <xml>_reconciled.xml. May equal --xml.")
-+    parser.add_argument("--reconcile", type=Path, help="Reconciliation YAML (see config/person_reconciliation.yaml).")
-+    parser.add_argument("--candidates", type=Path, help="CSV of possible matches to review; defaults to <out>_person_candidates.csv.")
-+    parser.add_argument(
-+        "--fuzzy-threshold",
-+        type=float,
-+        default=DEFAULT_FUZZY_THRESHOLD,
-+        help=f"Minimum similarity (0-1) for fuzzy candidates; default {DEFAULT_FUZZY_THRESHOLD}.",
-+    )
-+    parser.add_argument("-v", "--verbose", action="store_true", help="Detailed logging.")
-+    return parser
-+
-+
-+def main(argv: Iterable[str] | None = None) -> int:
-+    parser = build_parser()
-+    args = parser.parse_args(argv)
-+    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
-+    if not 0 < args.fuzzy_threshold <= 1:
-+        parser.error("--fuzzy-threshold must be in (0, 1].")
-+    output_path = args.out or args.xml.with_name(f"{args.xml.stem}_reconciled{args.xml.suffix}")
-+    candidates_path = args.candidates or default_candidates_path(output_path)
-+    try:
-+        summary = reconcile_file(args.main, args.xml, output_path, args.reconcile, candidates_path, args.fuzzy_threshold)
-+    except (OSError, ValueError) as exc:
-+        parser.error(str(exc))
-+    print(f"Wrote {output_path} ({summary})")
-+    print(f"Wrote {len(summary.candidates)} candidate match(es) to {candidates_path}")
-+    return 0
--- 
-2.43.0
-
-__LYNX_PATCH_END__
\ No newline at end of file
diff --git a/script/config/pipelines/all.txt b/script/config/pipelines/all.txt
new file mode 100644
index 0000000..ad90b79
--- /dev/null
+++ b/script/config/pipelines/all.txt
@@ -0,0 +1,6 @@
+# Datasets run by: script/run_pipeline.sh --all   (one per line, in order; names of files in this folder)
+person
+scheda_catalogo
+us_sabaudia
+places        # after person: normalizes the person timeline
+artwork       # skipped until it has a source
diff --git a/script/config/pipelines/artwork.conf b/script/config/pipelines/artwork.conf
new file mode 100644
index 0000000..1755f46
--- /dev/null
+++ b/script/config/pipelines/artwork.conf
@@ -0,0 +1,12 @@
+# Artworks -> E22. Bash syntax. Relative paths are relative to this file. See person.conf.
+# No source in lynx_dataset yet: run with --source /path/to/Artwork.xlsx or fill SOURCES.
+
+SOURCES=()
+STYLESHEET="../../xslt/artwork.xsl"
+
+MAPPINGS=(
+  "e22.yaml:main"
+)
+
+RDF_FORMAT="xml"
+PUBLISH_DIR=""
diff --git a/script/config/pipelines/person.conf b/script/config/pipelines/person.conf
new file mode 100644
index 0000000..e4d573b
--- /dev/null
+++ b/script/config/pipelines/person.conf
@@ -0,0 +1,31 @@
+# Person (Sperlonga): spreadsheet persons + timeline from entity-extraction -> E21.
+# Bash syntax. Relative paths are relative to this file; {dir} and {stem} are the directory and
+# file name (without extension) of each source. Command-line options override these values.
+
+# Sources: .xlsx (exported with STYLESHEET; add ::Sheet for one worksheet) or already exported .xml.
+# Several files and globs are allowed, e.g. ../../../../lynx_dataset/raw_data/*/raw/person/xml/Person.xml
+SOURCES=(
+  "../../../../lynx_dataset/raw_data/Sperlonga_Project/raw/person/xml/Person.xml"
+)
+STYLESHEET="../../xslt/person.xsl"
+
+# Entity extraction (--extract runs it on .xlsx sources; cached cells are not extracted again).
+ENTITY_EXTRACTION_DIR="../../../../entity-extraction"
+EXTRACT_FIELDS=(Biography Role Contribution)
+# Names as they are in lynx_dataset today (the JSON cache is called *_entities_timeline.xml).
+# If you rename it to Person_entities.json, use "{dir}/{stem}_entities.json" and
+# "{dir}/{stem}_entities_timeline.xml" instead.
+ENTITIES_JSON="{dir}/{stem}_entities_timeline.xml"
+TIMELINE_XML="{dir}/{stem}_entities_timeline_timeline.xml"
+
+# Manual person matches (reconcile:) and homonyms (distinct:).
+RECONCILE_PERSONS="../person_reconciliation.yaml"
+
+# <file in mappings/>:<input>. Inputs: main, relations, entities, timeline, or a path.
+MAPPINGS=(
+  "e21.yaml:main"
+  "e21_timeline.yaml:timeline"
+)
+
+RDF_FORMAT="xml"
+PUBLISH_DIR=""   # e.g. ../../../../lynx_dataset/processed_data/Sperlonga_Project/E21/v1.2
diff --git a/script/config/pipelines/places.conf b/script/config/pipelines/places.conf
new file mode 100644
index 0000000..4c00d6d
--- /dev/null
+++ b/script/config/pipelines/places.conf
@@ -0,0 +1,44 @@
+# Places and sites -> E53, then the places found in the person timelines (add_missing_places.py).
+# Bash syntax. Relative paths are relative to this file. See person.conf for all the options.
+# Run it after person (see all.txt): it also normalizes the latest person timeline RDF.
+
+SOURCES=(
+  "../../../../lynx_dataset/raw_data/Places_and_Sites/xml/places_and_sites.xml"
+)
+
+MAPPINGS=(
+  "e53.yaml:main"
+)
+
+RDF_FORMAT="xml"   # add_missing_places.py reads and writes RDF/XML
+PUBLISH_DIR=""     # e.g. ../../../../lynx_dataset/processed_data/Places_and_Sites/E53/v1.3
+
+# Inputs of the extra step.
+PLACES_XML="../../../../lynx_dataset/raw_data/Sperlonga_Project/raw/person/xml/places.xml"
+GEONAMES="~/.cache/geonames/allCountries.txt"
+PLACE_RECONCILE="../place_reconciliation.yaml"
+PERSON_TIMELINE_RDF="../../output_data/person/latest/*/e21_timeline.rdf"
+
+# Called by run_pipeline.sh after the mappings, once per source. Available: run, rel, warn, PY,
+# rdf_of <mapping name>, add_output <file>, UNIT_DIR, STEM, MAIN_XML.
+after_mappings() {
+  local geonames places
+  geonames="$(rel "$GEONAMES")"; places="$(rel "$PLACES_XML")"
+  if [[ ! -f "$geonames" ]]; then
+    warn "   GeoNames dump not found ($geonames): missing places not added (see README, Workflow 4)"
+    return 0
+  fi
+  [[ -f "$places" ]] || { warn "   places XML not found ($places): step skipped"; return 0; }
+  local args=(--rdf "$(rdf_of e53)" --places "$places" --geonames "$geonames"
+              --reconcile "$(rel "$PLACE_RECONCILE")" --out "$UNIT_DIR/e53_with_places.rdf")
+  local timelines
+  mapfile -t timelines < <(compgen -G "$(rel "$PERSON_TIMELINE_RDF")" || true)
+  if [[ ${#timelines[@]} -eq 1 ]]; then
+    args+=(--timeline "${timelines[0]}" --timeline-out "$UNIT_DIR/e21_timeline_normalized.rdf")
+    add_output "$UNIT_DIR/e21_timeline_normalized.rdf"
+  else
+    warn "   person timeline RDF not found or not unique (${#timelines[@]}): timeline not normalized"
+  fi
+  run "${PY[@]}" add_missing_places.py "${args[@]}"
+  add_output "$UNIT_DIR/e53_with_places.rdf"
+}
diff --git a/script/config/pipelines/scheda_catalogo.conf b/script/config/pipelines/scheda_catalogo.conf
new file mode 100644
index 0000000..0ad9dc0
--- /dev/null
+++ b/script/config/pipelines/scheda_catalogo.conf
@@ -0,0 +1,15 @@
+# Scheda Catalogo (Sperlonga) -> E18 objects and their relations.
+# Bash syntax. Relative paths are relative to this file. See person.conf for all the options.
+
+SOURCES=(
+  "../../../../lynx_dataset/raw_data/Sperlonga_Project/raw/scheda_catalogo/xml/Scheda_Catalogo_-_Scheda_Catalogo.xml"
+)
+STYLESHEET="../../xslt/default.xsl"
+
+MAPPINGS=(
+  "e18.yaml:main"
+  "e18_relations.yaml:relations"
+)
+
+RDF_FORMAT="xml"
+PUBLISH_DIR=""   # e.g. ../../../../lynx_dataset/processed_data/Sperlonga_Project/E18/v1.3
diff --git a/script/config/pipelines/us_sabaudia.conf b/script/config/pipelines/us_sabaudia.conf
new file mode 100644
index 0000000..6ecd5e6
--- /dev/null
+++ b/script/config/pipelines/us_sabaudia.conf
@@ -0,0 +1,17 @@
+# Schede US (Sabaudia) -> A8 stratigraphic units and their relations.
+# Bash syntax. Relative paths are relative to this file. See person.conf for all the options.
+# With the workbook as source, every worksheet (US_data_SAS1, SAS2, ...) is processed separately:
+#   SOURCES=("~/lynx/US_Digitale_Rilevamento.xlsx")   or one sheet: "...xlsx::US_data_SAS1"
+
+SOURCES=(
+  "../../../../lynx_dataset/raw_data/Sabaudia_Project/raw/xml/US_data_SAS*.xml"
+)
+STYLESHEET="../../xslt/schede_us.xsl"
+
+MAPPINGS=(
+  "a8_a2.yaml:main"
+  "a8_a2_relations.yaml:relations"
+)
+
+RDF_FORMAT="xml"
+PUBLISH_DIR=""   # e.g. ../../../../lynx_dataset/processed_data/Sabaudia_Project/A8_A2/v1.2
diff --git a/script/run_pipeline.sh b/script/run_pipeline.sh
new file mode 100755
index 0000000..2370f7d
--- /dev/null
+++ b/script/run_pipeline.sh
@@ -0,0 +1,310 @@
+#!/usr/bin/env bash
+# Run dataset pipelines end to end: spreadsheets or XML -> (entities, person reconciliation) -> RDF -> extra steps.
+#
+# Each dataset has a config file in config/pipelines/<dataset>.conf. config/pipelines/all.txt lists the
+# datasets run by --all, in order. Re-run whenever a spreadsheet, the entities, a reconciliation file or a
+# mapping changes: every run writes a new dated folder and output_data/<dataset>/latest points to it.
+#
+# Usage (from any directory):
+#   script/run_pipeline.sh person                        one dataset (config/pipelines/person.conf)
+#   script/run_pipeline.sh person us_sabaudia            several datasets, in this order
+#   script/run_pipeline.sh --all                         every dataset in config/pipelines/all.txt
+#   script/run_pipeline.sh path/to/other.conf            a config file outside config/pipelines
+#   script/run_pipeline.sh --list                        list the datasets and their sources
+#
+# Options (override the config file):
+#   --source PATH      source to process instead of SOURCES; repeatable. A .xlsx is exported first
+#                      (PATH.xlsx::Sheet for one worksheet), a .xml is used as it is. Globs are allowed.
+#   --extract          run entity-extraction on .xlsx sources first (needs ENTITY_EXTRACTION_DIR)
+#   --format FMT       RDF format: xml, turtle, trig, nt, nquads
+#   --out DIR          output root (default: script/output_data/<dataset>)
+#   --publish DIR      also copy the RDF files to DIR (e.g. a new lynx_dataset/processed_data/.../vX.Y)
+#   --dry-run          print the commands without running them
+#   -h, --help         this help
+
+set -euo pipefail
+
+SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
+SELF="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
+PIPELINES_DIR="$SCRIPT_DIR/config/pipelines"
+info() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
+warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
+fail() { printf '\n\033[1;31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
+usage() { sed -n 2,25p "$SELF"; }
+abspath() { local p="${1/#\~/$HOME}"; [[ "$p" = /* ]] && echo "$p" || echo "$PWD/$p"; }
+
+find_config() {
+  local name="$1"
+  for candidate in "$name" "$PIPELINES_DIR/$name" "$PIPELINES_DIR/$name.conf"; do
+    [[ -f "$candidate" ]] && { abspath "$candidate"; return 0; }
+  done
+  fail "Pipeline config not found: $name (looked in $PIPELINES_DIR)"
+}
+
+# --- arguments ---------------------------------------------------------------------------------
+CONFIGS=()
+OPTIONS=()          # forwarded when several configs are run
+CLI_SOURCES=()
+CLI_FORMAT="" CLI_OUT="" CLI_PUBLISH=""
+EXTRACT=0 DRY_RUN=0 ALL=0 LIST=0
+while [[ $# -gt 0 ]]; do
+  case "$1" in
+    --source) CLI_SOURCES+=("$(abspath "$2")"); OPTIONS+=("$1" "$2"); shift 2 ;;
+    --extract) EXTRACT=1; OPTIONS+=("$1"); shift ;;
+    --format) CLI_FORMAT="$2"; OPTIONS+=("$1" "$2"); shift 2 ;;
+    --out) CLI_OUT="$(abspath "$2")"; OPTIONS+=("$1" "$2"); shift 2 ;;
+    --publish) CLI_PUBLISH="$(abspath "$2")"; OPTIONS+=("$1" "$2"); shift 2 ;;
+    --dry-run) DRY_RUN=1; OPTIONS+=("$1"); shift ;;
+    --all) ALL=1; shift ;;
+    --list) LIST=1; shift ;;
+    -h|--help) usage; exit 0 ;;
+    -*) fail "Unknown option: $1 (see --help)" ;;
+    *) CONFIGS+=("$1"); shift ;;
+  esac
+done
+
+if [[ $ALL -eq 1 || $LIST -eq 1 ]]; then
+  [[ ${#CONFIGS[@]} -eq 0 ]] || fail "--all/--list cannot be combined with dataset names"
+  [[ -f "$PIPELINES_DIR/all.txt" ]] || fail "Missing $PIPELINES_DIR/all.txt"
+  mapfile -t CONFIGS < <(sed -e 's/#.*//' -e 's/[[:space:]]*$//' -e '/^$/d' "$PIPELINES_DIR/all.txt")
+fi
+[[ ${#CONFIGS[@]} -gt 0 ]] || { usage; exit 1; }
+
+if [[ $LIST -eq 1 ]]; then
+  for name in "${CONFIGS[@]}"; do
+    (
+      SOURCES=() MAPPINGS=()
+      # shellcheck source=/dev/null
+      source "$(find_config "$name")"
+      printf '%-18s %s\n' "$name" "mappings: ${MAPPINGS[*]:-none}"
+      for s in "${SOURCES[@]}"; do printf '%-18s   source: %s\n' "" "$s"; done
+      [[ ${#SOURCES[@]} -gt 0 ]] || printf '%-18s   source: (none, pass --source)\n' ""
+    )
+  done
+  exit 0
+fi
+
+# Several datasets: run each one in its own process, stop at the first failure.
+if [[ ${#CONFIGS[@]} -gt 1 ]]; then
+  [[ ${#CLI_SOURCES[@]} -eq 0 ]] || fail "--source can only be used with one dataset"
+  [[ -z "$CLI_OUT" && -z "$CLI_PUBLISH" ]] || fail "--out/--publish can only be used with one dataset"
+  done_list=() skipped=()
+  for name in "${CONFIGS[@]}"; do
+    set +e; "$SELF" "$name" "${OPTIONS[@]}"; status=$?; set -e
+    case $status in
+      0) done_list+=("$name") ;;
+      3) skipped+=("$name") ;;
+      *) fail "Pipeline '$name' failed; completed so far: ${done_list[*]:-none}" ;;
+    esac
+  done
+  info "Completed: ${done_list[*]:-none}"
+  [[ ${#skipped[@]} -eq 0 ]] || warn "Skipped (no sources): ${skipped[*]}"
+  exit 0
+fi
+
+# --- one dataset: configuration -----------------------------------------------------------------
+CONFIG="$(find_config "${CONFIGS[0]}")"
+CONFIG_DIR="$(dirname "$CONFIG")"
+
+DATASET="$(basename "$CONFIG" .conf)"
+SOURCES=()
+SHEET_NAME=""
+STYLESHEET=""
+ENTITY_EXTRACTION_DIR=""
+EXTRACT_FIELDS=()
+ENTITIES_JSON=""
+TIMELINE_XML=""
+RECONCILE_PERSONS=""
+MAPPINGS=()
+RDF_FORMAT="xml"
+OUT_ROOT=""
+PUBLISH_DIR=""
+
+# Relative paths in the config file are relative to the config file; ~ is the home directory.
+rel() {
+  local path="${1/#\~/$HOME}"
+  [[ -z "$path" ]] && return 0
+  [[ "$path" = /* ]] || path="$CONFIG_DIR/$path"
+  realpath -m "$path"
+}
+
+if [[ -n "${PIPELINE_PYTHON:-}" ]]; then read -r -a PY <<< "$PIPELINE_PYTHON"   # e.g. PIPELINE_PYTHON=python3
+elif command -v uv >/dev/null 2>&1; then PY=(uv run python)
+else PY=(python3); warn "uv not found, using python3"; fi
+
+run() {
+  printf '   $ %s\n' "$*"
+  [[ $DRY_RUN -eq 1 ]] || "$@"
+}
+
+# Helpers for after_mappings() hooks in config files.
+rdf_of() { echo "$UNIT_DIR/$1.$EXT"; }                       # output of mapping <name>.yaml
+add_output() { UNIT_OUTPUTS+=("$1"); }                       # extra file to list and publish
+
+# shellcheck source=/dev/null
+source "$CONFIG"
+
+[[ ${#CLI_SOURCES[@]} -gt 0 ]] && SOURCES=("${CLI_SOURCES[@]}")
+[[ -n "$CLI_FORMAT" ]] && RDF_FORMAT="$CLI_FORMAT"
+[[ -n "$CLI_OUT" ]] && OUT_ROOT="$CLI_OUT"
+[[ -n "$CLI_PUBLISH" ]] && PUBLISH_DIR="$CLI_PUBLISH"
+STYLESHEET="$(rel "$STYLESHEET")"; RECONCILE_PERSONS="$(rel "$RECONCILE_PERSONS")"
+ENTITY_EXTRACTION_DIR="$(rel "$ENTITY_EXTRACTION_DIR")"; PUBLISH_DIR="$(rel "$PUBLISH_DIR")"
+OUT_ROOT="$(rel "${OUT_ROOT:-$SCRIPT_DIR/output_data/$DATASET}")"
+
+case "$RDF_FORMAT" in xml) EXT=rdf ;; turtle) EXT=ttl ;; trig) EXT=trig ;; nt) EXT=nt ;; nquads) EXT=nq ;;
+  *) fail "Unknown RDF format: $RDF_FORMAT" ;; esac
+[[ ${#MAPPINGS[@]} -gt 0 ]] || fail "MAPPINGS is empty in $CONFIG"
+for entry in "${MAPPINGS[@]}"; do
+  [[ "$entry" == *:* ]] || fail "MAPPINGS entry '$entry' must be <mapping.yaml>:<input>"
+  [[ -f "$SCRIPT_DIR/mappings/${entry%%:*}" ]] || fail "Mapping not found: mappings/${entry%%:*}"
+done
+
+# Expand sources: config-relative paths, globs, and an optional ::Sheet suffix for workbooks.
+EXPANDED=()
+for spec in "${SOURCES[@]}"; do
+  path="${spec%%::*}"; sheet=""; [[ "$spec" == *::* ]] && sheet="${spec#*::}"
+  path="$(rel "$path")"
+  if [[ "$path" == *[*?[]* ]]; then
+    # Globs skip the files written next to a main XML (relations, sample, entities, timeline).
+    mapfile -t matches < <(compgen -G "$path" | grep -Ev '_(relations|sample|entities|entities_timeline|timeline)[^/]*\.xml$' | sort)
+    [[ ${#matches[@]} -gt 0 ]] || fail "No file matches $path"
+  else
+    [[ -f "$path" ]] || fail "Source not found: $path"
+    matches=("$path")
+  fi
+  for match in "${matches[@]}"; do EXPANDED+=("$match${sheet:+::$sheet}"); done
+done
+if [[ ${#EXPANDED[@]} -eq 0 ]]; then
+  warn "Pipeline '$DATASET': no sources in $CONFIG; pass --source PATH"
+  exit 3
+fi
+
+# {dir} and {stem} in ENTITIES_JSON / TIMELINE_XML are the directory and name of the source file.
+pattern() { local p="${1//\{dir\}/$2}"; p="${p//\{stem\}/$3}"; rel "$p"; }
+
+RUN_DIR="$OUT_ROOT/$(date +%Y-%m-%d_%H%M%S)"
+info "Pipeline '$DATASET' (${#EXPANDED[@]} source(s)) -> $RUN_DIR"
+[[ $DRY_RUN -eq 1 ]] || mkdir -p "$RUN_DIR"
+cd "$SCRIPT_DIR"
+
+ALL_OUTPUTS=()
+UNIT_COUNT=0
+
+# Process one main XML: person reconciliation, mappings, after_mappings hook.
+process_unit() {
+  local main_xml="$1" timeline="$2"
+  STEM="$(basename "$main_xml" .xml)"; MAIN_XML="$main_xml"; XML_DIR="$(dirname "$main_xml")"
+  UNIT_DIR="$RUN_DIR/$STEM"; UNIT_OUTPUTS=(); UNIT_COUNT=$((UNIT_COUNT + 1))
+  [[ $DRY_RUN -eq 1 ]] || mkdir -p "$UNIT_DIR"
+  info "[$STEM] main XML: $main_xml"
+
+  local reconciled=""
+  if [[ -n "$timeline" ]]; then
+    if [[ $DRY_RUN -eq 1 || -f "$timeline" ]]; then
+      reconciled="$UNIT_DIR/${STEM}_timeline_reconciled.xml"
+      local args=(--main "$main_xml" --xml "$timeline" --out "$reconciled"
+                  --candidates "$UNIT_DIR/${STEM}_timeline_person_candidates.csv")
+      [[ -n "$RECONCILE_PERSONS" ]] && args+=(--reconcile "$RECONCILE_PERSONS")
+      info "[$STEM] person reconciliation of the timeline"
+      run "${PY[@]}" reconcile_persons.py "${args[@]}"
+    else
+      warn "   timeline not found, timeline mappings skipped: $timeline"
+    fi
+  fi
+
+  info "[$STEM] XML -> RDF ($RDF_FORMAT)"
+  local entry mapping input xml out
+  for entry in "${MAPPINGS[@]}"; do
+    mapping="${entry%%:*}"; input="${entry#*:}"
+    case "$input" in
+      main) xml="$main_xml" ;;
+      relations) xml="$XML_DIR/${STEM}_relations.xml" ;;
+      entities) xml="$XML_DIR/${STEM}_entities.xml" ;;
+      timeline) xml="$reconciled"; [[ -n "$xml" ]] || { warn "   skipped $mapping: no timeline"; continue; } ;;
+      *) xml="$(rel "$input")" ;;
+    esac
+    if [[ $DRY_RUN -eq 0 && ! -f "$xml" ]]; then
+      warn "   skipped $mapping: input not found ($xml)"; continue
+    fi
+    out="$UNIT_DIR/$(basename "$mapping" .yaml).$EXT"
+    run "${PY[@]}" xml_to_rdf.py --mapping "mappings/$mapping" --xml "$xml" --format "$RDF_FORMAT" --out "$out"
+    UNIT_OUTPUTS+=("$out")
+  done
+
+  if declare -F after_mappings >/dev/null; then
+    info "[$STEM] extra steps (after_mappings in $(basename "$CONFIG"))"
+    after_mappings
+  fi
+  ALL_OUTPUTS+=("${UNIT_OUTPUTS[@]}")
+}
+
+for spec in "${EXPANDED[@]}"; do
+  path="${spec%%::*}"; sheet=""; [[ "$spec" == *::* ]] && sheet="${spec#*::}"
+  src_dir="$(dirname "$path")"; src_stem="$(basename "${path%.*}")"
+  entities=""; timeline=""
+  [[ -n "$ENTITIES_JSON" ]] && entities="$(pattern "$ENTITIES_JSON" "$src_dir" "$src_stem")"
+  [[ -n "$TIMELINE_XML" ]] && timeline="$(pattern "$TIMELINE_XML" "$src_dir" "$src_stem")"
+
+  case "${path,,}" in
+    *.xml)
+      process_unit "$path" "$timeline"
+      ;;
+    *.xlsx|*.xlsm)
+      if [[ $EXTRACT -eq 1 ]]; then
+        [[ -d "$ENTITY_EXTRACTION_DIR" ]] || fail "--extract: ENTITY_EXTRACTION_DIR is not a directory: $ENTITY_EXTRACTION_DIR"
+        [[ ${#EXTRACT_FIELDS[@]} -gt 0 ]] || fail "--extract: EXTRACT_FIELDS is empty in $CONFIG"
+        entities="${entities:-$src_dir/${src_stem}_entities.json}"
+        timeline="${timeline:-$src_dir/${src_stem}_entities_timeline.xml}"
+        info "[$src_stem] entity extraction (cached cells are not extracted again)"
+        args=(--file "$path" --fields "${EXTRACT_FIELDS[@]}" --output "$entities" --xml-output "$timeline")
+        [[ -n "$sheet$SHEET_NAME" ]] && args+=(--sheet-name "${sheet:-$SHEET_NAME}")
+        (cd "$ENTITY_EXTRACTION_DIR" && run "${PY[@]}" extract_entities.py "${args[@]}")
+      fi
+      info "[$src_stem] spreadsheet -> XML"
+      export_dir="$RUN_DIR/xml"
+      args=(--file "$path" --output-dir "$export_dir" --base-name "$src_stem")
+      [[ -n "$sheet$SHEET_NAME" ]] && args+=(--sheet-name "${sheet:-$SHEET_NAME}")
+      [[ -n "$STYLESHEET" ]] && args+=(--stylesheet-map "$STYLESHEET")
+      if [[ -n "$entities" && ( $DRY_RUN -eq 1 || -f "$entities" ) ]]; then
+        args+=(--entities "$entities")
+        [[ -n "$RECONCILE_PERSONS" ]] && args+=(--reconcile-persons "$RECONCILE_PERSONS")
+      fi
+      run "${PY[@]}" download_drive_excel.py "${args[@]}"
+      if [[ $DRY_RUN -eq 1 ]]; then
+        process_unit "$export_dir/$src_stem/<sheet>.xml" "$timeline"
+      else
+        # One CSV per exported worksheet; its XML is the main XML of that sheet.
+        mapfile -t sheets < <(find "$export_dir/$src_stem" -maxdepth 1 -name '*.csv' | sort)
+        [[ ${#sheets[@]} -gt 0 ]] || fail "No worksheet exported from $path"
+        for csv in "${sheets[@]}"; do process_unit "${csv%.csv}.xml" "$timeline"; done
+      fi
+      ;;
+    *) fail "Unsupported source (use .xlsx or .xml): $path" ;;
+  esac
+done
+
+# --- publish ------------------------------------------------------------------------------------
+if [[ -n "$PUBLISH_DIR" && ${#ALL_OUTPUTS[@]} -gt 0 ]]; then
+  info "Copy RDF to $PUBLISH_DIR"
+  for file in "${ALL_OUTPUTS[@]}"; do
+    target="$PUBLISH_DIR"
+    [[ $UNIT_COUNT -gt 1 ]] && target="$PUBLISH_DIR/$(basename "$(dirname "$file")")"
+    run mkdir -p "$target"
+    run cp "$file" "$target/"
+  done
+fi
+
+# --- summary ------------------------------------------------------------------------------------
+[[ $DRY_RUN -eq 1 ]] && { info "Dry run: nothing was written"; exit 0; }
+ln -sfn "$(basename "$RUN_DIR")" "$OUT_ROOT/latest"
+info "Done '$DATASET': $RUN_DIR (also $OUT_ROOT/latest)"
+for file in "${ALL_OUTPUTS[@]}"; do echo "   ${file#$RUN_DIR/}"; done
+shopt -s nullglob
+for csv in "$RUN_DIR"/*/*_person_candidates.csv "$RUN_DIR"/xml/*/*_person_candidates.csv; do
+  rows=$(( $(wc -l < "$csv") - 1 ))
+  if [[ $rows -gt 0 ]]; then
+    warn "   $rows possible person match(es) to review in ${csv#$RUN_DIR/}"
+    warn "   confirm them in ${RECONCILE_PERSONS:-config/person_reconciliation.yaml} and run again"
+  fi
+done
-- 
2.43.0

__LYNX_PATCH_END__