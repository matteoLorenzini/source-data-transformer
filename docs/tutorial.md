# Tutorial: dalla scheda Excel all'RDF

Questa guida spiega come far girare tutta la pipeline Lynx: dal foglio di calcolo (Excel, CSV o Google Sheets) ai file RDF CIDOC-CRM, passando per l'estrazione delle entità dai testi, la riconciliazione delle persone e l'arricchimento da GND e Wikidata.

Tutto passa da un solo comando, `lynx`. Le singole fasi si possono anche lanciare a mano (sezione 10), ma nel lavoro di tutti i giorni basta `lynx run`.

## Indice

1. [Come è fatta la pipeline](#1-come-è-fatta-la-pipeline)
2. [Installazione](#2-installazione)
3. [Primo controllo](#3-primo-controllo)
4. [Il percorso completo, passo per passo (dataset `person`)](#4-il-percorso-completo-passo-per-passo-dataset-person)
5. [Revisione: confermare candidati e correggere](#5-revisione-confermare-candidati-e-correggere)
6. [Gli altri dataset](#6-gli-altri-dataset)
7. [Tutto insieme: `lynx run --all`](#7-tutto-insieme-lynx-run---all)
8. [Pubblicare una versione in `processed_data`](#8-pubblicare-una-versione-in-processed_data)
9. [Aggiungere un dataset o un mapping](#9-aggiungere-un-dataset-o-un-mapping)
10. [Lanciare le fasi a mano](#10-lanciare-le-fasi-a-mano)
11. [Problemi frequenti](#11-problemi-frequenti)
12. [Promemoria dei comandi](#12-promemoria-dei-comandi)

---

## 1. Come è fatta la pipeline

### I tre repository

```text
lavoro/
├── source-data-transformer/   il codice: comando lynx, XSLT, mapping YAML, configurazione
├── lynx_dataset/              i dati: raw_data/, registries/, processed_data/
└── entity-extraction/         l'estrazione delle entità dai testi (GLiNER)
```

I tre repository devono stare **uno accanto all'altro**: `config/lynx.yaml` li cerca in `../lynx_dataset` e `../entity-extraction`.

### Le fasi

```text
 Excel / CSV / Google Sheets                         (lynx_dataset/raw_data)
          │
          │  0. estrazione entità (solo con --extract)  → cache JSON + timeline XML
          ▼
 1. sources   foglio → CSV + XML (XSLT), entità agganciate alle righe
          ▼
 2. persons   riconciliazione persone → un solo XML persone → arricchimento GND/Wikidata
          ▼
 3. rdf       XML → RDF con i mapping YAML (CIDOC-CRM)
          ▼
 4. places    luoghi mancanti da GeoNames (solo dataset places)
          ▼
 5. publish   copia dell'RDF in lynx_dataset/processed_data (solo se richiesto)
```

Ogni dataset (`person`, `scheda_catalogo`, `us_sabaudia`, `places`, `artwork`) è descritto da un file in `config/datasets/`, che dice quali fonti leggere, quale XSLT usare, quali mapping applicare e quali fasi servono. Le fasi che un dataset non usa vengono saltate.

### Chi scrive dove

| Cartella | Chi la scrive | Cosa contiene |
| --- | --- | --- |
| `lynx_dataset/raw_data/` | voi, a mano | Le fonti. `lynx` le legge soltanto (tranne la cache delle entità, con `--extract`). |
| `lynx_dataset/registries/` | `lynx run`, controllato da voi | Le decisioni sulle identità: ID delle persone, riconciliazioni, ID GND/Wikidata. |
| `lynx_dataset/processed_data/` | solo `lynx run --publish` | Le versioni rilasciate dell'RDF. |
| `source-data-transformer/output_data/` | `lynx run` | I risultati di ogni esecuzione. Non va nel repository. |

---

## 2. Installazione

Serve [uv](https://docs.astral.sh/uv/) e Python 3.12 o superiore.

### 2.1 Clonare i repository

```bash
mkdir -p ~/lavoro && cd ~/lavoro
git clone https://github.com/matteoLorenzini/source-data-transformer.git
git clone https://github.com/matteoLorenzini/lynx_dataset.git
git clone https://github.com/matteoLorenzini/entity-extraction.git
```

### 2.2 Installare le dipendenze

```bash
cd ~/lavoro/source-data-transformer
uv sync

cd ~/lavoro/entity-extraction
uv sync
# oppure, solo CPU:
# uv sync --extra-index-url https://download.pytorch.org/whl/cpu
```

Da qui in poi tutti i comandi `lynx` si lanciano dentro `source-data-transformer`, con `uv run lynx ...`.

Al primo uso vengono scaricati da Hugging Face due modelli, poi restano in cache:

- `urchade/gliner_multi-v2.1`: l'estrazione delle entità (solo con `--extract`);
- `Helsinki-NLP/opus-mt-en-it`: la traduzione dei nomi di luogo nella fase places.

### 2.3 GeoNames (solo per la fase places)

```bash
mkdir -p ~/.cache/geonames && cd ~/.cache/geonames
wget https://download.geonames.org/export/dump/allCountries.zip
unzip allCountries.zip        # crea allCountries.txt (circa 1,5 GB)
```

Il percorso è impostato in `config/lynx.yaml` alla voce `geonames:`. Senza questo file la fase places viene saltata con un avviso, e il resto gira lo stesso.

### 2.4 Contatto per Wikidata

Wikidata chiede che chi interroga il servizio si identifichi. In `config/lynx.yaml`:

```yaml
wikidata_contact: "matteo-lorenzini@outlook.it"
```

In alternativa si usa la variabile d'ambiente `PERSON_ENRICH_CONTACT`. Senza contatto viene usato l'indirizzo del repository, ma con un contatto si ricevono meno errori 429 (troppe richieste).

### 2.5 Google Sheets (solo se le fonti sono online)

Un foglio leggibile da chiunque abbia il link non richiede nulla. Per un foglio privato, prima di `lynx run`:

```bash
export GOOGLE_ACCESS_TOKEN="<token OAuth2 con accesso al foglio>"
```

`uv run lynx export --credentials-help` spiega le alternative, compreso il service account.

---

## 3. Primo controllo

```bash
cd ~/lavoro/source-data-transformer
uv run lynx list
```

Mostra la cartella di output, la cartella dei registri e, per ogni dataset, le fonti, le fasi e i mapping. Se un percorso è sbagliato, lo vedete qui.

```bash
uv run lynx registries
```

Dice dove sono i registri (di norma `../lynx_dataset/registries`).

```bash
uv run lynx run person --dry-run
```

Mostra ogni passo con i comandi esatti, **senza scrivere niente**. Conviene lanciarlo ogni volta che si cambia la configurazione.

---

## 4. Il percorso completo, passo per passo (dataset `person`)

Il dataset `person` è quello che usa tutte le fasi: è il caso migliore per capire la pipeline. La configurazione è in `config/datasets/person.yaml`.

### 4.1 La fonte

In `person.yaml`:

```yaml
sources:
  - ${lynx_dataset}/raw_data/Sperlonga_Project/csv/Person/Person.csv
stylesheet: xslt/person.xsl
```

Una fonte può essere:

| Fonte | Esempio |
| --- | --- |
| file Excel | `${lynx_dataset}/raw_data/.../Person.xlsx` |
| un solo foglio di un file Excel | `${lynx_dataset}/raw_data/.../Person.xlsx::Foglio1` |
| CSV (UTF-8) | `${lynx_dataset}/raw_data/.../Person.csv` |
| Google Sheets | `https://docs.google.com/spreadsheets/d/<id>/edit` |
| più file | `${lynx_dataset}/raw_data/Sabaudia_Project/csv/US/US_data_SAS*.csv` |

Per una sola esecuzione potete usare un'altra fonte senza toccare la configurazione:

```bash
uv run lynx run person --source ~/Scaricati/Person.xlsx
```

### 4.2 Estrazione delle entità (`--extract`)

L'estrazione legge le colonne di testo libero indicate in `entities.fields` (`Biography`, `Role`, `Contribution`) e trova persone, luoghi, organizzazioni, ruoli con date, eventi e opere. Produce due file in `lynx_dataset`:

```yaml
entities:
  fields: [Biography, Role, Contribution]
  json: ${lynx_dataset}/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml
  timeline: ${lynx_dataset}/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline_timeline.xml
```

- `json`: la **cache** dell'estrazione, una voce per ogni cella di testo. Nonostante l'estensione `.xml`, il file contiene JSON.
- `timeline`: un XML con un `<person>` per ogni riga e le voci della sua biografia ordinate per data (eventi, ruoli, opere, nascita, morte).

L'estrazione **non parte da sola**: serve `--extract`, e serve un file **.xlsx** o un Google Sheet (non un CSV):

```bash
uv run lynx run person --extract --source ~/Scaricati/Person.xlsx
# oppure da Google Sheets (tutto il file, non un gid: il foglio si indica con ::)
uv run lynx run person --extract --source "https://docs.google.com/spreadsheets/d/<id>/edit::Person"
```

Senza `--extract` la pipeline usa la cache e la timeline già presenti. È il caso normale quando i testi non sono cambiati.

La cache rende veloci le esecuzioni successive: vengono analizzate soltanto le celle nuove o modificate. Per opzioni più fini (rifare tutto, togliere le celle che non esistono più, cambiare modello o soglia) lanciate l'estrazione direttamente in `entity-extraction`:

```bash
cd ~/lavoro/entity-extraction
uv run python extract_entities.py --file ~/Scaricati/Person.xlsx \
  --fields Biography Role Contribution \
  --output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml \
  --xml-output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline_timeline.xml \
  --dry-run          # poi senza --dry-run; altre opzioni: --refresh, --prune, --threshold 0.4
```

Dopo l'estrazione, rileggete la timeline e fate il commit dei due file in `lynx_dataset`.

> **Attenzione:** l'estrazione aggiorna la cache e la timeline, ma **non** gli elenchi per tipo (`persons.xml`, `places.xml`, …) nella stessa cartella. Questi vengono letti così come sono. Se nei testi compaiono persone o luoghi nuovi, vanno aggiunti a mano a quei file.

### 4.3 Fase 1, sources: dal foglio all'XML

Per ogni foglio del file, `lynx`:

1. salva il foglio come CSV;
2. lo trasforma in XML (una `<row>` per riga, una `<cell>` per colonna);
3. applica l'XSLT del dataset (`xslt/person.xsl`);
4. aggancia alle righe le entità della cache e scrive `Person_entities.xml`, riconciliando le persone citate con quelle del foglio.

Risultato in `output_data/person/<data_ora>/1_xml/Person/`:

```text
Person.csv  Person.xml  Person_relations.xml  Person_entities.xml
Person_entities_person_candidates.csv     # possibili corrispondenze da controllare
Person_sample.xml  Person_relations_sample.xml
```

### 4.4 Fase 2, persons: riconciliazione e un solo XML delle persone

Questa fase mette insieme tre fonti di persone:

| Fonte | File | Tipo nel risultato |
| --- | --- | --- |
| il foglio Person | `1_xml/Person/Person.xml` | `sheet` |
| le persone trovate nei testi | `lynx_dataset/.../xml/Person/persons.xml` | `text` |
| gli autori delle opere | `lynx_dataset/raw_data/artwork_ansaldi/xml/artwork.xml/google_sheet_export/person.xml` | `artwork` |

Gli elenchi si configurano in `person.yaml`, alla voce `persons.lists`, in ordine di priorità.

**a) Riconciliazione della timeline.** Ogni `<participant>` della timeline viene collegato a una persona del foglio. Nell'ordine:

1. la regola scritta in `registries/person_reconciliation.yaml` (`reconcile:`), se c'è;
2. il nome identico dopo la normalizzazione (maiuscole, accenti, punteggiatura, ordine «Cognome, Nome»);
3. altrimenti nessun collegamento. I casi dubbi (iniziali, nomi simili, omonimi) finiscono in `timeline_person_candidates.csv` e **non** vengono collegati automaticamente.

I nomi elencati in `distinct:` non vengono mai collegati.

**b) Unione.** Le persone dei tre elenchi diventano una sola lista, `persons_merged.xml`:

- la stessa persona trovata in più fonti diventa un solo `<person>`;
- ogni campo indica da dove viene (`source="sheet"`, `"text"`, `"artwork"`);
- se due fonti danno valori diversi vince la prima in ordine di priorità (il foglio prima di tutto), e la differenza viene registrata in `persons_merged_conflicts.csv`.

**c) Unique_ID.** Chi è nel foglio tiene il suo `Unique_ID`. Chi non c'è riceve un ID casuale di 12 caratteri (es. `88156b803a97`), salvato in `registries/person_ids.yaml` e **riusato a ogni esecuzione**. L'ID entra nell'URI (`person/{Unique_ID}`), perciò non va mai cambiato né cancellato.

**d) Arricchimento GND + Wikidata.** Per ogni persona, `lynx` cerca l'identificativo GND e Wikidata e **riempie soltanto i campi vuoti**: date e luoghi di nascita e morte, occupazione, etichette nelle lingue di `persons.languages` (`it, en, de`).

- Una corrispondenza sicura (nome e anni compatibili, un solo candidato) viene registrata in `registries/person_authorities.yaml` e da quel momento usata senza cercare di nuovo.
- Una corrispondenza incerta va in `persons_authority_candidates.csv` e la persona non viene arricchita finché non decidete voi.
- I valori diversi da quelli già presenti restano quelli della fonte e vengono registrati in `persons_enriched_conflicts.csv`.
- Le risposte di GND e Wikidata vengono salvate in `output_data/person/cache/authorities.json`, così una seconda esecuzione non rifà le stesse richieste.

Senza rete, o per non fare richieste:

```bash
uv run lynx run person --offline      # usa solo registro e cache
```

Risultato in `2_persons/Person/`:

```text
timeline_reconciled.xml               timeline con gli Unique_ID dei partecipanti
timeline_person_candidates.csv
persons_merged.xml                    tutte le persone, una volta sola
persons_merged_person_candidates.csv
persons_merged_conflicts.csv
persons_enriched.xml                  persons_merged + dati GND/Wikidata  → va in RDF
persons_authority_candidates.csv
persons_enriched_conflicts.csv
```

### 4.5 Fase 3, rdf: mapping CIDOC-CRM

Ogni mapping YAML di `mappings/` trasforma un XML in RDF. In `person.yaml`:

```yaml
mappings:
  e21_persons.yaml: persons     # persons_enriched.xml → E21_Person, nomi, nascita/morte, owl:sameAs GND/Wikidata
  e21_timeline.yaml: timeline   # timeline_reconciled.xml → eventi, ruoli, opere della biografia
```

Il valore dopo i due punti dice quale XML usare:

| Input | File |
| --- | --- |
| `main` | l'XML del foglio (`1_xml/<foglio>/<foglio>.xml`) |
| `relations` | `<foglio>_relations.xml` |
| `entities` | `<foglio>_entities.xml` |
| `timeline` | `2_persons/.../timeline_reconciled.xml` |
| `persons` | `2_persons/.../persons_enriched.xml` (o `persons_merged.xml` se non c'è arricchimento) |

Il formato si sceglie con `format:` nel file del dataset o, per una sola esecuzione, con `--format turtle` (oppure `xml`, `trig`, `nt`, `nquads`).

Risultato: `3_rdf/Person/e21_persons.rdf` ed `e21_timeline.rdf`.

### 4.6 Il report e la cartella dei risultati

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

`report.md` riassume l'esecuzione: quante persone e da quali fonti, quanti collegamenti GND/Wikidata, quante triple per file, gli avvisi, e **quali CSV contengono qualcosa da controllare e in quale registro confermarlo**. È la prima cosa da aprire dopo ogni esecuzione. `latest` punta sempre all'ultima.

Per scrivere altrove: `output_dir:` in `config/lynx.yaml`, oppure `--output-dir` per una sola esecuzione.

---

## 5. Revisione: confermare candidati e correggere

La pipeline non indovina mai: i casi dubbi li decidete voi, scrivendo nei registri di `lynx_dataset/registries/`. Il ciclo è sempre lo stesso:

```text
lynx run  →  apro report.md  →  controllo i CSV  →  scrivo nel registro  →  lynx run  →  commit dei registri
```

### 5.1 Possibili corrispondenze di persone

File: `timeline_person_candidates.csv`, `persons_merged_person_candidates.csv`, `1_xml/.../Person_entities_person_candidates.csv`.

Colonne: `name` (come compare nella fonte), `method` e `score` (perché è un candidato), `candidate_unique_id` e `candidate_name` (la persona del foglio proposta).

**È la stessa persona.** Aggiungete una riga a `reconcile:` in `registries/person_reconciliation.yaml`. La chiave può essere il nome così come compare o l'id estratto:

```yaml
reconcile:
  "Rossi, G.": PER_0042
  person-g-rossi: PER_0042
```

**Non è la stessa persona (omonimo).** Aggiungetela a `distinct:`, così non verrà mai proposta di nuovo:

```yaml
distinct:
  - person-mario-bianchi
```

**Una persona fuori dal foglio va collegata a una riga del foglio.** Anche in questo caso basta `reconcile:`. L'ID casuale in `person_ids.yaml` resta, ma non viene più usato.

### 5.2 Candidati GND / Wikidata

File: `persons_authority_candidates.csv`.

Colonne: `uri` (lo Unique_ID), `name`, `authority` (`gnd` o `wikidata`), `candidate_id`, `candidate_name`, `years`, `description`, `reason` (perché non è stato accettato da solo).

In `registries/person_authorities.yaml`, la chiave è lo Unique_ID:

```yaml
'1000': {gnd: '117732974', wikidata: 'Q102913'}   # confermo entrambi
'88156b803a97': {wikidata: 'Q1682894'}             # solo Wikidata
'101c14dcb2f2': {wikidata: none}                   # non cercare su Wikidata
'b6fba18eeb63': none                               # non arricchire mai questa persona
```

Le voci aggiunte in automatico sono già nel file: controllatele, e correggete a mano un ID sbagliato.

### 5.3 Conflitti

File: `persons_merged_conflicts.csv` e `persons_enriched_conflicts.csv`.

Colonne: `field`, `kept_value` e `kept_source` (il valore tenuto), `other_value` e `other_source` (quello scartato).

Per i conflitti non c'è un registro: se il valore tenuto è sbagliato, correggete la **fonte** (il foglio in `raw_data/`, o l'elenco persone) e rilanciate.

### 5.4 Luoghi

`registries/place_reconciliation.yaml`:

```yaml
reconcile:          # id del luogo nella fonte → entità RDF già esistente
  tiberius-s-villa-in-sperlonga: http://www.lynx.com/resource/site/1
geonames:           # nome ambiguo → id GeoNames del luogo giusto
  marburg: 2873759
```

### 5.5 Rilanciare e salvare

```bash
uv run lynx run person
cd ../lynx_dataset
git add registries && git commit -m "Persone: conferme di riconciliazione e authority" && git push
```

I registri decidono gli URI: vanno sempre nel repository, insieme ai dati a cui si riferiscono.

---

## 6. Gli altri dataset

Funzionano allo stesso modo ma usano meno fasi.

| Dataset | Fonte | Fasi | Mapping → RDF |
| --- | --- | --- | --- |
| `scheda_catalogo` | `raw_data/Sperlonga_Project/csv/Scheda_Catalogo/*.csv` | sources → rdf | `e18.yaml` (oggetti E18), `e18_relations.yaml` |
| `us_sabaudia` | `raw_data/Sabaudia_Project/csv/US/US_data_SAS*.csv` (una esecuzione per file) | sources → rdf | `a8_a2.yaml`, `a8_a2_relations.yaml` |
| `artwork` | `raw_data/artwork_ansaldi/csv/artwork.xlsx` | sources → rdf | `e22.yaml` (opere E22) |
| `places` | `raw_data/Places_and_Sites/xml/places_and_sites.xml` (XML già pronto) | sources → rdf → places | `e53.yaml` (luoghi E53) + luoghi mancanti |

```bash
uv run lynx run scheda_catalogo
uv run lynx run us_sabaudia
uv run lynx run artwork
uv run lynx run places
```

**Artwork e autori.** `xslt/artwork.xsl` scrive anche l'elenco degli autori, `1_xml/artwork/person.xml`. Il dataset `person` però legge la copia che sta in `lynx_dataset` (`raw_data/artwork_ansaldi/xml/artwork.xml/google_sheet_export/person.xml`). Se il file delle opere cambia e ci sono autori nuovi, copiate la versione nuova e rilanciate `person`:

```bash
cp output_data/artwork/latest/1_xml/artwork/person.xml \
   ../lynx_dataset/raw_data/artwork_ansaldi/xml/artwork.xml/google_sheet_export/person.xml
uv run lynx run person
```

**Places.** Dopo l'RDF dei luoghi, la fase 4:

1. legge i luoghi trovati nelle biografie (`raw_data/Sperlonga_Project/xml/Person/places.xml`);
2. li cerca tra quelli che esistono già (per regola in `place_reconciliation.yaml` o per nome in inglese o italiano);
3. aggiunge quelli mancanti come nuovi `E53_Place`, con nome inglese e italiano e coordinate da GeoNames;
4. **normalizza la timeline delle persone** dell'ultima esecuzione di `person`, così i luoghi della biografia puntano agli stessi URI.

Per questo `person` va lanciato **prima** di `places`. Risultato in `4_places/<unità>/`: `e53_with_places.rdf` ed `e21_timeline_normalized.rdf`. La fase places lavora solo in RDF/XML (`format: xml`).

**Usare l'XML già esportato.** Se il foglio non c'è o non volete ri-esportarlo:

```bash
uv run lynx run artwork --from-xml          # usa xml_sources del dataset
uv run lynx run scheda_catalogo --source ../lynx_dataset/raw_data/Sperlonga_Project/xml/Scheda_Catalogo/Scheda_Catalogo_-_Scheda_Catalogo.xml
```

---

## 7. Tutto insieme: `lynx run --all`

```bash
uv run lynx run --all --dry-run     # controllo
uv run lynx run --all               # tutti i dataset di config/lynx.yaml, nell'ordine
```

L'ordine è quello di `datasets:` in `config/lynx.yaml`: `person`, `scheda_catalogo`, `us_sabaudia`, `places`, `artwork`. `person` viene prima di `places` perché places normalizza la timeline delle persone.

Si possono combinare le opzioni:

```bash
uv run lynx run --all --offline --format turtle
uv run lynx run person places               # solo questi due, in quest'ordine
```

Se un dataset fallisce, `lynx` si ferma lì, mostra l'errore e dice quali dataset aveva già completato: correggete e rilanciate a partire da quello. `LYNX_DEBUG=1` mostra l'errore completo:

```bash
LYNX_DEBUG=1 uv run lynx run person
```

### Il flusso consigliato quando cambiano i dati

1. Aggiornate il foglio in `lynx_dataset/raw_data/` (o il Google Sheet).
2. Se sono cambiati i testi biografici: `uv run lynx run person --extract --source <file.xlsx>`.
3. `uv run lynx run --all`.
4. Aprite i `report.md` in `output_data/<dataset>/latest/` e controllate i CSV (sezione 5).
5. Scrivete le decisioni nei registri e rilanciate i dataset interessati.
6. Quando l'RDF è giusto, pubblicate (sezione 8) e fate il commit di `lynx_dataset`.

---

## 8. Pubblicare una versione in `processed_data`

`processed_data/` contiene solo versioni rilasciate, una cartella `vX.Y` per ciascuna. Si scrive soltanto con `--publish`:

```bash
uv run lynx run person --publish ../lynx_dataset/processed_data/Sperlonga_Project/E21/v1.2
uv run lynx run places --publish ../lynx_dataset/processed_data/Places_and_Sites/E53/v1.3
```

`--publish` vale per un dataset alla volta. Per non riscrivere il percorso ogni volta, impostatelo nel file del dataset:

```yaml
# config/datasets/person.yaml
publish: ${lynx_dataset}/processed_data/Sperlonga_Project/E21/v1.2
```

Poi, in `lynx_dataset`:

```bash
git add processed_data registries
git commit -m "E21 v1.2"
git push
```

Usate sempre una cartella nuova per ogni versione: le versioni precedenti non si sovrascrivono.

---

## 9. Aggiungere un dataset o un mapping

### Un nuovo dataset

1. Mettete il foglio in `lynx_dataset/raw_data/<Progetto>/`.
2. Create `config/datasets/<nome>.yaml`:

```yaml
description: Cosa contiene e cosa produce.

sources:
  - ${lynx_dataset}/raw_data/<Progetto>/csv/<file>.xlsx
stylesheet: xslt/<nome>.xsl      # opzionale: senza XSLT l'XML ha una <row> per riga

mappings:
  <nome>.yaml: main
  # <nome>_relations.yaml: relations

format: xml
publish:
```

3. Aggiungete `<nome>` a `datasets:` in `config/lynx.yaml`, se deve partire con `--all`.
4. Verificate: `uv run lynx list`, poi `uv run lynx run <nome> --dry-run`, poi `uv run lynx run <nome>`.

Se il dataset ha testi da cui estrarre entità, aggiungete `entities:`. Se ha persone da unire, aggiungete `persons:` (copiate le sezioni da `person.yaml`). Una chiave sconosciuta o una variabile `${...}` inesistente producono un errore che indica il file e la riga.

### Un nuovo mapping

1. Scrivete `mappings/<nome>.yaml` (gli esempi sono negli altri file di `mappings/`).
2. Provatelo da solo sull'XML dell'ultima esecuzione:

```bash
uv run lynx map --mapping mappings/<nome>.yaml \
  --xml output_data/person/latest/2_persons/Person/persons_enriched.xml \
  --out /tmp/prova.ttl --format turtle
```

3. Aggiungetelo a `mappings:` nel file del dataset, con l'input giusto (tabella in 4.5).

Nei mapping l'XPath è la versione 1.0: per esempio `self::*[@gnd]`, non `.[@gnd]`.

---

## 10. Lanciare le fasi a mano

`lynx run` chiama queste stesse fasi. Lanciarle a mano serve per provare un mapping o per capire un problema. Tutte accettano `--help`.

```bash
# 1. Foglio → CSV + XML (+ entità)
uv run lynx export --file ../lynx_dataset/raw_data/Sperlonga_Project/csv/Person/Person.csv \
  --output-dir /tmp/xml --base-name Person --stylesheet-map xslt/person.xsl \
  --entities ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml \
  --reconcile-persons ../lynx_dataset/registries/person_reconciliation.yaml

# 2a. Riconciliare la timeline con il foglio
uv run lynx persons reconcile --main /tmp/xml/Person/Person.xml \
  --xml ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline_timeline.xml \
  --out /tmp/timeline_reconciled.xml \
  --reconcile ../lynx_dataset/registries/person_reconciliation.yaml \
  --ids ../lynx_dataset/registries/person_ids.yaml

# 2b. Unire le persone
uv run lynx persons merge --sheet /tmp/xml/Person/Person.xml \
  --persons ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/persons.xml \
  --persons ../lynx_dataset/raw_data/artwork_ansaldi/xml/artwork.xml/google_sheet_export/person.xml \
  --out /tmp/persons_merged.xml \
  --reconcile ../lynx_dataset/registries/person_reconciliation.yaml \
  --ids ../lynx_dataset/registries/person_ids.yaml

# 2c. Arricchire da GND e Wikidata
uv run lynx persons enrich --xml /tmp/persons_merged.xml --out /tmp/persons_enriched.xml \
  --authorities ../lynx_dataset/registries/person_authorities.yaml \
  --cache output_data/person/cache/authorities.json --contact matteo-lorenzini@outlook.it

# 3. XML → RDF
uv run lynx map --mapping mappings/e21_persons.yaml --xml /tmp/persons_enriched.xml --out /tmp/e21_persons.rdf
uv run lynx map --mapping mappings/e21_timeline.yaml --xml /tmp/timeline_reconciled.xml --out /tmp/e21_timeline.rdf

# 4. Luoghi mancanti
uv run lynx places --rdf output_data/places/latest/3_rdf/places_and_sites/e53.rdf \
  --places ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/places.xml \
  --geonames ~/.cache/geonames/allCountries.txt \
  --reconcile ../lynx_dataset/registries/place_reconciliation.yaml \
  --timeline /tmp/e21_timeline.rdf --timeline-out /tmp/e21_timeline_normalized.rdf \
  --out /tmp/e53_with_places.rdf
```

Attenzione: anche a mano, `--ids` e `--authorities` scrivono nei registri veri. Per una prova che non deve lasciare tracce, passate una copia dei registri.

---

## 11. Problemi frequenti

| Messaggio o sintomo | Causa | Cosa fare |
| --- | --- | --- |
| `lynx: command not found` | comando lanciato fuori da uv | `uv run lynx ...` dentro `source-data-transformer`, dopo `uv sync` |
| file non trovati, percorsi sbagliati in `lynx list` | i repository non sono uno accanto all'altro | spostateli, o correggete `paths:` in `config/lynx.yaml` |
| `unknown key(s) ...` / `Unknown variable ${...}` | refuso in un file di `config/` | il messaggio elenca le chiavi e le variabili ammesse |
| errore YAML su `[${...}/...]` | `${` dentro una lista tra `[ ]` | mettete il valore tra virgolette o usate una lista a righe `- ...` |
| `--extract needs an .xlsx workbook` | la fonte è un CSV | `--source file.xlsx` o il Google Sheet |
| `--extract needs the whole workbook: remove gid=` | URL con `gid=` | togliete `gid=...` e indicate il foglio con `::NomeFoglio` |
| `entity extraction cache not found, entities skipped` | manca la cache delle entità | lanciate una volta con `--extract` |
| `Google denied access` | foglio privato | rendetelo leggibile con il link, o `export GOOGLE_ACCESS_TOKEN=...` |
| `429 Too Many Requests` da Wikidata | troppe richieste | impostate `wikidata_contact`, aspettate e rilanciate: la cache conserva le risposte già ricevute |
| `N GND/Wikidata request(s) failed: run again` | rete o servizio non disponibili | rilanciate; nel frattempo `--offline` |
| `places step skipped: GeoNames dump not found` | manca `allCountries.txt` | sezione 2.3 |
| `person timeline not normalized` | `person` non è stato lanciato prima | `uv run lynx run person places` |
| `Registries not found where lynx.yaml says` | registri rimasti nel posto vecchio (`script/config`) | `uv run lynx registries --move` |
| una persona ha un ID nuovo a ogni esecuzione | `person_ids.yaml` non salvato o non nel repository | fate il commit di `registries/` |
| un valore sbagliato resta nell'RDF | il valore viene dalla fonte con priorità | correggete la fonte (sezione 5.3) |

---

## 12. Promemoria dei comandi

```bash
cd ~/lavoro/source-data-transformer

uv run lynx list                                   # dataset, fonti, fasi, mapping
uv run lynx registries                             # dove sono i registri
uv run lynx run person --dry-run                   # cosa farebbe, senza scrivere

uv run lynx run person                             # un dataset
uv run lynx run person --extract --source F.xlsx   # con estrazione delle entità
uv run lynx run person --offline                   # senza richieste a GND/Wikidata
uv run lynx run --all                              # tutti i dataset
uv run lynx run artwork --from-xml                 # dall'XML già esportato
uv run lynx run person --format turtle             # altro formato RDF
uv run lynx run person --output-dir /tmp/prova     # altra cartella di output
uv run lynx run person --publish ../lynx_dataset/processed_data/Sperlonga_Project/E21/v1.2

uv run python -m unittest discover -s tests        # test
```

Dopo ogni esecuzione: `output_data/<dataset>/latest/report.md`.
