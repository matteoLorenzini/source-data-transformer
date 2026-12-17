# source-data-transformer

## Scope

This project transforms cultural heritage records from Google Sheets, Excel, or CSV into normalized XML and CIDOC-CRM RDF for ResearchSpace. It also reconciles people and places, builds the Harris Matrix of the excavations and the RDF of their documentation, and integrates the output of the separate [entity-extraction project](https://github.com/matteoLorenzini/entity-extraction).

## Installation

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```bash
git clone https://github.com/matteoLorenzini/source-data-transformer.git
cd source-data-transformer
uv sync
```

Clone the data repository [lynx_dataset](https://github.com/matteoLorenzini/lynx_dataset) next to this one (or set its path, see below). To use `--extract`, also install the separate [entity-extraction project](https://github.com/matteoLorenzini/entity-extraction) and set its path in the same file.

## Everyday work

```bash
uv run lynx aggiorna      # redo what changed, with what follows from it
uv run lynx stato         # what is up to date and what is not, data warnings
uv run lynx pubblica      # files and instructions to load into ResearchSpace
```

- `lynx aggiorna` runs, in the order of `lynx.yaml`, only the datasets whose sources, stylesheet, mappings or configuration changed, or whose upstream datasets changed (places -> person -> artwork). For each dataset it also does what its configuration asks: the Excel of the Schede US converted to CSV (`workbook:`), the Harris Matrix and the excavation documentation (`after:`). Then the reconciliation and the SHACL check, and a summary. `lynx aggiorna person` runs only that dataset, `--tutto` runs everything, `--offline` uses no web services. The first time everything runs once.
- `lynx pubblica` writes `<output_dir>/pubblica/`: the RDF of the latest runs with stable names, `1-svuota.rq` (removes the previous upload of these files from ResearchSpace), `3-dopo-il-caricamento.rq` (the sets of the knowledge maps) and `LEGGIMI.txt` with the steps and, if the documentation changed, the `rsync` commands for images and documents. The upload into ResearchSpace stays by hand.

## Where things are configured

Everything is in `config/`. If `config/local/lynx.yaml` exists (your own copy, ignored by Git), it is used instead of `config/lynx.yaml`; `lynx stato` shows which one is in use.

| What | Where |
|---|---|
| raw data (the data repository) | `paths: lynx_dataset:` in `lynx.yaml` (default `../lynx_dataset`), used as `${lynx_dataset}` |
| results | `output_dir:` in `lynx.yaml` (default `output_data`, relative to this repository; absolute and `~/...` paths work) |
| registries (ids, reconciliation decisions) | `registries:` in `lynx.yaml` (default `${lynx_dataset}/registries`) |
| server paths for images and documents (`lynx pubblica`) | `server:` in `lynx.yaml` |
| datasets and their order | `datasets:` in `lynx.yaml` |
| sources of a dataset | `sources:` in `config/datasets/<dataset>.yaml` |
| Excel of the Schede US | `workbook:` in `config/datasets/stratigraphic_unit.yaml` |
| folders of the excavation documentation | `after: documentation: folders:` in `config/datasets/stratigraphic_unit.yaml` |

The results are in `<output_dir>/<dataset>/<date_time>/` (`latest` is the last run), `<output_dir>/matrix`, `documentation`, `reconcile`, and `<output_dir>/pubblica`. Changing `output_dir` makes the next `lynx aggiorna` run everything once.

To make your own copy:

```bash
mkdir -p config/local
cp config/lynx.yaml config/local/lynx.yaml
cp -R config/datasets config/local/datasets     # only if you change dataset files; then add datasets_dir: config/local/datasets
```

## Advanced commands

```bash
uv run lynx list                         # datasets, sources (resolved), stages, mappings
uv run lynx run person                   # one dataset end to end, changed or not
uv run lynx run --all                    # every dataset
uv run lynx run person --extract         # invoke external entity extraction first
uv run lynx run --all --dry-run          # preview stages
uv run lynx reconcile                    # link all persons and places to Wikidata, GND, VIAF, ULAN, GeoNames
uv run lynx validate                     # SHACL checks of the latest runs (shapes/)
uv run lynx matrix                       # Harris Matrix of every excavation
uv run lynx documentation <folders>      # excavation documentation -> web images, documents, RDF
uv run lynx --config other.yaml stato    # another project file
uv run lynx --help                       # all commands
```

Individual stages are available through `lynx export`, `lynx persons reconcile`, `lynx persons merge`, `lynx persons enrich`, `lynx map`, `lynx places` and `lynx us-workbook`; use `--help` after a stage for its options.

For the methodology and full transformation process, see the [wiki](https://github.com/matteoLorenzini/source-data-transformer/wiki) and the [Italian tutorial](docs/tutorial.md).
