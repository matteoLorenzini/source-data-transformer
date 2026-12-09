#!/usr/bin/env python3
"""
Copie web delle foto dei reperti (E18) o delle opere (E22) e RDF che le collega,
per ResearchSpace + digilib.

Componenti delle unità archivistiche Magnani (E22 di un'unità E78), foto 07.3_TreLune_B8.jpg
(n° d'ordine all'inizio, segnatura in fondo; gli URI con ID vengono da e78_archival_unit.rdf):
  python3 images_to_rdf.py --preset archival --rdf e78_archival_unit.rdf --source ~/Scaricati/magnani \
      --out-images ~/lynx_images/web --out-rdf e78_immagini.rdf

Opere Ansaldi (E22 -P138i-> E36 -pico:preview-> EX_File, come il template), foto in una cartella unica con l'inventario all'inizio del nome
(d29_.jpg, d29_fronte.jpg):
  python3 images_to_rdf.py --preset artwork --rdf e22.rdf --source ~/Scaricati/ansaldi \
      --out-images ~/lynx_images/web --out-rdf e22_immagini.rdf

Gli originali restano su Google Drive (o in una cartella): sulla VPS vanno solo copie JPEG
ridotte, nella cartella immagini di digilib.

Per ogni E18 del file RDF di input (e18.rdf della pipeline):
  1. legge l'identificatore con tipo .../identifier/internal-id (es. SPE_238)
  2. cerca le foto nella cartella <sorgente>/<internal-id>/ (anche nelle sottocartelle;
     le maiuscole del nome della cartella non contano)
  3. per ogni foto nuova o cambiata: scarica l'originale in una cartella temporanea (rclone),
     ne scrive in --out-images una copia JPEG con lato lungo al massimo --max-size,
     nome <internal-id>_<percorso>.jpg (es. SPE_238_DSC_3749.jpg), e cancella l'originale
  4. scrive l'RDF:
        E18 --P70i_is_documented_in--> E31_Document --pico:preview--> EX_File
     con rs:PX_has_file_name = nome della copia (la struttura letta dal template)

Le foto già fatte sono annotate in <out-images>/.copie_web.json (dimensione e data
dell'originale): alle esecuzioni successive si scaricano e ridimensionano solo le nuove o cambiate.

Uso, sulla VPS:
  python3 images_to_rdf.py --rdf e18.rdf --source "gdrive:Percorso/Foto" \\
      --out-images /percorso/digilib/immagini --out-rdf e18_immagini.rdf
  (--source può anche essere una cartella locale)

Serve: Python 3, rclone (se la sorgente è Drive) e uno tra vipsthumbnail (libvips),
ImageMagick o Pillow per ridimensionare; per le foto HEIC (iPhone) il supporto HEIF:
Fedora  sudo dnf install vips-tools vips-heif
Ubuntu  sudo apt install libvips-tools libheif1
Se vips rifiuta degli HEIC ("Security limit exceeded"), lanciare con pillow-heif:
uv run --with pillow --with pillow-heif python images_to_rdf.py ...
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

CRM = "http://www.cidoc-crm.org/cidoc-crm/"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
E18 = CRM + "E18_Physical_Thing"
INTERNAL_ID_TYPE = "http://www.lynx.com/resource/cultural-heritage-object/identifier/internal-id"
EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".heic", ".heif"}
MANIFEST = ".copie_web.json"

A = lambda ns, n: f"{{{ns}}}{n}"


# --- 1. reperti e id interni ----------------------------------------------------------------

def iri_of_tag(tag):
    return tag[1:].replace("}", "", 1) if tag.startswith("{") else tag


PRESETS = {
    # reperti: una cartella per oggetto, chiamata con l'id interno (SPE_233/...)
    "e18": {"cls": E18, "id_type": INTERNAL_ID_TYPE, "match": "folder"},
    # opere Ansaldi: il nome del file comincia con il numero di inventario (d29_fronte.jpg)
    "artwork": {"cls": CRM + "E22_Human-Made_Object",
                "id_type": "http://www.lynx.com/resource/artwork/identifier/inventory-number",
                "match": "prefix", "shape": "representation"},
    # unità archivistiche Magnani: <n° ordine>[.<k>]_<descrizione>_<segnatura>.jpg, es.
    # 07.3_TreLune_B8.jpg -> il componente (E22, archival-component/{ID}) n° 7 dell'unità B/8;
    # senza n° all'inizio (B8_coperta.jpg) -> l'unità (E78, archival-unit/{ID})
    "archival": {"cls": "", "id_type": None, "match": "archival", "shape": "representation"},
}


def read_internal_ids(rdf_path, cls=None, id_type=INTERNAL_ID_TYPE):
    """ritorna {iri_oggetto: id}; legge sia elementi tipizzati sia rdf:Description + rdf:type"""
    cls = cls or E18
    root = ET.parse(rdf_path).getroot()
    types, labels, links = {}, {}, {}
    for node in root.iter():
        iri = node.get(A(RDF, "about"))
        if not iri:
            continue
        if node.tag != A(RDF, "Description"):
            types.setdefault(iri, set()).add(iri_of_tag(node.tag))
        for prop in node:
            target = prop.get(A(RDF, "resource")) or next((c.get(A(RDF, "about")) for c in prop), None)
            if prop.tag == A(RDF, "type") and target:
                types.setdefault(iri, set()).add(target)
            elif prop.tag == A(RDFS, "label") and prop.text:
                labels[iri] = prop.text.strip()
            elif target:
                links.setdefault(iri, []).append((prop.tag, target))
    out = {}
    for iri, kinds in types.items():
        if cls not in kinds:
            continue
        for tag, ident in links.get(iri, []):
            if tag != A(CRM, "P1_is_identified_by"):
                continue
            ident_types = {t for p, t in links.get(ident, []) if p == A(CRM, "P2_has_type")}
            if id_type in ident_types and labels.get(ident):
                out[iri] = labels[ident]
    return out


def archival_key(unit, order=""):
    """B-8 / B/8 / B8 e 07 / 7 -> 'B8|7'; senza n° d'ordine -> 'B8' (l'unità stessa)"""
    unit = re.sub(r"[^0-9A-Za-z]", "", unit).upper()
    order = order.lstrip("0") or ("0" if order else "")
    return f"{unit}|{order}" if order else unit


def read_archival_units(rdf_path):
    """{iri: chiave} delle unità (E78, chiave 'B8') e dei loro componenti (E22, chiave 'B8|7'),
    dagli URI con ID di e78_archival_unit.rdf: la segnatura è l'rdfs:label dell'unità, il n°
    d'ordine l'identificatore di tipo order-number del componente"""
    root = ET.parse(rdf_path).getroot()
    types, labels, links = {}, {}, {}
    for node in root.iter():
        iri = node.get(A(RDF, "about"))
        if not iri:
            continue
        if node.tag != A(RDF, "Description"):
            types.setdefault(iri, set()).add(iri_of_tag(node.tag))
        for prop in node:
            target = prop.get(A(RDF, "resource")) or next((c.get(A(RDF, "about")) for c in prop), None)
            if prop.tag == A(RDF, "type") and target:
                types.setdefault(iri, set()).add(target)
            elif prop.tag == A(RDFS, "label") and prop.text:
                labels[iri] = prop.text.strip()
            elif target:
                links.setdefault(iri, []).append((prop.tag, target))
    order_type = "http://www.lynx.com/resource/archival-unit/identifier/order-number"
    out = {}
    for iri, kinds in types.items():
        if CRM + "E78_Curated_Holding" in kinds and labels.get(iri):
            out[iri] = archival_key(labels[iri])
        elif CRM + "E22_Human-Made_Object" in kinds:
            unit = next((t for p, t in links.get(iri, []) if p == A(CRM, "P46i_forms_part_of")), None)
            order = next((labels.get(t) for p, t in links.get(iri, []) if p == A(CRM, "P1_is_identified_by")
                          and (A(CRM, "P2_has_type"), order_type) in links.get(t, [])), None)
            if unit and order and labels.get(unit):
                out[iri] = archival_key(labels[unit], order)
    return out


def archival_key_of_filename(filename):
    """07.3_TreLune_B8.jpg -> 'B8|7'; B8_coperta.jpg (senza n° all'inizio) -> 'B8'"""
    parts = PurePosixPath(filename).stem.split("_")
    if len(parts) < 2:
        return None
    first = re.match(r"^(\d+)(?:\.\d+)*$", parts[0])
    return archival_key(parts[-1], first.group(1) if first else "")


# --- 2. le foto della sorgente (Drive con rclone, o cartella) ---------------------------------

def is_remote(source):
    return ":" in source and not Path(source).exists()


def list_source(source):
    """[(percorso relativo, dimensione, data)] delle foto della sorgente"""
    if is_remote(source):
        result = subprocess.run(["rclone", "lsjson", "-R", "--files-only", source],
                                capture_output=True, text=True)
        if result.returncode != 0:
            sys.exit(f"rclone lsjson non riuscito su {source}:\n{result.stderr.strip()}")
        entries = [(e["Path"], e.get("Size", 0), e.get("ModTime", "")) for e in json.loads(result.stdout or "[]")]
    else:
        root = Path(source).expanduser()
        if not root.is_dir():
            sys.exit(f"Cartella delle foto non trovata: {root}")
        entries = [(p.relative_to(root).as_posix(), p.stat().st_size, str(int(p.stat().st_mtime)))
                   for p in root.rglob("*") if p.is_file()]
    return sorted((e for e in entries if PurePosixPath(e[0]).suffix.lower() in EXT), key=lambda e: e[0].lower())


def fetch(source, relative, temp_dir):
    """l'originale come file locale (scaricato in temp_dir se la sorgente è Drive)"""
    if not is_remote(source):
        return Path(source).expanduser() / relative, False
    target = Path(temp_dir) / relative.replace("/", "_")
    result = subprocess.run(["rclone", "copyto", f"{source.rstrip('/')}/{relative}", str(target)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"download non riuscito: {relative}: {result.stderr.strip()}")
    return target, True


# --- 3. copie ridotte -----------------------------------------------------------------------

def resizers():
    """gli strumenti disponibili per ridimensionare, nell'ordine in cui provarli"""
    tools = [t for t in ("vipsthumbnail", "magick", "convert") if shutil.which(t)]
    try:
        import PIL  # noqa: F401
        tools.append("pillow")
    except ImportError:
        pass
    if not tools:
        sys.exit("Serve uno strumento per ridimensionare: sudo dnf install vips-tools vips-heif "
                 "(Ubuntu: sudo apt install libvips-tools)")
    return tools


def resize_with(tool, source, target, max_size, quality):
    tmp = target.with_name(target.name + ".tmp.jpg")
    if tool == "vipsthumbnail":
        command = ["vipsthumbnail", str(source), "--size", f"{max_size}x{max_size}>",
                   "-o", f"{tmp}[Q={quality},strip]"]
    elif tool in ("magick", "convert"):
        command = [tool, f"{source}[0]", "-auto-orient", "-resize", f"{max_size}x{max_size}>",
                   "-quality", str(quality), "-strip", str(tmp)]
    else:
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = None                           # foto nostre, file fidati
        try:
            import pillow_heif                                  # HEIC con Pillow, se installato
            pillow_heif.options.DISABLE_SECURITY_LIMITS = True  # alcuni HEIC superano i limiti di libheif
            pillow_heif.register_heif_opener()
        except (ImportError, AttributeError):
            pass
        try:
            with Image.open(source) as image:
                image = ImageOps.exif_transpose(image)
                image.thumbnail((max_size, max_size))
                image.convert("RGB").save(tmp, "JPEG", quality=quality, optimize=True)
        except Exception as error:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"pillow: {error}")
        tmp.replace(target)
        return
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{tool}: {(result.stderr or '').strip().splitlines()[-1:] or ['errore']}")
    tmp.replace(target)


def resize(tools, source, target, max_size, quality):
    """prova gli strumenti in ordine (es. vips senza HEIC -> ImageMagick); ritorna quello riuscito"""
    errors = []
    if source.suffix.lower() in (".heic", ".heif") and "pillow" in tools:
        tools = ["pillow"] + [t for t in tools if t != "pillow"]   # per gli HEIC prima pillow-heif
    for tool in tools:
        try:
            resize_with(tool, source, target, max_size, quality)
            return tool
        except RuntimeError as error:
            errors.append(str(error))
    raise RuntimeError(f"ridimensionamento non riuscito: {source.name}: " + " | ".join(errors))


def web_name(sid, relative_in_folder):
    """SPE_238 + dettagli/DSC 3749.TIF -> SPE_238_dettagli_DSC_3749.jpg"""
    stem = PurePosixPath(relative_in_folder).with_suffix("").as_posix().replace("/", "_")
    return f"{sid}_{stem}".replace(" ", "_") + ".jpg"


# --- 4. RDF ---------------------------------------------------------------------------------

def prefix_name(relative):
    """Ansaldi/d29 fronte.JPG -> Ansaldi_d29_fronte.jpg (il nome contiene già l'inventario)"""
    return PurePosixPath(relative).with_suffix("").as_posix().replace("/", "_").replace(" ", "_") + ".jpg"


def id_of_filename(filename, ids_lower):
    """l'inventario più lungo con cui comincia il nome, seguito da un non-alfanumerico:
    d29_fronte -> d29 (non d2); d290 -> d290"""
    stem = PurePosixPath(filename).stem.lower()
    best = None
    for key in ids_lower:
        if stem.startswith(key) and (len(stem) == len(key) or not stem[len(key)].isalnum()):
            if best is None or len(key) > len(best):
                best = key
    return best


def rdf_document(per_object, cls=None, shape="document"):
    """document (E18): oggetto -P70i-> E31_Document -pico:preview-> EX_File
    representation (opere): oggetto -P138i-> E36_Visual_Item -pico:preview-> EX_File (come il template)"""
    cls = E18 if cls is None else cls          # "" -> rdf:Description (unità e componenti insieme)
    prop, kind, part = (("P138i_has_representation", "E36_Visual_Item", "image") if shape == "representation"
                        else ("P70i_is_documented_in", "E31_Document", "document"))
    ns, _, local = cls.rpartition("/")
    tag = f"crm:{local}" if ns + "/" == CRM else "rdf:Description"
    blocks = []
    for iri, names in per_object:
        refs = "\n".join(
            f'    <crm:{prop} rdf:resource="{escape(iri)}/{part}/{quote(n)}"/>' for n in names)
        blocks.append(f'  <{tag} rdf:about="{escape(iri)}">\n{refs}\n  </{tag}>')
        for name in names:
            blocks.append(f'''  <crm:{kind} rdf:about="{escape(iri)}/{part}/{quote(name)}">
    <rdfs:label>{escape(name)}</rdfs:label>
    <pico:preview>
      <rs:EX_File rdf:about="http://www.researchspace.org/resource/EX_File/{quote(name)}">
        <rs:PX_has_file_name>{escape(name)}</rs:PX_has_file_name>
      </rs:EX_File>
    </pico:preview>
  </crm:{kind}>''')
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF
    xmlns:rdf="{RDF}"
    xmlns:rdfs="{RDFS}"
    xmlns:crm="{CRM}"
    xmlns:pico="http://data.cochrane.org/ontologies/pico/"
    xmlns:rs="http://www.researchspace.org/ontology/">
{chr(10).join(blocks)}
</rdf:RDF>
'''


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preset", choices=sorted(PRESETS), default="e18",
                    help="e18: cartelle SPE_xxx (predefinito); artwork: E22, inventario all'inizio del nome file; "
                         "archival: E78, 07.3_TreLune_B8.jpg (n° d'ordine all'inizio, segnatura alla fine)")
    ap.add_argument("--rdf", required=True, help="RDF degli oggetti, es. e18.rdf o e22.rdf")
    ap.add_argument("--source", required=True,
                    help='originali: remote rclone ("gdrive:Percorso/Foto") o cartella con le cartelle SPE_xxx')
    ap.add_argument("--out-images", required=True, help="cartella immagini di digilib (copie web)")
    ap.add_argument("--out-rdf", default="e18_immagini.rdf")
    ap.add_argument("--max-size", type=int, default=2500, help="lato lungo massimo delle copie, in pixel (2500)")
    ap.add_argument("--quality", type=int, default=85, help="qualità JPEG delle copie (85)")
    ap.add_argument("--jobs", type=int, default=4, help="foto lavorate in parallelo (4)")
    ap.add_argument("--dry-run", action="store_true", help="mostra cosa farebbe, senza scaricare né scrivere")
    args = ap.parse_args()

    preset = PRESETS[args.preset]
    ids = (read_archival_units(args.rdf) if preset["match"] == "archival"
           else read_internal_ids(args.rdf, preset["cls"], preset["id_type"]))
    files = list_source(args.source)
    out_img = Path(args.out_images).expanduser()
    manifest_path = out_img / MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}

    by_sid, unmatched = {}, []
    if preset["match"] == "folder":
        # foto per id interno: la prima cartella del percorso è l'id (SPE_233/...)
        for relative, size, modified in files:
            first, _, rest = relative.partition("/")
            if rest:
                by_sid.setdefault(first.lower(), []).append((relative, rest, size, modified))
    elif preset["match"] == "archival":
        # foto per segnatura e n° d'ordine, alla fine e all'inizio del nome (07.3_TreLune_B8.jpg)
        known = {sid.lower() for sid in ids.values()}
        for relative, size, modified in files:
            key = archival_key_of_filename(PurePosixPath(relative).name)
            if key and key.lower() in known:
                by_sid.setdefault(key.lower(), []).append((relative, relative, size, modified))
            else:
                unmatched.append(relative)
    else:
        # foto per inventario: il nome del file comincia con l'inventario (d29_fronte.jpg)
        ids_lower = {sid.lower() for sid in ids.values()}
        for relative, size, modified in files:
            key = id_of_filename(PurePosixPath(relative).name, ids_lower)
            if key:
                by_sid.setdefault(key, []).append((relative, relative, size, modified))
            else:
                unmatched.append(relative)
    taken = {}

    per_object, todo, no_folder = [], [], []
    for iri, sid in sorted(ids.items(), key=lambda item: item[1]):
        photos = by_sid.get(sid.lower(), [])
        if not photos:
            no_folder.append((iri, sid))
            continue
        names = []
        for relative, rest, size, modified in photos:
            name = web_name(sid, rest) if preset["match"] == "folder" else prefix_name(rest)
            if name in taken and taken[name] != relative:      # d29.tif e d29.jpg: stesso nome
                name = name[:-4] + "_" + PurePosixPath(relative).suffix.lstrip(".").lower() + ".jpg"
            taken[name] = relative
            names.append(name)
            stamp = {"source": relative, "size": size, "modified": modified, "max_size": args.max_size}
            if manifest.get(name) != stamp or not (out_img / name).is_file():
                todo.append((relative, name, stamp))
        per_object.append((iri, names))

    print(f"Oggetti con ID nel file RDF         : {len(ids)}")
    print(f"Foto nella sorgente                 : {len(files)}")
    print(f"Foto collegate ai reperti           : {sum(len(n) for _, n in per_object)}")
    print(f"Copie web da fare (nuove o cambiate): {len(todo)}")
    if args.dry_run:
        for relative, name, _ in todo[:20]:
            print(f"  {relative} -> {name}")
        return 0

    out_img.mkdir(parents=True, exist_ok=True)
    tools = resizers() if todo else []
    used = {}
    failed = []
    with tempfile.TemporaryDirectory(prefix="copie_web_") as temp_dir:
        def work(item):
            relative, name, stamp = item
            original, downloaded = fetch(args.source, relative, temp_dir)
            try:
                tool = resize(tools, original, out_img / name, args.max_size, args.quality)
                used[tool] = used.get(tool, 0) + 1
            finally:
                if downloaded:
                    original.unlink(missing_ok=True)       # l'originale non resta sulla VPS
            return name, stamp

        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
            futures = [pool.submit(work, item) for item in todo]
            for done, (item, future) in enumerate(zip(todo, futures), start=1):
                try:
                    name, stamp = future.result()
                    manifest[name] = stamp
                except Exception as error:                # una foto rovinata non ferma le altre
                    failed.append((item[0], str(error)))
                if done % 50 == 0 or done == len(todo):
                    print(f"  {done}/{len(todo)} copie", flush=True)
                    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")

    # nell'RDF solo le foto che hanno davvero una copia
    per_object = [(iri, [n for n in names if (out_img / n).is_file()]) for iri, names in per_object]
    per_object = [(iri, names) for iri, names in per_object if names]
    Path(args.out_rdf).write_text(rdf_document(per_object, preset["cls"], preset.get("shape", "document")), encoding="utf-8")

    print(f"Ridimensionate con                  : {', '.join(f'{t} ({n})' for t, n in used.items()) or '-'}")
    print(f"RDF scritto in                      : {args.out_rdf} ({sum(len(n) for _, n in per_object)} foto)")
    if failed:
        print(f"\nFoto NON riuscite ({len(failed)}), riprovate alla prossima esecuzione:")
        for relative, error in failed[:20]:
            print(f"  {relative}: {error}")
    if no_folder:
        print(f"\nOggetti SENZA foto ({len(no_folder)}):")
        for iri, sid in no_folder[:20]:
            print(f"  {sid}  <- {iri}")
        if len(no_folder) > 20:
            print("  ...")
    if unmatched:
        print(f"\nFoto senza oggetto corrispondente nel RDF ({len(unmatched)}): "
              + ", ".join(unmatched[:20]) + (" ..." if len(unmatched) > 20 else ""))
    known = {sid.lower() for sid in ids.values()} if preset["match"] == "folder" else set()
    orphan = sorted({r.split("/", 1)[0] for r, *_ in files if "/" in r and r.split("/", 1)[0].lower() not in known})
    if orphan and preset["match"] == "folder":
        print(f"\nCartelle senza reperto nel RDF ({len(orphan)}): {', '.join(orphan[:20])}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
