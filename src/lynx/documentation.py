"""``lynx documentation``: the excavation documentation folder -> web images, documents and RDF for ResearchSpace.

    lynx documentation ~/Scavo/Documentazione_SDMZ_2026 ["~/Scavo/Documentazione_SDMZ_2026 (1)" ...]

Every file of the folders is classified by its path:

- the US of a photograph come from its folder ("Foto UUSS/1041/DSC_0003.JPG", "1081-1082",
  "Intonaci_1041_1043_1044") or from its name ("Immagini_diario/3008_25_09_2026_1.jpg", "US_3008_1.heif",
  "3008_validazione.JPG"); "Materiali/RPT/<n>/" are the finds RPT <n>, linked to the US whose
  "Riferimenti materiali" lists them (US CSV files, --us-csv);
- the records "Scheda_US_<US>" / "Scheda_USM_<US>" go to their US; diaries, US lists, matrix, reports and
  the photographs of no US go to the excavation site (--site);
- the trench is the folder "SAS <n>"; the date of a diary photograph is in its name (dd_mm_yyyy).

Folders given more than once (copies such as "Documentazione_SDMZ_2026 (1)") are merged: a file with the
same path inside them is taken once. RAW files (.NEF ...), .hmcx and .xlsx are skipped; a .docx is skipped
when a PDF of the same name exists.

Output: <output_dir>/documentation/<date_time>/ (and documentation/latest):

- immagini/    reduced JPEG copies (--max-size, long side) with unique flat names, for digilib; made with
               vipsthumbnail, ImageMagick or Pillow, as images_to_rdf.py (HEIC: vips-heif or libheif);
- documenti/   copies of the PDF/DOCX documents, to serve from ResearchSpace (runtime-data/images/documenti);
- documentazione.rdf  E36_Visual_Item and rs:EX_Digital_Image (P138_represents, pico:preview -> rs:EX_File as
               the artwork images, L60i/L11 to the file for the thumbnails; the photograph of the US, else
               of the diary, is the rs:PX_has_main_representation of the US)
               and E31_Document (P70_documents, rs:PX_has_file_name), in the graph <GRAPH>;
- manifest.csv every file with what it became; report.md what was skipped or not linked.

--list <file> reads a listing ("path<TAB>size" per line, paths starting with the folder name) instead of
the folders: manifest, RDF and report only, nothing copied. Useful to check the classification.
"""

from __future__ import annotations

import argparse
import csv
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

LYNX = "http://www.lynx.com/resource/"
RSRES = "http://www.researchspace.org/resource/"
GRAPH = "http://www.lynx.com/graph/documentation"

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".heic", ".heif"}
DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".doc"}
SKIPPED_EXTENSIONS = {".nef", ".cr2", ".cr3", ".arw", ".dng", ".raw", ".hmcx", ".xlsx", ".xls"}

# documentation types: slug -> label
TYPES = {
    "foto-us": "Fotografia di US",
    "foto-diario": "Fotografia del diario di scavo",
    "foto-materiali": "Fotografia di materiali",
    "foto-reperto": "Fotografia di reperto (RPT)",
    "foto-scavo": "Fotografia di scavo",
    "scheda-us": "Scheda US",
    "scheda-usm": "Scheda USM",
    "diario": "Diario di scavo",
    "elenco-us": "Elenco US",
    "matrix": "Matrix",
    "relazione": "Relazione di scavo",
    "elenco-materiali": "Elenco materiali",
    "documento": "Documento",
}

US = r"-?\d{4}"
US_FOLDER = re.compile(rf"^({US}(?:\s*[-_]\s*{US})*)$")                      # 1041, 1081-1082
NAMED_US_FOLDER = re.compile(rf"^[A-Za-z]+((?:_{US})+)$")                     # Intonaci_1041_1043_1044
DIARY_NAME = re.compile(rf"^({US}(?:-{US})*)_(\d{{1,2}})_(\d{{1,2}})_(\d{{4}})(?:_\d+)?$")
US_NAME = re.compile(rf"^(?:Scheda_(USM?)_|US_?)?({US})(?=[_\s.]|$)", re.IGNORECASE)
TRENCH = re.compile(r"^SAS\s*(\d+)$", re.IGNORECASE)
RPT_FOLDER = re.compile(r"^RPT$", re.IGNORECASE)


@dataclass
class Item:
    path: PurePosixPath            # path inside the documentation folder (without the folder itself)
    source: str = ""               # the real file ("" with --list)
    kind: str = ""                 # image | document | skipped
    type: str = ""                 # key of TYPES
    units: list[str] = field(default_factory=list)
    trench: str = ""
    find: str = ""                 # RPT number
    date: str = ""                 # dd/mm/yyyy
    file: str = ""                 # output file name
    note: str = ""


def units_in(text: str) -> list[str]:
    return re.findall(r"(?<![\d])-?\d{4}(?!\d)", text.replace(" ", ""))


def classify(path: PurePosixPath) -> Item:
    """What a documentation file is, from its path alone."""

    item = Item(path)
    suffix = path.suffix.lower()
    name, folders = path.stem, path.parts[:-1]
    if path.name.startswith(("._", "~$", ".")) or suffix in SKIPPED_EXTENSIONS:
        item.kind, item.note = "skipped", f"{suffix or path.name} non pubblicato"
        return item
    if suffix in IMAGE_EXTENSIONS:
        item.kind = "image"
    elif suffix in DOCUMENT_EXTENSIONS:
        item.kind = "document"
    else:
        item.kind, item.note = "skipped", f"formato {suffix or '?'} non gestito"
        return item

    for index, folder in enumerate(folders):
        if match := TRENCH.match(folder):
            item.trench = f"SAS {match.group(1)}"
        if RPT_FOLDER.match(folder) and index + 1 < len(folders) and folders[index + 1].isdigit():
            item.find = folders[index + 1]
        elif match := US_FOLDER.match(folder):
            item.units = units_in(match.group(1))
        elif match := NAMED_US_FOLDER.match(folder):
            item.units = units_in(match.group(1))

    lower = "/".join(path.parts).lower()
    if item.kind == "image":
        if match := DIARY_NAME.match(name):
            item.units = units_in(match.group(1))
            day, month, year = match.group(2, 3, 4)
            item.date = f"{int(day):02d}/{int(month):02d}/{year}"
        elif not item.units and (match := US_NAME.match(name)):
            item.units = [match.group(2)]
        if not item.date and (match := re.search(r"(?:^|_)(\d{1,2})_(\d{1,2})_(\d{4})(?:_|$)", name)):
            item.date = f"{int(match.group(1)):02d}/{int(match.group(2)):02d}/{match.group(3)}"
        if "immagini_diario" in lower:
            item.type = "foto-diario"
        elif item.find:
            item.type = "foto-reperto"
        elif "materiali" in lower:
            item.type = "foto-materiali"
        elif item.units:
            item.type = "foto-us"
        else:
            item.type = "foto-scavo"
        return item

    match = US_NAME.match(name)
    if name.lower().startswith("scheda_") and match:
        item.units = [match.group(2)]
        item.type = "scheda-usm" if (match.group(1) or "").upper() == "USM" else "scheda-us"
    elif "diario" in name.lower():
        item.type = "diario"
    elif "elenco_us" in name.lower() or "elenco us" in name.lower():
        item.type = "elenco-us"
    elif "matrix" in name.lower():
        item.type = "matrix"
    elif "relazione" in name.lower():
        item.type = "relazione"
    elif "materiali" in lower:
        item.type = "elenco-materiali"
    else:
        item.type = "documento"
    if not item.trench and (match := re.search(r"SAS\s*(\d+)", name, re.IGNORECASE)):
        item.trench = f"SAS {match.group(1)}"
    return item


def slug(text: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9-]+", "_", text)).strip("_")


def output_name(item: Item, used: set[str]) -> str:
    stem = slug("_".join(item.path.with_suffix("").parts))
    suffix = ".jpg" if item.kind == "image" else item.path.suffix.lower()
    name, n = stem + suffix, 2
    while name.lower() in used:
        name, n = f"{stem}_{n}{suffix}", n + 1
    used.add(name.lower())
    return name


def finds_of(csv_files: list[Path]) -> dict[str, list[str]]:
    """RPT number -> US, from the column "Riferimenti materiali" of the US CSV files."""

    finds: dict[str, list[str]] = {}
    for path in csv_files:
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                us = (row.get("US_ID") or "").strip()
                for number in re.findall(r"RPT\s*(\d+)", row.get("Riferimenti materiali") or "", re.IGNORECASE):
                    if us and us not in finds.setdefault(number, []):
                        finds[number].append(us)
    return finds


def collect(entries: list[tuple[PurePosixPath, str]], finds: dict[str, list[str]]) -> list[Item]:
    """Classify the files (path inside the folder, real file); merge the copies; link the finds."""

    items, seen = [], set()
    for path, source in entries:
        key = str(path).casefold()
        if key in seen:
            continue
        seen.add(key)
        item = classify(path)
        item.source = source
        if item.find and not item.units:
            item.units = list(finds.get(item.find, []))
        items.append(item)
    pdfs = {i.path.stem.casefold() for i in items if i.kind == "document" and i.path.suffix.lower() == ".pdf"}
    for item in items:
        if item.kind == "document" and item.path.suffix.lower() != ".pdf" and item.path.stem.casefold() in pdfs:
            item.kind, item.note = "skipped", "esiste il PDF"
    used: set[str] = set()
    for item in items:
        if item.kind in ("image", "document"):
            item.file = output_name(item, used)
    return items


def label(item: Item) -> str:
    parts = [TYPES[item.type]]
    if item.find:
        parts.append(f"RPT {item.find}")
    if item.units:
        parts.append("US " + ", ".join(item.units))
    elif item.trench:
        parts.append(item.trench)
    if item.date:
        parts.append(item.date)
    return " – ".join(parts) + f" ({item.path.name})"


def to_graph(items: list[Item], site: str):
    from rdflib import Graph, Literal, Namespace, URIRef
    from rdflib.namespace import RDF, RDFS

    crm = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
    rs = Namespace("http://www.researchspace.org/ontology/")
    pico = Namespace("http://data.cochrane.org/ontologies/pico/")
    crmdig = Namespace("http://www.ics.forth.gr/isl/CRMdig/")
    g = Graph()
    for prefix, ns in (("lynx", LYNX), ("crm", crm), ("rs", rs), ("pico", pico), ("rsres", RSRES), ("crmdig", crmdig)):
        g.bind(prefix, ns)
    site_iri = URIRef(site if site.startswith("http") else LYNX + site)

    for key, text in TYPES.items():
        term = URIRef(f"{LYNX}vocabulary/documentation-type/{key}")
        g.add((term, RDF.type, crm.E55_Type))
        g.add((term, RDFS.label, Literal(text, lang="it")))

    order = {"foto-us": 0, "foto-diario": 1}
    main: dict[URIRef, tuple] = {}                              # the image shown as thumbnail of a US or site
    for item in items:
        if item.kind not in ("image", "document"):
            continue
        targets = [URIRef(f"{LYNX}stratigraphic-unit/{us}") for us in item.units] or [site_iri]
        kind = "image" if item.kind == "image" else "document"
        node = URIRef(f"{LYNX}documentation/{kind}/{Path(item.file).stem}")
        g.add((node, RDFS.label, Literal(label(item), lang="it")))
        g.add((node, crm.P2_has_type, URIRef(f"{LYNX}vocabulary/documentation-type/{item.type}")))
        if item.kind == "image":
            g.add((node, RDF.type, crm.E36_Visual_Item))
            file = URIRef(f"{RSRES}EX_File/{item.file}")
            g.add((node, pico.preview, file))
            g.add((file, RDF.type, rs.EX_File))
            g.add((file, rs.PX_has_file_name, Literal(item.file)))
            # as ResearchSpace images, so thumbnails (knowledge maps, cards) and the image library find them
            g.add((node, RDF.type, rs.EX_Digital_Image))
            digitisation = URIRef(f"{node}/digitisation")
            g.add((node, crmdig.L60i_is_documented_by, digitisation))
            g.add((digitisation, RDF.type, crmdig.D2_Digitization_Process))
            g.add((digitisation, crmdig.L11_had_output, file))
            for target in targets:
                g.add((node, crm.P138_represents, target))
                g.add((target, crm.P138i_has_representation, node))
                key = (order.get(item.type, 2), item.file)
                if target not in main or key < main[target][0]:
                    main[target] = (key, node)
        else:
            g.add((node, RDF.type, crm.E31_Document))
            g.add((node, rs.PX_has_file_name, Literal(item.file)))
            for target in targets:
                g.add((node, crm.P70_documents, target))
                g.add((target, crm.P70i_is_documented_in, node))
    for target, (_, node) in main.items():
        g.add((target, rs.PX_has_main_representation, node))
    return g


def resizers() -> list[str]:
    """Tools to reduce the images, in the order they are tried (as images_to_rdf.py)."""

    tools = [t for t in ("vipsthumbnail", "magick", "convert") if shutil.which(t)]
    try:
        import PIL  # noqa: F401

        tools.append("pillow")
    except ImportError:
        pass
    return tools


def resize_with(tool: str, source: Path, target: Path, max_size: int) -> None:
    if tool == "pillow":
        from PIL import Image, ImageOps

        Image.MAX_IMAGE_PIXELS = None                       # our photographs, trusted files
        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
        except ImportError:
            pass
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((max_size, max_size))
            image.convert("RGB").save(target, "JPEG", quality=85)
        return
    if tool == "vipsthumbnail":
        command = ["vipsthumbnail", str(source), "--size", f"{max_size}x{max_size}>", "-o", f"{target}[Q=85,strip]"]
    else:
        command = [tool, f"{source}[0]", "-auto-orient", "-resize", f"{max_size}x{max_size}>",
                   "-quality", "85", "-strip", str(target)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0 or not target.is_file():
        raise RuntimeError((result.stderr or result.stdout).strip().splitlines()[-1:] or "errore")


def reduce_image(source: Path, target: Path, max_size: int, tools: list[str]) -> str:
    """Reduced JPEG copy; '' or why it was not made."""

    errors = []
    for tool in tools:
        try:
            resize_with(tool, source, target, max_size)
            return ""
        except Exception as exc:                            # try the next tool
            target.unlink(missing_ok=True)
            errors.append(f"{tool}: {exc}")
    return "immagine non convertita (" + "; ".join(errors) + ")"


def base_name(name: str) -> str:
    """Name of a folder without the " (1)" of its copies."""

    return re.sub(r"\s*\(\d+\)$", "", name).casefold()


def inside(path: PurePosixPath, roots: set[str]) -> PurePosixPath:
    """Path inside the documentation: without the folder, also when a copy holds the folder again."""

    parts = list(path.parts)
    while len(parts) > 1 and base_name(parts[0]) in roots:
        parts.pop(0)
    return PurePosixPath(*parts)


def scan(folders: list[Path]) -> list[tuple[PurePosixPath, str]]:
    roots = {base_name(f.name) for f in folders}
    entries = []
    for folder in folders:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            relative = PurePosixPath(folder.name, *path.relative_to(folder).parts)
            entries.append((inside(relative, roots), str(path)))
    return entries


def read_listing(listing: Path) -> list[tuple[PurePosixPath, str]]:
    paths = [PurePosixPath(line.split("\t")[0].strip())
             for line in listing.read_text(encoding="utf-8").splitlines() if "/" in line]
    roots = {base_name(p.parts[0]) for p in paths}
    return [(inside(p, roots), "") for p in paths]


def write_manifest(items: list[Item], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["percorso", "esito", "tipo", "saggio", "US", "RPT", "data", "file", "nota"])
        for i in items:
            writer.writerow([str(i.path), i.kind, TYPES.get(i.type, ""), i.trench, " ".join(i.units), i.find,
                             i.date, i.file, i.note])


def report(items: list[Item], name: str) -> str:
    from collections import Counter

    published = [i for i in items if i.kind in ("image", "document")]
    lines = [f"# Documentazione di scavo ({name})", "",
             f"- file pubblicati: {len(published)} "
             f"({sum(i.kind == 'image' for i in published)} immagini, "
             f"{sum(i.kind == 'document' for i in published)} documenti)",
             f"- US collegate: {len({u for i in published for u in i.units})}",
             f"- non pubblicati: {sum(i.kind == 'skipped' for i in items)}", "", "## Per tipo", ""]
    for key, count in Counter(i.type for i in published).most_common():
        lines.append(f"- {TYPES[key]}: {count}")
    unlinked = [i for i in published if not i.units and i.type in ("foto-reperto", "foto-materiali", "foto-us")]
    if unlinked:
        lines += ["", "## Collegati al sito, senza US", ""]
        lines += [f"- {i.path}" + (f" (RPT {i.find})" if i.find else "") for i in unlinked]
    notes = [i for i in items if i.note.startswith("immagine")]
    if notes:
        lines += ["", "## Problemi", ""] + [f"- {i.path}: {i.note}" for i in notes]
    lines += ["", "## Non pubblicati", ""]
    for reason, count in Counter(i.note for i in items if i.kind == "skipped").most_common():
        lines.append(f"- {reason}: {count}")
    return "\n".join(lines) + "\n"


def run(project, folders: list[Path], listing: Path | None, site: str, us_csv: str, max_size: int,
        fmt: str = "xml") -> int:
    import glob

    if listing:
        entries = read_listing(listing)
    else:
        missing = [f for f in folders if not f.is_dir()]
        if missing:
            print("Cartella non trovata: " + ", ".join(map(str, missing)))
            return 2
        entries = scan(folders)
    if not entries:
        print("Nessun file trovato.")
        return 2
    csv_files = [Path(p) for p in sorted(glob.glob(project.expand(us_csv)))] if us_csv else []
    items = collect(entries, finds_of(csv_files))

    out = project.output_dir / "documentation" / datetime.now().strftime("%Y%m%d_%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    if not listing:
        tools = resizers()
        if not tools:
            print("Serve uno strumento per ridurre le immagini: sudo dnf install vips-tools vips-heif "
                  "(oppure ImageMagick, o uv add pillow pillow-heif)")
            return 2
        (out / "immagini").mkdir()
        (out / "documenti").mkdir()
        for n, item in enumerate(items, 1):
            if item.kind == "image":
                problem = reduce_image(Path(item.source), out / "immagini" / item.file, max_size, tools)
                if problem:
                    item.kind, item.note, item.file = "skipped", problem, ""
            elif item.kind == "document":
                shutil.copy2(item.source, out / "documenti" / item.file)
            if n % 100 == 0:
                print(f"   {n}/{len(items)} file")

    suffix = {"xml": "rdf", "turtle": "ttl", "nt": "nt"}[fmt]
    to_graph(items, site).serialize(destination=str(out / f"documentazione.{suffix}"), format=fmt)
    write_manifest(items, out / "manifest.csv")
    (out / "report.md").write_text(report(items, out.name), encoding="utf-8")
    latest = out.parent / "latest"
    if latest.is_symlink() or latest.exists():
        latest.unlink()
    try:
        latest.symlink_to(out.name, target_is_directory=True)
    except OSError:
        latest.with_suffix(".txt").write_text(out.name + "\n", encoding="utf-8")

    images = sum(i.kind == "image" for i in items)
    documents = sum(i.kind == "document" for i in items)
    print(f"{images} immagini, {documents} documenti, "
          f"{len({u for i in items for u in i.units if i.kind != 'skipped'})} US collegate, "
          f"{sum(i.kind == 'skipped' for i in items)} file non pubblicati (report.md)")
    print(f"\n{out}\nLoad documentazione.{suffix} into ResearchSpace in the graph {GRAPH} "
          f"(DROP SILENT GRAPH <{GRAPH}> first).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx documentation", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folders", nargs="*", type=Path,
                        help="Documentation folders (copies of the same folder are merged).")
    parser.add_argument("--list", type=Path, dest="listing",
                        help="Listing of the files (path<TAB>size) instead of the folders: nothing is copied.")
    parser.add_argument("--site", default="site/2",
                        help="Site of the documents of no US (default site/2, Villa di Domiziano).")
    parser.add_argument("--us-csv", default="${lynx_dataset}/raw_data/Sabaudia_Project/csv/US/US_data_*.csv",
                        help="US CSV files, for RPT -> US (column 'Riferimenti materiali').")
    parser.add_argument("--max-size", type=int, default=2000, help="Long side of the web images (default 2000 px).")
    parser.add_argument("--format", choices=["xml", "turtle", "nt"], default="xml",
                        help="RDF format of the output (default xml: documentazione.rdf).")
    return parser


def main(argv: list[str] | None = None) -> int:
    from lynx.pipeline.project import load_project

    args = build_parser().parse_args(argv)
    if not args.folders and not args.listing:
        build_parser().error("give the documentation folders (or --list)")
    return run(load_project(), [f.expanduser() for f in args.folders], args.listing, args.site, args.us_csv,
               args.max_size, args.format)
