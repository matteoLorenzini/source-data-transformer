# Tutorial: dalla scheda Excel all'RDF

Questa guida spiega come far girare tutta la pipeline Lynx: dal foglio di calcolo (Excel, CSV o Google Sheets) ai file RDF CIDOC-CRM, passando per l'estrazione delle entità dai testi, la riconciliazione delle persone e dei luoghi e l'arricchimento da GND e Wikidata.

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
 2. persons   riconciliazione della timeline (persone e URI dei luoghi) → un solo XML persone → GND/Wikidata
          ▼
 3. rdf       XML → RDF con i mapping YAML (CIDOC-CRM)
          ▼
 4. places    luoghi dei testi: riconciliati con l'E53 o aggiunti da GeoNames (solo dataset places)
          ▼
 5. publish   copia dell'RDF in lynx_dataset/processed_data (solo se richiesto)
```

Ogni dataset (`places`, `person`, `artwork`, `scheda_catalogo`, `us_sabaudia`) è descritto da un file in `config/datasets/`, che dice quali fonti leggere, quale XSLT usare, quali mapping applicare e quali fasi servono. Le fasi che un dataset non usa vengono saltate.

Tre dataset dipendono l'uno dall'altro, e `lynx run --all` li lancia in quest'ordine:

```text
places ──(URI di tutti i luoghi, place_uris.yaml)──► person ──(Unique_ID degli autori, person_uris.yaml)──► artwork
```

- `places` raccoglie tutti i luoghi in un unico file, `e53_with_places.rdf`: luoghi e siti, luoghi citati nei testi, luoghi di nascita e di morte delle persone e degli autori delle opere. Li legge direttamente dalle fonti (timeline dell'estrazione, foglio persone, foglio opere), quindi non dipende da un'esecuzione precedente degli altri dataset.
- `person` decide gli Unique_ID di tutte le persone: righe del foglio, persone dei testi e autori delle opere. Gli autori li prende esportando da sé il foglio delle opere, con lo stesso XSLT di `artwork`. Produce **una sola** timeline (`e21_timeline.rdf`), con i luoghi che puntano agli stessi `E53_Place` di `e53_with_places.rdf`.
- `artwork` dà a ogni autore lo Unique_ID deciso da `person`: in `e22` l'autore è `person/{Unique_ID}`, lo stesso IRI che ha in `e21_persons.rdf`.

### Chi scrive dove

| Cartella | Chi la scrive | Cosa contiene |
| --- | --- | --- |
| `lynx_dataset/raw_data/` | voi, a mano | Le fonti. `lynx` le legge soltanto; con `--extract` aggiorna anche la cache e la timeline delle entità. |
| `lynx_dataset/registries/` | `lynx run`, controllato da voi | Le decisioni sulle identità: ID di persone e luoghi, riconciliazioni, ID GND/Wikidata. |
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

Il percorso è impostato in `config/lynx.yaml` alla voce `geonames:`. Senza questo file la fase places gira lo stesso, ma i luoghi aggiunti restano senza coordinate (il report lo segnala).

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

Dice dove sono i registri (di norma `../lynx_dataset/registries`) e quali esistono già.

```bash
uv run lynx run person --dry-run
```

Mostra ogni passo con i comandi esatti, **senza scrivere niente**. Conviene lanciarlo ogni volta che si cambia la configurazione.

---

## 4. Il percorso completo, passo per passo (dataset `person`)

Il dataset `person` è quello che usa tutte le fasi: è il caso migliore per capire la pipeline. La configurazione è in `config/datasets/person.yaml`.

Siccome `person` legge gli URI dei luoghi dall'ultima esecuzione di `places`, la prima volta lanciate prima quello:

```bash
uv run lynx run places
```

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

L'estrazione legge le colonne di testo libero indicate in `entities.fields` (`Biography`, `Role`, `Contribution`) e trova persone, luoghi, organizzazioni, ruoli con date, eventi e opere. Aggiorna due file in `lynx_dataset`:

```yaml
entities:
  fields: [Biography, Role, Contribution]
  json: ${lynx_dataset}/raw_data/Sperlonga_Project/xml/Person/Person_entities.json
  timeline: ${lynx_dataset}/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml
```

- `Person_entities.json` è la **cache** dell'estrazione, con una voce per ogni cella di testo.
- `Person_entities_timeline.xml` è la **timeline**: un `<person>` per ogni riga del foglio, con le voci della biografia ordinate per data (eventi, ruoli, opere, nascita, morte) e, dentro ogni voce, le persone (`<participant>`) e i luoghi (`<place>`) citati.

L'estrazione **non parte da sola**: serve `--extract`.

```bash
uv run lynx run person --extract
```

Va bene qualunque fonte: Excel, CSV o Google Sheets. Il modello di estrazione legge solo file `.xlsx`, quindi `lynx` copia prima un CSV in un file Excel dentro la cartella dell'esecuzione (`1_xml/Person/Person_for_extraction.xlsx`). Da Google Sheets serve il file intero: niente `gid=` nell'URL, e il foglio si indica con `::NomeFoglio`.

Senza `--extract` la pipeline usa la cache e la timeline già presenti. È il caso normale quando i testi non sono cambiati.

La cache rende veloci le esecuzioni successive: vengono analizzate soltanto le celle nuove o modificate. Per opzioni più fini (rifare tutto, togliere le celle che non esistono più, cambiare modello o soglia) lanciate l'estrazione direttamente in `entity-extraction`:

```bash
cd ~/lavoro/entity-extraction
uv run python extract_entities.py --file ~/Scaricati/Person.xlsx \
  --fields Biography Role Contribution \
  --output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities.json \
  --xml-output ../lynx_dataset/raw_data/Sperlonga_Project/xml/Person/Person_entities_timeline.xml \
  --dry-run          # poi senza --dry-run; altre opzioni: --refresh, --prune, --threshold 0.4
```

Dopo l'estrazione, rileggete la timeline e fate il commit dei due file in `lynx_dataset`.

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

### 4.4 Fase 2, persons: timeline, persone dei testi, un solo XML

**a) Persone dei testi.** Dalla timeline, `lynx` ricava `persons.xml`: le persone di cui c'è una biografia (`subject="true"`, con la loro occupazione) e tutte quelle citate nelle voci, una volta sola, nell'ordine in cui compaiono. Viene scritto a ogni esecuzione, quindi corrisponde sempre all'ultima estrazione: una persona nuova nei testi arriva fino all'RDF senza che dobbiate aggiornare niente a mano. (I luoghi dei testi li ricava la fase places, vedi sezione 6.)

**b) Riconciliazione della timeline.** La timeline è la fonte di `e21_timeline.rdf`, e le persone vi compaiono dentro gli eventi con l'id del testo (`<participant id="friedrich-matz">`). Questo passo dà a ciascuna lo stesso Unique_ID che avrà in `persons_merged.xml`; senza, la timeline creerebbe per la stessa persona un secondo nodo con un altro URI. Non aggiunge né toglie persone. Ogni `<participant>` viene collegato a una persona del foglio. Nell'ordine:

1. la regola scritta in `registries/person_reconciliation.yaml` (`reconcile:`), se c'è;
2. il nome identico dopo la normalizzazione (maiuscole, accenti, punteggiatura, ordine «Cognome, Nome»);
3. altrimenti nessun collegamento. I casi dubbi (iniziali, nomi simili, omonimi) finiscono in `timeline_person_candidates.csv` e **non** vengono collegati automaticamente.

I nomi elencati in `distinct:` non vengono mai collegati. Chi non è nel foglio prende il suo Unique_ID dal registro `person_ids.yaml` (punto d), lo stesso usato nell'unione. Nel report la riga `Timeline` riassume: quanti partecipanti sono collegati al foglio, quanti hanno l'ID dal registro, quanti hanno candidati da controllare.

**Luoghi della timeline.** Nello stesso passo ogni `<place>` della timeline riceve l'URI che gli ha dato l'ultima esecuzione di `places` (`place_uris.yaml`): `place/5` per Marburg, `site/1` per la villa di Tiberio, e così via. `e21_timeline.rdf` usa direttamente questi URI, quindi c'è un'unica timeline e i suoi luoghi sono gli stessi `E53_Place` di `e53_with_places.rdf`. In `person.yaml`:

```yaml
entities:
  place_uris: ${output_dir}/places/latest/4_places/*/place_uris.yaml
```

Se `places` non è mai stato lanciato in quella cartella di output, `person` si ferma e indica il comando da lanciare prima. Se nella timeline c'è un luogo che `places` non conosce (per esempio dopo un `--extract` lanciato dopo `places`), quel luogo resta `place/<id>` e il report lo segnala: rilanciate `uv run lynx run places person`. Il report riassume con la riga `Places [Person]: N places of the timeline with their E53 URI`.

Lo stesso vale per i **luoghi di nascita e di morte** delle persone (`birth_place`, `death_place` in `persons_enriched.xml`): dopo l'arricchimento ricevono l'URI di `place_uris.yaml`, cercati per testo esatto del campo ("Graz (Austria)" → `place/3`), ed `e21_persons.rdf` li usa. Il report: `Places [Person]: N birth / death places with their E53 URI`. Sui luoghi collegati il mapping non aggiunge etichette: nomi ed etichette sono quelli di `e53_with_places.rdf`.

**c) Unione.** Le persone di tutte le fonti diventano una sola lista, `persons_merged.xml`. Le fonti, in ordine di priorità:

| Fonte | Da dove | Tipo nel risultato |
| --- | --- | --- |
| il foglio Person | `1_xml/Person/Person.xml` | `sheet` |
| le persone dei testi | `2_persons/Person/persons.xml` (punto a) | `text` |
| gli autori delle opere | `person.xml` scritto da `artwork.xsl`: `person` esporta da sé il foglio delle opere in `2_persons/Person/artwork_export/` | `artwork` |

Gli elenchi aggiuntivi si configurano in `person.yaml`, alla voce `persons.lists`. Un elenco è un file (si possono usare caratteri jolly, `*`) oppure un file prodotto dall'export di un altro dataset:

```yaml
persons:
  lists:
    - dataset: artwork        # esporta le fonti di artwork.yaml dentro questa esecuzione
      file: person.xml        # e legge il file scritto dal suo XSLT
```

Così `person` non dipende da un'esecuzione precedente di `artwork`, e gli autori corrispondono sempre al foglio delle opere attuale. Se un elenco non c'è, `person` si ferma con un errore: nessuna persona sparisce dall'RDF senza che ve ne accorgiate.

Nell'unione:

- la stessa persona trovata in più fonti diventa un solo `<person>`;
- ogni campo indica da dove viene (`source="sheet"`, `"text"`, `"artwork"`);
- se due fonti danno valori diversi vince la prima in ordine di priorità (il foglio prima di tutto), e la differenza viene registrata in `persons_merged_conflicts.csv`.

**Gli ID per gli altri dataset.** Dopo l'unione, `person` scrive `person_uris.yaml`: per ogni nome (e variante di nome) lo Unique_ID della persona, per esempio `giovanni-fattori: 'b6fba18eeb63'`. `artwork` lo usa per i suoi autori (sezione 6). Un nome che appartiene a due persone diverse resta fuori dalla tabella, e il report lo segnala.

**d) Unique_ID.** Chi è nel foglio tiene il suo `Unique_ID`. Chi non c'è riceve un ID casuale di 12 caratteri (es. `88156b803a97`), salvato in `registries/person_ids.yaml` e **riusato a ogni esecuzione**. L'ID entra nell'URI (`person/{Unique_ID}`), perciò non va mai cambiato né cancellato.

**e) Arricchimento GND + Wikidata.** Per ogni persona, `lynx` cerca l'identificativo GND e Wikidata e **riempie soltanto i campi vuoti**: date e luoghi di nascita e morte, occupazione, etichette nelle lingue di `persons.languages` (`it, en, de`).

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
persons.xml                           persone dei testi
artwork_export/                       export del foglio delle opere (per gli autori, person.xml)
timeline_reconciled.xml               timeline con gli Unique_ID dei partecipanti e gli URI dei luoghi
timeline_person_candidates.csv
persons_merged.xml                    tutte le persone, una volta sola
person_uris.yaml                      nome → Unique_ID, per gli altri dataset (artwork)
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
  e21_timeline.yaml: timeline   # timeline_reconciled.xml → eventi, ruoli, opere della biografia, con i luoghi E53
```

Nella timeline, gli inizi e le fini degli eventi (`P82a` / `P82b` degli `E52_Time-Span`) sono `xsd:date`, come la cronologia delle opere: si possono filtrare per intervallo.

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

`report.md` riassume l'esecuzione: quante persone sono state trovate nei testi e quanti luoghi della timeline hanno l'URI dell'E53, quante persone ci sono in tutto e da quali fonti, quanti collegamenti GND/Wikidata, quante triple per file, gli avvisi, e **quali CSV contengono qualcosa da controllare e in quale registro confermarlo**. È la prima cosa da aprire dopo ogni esecuzione. `latest` punta sempre all'ultima.

Per scrivere i risultati in un'altra cartella, vedete 4.7.

### 4.7 Cambiare la cartella di output

Di norma i risultati vanno in `output_data/`, dentro `source-data-transformer`. Si cambia in due modi.

**Sempre:** modificate `output_dir` in `config/lynx.yaml`.

```yaml
output_dir: ~/lynx_output        # al posto di output_data
```

**Per una sola esecuzione:** aggiungete `--output-dir` a `lynx run`.

```bash
uv run lynx run person --output-dir ~/lynx_output
uv run lynx run --all --output-dir ~/lynx_output
```

Tre cose da sapere:

- **Percorsi relativi.** Sia `output_dir` sia `--output-dir` partono dalla cartella principale di `source-data-transformer`, non dalla cartella in cui vi trovate: `--output-dir prova` scrive in `source-data-transformer/prova`. Per non sbagliare usate un percorso assoluto o con `~`.
- **Una sola cartella per places, person e artwork.** `person` cerca gli URI dei luoghi nell'ultima esecuzione di `places`, e `artwork` cerca gli Unique_ID degli autori nell'ultima esecuzione di `person`, sempre dentro la cartella di output. Lanciate questi tre dataset con la stessa cartella; se la cambiate in `lynx.yaml` il problema non si pone. Altrimenti il dataset che non trova i dati si ferma e dice quale lanciare prima.
- **La cache di GND e Wikidata.** Sta in `<cartella di output>/person/cache/authorities.json`. In una cartella nuova spostatela, così le richieste già fatte non vengono ripetute:

```bash
mkdir -p ~/lynx_output/person
mv output_data/person/cache ~/lynx_output/person/
```

`uv run lynx list` mostra, alla riga `Output:`, la cartella in uso.

---

## 5. Revisione: confermare candidati e correggere

La pipeline non indovina mai: i casi dubbi li decidete voi, scrivendo nei registri di `lynx_dataset/registries/`. Il ciclo è sempre lo stesso:

```text
lynx run  →  apro report.md  →  controllo i CSV  →  scrivo nel registro  →  lynx run  →  commit dei registri
```

I registri:

| File | Cosa decide | Chi lo scrive |
| --- | --- | --- |
| `person_ids.yaml` | lo Unique_ID delle persone fuori dal foglio | `lynx run` (non modificare gli ID) |
| `person_reconciliation.yaml` | quali nomi sono la stessa persona del foglio, quali no | voi |
| `person_authorities.yaml` | l'ID GND e Wikidata di ogni persona | `lynx run` e voi |
| `place_reconciliation.yaml` | quali luoghi dei testi sono luoghi già esistenti; l'ID GeoNames dei nomi ambigui | voi |
| `place_ids.yaml` | l'URI dei luoghi aggiunti da GeoNames | `lynx run` (non modificare gli URI) |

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

Per i conflitti non c'è un registro: se il valore tenuto è sbagliato, correggete la **fonte** (il foglio in `raw_data/`) e rilanciate.

### 5.4 Luoghi

Ogni luogo (dei testi o di un campo come `Birth_place`) viene cercato, nell'ordine:

1. in `reconcile:` di `registries/place_reconciliation.yaml`;
2. tra i nomi inglesi e italiani dei luoghi già presenti nell'RDF (`Graz` → `place/3`);
3. tra i luoghi aggiunti nella stessa esecuzione, per nome o per identificativo GeoNames: "Rome" dei testi e "Roma" di un autore sono lo stesso luogo;
4. in `registries/place_ids.yaml`, se è già stato aggiunto in un'esecuzione precedente;
5. se non c'è da nessuna parte, viene aggiunto come nuovo `place/N`, con il numero successivo al più alto usato, e registrato in `place_ids.yaml`.

Così un luogo mantiene il suo URI anche quando nei testi compaiono luoghi nuovi prima di lui. Il nome usato è il testo del campo senza la parte tra parentesi ("Graz (Austria)" → "Graz"). Per i nomi italiani (`lang: it`) la ricerca in GeoNames preferisce i luoghi in Italia ("Roma" è Roma, non Roma nel Queensland) e il luogo riceve come etichetta inglese il nome GeoNames ("Firenze" → "Florence"). L'URI finale di ogni luogo, comunque sia stato trovato, è scritto in `4_places/places_and_sites/place_uris.yaml`, che `person` usa per la timeline (4.4).

```yaml
# place_reconciliation.yaml
reconcile:          # id del luogo nei testi → entità RDF già esistente
  tiberius-s-villa-in-sperlonga: http://www.lynx.com/resource/site/1
geonames:           # nome ambiguo → id GeoNames del luogo giusto
  marburg: 2873759
```

```yaml
# place_ids.yaml (scritto da lynx run)
italy: http://www.lynx.com/resource/place/4
marburg: http://www.lynx.com/resource/place/5
```

Se un luogo ha preso le coordinate sbagliate (un'omonima in un altro paese), fissatelo con `geonames:`. Se un luogo aggiunto è in realtà un sito già esistente, aggiungetelo a `reconcile:`. Dopo ogni modifica ai registri dei luoghi rilanciate `places` e poi `person`, così anche la timeline prende gli URI nuovi.

### 5.5 Rilanciare e salvare

```bash
uv run lynx run places person artwork
cd ../lynx_dataset
git add registries && git commit -m "Conferme di riconciliazione e authority" && git push
```

I registri decidono gli URI: vanno sempre nel repository, insieme ai dati a cui si riferiscono.

---

## 6. Gli altri dataset

Funzionano allo stesso modo ma usano meno fasi.

| Dataset | Fonte | Fasi | Mapping → RDF |
| --- | --- | --- | --- |
| `artwork` | `raw_data/artwork_ansaldi/csv/artwork.xlsx` | sources → prepare (autori, date, immagini) → rdf | `e22.yaml` (opere E22) |
| `places` | `raw_data/Places_and_Sites/xml/places_and_sites.xml` (XML già pronto) + luoghi della timeline dell'estrazione di `person` | sources → rdf → places | `e53.yaml` (luoghi E53) + luoghi aggiunti |
| `scheda_catalogo` | `raw_data/Sperlonga_Project/csv/Scheda_Catalogo/*.csv` | sources → rdf | `e18.yaml` (oggetti E18), `e18_relations.yaml` |
| `us_sabaudia` | `raw_data/Sabaudia_Project/csv/US/US_data_SAS*.csv` (una esecuzione per file) | sources → rdf | `a8_a2.yaml`, `a8_a2_relations.yaml` |
| `archival_magnani` | `raw_data/archival_magnani/xlsx/*.xlsx` (un file per unità archivistica, uniti in un solo XML) | sources → prepare (ID, date) → rdf | `e78_archival_unit.yaml` (unità E78 e componenti E22, modello SARI) |

```bash
uv run lynx run artwork
uv run lynx run places
uv run lynx run scheda_catalogo
uv run lynx run us_sabaudia
uv run lynx run archival_magnani
```

**Artwork e autori.** `xslt/artwork.xsl` scrive, accanto all'XML delle opere, anche l'elenco degli autori (`person.xml`), con luogo e data di nascita e di morte ricavati dal campo `Autore`. Gli autori diventano persone del dataset `person`, che esporta da sé il foglio delle opere (4.4 c). Poi, in `artwork`, ogni `<Autore>` riceve lo Unique_ID che `person` gli ha dato (da `person_uris.yaml` dell'ultima esecuzione di `person`), e `e22.yaml` lo mappa come `person/{Unique_ID}`: lo stesso IRI di `e21_persons.rdf`, così opere e persone sono collegate. In `artwork.yaml`:

```yaml
person_links:
  file: ${output_dir}/person/latest/2_persons/*/person_uris.yaml
  elements: [Autore]
```

Per questo `person` va lanciato **prima** di `artwork`. Se `person` non è mai stato lanciato in quella cartella di output, `artwork` si ferma e lo dice. Un autore che `person` non conosce resta `actor/<nome>` e il report lo segnala: succede se il foglio delle opere è cambiato dopo l'ultima esecuzione di `person`, e basta rilanciare `uv run lynx run person artwork`. Quando cambia il file delle opere, lanciate sempre `person` e poi `artwork`.

**Artwork: date, misure e fotografie.** Prima del mapping, `artwork` prepara una copia dell'XML delle opere in `2_prepared/<foglio>/`, con gli autori collegati (sopra) e altre due aggiunte configurate in `artwork.yaml`:

- **Cronologia → anni.** `dates: {elements: [Cronologia]}` aggiunge a `<Cronologia>` gli attributi `begin` / `end`, ed `e22.yaml` li mappa come `E4_Period → P4_has_time-span → E52_Time-Span` con `P82a` / `P82b` in `xsd:date`, filtrabili per intervallo. Le espressioni riconosciute (`lynx/ingest/dates.py`):

  | Cronologia | Intervallo |
  | --- | --- |
  | `1912`, `1912 ca.` | 1912 – 1912 |
  | `1850-1875`, `1850-75`, `1850/1875` | 1850 – 1875 |
  | `XIX secolo`, `sec. XIX`, `Ottocento` | 1800 – 1900 |
  | `prima` / `seconda metà del XIX secolo` | 1800 – 1850 / 1850 – 1900 |
  | `primo` / `secondo` / `terzo` / `ultimo quarto del XIX secolo` | 1800 – 1825 / 1825 – 1850 / 1850 – 1875 / 1875 – 1900 |
  | `inizio` / `metà` / `fine del XIX secolo` | 1800 – 1810 / 1840 – 1860 / 1890 – 1900 |
  | `XIX-XX secolo`, `fine XIX - inizio XX secolo` | 1800 – 2000, 1890 – 1910 |

  Una cronologia non riconosciuta resta solo con l'etichetta (`E4_Period`), senza time-span, e il report la elenca: per gestirla si aggiunge il formato in `dates.py`.
- **Fotografie.** `images: {folder, key: N._inv, element: Immagine}` aggiunge a ogni opera un `<Immagine>` per ogni file della cartella il cui nome inizia con il numero d'inventario (`d29-fronte.JPG`, `d29_.JPG`; maiuscole e minuscole non contano). `e22.yaml` li mappa come `P138i_has_representation → E36_Visual_Item → pico:preview → rs:EX_File → rs:PX_has_file_name`, la stessa forma di `e18_immagini.rdf`, così ResearchSpace mostra l'immagine servita da digilib. Due cose da fare a mano: copiare gli stessi file, con lo stesso nome, nella cartella delle immagini di digilib; ed evitare gli spazi nei nomi dei file (`d29-nota manoscritta.JPG` → `d29-nota_manoscritta.JPG`), che nell'URL servono codificati. Le opere senza immagini sono elencate nel report. La colonna `Fotografia opera` viene usata solo se contiene un nome di file (oggi contiene `#VALUE!`).
- **Misure.** `P90_has_value` è `xsd:decimal`: `35,5` diventa `35.5`, quindi una ricerca per intervallo funziona senza `REPLACE` nella query. Lo fa il motore dei mapping, con `datatype: xsd:decimal` sul letterale (sezione 9). L'etichetta della dimensione resta il testo originale.

**Archival_magnani.** Ogni file Excel (`ES._Campione_D119_ASMagnani.xlsx`) è un'unità archivistica: in alto la scheda (riga 1 `Unità archivistica - Nuova segnatura: D/119`, riga 2 la descrizione, riga 3 `Vecchia segnatura` e `Cronologia`), poi la tabella dei suoi componenti, uno per riga (`N° ORDINE`, `SEGNATURA SOTTOUNITÀ`, `CARTIERA`, `DATI CAMPIONE`, `DESCRIZIONE - MOTIVO FILIGRANA`, `NOTE`, `FOTO 1–3`). L'unità ha quindi 1:n componenti. `archival.xsl` legge questa disposizione (le colonne della tabella per intestazione, non per posizione) e scrive un `<unit>` con i suoi `<component>`. `e78_archival_unit.yaml` segue i campi SARI dell'*archival unit* (il numero del campo è nei commenti):

| Dato | Campo SARI | Percorso |
| --- | --- | --- |
| unità | — | `E78_Curated_Holding` (`archival-unit/{ID}`) |
| componente (riga, N° ORDINE) | 25, 26 | unità `P46 → E22_Human-Made_Object` (`archival-component/{ID}`), tipo `P2 → E55` campione; il componente `P46i →` unità |
| numero dei componenti | 27 | `P57` (`xsd:integer`) |
| nuova / vecchia segnatura (unità), N° d'ordine, segnatura sottounità (componente) | 1, 2 | `P1 → E42 → P190`, tipo `P2 → E55` |
| livello (unità) | 273 | `P128 → E33 → P2 → E55` |
| descrizione (unità), dati campione, motivo filigrana, note (componente) | 188, 190 | `P129i → E33 → P190`, tipo `P2 → E55` |
| cronologia (unità) | 58, 59 | `P108i → E12 → P4 → E52 → P82a / P82b` (`xsd:dateTime`) |
| cartiera (componente) | 60 | `P108i → E12 → P7 → E53` (`paper-mill/s-lorenzo`) |
| conservatore (unità) | 138 | `P50 → E39` Archivio Storico Magnani |
| fotografie (componente) | 195 | `P138i → E36 → pico:preview → rs:EX_File` (`images_to_rdf.py --preset archival`) |

Opzioni del file del dataset usate qui:

- `ids:` dà a ogni unità e a ogni componente un **ID numerico stabile**, salvato in `registries/archival_ids.yaml` (da versionare con i dati). Gli URI sono `archival-unit/{ID}` e `archival-component/{ID}`, non costruiti dalla segnatura o dal N° d'ordine, che diventano identificatori (`E42`): un N° d'ordine si ripete in ogni unità e una segnatura può essere corretta, l'ID resta e tiene i collegamenti del grafo. Un componente è identificato dalla sua unità e dal suo N° d'ordine (`B/8 | 7`); una riga nuova prende il numero successivo, quelle già viste riprendono il loro. Se si corregge una segnatura nel foglio, va corretta anche la chiave nel registro, perché il record tenga il suo ID.
- `combine: true` unisce gli XML di tutti i file in uno solo, quindi l'esecuzione produce un solo `e78_archival_unit.rdf`. Senza `combine`, file con fogli dallo stesso nome (`Foglio1`) vanno in cartelle chiamate anche col nome del file (`ES._Campione_B8_ASMagnani_Foglio1`).

Le fotografie stanno in una cartella a parte e si chiamano `<N° ordine>[.<n>]_<descrizione>_<segnatura>.jpg` (`07.3_TreLune_B8.jpg` → componente 7 di B/8). Le collega `images_to_rdf.py --preset archival`, che legge gli URI dei componenti da `e78_archival_unit.rdf`, fa le copie per digilib e scrive `e78_immagini.rdf`.

**Places.** Dopo l'RDF dei luoghi e dei siti, la fase 4:

1. raccoglie i luoghi in `4_places/places_and_sites/places.xml`, ognuno una volta sola:
   - quelli citati nella timeline dell'estrazione del dataset `texts` (`person`, cioè `Person_entities_timeline.xml`);
   - i nomi dei campi elencati in `names`: `Birth_place` / `Death_place` del foglio persone e degli autori delle opere (`places` esporta da sé i due fogli), e i luoghi di `persons_enriched.xml` dell'ultima esecuzione di `person`, cioè anche quelli aggiunti da GND/Wikidata (`optional`: al primo giro non c'è);
2. li risolve come descritto in 5.4;
3. aggiunge quelli nuovi come `E53_Place`, con nome inglese e italiano e coordinate da GeoNames;
4. scrive `place_uris.yaml`, l'URI di ogni luogo, che `person` usa per la timeline e per i luoghi di nascita e di morte.

```yaml
places:
  mapping: e53.yaml
  texts: person
  names:
    - dataset: person                 # foglio persone
      elements: [Birth_place, Death_place]
      lang: en
    - dataset: artwork                # autori delle opere (person.xml di artwork.xsl)
      file: person.xml
      elements: [Birth_place, Death_place]
      lang: it
    - path: ${output_dir}/person/latest/2_persons/*/persons_enriched.xml
      elements: [birth_place, death_place]
      lang: it
      optional: true
```

Il report riassume da dove vengono i luoghi: `Places to resolve: 11 (7 from the texts of 'person', 1 from person, 3 from artwork, 0 from ...)`. Un luogo che GND/Wikidata aggiungono a una persona arriva nel file dei luoghi al giro successivo: il report di `person` lo segnala, e basta `uv run lynx run places person`.

Le collocazioni delle opere (`Collocazione`, `N. rastrelliera o scaffale`: "Lato finestra", "23") restano in `e22.rdf` come `location/...`: sono posizioni nel deposito, non luoghi geografici, e GeoNames darebbe risultati sbagliati.

Per questo `places` va lanciato **prima** di `person`. Risultato in `4_places/places_and_sites/`: `e53_with_places.rdf`, `places.xml` e `place_uris.yaml`. La fase places lavora solo in RDF/XML (`format: xml`). Per usare un altro elenco di luoghi, indicatelo con `places_xml:` nella sezione `places` di `places.yaml`.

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

L'ordine è quello di `datasets:` in `config/lynx.yaml`: `places`, `person`, `artwork`, `scheda_catalogo`, `us_sabaudia`. `places` viene prima di `person`, che usa gli URI dei luoghi; `person` viene prima di `artwork`, che usa gli Unique_ID degli autori.

Si possono combinare le opzioni:

```bash
uv run lynx run --all --offline --format turtle
uv run lynx run --all --extract                  # rifà l'estrazione dove è configurata (entities:)
uv run lynx run places person                    # solo questi due, in quest'ordine
```

Se un dataset fallisce, `lynx` si ferma lì, mostra l'errore e dice quali dataset aveva già completato: correggete e rilanciate a partire da quello. `LYNX_DEBUG=1` mostra l'errore completo:

```bash
LYNX_DEBUG=1 uv run lynx run person
```

### Il flusso consigliato quando cambiano i dati

1. Aggiornate il foglio in `lynx_dataset/raw_data/` (o il Google Sheet).
2. Se sono cambiati i testi biografici: `uv run lynx run --all --extract`, poi `uv run lynx run places person artwork`. L'estrazione avviene dentro `person`, cioè dopo `places`: il secondo giro dà l'URI anche ai luoghi nuovi (il report di `person` li segnala). Se i testi non sono cambiati basta `uv run lynx run --all`.
3. Aprite i `report.md` in `output_data/<dataset>/latest/` e controllate i CSV (sezione 5).
4. Scrivete le decisioni nei registri e rilanciate i dataset interessati (per luoghi, persone e autori: `uv run lynx run places person artwork`).
5. Quando l'RDF è giusto, pubblicate (sezione 8) e fate il commit di `lynx_dataset`: fonti, cache e timeline delle entità, registri, `processed_data`.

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

La timeline è una sola: `e21_timeline.rdf` di `person`, già con gli URI dei luoghi di `places`. Pubblicate `places` e `person` dalla stessa serie di esecuzioni (prima `places`, poi `person`), così i luoghi della timeline sono quelli di `e53_with_places.rdf`.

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

3. Aggiungete `<nome>` a `datasets:` in `config/lynx.yaml`, se deve partire con `--all`, dopo i dataset da cui dipende.
4. Verificate: `uv run lynx list`, poi `uv run lynx run <nome> --dry-run`, poi `uv run lynx run <nome>`.

Se il dataset ha testi da cui estrarre entità, aggiungete `entities:`. Se ha persone da unire, aggiungete `persons:` (copiate le sezioni da `person.yaml`): le persone e i luoghi dei testi vengono ricavati dalla timeline come per `person`. Una chiave sconosciuta o una variabile `${...}` inesistente producono un errore che indica il file e la chiave.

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

Un letterale può avere un tipo con `datatype`, per esempio `xsd:decimal`, `xsd:integer`, `xsd:date`, `xsd:gYear`:

```yaml
- predicate: crm:P90_has_value
  entity:
    types: [rdfs:Literal]
    datatype: xsd:decimal       # "35,5" -> "35.5"^^xsd:decimal
    uri: {generator: Literal, args: {text: text()}}
```

I numeri accettano la virgola decimale; le date devono essere già in formato ISO (`1850-01-01`). Un valore che non rispetta il tipo resta un letterale semplice e viene segnalato nel log.

---

## 10. Lanciare le fasi a mano

`lynx run` chiama queste stesse fasi. Lanciarle a mano serve per provare un mapping o per capire un problema. Tutte accettano `--help`.

```bash
P=../lynx_dataset/raw_data/Sperlonga_Project/xml/Person
R=../lynx_dataset/registries

# 1. Foglio → CSV + XML (+ entità)
uv run lynx export --file ../lynx_dataset/raw_data/Sperlonga_Project/csv/Person/Person.csv \
  --output-dir /tmp/xml --base-name Person --stylesheet-map xslt/person.xsl \
  --entities $P/Person_entities.json --reconcile-persons $R/person_reconciliation.yaml

# 2. Luoghi dei testi (prima delle persone): E53 + URI di ogni luogo
uv run lynx map --mapping mappings/e53.yaml --format xml \
  --xml ../lynx_dataset/raw_data/Places_and_Sites/xml/places_and_sites.xml --out /tmp/e53.rdf
uv run python -c "from pathlib import Path; from lynx.entities.lists import write_lists; \
  write_lists(Path('$P/Person_entities_timeline.xml'), Path('/tmp/lists'))"     # /tmp/lists/places.xml
uv run lynx places --rdf /tmp/e53.rdf --places /tmp/lists/places.xml \
  --geonames ~/.cache/geonames/allCountries.txt \
  --reconcile $R/place_reconciliation.yaml --ids $R/place_ids.yaml \
  --out /tmp/e53_with_places.rdf --uris-out /tmp/place_uris.yaml

# 3a. Riconciliare la timeline con il foglio e dare ai luoghi gli URI di place_uris.yaml
uv run lynx persons reconcile --main /tmp/xml/Person/Person.xml \
  --xml $P/Person_entities_timeline.xml --out /tmp/timeline_reconciled.xml \
  --reconcile $R/person_reconciliation.yaml --ids $R/person_ids.yaml \
  --place-uris /tmp/place_uris.yaml

# 3b. Unire le persone (persons.xml dei testi: /tmp/lists, scritto al passo 2; autori delle opere:
#     uv run lynx export --file ../lynx_dataset/raw_data/artwork_ansaldi/csv/artwork.xlsx \
#       --output-dir /tmp/art --base-name artwork --stylesheet-map xslt/artwork.xsl)
uv run lynx persons merge --sheet /tmp/xml/Person/Person.xml \
  --persons /tmp/lists/persons.xml \
  --persons /tmp/art/artwork/person.xml \
  --out /tmp/persons_merged.xml \
  --reconcile $R/person_reconciliation.yaml --ids $R/person_ids.yaml

# 3c. Arricchire da GND e Wikidata
uv run lynx persons enrich --xml /tmp/persons_merged.xml --out /tmp/persons_enriched.xml \
  --authorities $R/person_authorities.yaml \
  --cache output_data/person/cache/authorities.json --contact matteo-lorenzini@outlook.it

# 4. XML → RDF: una sola timeline, con i luoghi E53
uv run lynx map --mapping mappings/e21_persons.yaml --xml /tmp/persons_enriched.xml --out /tmp/e21_persons.rdf
uv run lynx map --mapping mappings/e21_timeline.yaml --xml /tmp/timeline_reconciled.xml --out /tmp/e21_timeline.rdf
```

Il nome della cartella degli autori (`/tmp/art/artwork/`) è il nome del file Excel (o del foglio, per un CSV). Il collegamento degli autori di `e22` agli Unique_ID (`person_links`) lo fa solo `lynx run artwork`: a mano, `e22.yaml` usa `person/{Unique_ID}` solo per gli `<Autore>` che hanno l'attributo `unique_id`.

Attenzione: anche a mano, `--ids` e `--authorities` scrivono nei registri veri. Per una prova che non deve lasciare tracce, passate una copia dei registri.

---

## 11. Problemi frequenti

| Messaggio o sintomo | Causa | Cosa fare |
| --- | --- | --- |
| `lynx: command not found` | comando lanciato fuori da uv | `uv run lynx ...` dentro `source-data-transformer`, dopo `uv sync` |
| file non trovati, percorsi sbagliati in `lynx list` | i repository non sono uno accanto all'altro | spostateli, o correggete `paths:` in `config/lynx.yaml` |
| `unknown key(s) ...` / `Unknown variable ${...}` | refuso in un file di `config/` | il messaggio elenca le chiavi e le variabili ammesse |
| errore YAML su `[${...}/...]` | `${` dentro una lista tra `[ ]` | mettete il valore tra virgolette o usate una lista a righe `- ...` |
| `--extract needs the whole workbook: remove gid=` | URL di Google Sheets con `gid=` | togliete `gid=...` e indicate il foglio con `::NomeFoglio` |
| `entity extraction cache not found, entities skipped` | manca la cache delle entità | lanciate una volta con `--extract` |
| `ERROR in person: person list not found: ...` | un file di `persons.lists` non esiste | correggete il percorso in `person.yaml` |
| `ERROR in artwork: person ids: 0 files match .../person/latest/...` | `person` non è mai stato lanciato in questa cartella di output | `uv run lynx run person artwork` (con la stessa `--output-dir`, se la usate) |
| `N names not among the persons of the latest person run` | foglio delle opere cambiato dopo `person` | `uv run lynx run person artwork` |
| `ERROR in person: place URIs: 0 files match .../places/latest/...` | `places` non è mai stato lanciato in questa cartella di output | `uv run lynx run places person` |
| `N places of the timeline are not in the latest places run (...)` | nuova estrazione dopo `places` | `uv run lynx run places person` |
| `places step skipped: no entity timeline of 'person'` | manca la timeline dell'estrazione | `uv run lynx run person --extract`, poi `places person` |
| `GeoNames dump not found: the added places get no coordinates` | manca `allCountries.txt` | sezione 2.3 |
| `Google denied access` | foglio privato | rendetelo leggibile con il link, o `export GOOGLE_ACCESS_TOKEN=...` |
| `429 Too Many Requests` da Wikidata | troppe richieste | impostate `wikidata_contact`, aspettate e rilanciate: la cache conserva le risposte già ricevute |
| `N GND/Wikidata request(s) failed: run again` | rete o servizio non disponibili | rilanciate; nel frattempo `--offline` |
| `Registries not found where lynx.yaml says` | registri rimasti nel posto vecchio (`script/config`) | `uv run lynx registries --move` |
| una persona o un luogo cambia URI a ogni esecuzione | `person_ids.yaml` o `place_ids.yaml` non salvati nel repository | fate il commit di `registries/` |
| un valore sbagliato resta nell'RDF | il valore viene dalla fonte con priorità | correggete la fonte (sezione 5.3) |
| un luogo ha coordinate sbagliate | nome ambiguo in GeoNames | aggiungetelo a `geonames:` in `place_reconciliation.yaml` |

---

## 12. Promemoria dei comandi

```bash
cd ~/lavoro/source-data-transformer

uv run lynx list                                   # dataset, fonti, fasi, mapping, cartella di output
uv run lynx registries                             # dove sono i registri
uv run lynx run person --dry-run                   # cosa farebbe, senza scrivere

uv run lynx run --all                              # tutti i dataset, nell'ordine giusto
uv run lynx run --all --extract                    # con nuova estrazione (poi: places person artwork)
uv run lynx run places person artwork              # solo la catena di luoghi, persone e opere
uv run lynx run person --offline                   # senza richieste a GND/Wikidata
uv run lynx run person --source F.xlsx             # un'altra fonte, solo per questa volta
uv run lynx run artwork --from-xml                 # dall'XML già esportato
uv run lynx run person --format turtle             # altro formato RDF
uv run lynx run --all --output-dir ~/lynx_output   # risultati in un'altra cartella (sempre: output_dir in lynx.yaml)
uv run lynx run person --publish ../lynx_dataset/processed_data/Sperlonga_Project/E21/v1.2

uv run python -m unittest discover -s tests        # test
```

Dopo ogni esecuzione: `<cartella di output>/<dataset>/latest/report.md` (di norma `output_data/`).
