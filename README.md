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

- `lynx aggiorna` runs, in the order of `lynx.yaml`, only the datasets whose sources, stylesheet, mappings or configuration changed, or whose upstream datasets changed (places -> person -> artwork). For each dataset it also does what its configuration asks: the Excel of the Schede US converted to CSV (`workbook:`), the Harris Matrix, the excavation documentation and the layers of the WebGIS (`after:`). Then the reconciliation and the SHACL check, and a summary. `lynx aggiorna person` runs only that dataset, `--tutto` runs everything, `--offline` uses no web services. The first time everything runs once.
- `lynx pubblica` writes `<output_dir>/pubblica/`: the RDF of the latest runs with stable names, `1-svuota.rq` (removes the previous upload of these files from ResearchSpace), `3-dopo-il-caricamento.rq` (the sets of the knowledge maps) and `LEGGIMI.txt` with the steps and the `rsync` commands for images, documents and WebGIS layers. The upload into ResearchSpace stays by hand.

## Where things are configured

Everything is in `config/`. If `config/local/lynx.yaml` exists (your own copy, ignored by Git), it is used instead of `config/lynx.yaml`; `lynx stato` shows which one is in use.

| What | Where |
|---|---|
| raw data (the data repository) | `paths: lynx_dataset:` in `lynx.yaml` (default `../lynx_dataset`), used as `${lynx_dataset}` |
| results | `output_dir:` in `lynx.yaml` (default `output_data`, relative to this repository; absolute and `~/...` paths work) |
| registries (ids, reconciliation decisions) | `registries:` in `lynx.yaml` (default `${lynx_dataset}/registries`) |
| server paths for images, documents and WebGIS layers (`lynx pubblica`) | `server:` in `lynx.yaml` |
| datasets and their order | `datasets:` in `lynx.yaml` |
| sources of a dataset | `sources:` in `config/datasets/<dataset>.yaml` |
| Excel of the Schede US | `workbook:` in `config/datasets/stratigraphic_unit.yaml` |
| folders of the excavation documentation | `after: documentation: folders:` in `config/datasets/stratigraphic_unit.yaml` |
| shapefiles and orthophotos of the WebGIS | `after: gis:` in `config/datasets/stratigraphic_unit.yaml` (commented example there) |

The results are in `<output_dir>/<dataset>/<date_time>/` (`latest` is the last run), `<output_dir>/matrix`, `documentation`, `reconcile`, `gis/<site>`, and `<output_dir>/pubblica`. Changing `output_dir` makes the next `lynx aggiorna` run everything once.

To make your own copy:

```bash
mkdir -p config/local
cp config/lynx.yaml config/local/lynx.yaml
cp -R config/datasets config/local/datasets     # only if you change dataset files; then add datasets_dir: config/local/datasets
```

## WebGIS layers

The WebGIS of an excavation (lynx-app, `assets/webgis`) shows the US of a site from ResearchSpace together with
layers made by `lynx gis` from the files listed in `after: gis:` of the dataset:

| `kind` | file | `field` |
|---|---|---|
| `saggi` | polygons of the trenches (shapefile, GeoPackage or GeoJSON) | the name of the trench (`SAS 1`) |
| `us` | polygons of the US | the number of the US, as in the Schede US (`1043`, `-1045`) |
| `punti` | points (elevations, finds) | the number of their US |
| `altro` | any other vector layer | - |
| `raster` | GeoPackage with tiles, GeoTIFF (better Cloud Optimized), or JPG/PNG with its world file | - |

A GeoPackage with more than one layer needs `layer:` (the name of the layer, as in QGIS); `lynx gis` lists them
if it is missing. A GeoPackage carries its own reference system, which wins over `crs:`.
`prefix:` is put before the value of `field` (a field `SAS` = `1` with `prefix: "SAS "` gives `SAS 1`, as in the
Schede US); `visible: false` keeps a layer off until it is switched on in the WebGIS. On a raster,
`transparent_white: 240` hides the pixels whose red, green and blue are all 240 or more: the white background
of a drone mosaic or of a scanned drawing (lower it for a drawing, e.g. 205, to hide the grey of the paper too).

`crs:` is the reference system of the files (default `EPSG:3004`, Monte Mario / Italy zone 2; known: 3003, 3004,
32632, 32633, 25833, 6708, 7792, 4326; any other with `proj4:`). The coordinates are kept as they are, the WebGIS
reprojects them. The shapefile and GeoPackage readers are built in: no GIS library is needed. The output is
`<output_dir>/gis/<site>/` (`layers.json` and the files); `lynx pubblica` prints the `rsync` command that copies it
to `server: gis:` (`runtime-data/assets/gis/`), where the WebGIS reads it. A US of the shapefile without a record
in ResearchSpace is drawn, but not linked; a US without geometry stays in the list of the WebGIS.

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
uv run lynx gis                          # shapefiles, GeoPackages, orthophotos -> layers of the WebGIS (after.gis)
uv run lynx gis --mostra scavo.gpkg      # layers, reference system and fields of a GIS file
uv run lynx gis --mostra <folder>        # every GIS file of a folder, rasters too, with what to do for the WebGIS
uv run lynx --config other.yaml stato    # another project file
uv run lynx --help                       # all commands
```

Individual stages are available through `lynx export`, `lynx persons reconcile`, `lynx persons merge`, `lynx persons enrich`, `lynx map`, `lynx places` and `lynx us-workbook`; use `--help` after a stage for its options.

For the methodology and full transformation process, see the [wiki](https://github.com/matteoLorenzini/source-data-transformer/wiki) and the [Italian tutorial](docs/tutorial.md).
