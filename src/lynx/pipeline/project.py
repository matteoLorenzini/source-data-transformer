"""Project and dataset configuration for ``lynx`` (config/lynx.yaml and config/datasets/*.yaml).

``config/lynx.yaml`` holds what every dataset shares::

    paths:                         # named folders, usable as ${name} in every value
      lynx_dataset: ../../lynx_dataset
      entity_extraction: ../../entity-extraction
    output_dir: output_data        # results: <output_dir>/<dataset>/<date_time>/ and <dataset>/latest
    registries: ${lynx_dataset}/registries   # person ids, authority ids, reconciliation files
    geonames: ~/.cache/geonames/allCountries.txt
    wikidata_contact: ""           # contact sent to Wikidata in the User-Agent
    datasets: [person, artifacts, stratigraphic_unit, places, artwork]   # order of `lynx run --all`
    datasets_dir: config/datasets  # optional alternative directory for dataset files

``config/datasets/<name>.yaml`` describes one dataset (see config/datasets/person.yaml).

Relative paths are relative to the repository root; ``~`` is the home directory; ``${name}``
is a path from ``paths``, ``${output_dir}`` or ``${registries}``. Unknown keys are errors, so a typo
does not silently disable a step.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lynx.paths import CONFIG_DIR, MAPPINGS_DIR, ROOT

PROJECT_FILE = CONFIG_DIR / "lynx.yaml"
LOCAL_PROJECT_FILE = CONFIG_DIR / "local" / "lynx.yaml"     # your own copy (git-ignored): used when present


def default_project_file() -> Path:
    """config/local/lynx.yaml if you made one, else config/lynx.yaml."""

    return LOCAL_PROJECT_FILE if LOCAL_PROJECT_FILE.is_file() else PROJECT_FILE
DATASETS_DIR = CONFIG_DIR / "datasets"
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

# Registry files kept with the data (they decide URIs and links), by role.
REGISTRY_FILES = {
    "person_ids": "person_ids.yaml",
    "person_authorities": "person_authorities.yaml",
    "person_reconciliation": "person_reconciliation.yaml",
    "place_reconciliation": "place_reconciliation.yaml",
    "place_ids": "place_ids.yaml",
    "archival_ids": "archival_ids.yaml",
    "authorities": "authorities.yaml",
}
FORMATS = {"xml": "rdf", "turtle": "ttl", "trig": "trig", "nt": "nt", "nquads": "nq"}
MAPPING_INPUTS = {"main", "relations", "entities", "timeline", "persons"}


class ConfigError(ValueError):
    pass


def load_yaml(path: Path) -> dict[str, Any]:
    import yaml

    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise ConfigError(f"Configuration file not found: {path}") from exc
    except yaml.YAMLError as exc:
        hint = ""
        if "${" in path.read_text(encoding="utf-8"):
            hint = ("\nHint: inside [ ] or { } a value with ${...} must be quoted: [\"${lynx_dataset}/a.csv\"], "
                    "or write the list one item per line ( - ${lynx_dataset}/a.csv ).")
        raise ConfigError(f"Invalid YAML in {path}: {exc}{hint}") from exc
    if not isinstance(document, dict):
        raise ConfigError(f"{path} must be a YAML mapping.")
    return document


def check_keys(where: str, document: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(document) - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown key(s) {', '.join(unknown)}; allowed: {', '.join(sorted(allowed))}")


@dataclass
class Project:
    file: Path
    variables: dict[str, str]
    output_dir: Path
    registries: Path
    geonames: Path | None
    wikidata_contact: str
    datasets: list[str]
    datasets_dir: Path = DATASETS_DIR
    reconcile: dict[str, Any] = field(default_factory=dict)   # lynx reconcile settings (lynx.reconcile.main)
    server: dict[str, str] = field(default_factory=dict)      # lynx pubblica: where images, documents and GIS layers go

    def expand(self, value: str) -> str:
        def replace(match: re.Match) -> str:
            name = match.group(1)
            if name not in self.variables:
                raise ConfigError(f"Unknown variable ${{{name}}} in {value!r}; known: {', '.join(sorted(self.variables))}")
            return self.variables[name]

        return VARIABLE.sub(replace, value)

    def path(self, value: str | None) -> Path | None:
        """A configured path: variables, ~, relative to the repository root. URLs are kept as they are."""

        if value is None or str(value).strip() == "":
            return None
        return resolve_path(self.expand(str(value)))

    def source(self, value: str) -> str:
        """A source spec: a path (made absolute) or a URL, with an optional ::Sheet suffix."""

        text = self.expand(str(value))
        location, separator, sheet = text.partition("::")
        if is_url(location):
            return text
        return str(resolve_path(location)) + (separator + sheet if separator else "")

    def registry(self, role: str) -> Path:
        return self.registries / REGISTRY_FILES[role]

    def dataset_file(self, name: str) -> Path:
        candidate = Path(name)
        if candidate.suffix in {".yaml", ".yml"} and candidate.is_file():
            return candidate.resolve()
        path = self.datasets_dir / f"{name}.yaml"
        if not path.is_file():
            known = ", ".join(sorted(p.stem for p in self.datasets_dir.glob("*.yaml")))
            raise ConfigError(f"Unknown dataset {name!r}; known: {known}")
        return path


def is_url(value: str) -> bool:
    return value.startswith(("http://", "https://"))


def resolve_path(value: str) -> Path:
    """Absolute, normalized path (``..`` removed, symlinks and glob characters kept)."""

    path = Path(value).expanduser()
    if not path.is_absolute():
        path = ROOT / path
    return Path(os.path.normpath(path))


def load_project(file: Path | None = None, output_dir: str | None = None) -> Project:
    file = file or default_project_file()
    document = load_yaml(file)
    check_keys(str(file), document, {"paths", "output_dir", "registries", "geonames", "wikidata_contact",
                                     "datasets", "datasets_dir", "reconcile", "server"})
    variables: dict[str, str] = {}
    project = Project(file, variables, ROOT, ROOT, None, "", [])
    for name, value in (document.get("paths") or {}).items():
        variables[name] = str(project.path(str(value)))
    output = output_dir or document.get("output_dir") or "output_data"
    project.output_dir = project.path(output)
    variables["output_dir"] = str(project.output_dir)
    project.registries = project.path(document.get("registries") or "config")
    variables["registries"] = str(project.registries)
    project.geonames = project.path(document.get("geonames"))
    project.wikidata_contact = str(document.get("wikidata_contact") or "")
    project.datasets = [str(name) for name in document.get("datasets") or []]
    server = document.get("server") or {}
    if not isinstance(server, dict):
        raise ConfigError(f"{file}: server must be a mapping (ssh, images, documents)")
    check_keys(f"{file} server", server, {"ssh", "images", "documents", "gis"})
    project.server = {k: str(v) for k, v in server.items() if v}
    reconcile = document.get("reconcile") or {}
    if not isinstance(reconcile, dict):
        raise ConfigError(f"{file}: reconcile must be a mapping")
    project.reconcile = reconcile
    if "datasets_dir" in document:
        datasets_dir = project.path(document["datasets_dir"])
        if datasets_dir is None or not datasets_dir.is_dir():
            raise ConfigError(f"{file}: dataset directory not found: {datasets_dir}")
        project.datasets_dir = datasets_dir
    return project


# --- datasets -------------------------------------------------------------------------------------

@dataclass
class Entities:
    fields: list[str]
    json: str                      # path pattern with {dir} / {stem} of the source
    timeline: str
    place_uris: Path | None = None # place_uris.yaml of a places run: URIs of the timeline places


@dataclass
class DatasetFile:
    """A file written by the export (stage 1) of another dataset, e.g. the artwork authors."""

    dataset: str
    file: str


@dataclass
class Persons:
    lists: list[Path | DatasetFile]
    enrich: list[str]
    languages: list[str]


@dataclass
class PersonLinks:
    """Elements of this dataset that name persons of the person dataset (person_uris.yaml)."""

    file: Path                     # person_uris.yaml of a person run (globs allowed)
    elements: list[str]            # element names, e.g. Autore


@dataclass
class Images:
    """Image files of the records, found by name in a folder (lynx.ingest.images)."""

    folder: Path
    key: str                       # element of a record whose value starts the file names (N._inv)
    element: str                   # element added to the record for each file (Immagine)
    record: str = "row"


@dataclass
class PlaceNames:
    """Place names in a field of other records: of the export of a dataset (its main XML, or
    ``file`` written by its stylesheet) or of a file (globs allowed, e.g. the latest person run)."""

    elements: list[str]
    dataset: str | None = None
    file: str | None = None
    path: Path | None = None
    lang: str = "en"
    optional: bool = False


@dataclass
class Places:
    mapping: str
    places_xml: Path | None        # default: the places of the timeline of the dataset `texts`
    texts: str                     # dataset whose entity timeline names the places
    names: list[PlaceNames] = field(default_factory=list)


@dataclass
class RecordIdsConfig:
    """Stable numeric ids of the records (lynx.ingest.record_ids), kept in a registry."""

    registry: str                  # role in REGISTRY_FILES (archival_ids)
    records: list                  # lynx.ingest.record_ids.RecordSpec


@dataclass
class Documentation:
    """Excavation documentation of a dataset (lynx.documentation), run by `lynx aggiorna`."""

    folders: list[Path]
    site: str = "site/2"
    max_size: int = 2000


def load_gis(project, where: str, section):
    """after.gis of a dataset (see lynx.gis)."""

    if not section:
        return None
    from lynx.gis import KINDS, Gis, Layer

    if not isinstance(section, dict):
        raise ConfigError(f"{where}: after.gis must be a mapping (site, crs, layers)")
    check_keys(f"{where} after.gis", section, {"site", "crs", "proj4", "layers"})
    layers = []
    for i, item in enumerate(section.get("layers") or []):
        if not isinstance(item, dict):
            raise ConfigError(f"{where}: after.gis.layers[{i}] must be a mapping (name, file, kind, field)")
        check_keys(f"{where} after.gis.layers[{i}]", item, {"name", "file", "layer", "kind", "field", "prefix", "visible", "transparent_white"})
        if not item.get("file"):
            raise ConfigError(f"{where}: after.gis.layers[{i}] needs file")
        kind = str(item.get("kind") or "altro")
        if kind not in KINDS:
            raise ConfigError(f"{where}: after.gis.layers[{i}].kind must be one of {', '.join(KINDS)}")
        file = project.path(item["file"])
        white = item.get("transparent_white")
        if white is not None and (isinstance(white, bool) or not isinstance(white, int) or not 0 <= white <= 255):
            raise ConfigError(f"{where}: after.gis.layers[{i}].transparent_white must be a number from 0 to 255")
        layers.append(Layer(name=str(item.get("name") or file.stem), file=file, kind=kind,
                            field=str(item["field"]) if item.get("field") else None,
                            visible=bool(item.get("visible", True)),
                            layer=str(item["layer"]) if item.get("layer") else None,
                            prefix=str(item.get("prefix") or ""), transparent_white=white))
    return Gis(site=str(section.get("site") or "site/2"), crs=str(section.get("crs") or "EPSG:3004"),
               proj4=str(section["proj4"]) if section.get("proj4") else None, layers=layers)


@dataclass
class After:
    """Steps that `lynx aggiorna` runs after the RDF of a dataset."""

    matrix: bool = False
    documentation: Documentation | None = None
    gis: "object | None" = None             # lynx.gis.Gis: layers of the WebGIS (lynx gis)


@dataclass
class Dataset:
    name: str
    file: Path
    sources: list[str]
    xml_sources: list[str]
    stylesheet: Path | None
    sheet: str
    entities: Entities | None
    persons: Persons | None
    mappings: list[tuple[str, str]]          # (mapping file in mappings/, input)
    places: Places | None
    person_links: PersonLinks | None
    dates: list[str]                         # elements whose dating text gets begin / end
    images: Images | None
    format: str
    publish: Path | None
    description: str = ""
    combine: bool = False                    # one XML (and one RDF file per mapping) for all sources
    workbook: Path | None = None             # Excel of the Schede US -> the CSV of `sources` (lynx aggiorna)
    after: "After | None" = None             # steps after the RDF in `lynx aggiorna` (matrix, documentation)
    record_ids: RecordIdsConfig | None = None  # stable ids of the records (ids:)
    notes: list[str] = field(default_factory=list)


DATASET_KEYS = {"description", "sources", "xml_sources", "stylesheet", "sheet", "entities", "persons",
                "mappings", "places", "person_links", "dates", "images", "format", "publish", "combine", "ids",
                "workbook", "after"}


def load_dataset(project: Project, name: str) -> Dataset:
    file = project.dataset_file(name)
    document = load_yaml(file)
    where = f"{file.name}"
    check_keys(where, document, DATASET_KEYS)

    def as_list(key: str) -> list[Any]:
        value = document.get(key) or []
        if not isinstance(value, list):
            raise ConfigError(f"{where}: {key} must be a list.")
        return value

    entities = None
    if document.get("entities"):
        section = document["entities"]
        check_keys(f"{where} entities", section, {"fields", "json", "timeline", "place_uris"})
        entities = Entities([str(f) for f in section.get("fields") or []],
                            project.expand(str(section.get("json") or "")), project.expand(str(section.get("timeline") or "")),
                            project.path(section.get("place_uris")))
    persons = None
    if document.get("persons"):
        section = document["persons"]
        check_keys(f"{where} persons", section, {"lists", "enrich", "languages"})
        enrich = [str(s) for s in section.get("enrich") or []]
        unknown = set(enrich) - {"gnd", "wikidata"}
        if unknown:
            raise ConfigError(f"{where}: persons.enrich accepts gnd and wikidata, not {', '.join(sorted(unknown))}")
        lists: list[Path | DatasetFile] = []
        for entry in section.get("lists") or []:
            if isinstance(entry, dict):
                check_keys(f"{where} persons.lists", entry, {"dataset", "file"})
                if not entry.get("dataset") or not entry.get("file"):
                    raise ConfigError(f"{where}: a persons.lists entry needs both dataset and file")
                lists.append(DatasetFile(str(entry["dataset"]), str(entry["file"])))
            else:
                lists.append(project.path(entry))
        persons = Persons(lists, enrich, [str(l) for l in section.get("languages") or ["it", "en", "de"]])
    mappings: list[tuple[str, str]] = []
    raw_mappings = document.get("mappings") or {}
    if not isinstance(raw_mappings, dict):
        raise ConfigError(f"{where}: mappings must be a mapping of <file in mappings/>: <input>.")
    for mapping, source in raw_mappings.items():
        mapping_path = MAPPINGS_DIR / str(mapping)
        if not mapping_path.is_file():
            raise ConfigError(f"{where}: mapping not found: mappings/{mapping}")
        if str(source) not in MAPPING_INPUTS:
            raise ConfigError(f"{where}: input of {mapping} must be one of {', '.join(sorted(MAPPING_INPUTS))}")
        mappings.append((str(mapping), str(source)))
    places = None
    if document.get("places"):
        section = document["places"]
        check_keys(f"{where} places", section, {"mapping", "places_xml", "texts", "names"})
        names = []
        for entry in section.get("names") or []:
            check_keys(f"{where} places.names", entry, {"dataset", "file", "path", "elements", "lang", "optional"})
            elements = [str(e) for e in entry.get("elements") or []]
            if not elements or not (entry.get("dataset") or entry.get("path")):
                raise ConfigError(f"{where}: a places.names entry needs elements and dataset or path")
            lang = str(entry.get("lang") or "en")
            if lang not in {"en", "it"}:
                raise ConfigError(f"{where}: places.names lang must be en or it, not {lang!r}")
            names.append(PlaceNames(elements, str(entry["dataset"]) if entry.get("dataset") else None,
                                    str(entry["file"]) if entry.get("file") else None,
                                    project.path(entry.get("path")), lang, bool(entry.get("optional"))))
        places = Places(str(section.get("mapping") or "e53.yaml"), project.path(section.get("places_xml")),
                        str(section.get("texts") or "person"), names)
    person_links = None
    if document.get("person_links"):
        section = document["person_links"]
        check_keys(f"{where} person_links", section, {"file", "elements"})
        elements = [str(e) for e in section.get("elements") or []]
        if not section.get("file") or not elements:
            raise ConfigError(f"{where}: person_links needs file and elements")
        person_links = PersonLinks(project.path(section["file"]), elements)
    dates: list[str] = []
    if document.get("dates"):
        section = document["dates"]
        check_keys(f"{where} dates", section, {"elements"})
        dates = [str(e) for e in section.get("elements") or []]
    images = None
    if document.get("images"):
        section = document["images"]
        check_keys(f"{where} images", section, {"folder", "key", "element", "record"})
        if not section.get("folder") or not section.get("key"):
            raise ConfigError(f"{where}: images needs folder and key")
        images = Images(project.path(section["folder"]), str(section["key"]),
                        str(section.get("element") or "Immagine"), str(section.get("record") or "row"))
    record_ids = None
    if document.get("ids"):
        from lynx.ingest.record_ids import RecordSpec

        section = document["ids"]
        check_keys(f"{where} ids", section, {"registry", "records"})
        role = str(section.get("registry") or "")
        if role not in REGISTRY_FILES:
            raise ConfigError(f"{where}: ids.registry must be one of {', '.join(REGISTRY_FILES)}")
        specs = []
        for item in section.get("records") or []:
            check_keys(f"{where} ids.records", item, {"kind", "record", "key", "parent", "element"})
            if not all(item.get(k) for k in ("kind", "record", "key")):
                raise ConfigError(f"{where}: each ids record needs kind, record and key")
            specs.append(RecordSpec(str(item["kind"]), str(item["record"]), str(item["key"]),
                                    str(item["parent"]) if item.get("parent") else None,
                                    str(item.get("element") or "ID")))
        if not specs:
            raise ConfigError(f"{where}: ids needs records")
        record_ids = RecordIdsConfig(role, specs)
    after = None
    if document.get("after"):
        section = document["after"]
        if not isinstance(section, dict):
            raise ConfigError(f"{where}: after must be a mapping (matrix, documentation, gis)")
        check_keys(f"{where} after", section, {"matrix", "documentation", "gis"})
        documentation = None
        if section.get("documentation"):
            doc = section["documentation"]
            check_keys(f"{where} after.documentation", doc, {"folders", "site", "max_size"})
            documentation = Documentation(
                folders=[p for p in (project.path(f) for f in (doc.get("folders") or [])) if p],
                site=str(doc.get("site") or "site/2"), max_size=int(doc.get("max_size") or 2000))
        after = After(matrix=bool(section.get("matrix")), documentation=documentation,
                      gis=load_gis(project, where, section.get("gis")))
    rdf_format = str(document.get("format") or "xml")
    if rdf_format not in FORMATS:
        raise ConfigError(f"{where}: format must be one of {', '.join(FORMATS)}")
    return Dataset(
        name=file.stem, file=file,
        sources=[project.source(s) for s in as_list("sources")],
        xml_sources=[project.source(s) for s in as_list("xml_sources")],
        stylesheet=project.path(document.get("stylesheet")),
        sheet=str(document.get("sheet") or ""),
        entities=entities, persons=persons, mappings=mappings, places=places, person_links=person_links,
        dates=dates, images=images,
        format=rdf_format, publish=project.path(document.get("publish")),
        description=str(document.get("description") or ""),
        combine=bool(document.get("combine")), record_ids=record_ids,
        workbook=project.path(document.get("workbook")), after=after,
    )
