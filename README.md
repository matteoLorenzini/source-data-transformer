# source-data-transformer

## Scope

This project transforms cultural heritage records from Google Sheets, Excel, or CSV into normalized XML and CIDOC-CRM RDF. It also reconciles people and places and integrates the output of the separate [entity-extraction project](https://github.com/matteoLorenzini/entity-extraction).

## Installation

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```bash
git clone https://github.com/matteoLorenzini/source-data-transformer.git
cd source-data-transformer
uv sync
```

Default dataset paths expect `lynx_dataset` alongside this repository; configure paths in [config/lynx.yaml](config/lynx.yaml) as needed. To use `--extract`, also install the separate [entity-extraction project](https://github.com/matteoLorenzini/entity-extraction) and set its path in the same file.

For machine-specific paths and dataset files without changing tracked configuration, see [local configuration](docs/tutorial.md#local-configuration).

## Commands

Run commands from the repository root. Everyday work:

```bash
uv run lynx aggiorna                     # redo what changed (datasets, Matrix, documentation, reconciliation, SHACL)
uv run lynx stato                        # what is up to date and what is not
uv run lynx pubblica                     # files and instructions to load into ResearchSpace (output_data/pubblica)
```

Advanced:

```bash
uv run lynx list                         # list datasets and stages
uv run lynx run person                   # run one dataset
uv run lynx run --all                    # run all configured datasets
uv run lynx run person --extract         # invoke external entity extraction first
uv run lynx run person --offline         # skip GND/Wikidata network requests
uv run lynx run --all --dry-run          # preview stages
uv run lynx reconcile                    # link all persons and places to Wikidata, GND, VIAF, ULAN, GeoNames
uv run lynx validate                     # SHACL checks of the latest runs (shapes/)
uv run lynx matrix                       # Harris Matrix of every excavation (matrix.rdf for ResearchSpace)
uv run lynx --help                       # list commands
uv run lynx run --help                   # list run options
```

Individual stages are available through `lynx export`, `lynx persons reconcile`, `lynx persons merge`, `lynx persons enrich`, `lynx map`, and `lynx places`; use `--help` after a stage for its options.

For the methodology and full transformation process, see the [wiki](https://github.com/matteoLorenzini/source-data-transformer/wiki) and the [Italian tutorial](docs/tutorial.md).
