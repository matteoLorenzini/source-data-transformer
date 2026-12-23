"""``lynx gis``: the layers of the excavation WebGIS, from shapefiles and georeferenced images.

    lynx gis stratigraphic_unit          (the dataset whose after.gis lists the layers)

The layers are listed in the dataset file::

    after:
      gis:
        site: site/2                     # the E27 site the layers belong to
        crs: EPSG:3004                   # reference system of the files (Monte Mario / Italy zone 2)
        layers:
          - name: Saggi                  # shown in the layer list of the WebGIS
            file: ${lynx_dataset}/raw_data/Sabaudia_Project/gis/saggi.shp
            kind: saggi                  # saggi | us | punti | altro | raster
            field: SAGGIO                # saggi: the field with the name of the saggio (SAS 1 ...)
            prefix: "SAS "               # put before the value of field (a field SAS = 1 becomes SAS 1)
          - name: Unità stratigrafiche
            file: ${lynx_dataset}/raw_data/Sabaudia_Project/gis/scavo.gpkg
            layer: us                    # GeoPackage: the layer (table) to read; not needed if it has only one
            kind: us
            field: US                    # us, punti: the field with the number of the US
          - name: Ortofoto 2026
            file: ${lynx_dataset}/raw_data/Sabaudia_Project/gis/ortofoto.gpkg
            kind: raster                 # a GeoPackage with tiles, a GeoTIFF (better Cloud Optimized), or a
                                         # JPG/PNG with its world file (.jgw/.pgw/.wld) in the same crs

Vector layers: shapefile (.shp), GeoPackage (.gpkg) or GeoJSON. A GeoPackage gives its own reference system;
`crs:` is used for the others (and for a GeoPackage layer without one).

Writes <output_dir>/gis/<site>/ (site/2 -> site-2): one GeoJSON per vector layer (coordinates left in the
crs of the files: the WebGIS reprojects them), the images or tiles, and layers.json, read by the WebGIS
(lynx-app assets/webgis). `lynx aggiorna` runs it when a file changes; `lynx pubblica` prints the command
that copies the folder to the server.

The shapefile and GeoPackage readers are built in (points, lines, polygons, multi-, also with Z and M; tiles of a
raster GeoPackage), so no GIS library is needed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import struct
from dataclasses import dataclass, field
from pathlib import Path

LYNX = "http://www.lynx.com/resource/"
KINDS = ("saggi", "us", "punti", "altro", "raster")
IMAGE_WORLD_FILES = {".jpg": (".jgw", ".jpgw", ".wld"), ".jpeg": (".jgw", ".jpegw", ".wld"),
                     ".png": (".pgw", ".pngw", ".wld"), ".tif": (".tfw", ".tifw", ".wld"),
                     ".tiff": (".tfw", ".tiffw", ".wld")}

# proj4 definitions of the reference systems used in Italian excavations; others can be given with `proj4:`
PROJ4 = {
    "EPSG:3004": "+proj=tmerc +lat_0=0 +lon_0=15 +k=0.9996 +x_0=2520000 +y_0=0 +ellps=intl "
                 "+towgs84=-104.1,-49.1,-9.9,0.971,-2.917,0.714,-11.68 +units=m +no_defs",
    "EPSG:3003": "+proj=tmerc +lat_0=0 +lon_0=9 +k=0.9996 +x_0=1500000 +y_0=0 +ellps=intl "
                 "+towgs84=-104.1,-49.1,-9.9,0.971,-2.917,0.714,-11.68 +units=m +no_defs",
    "EPSG:32633": "+proj=utm +zone=33 +datum=WGS84 +units=m +no_defs",
    "EPSG:32632": "+proj=utm +zone=32 +datum=WGS84 +units=m +no_defs",
    "EPSG:25833": "+proj=utm +zone=33 +ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs",
    "EPSG:6708": "+proj=utm +zone=33 +ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs",
    "EPSG:7792": "+proj=utm +zone=33 +ellps=GRS80 +towgs84=0,0,0,0,0,0,0 +units=m +no_defs",
    "EPSG:4326": "+proj=longlat +datum=WGS84 +no_defs",
}


class GisError(ValueError):
    pass


# --- shapefile ----------------------------------------------------------------------------------------

def _rings_to_polygons(rings: list[list[list[float]]]) -> list[list[list[list[float]]]]:
    """Shapefile rings -> GeoJSON polygons: a clockwise ring starts a polygon, the others are its holes."""

    def area(ring):
        return sum(x1 * y2 - x2 * y1 for (x1, y1, *_), (x2, y2, *_) in zip(ring, ring[1:] + ring[:1])) / 2

    polygons: list[list[list[list[float]]]] = []
    for ring in rings:
        if area(ring) <= 0 or not polygons:       # clockwise (negative area): outer ring
            polygons.append([ring])
        else:
            polygons[-1].append(ring)
    return polygons


def _geometry(shape_type: int, data: bytes) -> dict | None:
    base = shape_type % 10 if shape_type not in (31,) else None
    if shape_type == 0:
        return None
    if base == 1:                                  # Point, PointZ (11), PointM (21)
        x, y = struct.unpack("<2d", data[4:20])
        coords = [x, y]
        if shape_type == 11:
            coords.append(struct.unpack("<d", data[20:28])[0])
        return {"type": "Point", "coordinates": coords}
    if base == 8:                                  # MultiPoint
        (count,) = struct.unpack("<i", data[36:40])
        points = [list(struct.unpack("<2d", data[40 + 16 * i:56 + 16 * i])) for i in range(count)]
        return {"type": "MultiPoint", "coordinates": points}
    if base in (3, 5):                             # PolyLine, Polygon (+Z, +M)
        parts_count, points_count = struct.unpack("<2i", data[36:44])
        parts = list(struct.unpack(f"<{parts_count}i", data[44:44 + 4 * parts_count]))
        start = 44 + 4 * parts_count
        points = [list(struct.unpack("<2d", data[start + 16 * i:start + 16 * i + 16])) for i in range(points_count)]
        if shape_type in (13, 15):                 # Z values after the points (with their range)
            zstart = start + 16 * points_count + 16
            for i, point in enumerate(points):
                point.append(struct.unpack("<d", data[zstart + 8 * i:zstart + 8 * i + 8])[0])
        rings = [points[a:b] for a, b in zip(parts, parts[1:] + [points_count])]
        if base == 3:
            if len(rings) == 1:
                return {"type": "LineString", "coordinates": rings[0]}
            return {"type": "MultiLineString", "coordinates": rings}
        polygons = _rings_to_polygons(rings)
        if len(polygons) == 1:
            return {"type": "Polygon", "coordinates": polygons[0]}
        return {"type": "MultiPolygon", "coordinates": polygons}
    raise GisError(f"tipo di geometria dello shapefile non supportato: {shape_type}")


def _encoding(path: Path) -> str | None:
    cpg = path.with_suffix(".cpg")
    for candidate in (cpg, cpg.with_suffix(".CPG")):
        if candidate.is_file():
            name = candidate.read_text(encoding="ascii", errors="ignore").strip().lower()
            return {"ansi 1252": "cp1252", "1252": "cp1252", "utf8": "utf-8"}.get(name, name) or None
    return None


def read_dbf(path: Path) -> list[dict]:
    data = path.read_bytes()
    count, header_size, record_size = struct.unpack("<IHH", data[4:12])
    fields = []
    for offset in range(32, header_size - 1, 32):
        if data[offset] == 0x0D:
            break
        name = data[offset:offset + 11].split(b"\x00")[0].decode("latin-1").strip()
        kind = chr(data[offset + 11])
        size, decimals = data[offset + 16], data[offset + 17]
        fields.append((name, kind, size, decimals))
    encoding = _encoding(path.with_suffix(".shp"))
    rows = []
    for i in range(count):
        start = header_size + i * record_size
        record = data[start:start + record_size]
        if record[:1] == b"*":                     # deleted
            rows.append(None)
            continue
        values, position = {}, 1
        for name, kind, size, decimals in fields:
            raw = record[position:position + size]
            position += size
            if encoding:
                text = raw.decode(encoding, errors="replace").strip()
            else:
                try:
                    text = raw.decode("utf-8").strip()
                except UnicodeDecodeError:
                    text = raw.decode("latin-1").strip()
            text = text.strip("\x00 ")
            if kind in "NF" and text:
                try:
                    number = float(text)
                    values[name] = int(number) if decimals == 0 and number.is_integer() else number
                except ValueError:
                    values[name] = text
            elif kind == "L":
                values[name] = {"T": True, "Y": True, "F": False, "N": False}.get(text.upper()[:1])
            else:
                values[name] = text or None
        rows.append(values)
    return rows


def read_shapefile(path: Path) -> list[dict]:
    """GeoJSON features of a shapefile (coordinates as they are in the file)."""

    shp = path.read_bytes()
    if len(shp) < 100 or struct.unpack(">i", shp[:4])[0] != 9994:
        raise GisError(f"{path} non è uno shapefile")
    dbf = path.with_suffix(".dbf")
    if not dbf.is_file():
        dbf = path.with_suffix(".DBF")
    rows = read_dbf(dbf) if dbf.is_file() else []
    features, offset, index = [], 100, 0
    while offset + 8 <= len(shp):
        _, length = struct.unpack(">2i", shp[offset:offset + 8])
        content = shp[offset + 8:offset + 8 + 2 * length]
        offset += 8 + 2 * length
        (shape_type,) = struct.unpack("<i", content[:4])
        properties = rows[index] if index < len(rows) else {}
        index += 1
        if properties is None:                     # deleted in the .dbf
            continue
        geometry = _geometry(shape_type, content)
        if geometry is None:
            continue
        features.append({"type": "Feature", "geometry": geometry, "properties": properties or {}})
    return features


# --- GeoPackage ---------------------------------------------------------------------------------------

def _wkb(data: bytes, offset: int = 0) -> tuple[dict, int]:
    """One WKB geometry (ISO or EWKB, 2D/Z/M/ZM) -> (GeoJSON geometry, offset after it)."""

    order = "<" if data[offset] == 1 else ">"
    (code,) = struct.unpack(order + "I", data[offset + 1:offset + 5])
    offset += 5
    has_z = bool(code & 0x80000000)
    has_m = bool(code & 0x40000000)
    if code & 0x20000000:                          # EWKB with SRID
        offset += 4
    code &= 0x0FFFFFFF
    if code >= 1000:
        dims = code // 1000
        has_z, has_m = has_z or dims in (1, 3), has_m or dims in (2, 3)
        code %= 1000
    width = 2 + has_z + has_m

    def point(at: int) -> tuple[list[float], int]:
        values = list(struct.unpack(order + "d" * width, data[at:at + 8 * width]))
        return values[:3] if has_z else values[:2], at + 8 * width

    def points(at: int) -> tuple[list[list[float]], int]:
        (count,) = struct.unpack(order + "I", data[at:at + 4])
        at += 4
        result = []
        for _ in range(count):
            p, at = point(at)
            result.append(p)
        return result, at

    def rings(at: int) -> tuple[list, int]:
        (count,) = struct.unpack(order + "I", data[at:at + 4])
        at += 4
        result = []
        for _ in range(count):
            ring, at = points(at)
            result.append(ring)
        return result, at

    if code == 1:
        coords, offset = point(offset)
        return {"type": "Point", "coordinates": coords}, offset
    if code == 2:
        coords, offset = points(offset)
        return {"type": "LineString", "coordinates": coords}, offset
    if code == 3:
        coords, offset = rings(offset)
        return {"type": "Polygon", "coordinates": coords}, offset
    if code in (4, 5, 6, 7):
        (count,) = struct.unpack(order + "I", data[offset:offset + 4])
        offset += 4
        parts = []
        for _ in range(count):
            part, offset = _wkb(data, offset)
            parts.append(part)
        if code == 7:
            return {"type": "GeometryCollection", "geometries": parts}, offset
        kind = {4: "MultiPoint", 5: "MultiLineString", 6: "MultiPolygon"}[code]
        return {"type": kind, "coordinates": [p["coordinates"] for p in parts]}, offset
    raise GisError(f"tipo di geometria non supportato nel GeoPackage: {code}")


def _gpkg_geometry(blob: bytes) -> dict | None:
    if not blob:
        return None
    if blob[:2] != b"GP":                          # plain WKB (not standard, but found)
        return _wkb(blob)[0]
    flags = blob[3]
    if flags & 0b10000:                            # empty geometry
        return None
    envelope = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get((flags >> 1) & 0b111, 0)
    return _wkb(blob, 8 + envelope)[0]


def _gpkg_crs(db: sqlite3.Connection, srs_id) -> str | None:
    row = db.execute("SELECT organization, organization_coordsys_id FROM gpkg_spatial_ref_sys WHERE srs_id = ?",
                     (srs_id,)).fetchone()
    if row and row[0] and str(row[0]).upper() == "EPSG" and row[1] and int(row[1]) > 0:
        return f"EPSG:{int(row[1])}"
    return None


def gpkg_layers(path: Path) -> list[tuple[str, str]]:
    """(table, data_type) of the layers of a GeoPackage: data_type is features or tiles."""

    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        return [(r[0], r[1]) for r in db.execute(
            "SELECT table_name, data_type FROM gpkg_contents WHERE data_type IN ('features', 'tiles') ORDER BY table_name")]


def _gpkg_table(path: Path, layer: str | None, data_type: str, name: str) -> str:
    try:
        tables = [t for t, kind in gpkg_layers(path) if kind == data_type]
    except sqlite3.DatabaseError as exc:
        raise GisError(f"strato {name}: {path.name} non è un GeoPackage ({exc})") from exc
    if layer:
        if layer not in tables:
            raise GisError(f"strato {name}: layer {layer} non trovato in {path.name}; "
                           f"{'layer: ' + ', '.join(tables) if tables else 'nessun layer di questo tipo'}")
        return layer
    if len(tables) != 1:
        what = "vettoriali" if data_type == "features" else "raster"
        raise GisError(f"strato {name}: {path.name} ha {len(tables)} layer {what}"
                       f"{' (' + ', '.join(tables) + ')' if tables else ''}: scegli con layer:")
    return tables[0]


def read_geopackage(path: Path, layer: str | None = None, name: str = "") -> tuple[list[dict], str | None]:
    """GeoJSON features of a vector layer of a GeoPackage, and its reference system (EPSG:n or None)."""

    table = _gpkg_table(path, layer, "features", name or path.name)
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        column, srs_id = db.execute("SELECT column_name, srs_id FROM gpkg_geometry_columns WHERE table_name = ?",
                                    (table,)).fetchone()
        crs = _gpkg_crs(db, srs_id)
        cursor = db.execute(f'SELECT * FROM "{table}"')
        names = [d[0] for d in cursor.description]
        pk = {r[1] for r in db.execute(f'PRAGMA table_info("{table}")') if r[5]}
        features = []
        for row in cursor:
            properties, geometry = {}, None
            for key, value in zip(names, row):
                if key == column:
                    geometry = _gpkg_geometry(value)
                elif key in pk or isinstance(value, (bytes, memoryview)):
                    continue
                else:
                    properties[key] = value
            if geometry is not None:
                features.append({"type": "Feature", "geometry": geometry, "properties": properties})
    return features, crs


def export_gpkg_tiles(path: Path, layer: str | None, out: Path, name: str) -> dict:
    """Writes the tiles of a raster GeoPackage to out/<z>/<x>/<y>.<ext>; returns the tile grid for the WebGIS."""

    table = _gpkg_table(path, layer, "tiles", name)
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        min_x, min_y, max_x, max_y, srs_id = db.execute(
            "SELECT min_x, min_y, max_x, max_y, srs_id FROM gpkg_tile_matrix_set WHERE table_name = ?",
            (table,)).fetchone()
        crs = _gpkg_crs(db, srs_id)
        levels = db.execute("SELECT zoom_level, tile_width, tile_height, pixel_x_size FROM gpkg_tile_matrix "
                            f"WHERE table_name = ? AND zoom_level IN (SELECT DISTINCT zoom_level FROM \"{table}\") "
                            "ORDER BY zoom_level", (table,)).fetchall()
        if not levels:
            raise GisError(f"strato {name}: il GeoPackage non contiene tile")
        index = {level[0]: i for i, level in enumerate(levels)}
        formats: set[str] = set()
        count = 0
        for zoom, column, row, data in db.execute(f'SELECT zoom_level, tile_column, tile_row, tile_data FROM "{table}"'):
            if zoom not in index or not data:
                continue
            ext = "png" if bytes(data[:4]) == b"\x89PNG" else "jpg" if bytes(data[:2]) == b"\xff\xd8" \
                else "webp" if bytes(data[8:12]) == b"WEBP" else "png"
            formats.add(ext)
            target = out / str(index[zoom]) / str(column) / f"{row}.{ext}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bytes(data))
            count += 1
    ext = formats.pop() if len(formats) == 1 else None
    if ext is None and formats:
        # mixed formats: browsers recognise the image by its content, one name for all keeps the URLs simple
        for tile in out.rglob("*.*"):
            tile.rename(tile.with_suffix(".png"))
        ext = "png"
    return {"crs": crs, "extent": [min_x, min_y, max_x, max_y], "origin": [min_x, max_y],
            "resolutions": [level[3] for level in levels], "tile_size": [levels[0][1], levels[0][2]],
            "format": ext or "png", "tiles": count}


# --- images -------------------------------------------------------------------------------------------

def world_file(image: Path) -> Path | None:
    for suffix in IMAGE_WORLD_FILES.get(image.suffix.lower(), ()):
        for candidate in (image.with_suffix(suffix), image.with_suffix(suffix.upper())):
            if candidate.is_file():
                return candidate
    return None


def image_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:64 * 1024]
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">2I", data[16:24])
    if data[:2] == b"\xff\xd8":
        position = 2
        while position < len(data):
            if data[position] != 0xFF:
                position += 1
                continue
            marker = data[position + 1]
            length = struct.unpack(">H", data[position + 2:position + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height, width = struct.unpack(">2H", data[position + 5:position + 9])
                return width, height
            position += 2 + length
    raise GisError(f"dimensioni dell'immagine non lette: {path} (usa JPG o PNG)")


def image_extent(image: Path, world: Path) -> list[float]:
    a, d, b, e, c, f = (float(line) for line in world.read_text().split()[:6])
    if d or b:
        raise GisError(f"{world}: immagine ruotata, non supportata (esportala senza rotazione)")
    width, height = image_size(image)
    left, top = c - a / 2, f - e / 2              # the world file gives the centre of the top-left pixel
    return [left, top + e * height, left + a * width, top]


# --- layers -------------------------------------------------------------------------------------------

@dataclass
class Layer:
    name: str
    file: Path
    kind: str = "altro"
    field: str | None = None
    visible: bool = True
    layer: str | None = None                       # GeoPackage: the layer (table) to read
    prefix: str = ""                               # put before the value of field (SAS 1 from 1)
    transparent_white: int | None = None           # raster: pixels with red, green and blue all >= this are hidden


@dataclass
class Gis:
    site: str = "site/2"
    crs: str = "EPSG:3004"
    proj4: str | None = None
    layers: list[Layer] = field(default_factory=list)


def slug(text: str) -> str:
    import re
    import unicodedata

    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "strato"


def _bounds(features: list[dict]) -> list[float] | None:
    xs, ys = [], []

    def walk(coords):
        if coords and isinstance(coords[0], (int, float)):
            xs.append(coords[0])
            ys.append(coords[1])
        else:
            for item in coords:
                walk(item)

    for feature in features:
        walk(feature["geometry"]["coordinates"])
    return [min(xs), min(ys), max(xs), max(ys)] if xs else None


def _merge(a: list[float] | None, b: list[float] | None) -> list[float] | None:
    if not a or not b:
        return a or b
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def build(gis: Gis, out: Path) -> dict:
    """Writes the layers into out/ and returns layers.json."""

    if gis.crs not in PROJ4 and not gis.proj4:
        raise GisError(f"sistema di riferimento {gis.crs} sconosciuto: aggiungi proj4: con la sua definizione")
    out.mkdir(parents=True, exist_ok=True)
    site = gis.site if gis.site.startswith("http") else LYNX + gis.site
    manifest = {"site": site, "crs": gis.crs, "proj4": gis.proj4 or PROJ4[gis.crs], "extent": None, "layers": [],
                "proj4_defs": {}}

    def use_crs(entry: dict, crs: str | None) -> None:
        """A layer in another reference system than crs: (from its GeoPackage) carries its own."""
        if crs and crs != gis.crs:
            if crs not in PROJ4:
                raise GisError(f"strato {entry['name']}: sistema {crs} del GeoPackage sconosciuto; "
                               f"riproietta il layer in {gis.crs} in QGIS")
            entry["crs"] = crs
            manifest["proj4_defs"][crs] = PROJ4[crs]

    def add_extent(entry: dict, extent) -> None:
        if extent and "crs" not in entry:
            manifest["extent"] = _merge(manifest["extent"], extent)
    used: set[str] = set()
    for layer in gis.layers:
        if layer.kind not in KINDS:
            raise GisError(f"strato {layer.name}: kind deve essere uno di {', '.join(KINDS)}")
        if not layer.file.is_file():
            raise GisError(f"strato {layer.name}: file non trovato {layer.file}")
        name = slug(layer.name)
        while name in used:
            name += "-1"
        used.add(name)
        entry = {"id": name, "name": layer.name, "kind": layer.kind, "visible": layer.visible}
        if layer.transparent_white is not None:
            entry["transparent_white"] = layer.transparent_white
        suffix = layer.file.suffix.lower()
        if layer.kind == "raster" and suffix == ".gpkg":
            grid = export_gpkg_tiles(layer.file, layer.layer, out / name, layer.name)
            use_crs(entry, grid.pop("crs"))
            entry.update(type="tiles", url=f"{name}/{{z}}/{{x}}/{{y}}.{grid['format']}", **grid)
            add_extent(entry, entry["extent"])
        elif layer.kind == "raster":
            target = out / (name + suffix)
            shutil.copy2(layer.file, target)
            world = world_file(layer.file)
            if suffix in (".tif", ".tiff") and not world:
                entry.update(type="geotiff", url=target.name)   # georeferencing read by the WebGIS
            else:
                if not world:
                    raise GisError(f"strato {layer.name}: manca il world file (.jgw/.pgw/.wld) di {layer.file.name}")
                entry.update(type="image", url=target.name, extent=image_extent(layer.file, world))
                add_extent(entry, entry["extent"])
        else:
            if suffix == ".shp":
                features = read_shapefile(layer.file)
            elif suffix == ".gpkg":
                features, crs = read_geopackage(layer.file, layer.layer, layer.name)
                use_crs(entry, crs)
            elif suffix in (".geojson", ".json"):
                features = json.loads(layer.file.read_text(encoding="utf-8")).get("features", [])
            else:
                raise GisError(f"strato {layer.name}: usa uno shapefile (.shp), un GeoPackage (.gpkg) o un GeoJSON")
            if layer.field:
                missing = [f for f in features if layer.field not in f["properties"]]
                if features and len(missing) == len(features):
                    fields = ", ".join(sorted(features[0]["properties"]))
                    raise GisError(f"strato {layer.name}: campo {layer.field} non trovato; campi: {fields}")
                for feature in features:
                    value = feature["properties"].get(layer.field)
                    if isinstance(value, float) and value.is_integer():
                        value = int(value)
                    key = {"us": "us", "punti": "us", "saggi": "saggio"}.get(layer.kind, "nome")
                    feature["properties"]["_" + key] = None if value in (None, "") else layer.prefix + str(value).strip()
            (out / f"{name}.geojson").write_text(
                json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
                encoding="utf-8")
            add_extent(entry, _bounds(features))
            entry.update(type="vector", url=f"{name}.geojson", count=len(features), field=layer.field)
        manifest["layers"].append(entry)
    if not manifest["proj4_defs"]:
        del manifest["proj4_defs"]
    (out / "layers.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def output_folder(project, gis: Gis) -> Path:
    return project.output_dir / "gis" / slug(gis.site.replace(LYNX, ""))


def run(project, names: list[str]) -> int:
    from lynx.pipeline.project import load_dataset

    done = 0
    for name in names:
        dataset = load_dataset(project, name)
        gis = dataset.after.gis if dataset.after else None
        if not gis:
            print(f"{name}: nessuno strato GIS (after.gis in {dataset.file.name})")
            continue
        out = output_folder(project, gis)
        if out.exists():
            shutil.rmtree(out)
        manifest = build(gis, out)
        for layer in manifest["layers"]:
            extra = f"{layer['count']} elementi" if "count" in layer else layer["type"]
            print(f"   {layer['name']:30} {layer['kind']:8} {extra}")
        print(f"{name}: strati GIS in {out}")
        done += 1
    return 0 if done or not names else 1


# --- raster inspection (lynx gis --mostra) ------------------------------------------------------------

TIFF_TYPES = {1: ("B", 1), 2: ("s", 1), 3: ("H", 2), 4: ("I", 4), 5: ("II", 8), 6: ("b", 1), 7: ("B", 1),
              8: ("h", 2), 9: ("i", 4), 10: ("ii", 8), 11: ("f", 4), 12: ("d", 8), 16: ("Q", 8), 17: ("q", 8)}
COMPRESSION = {1: "nessuna", 5: "LZW", 6: "JPEG (vecchio)", 7: "JPEG", 8: "Deflate", 32773: "PackBits",
               32946: "Deflate", 34887: "LERC", 50000: "ZSTD", 50001: "WebP"}
RASTER_SUFFIXES = {".tif", ".tiff", ".jpg", ".jpeg", ".png", ".gpkg", ".ecw", ".jp2", ".vrt", ".asc", ".img"}


def read_tiff(path: Path) -> dict:
    """Main facts of a (Big)TIFF / GeoTIFF from its header: size, bands, tiles, overviews, georeferencing."""

    with path.open("rb") as f:
        head = f.read(16)
        order = {b"II": "<", b"MM": ">"}.get(head[:2])
        if not order:
            raise GisError(f"{path.name} non è un TIFF")
        (magic,) = struct.unpack(order + "H", head[2:4])
        big = magic == 43
        if magic not in (42, 43):
            raise GisError(f"{path.name} non è un TIFF")
        offset = struct.unpack(order + "Q", head[8:16])[0] if big else struct.unpack(order + "I", head[4:8])[0]

        def ifd(at: int) -> tuple[dict, int]:
            f.seek(at)
            count = struct.unpack(order + ("Q" if big else "H"), f.read(8 if big else 2))[0]
            size = 20 if big else 12
            raw = f.read(count * size)
            (next_at,) = struct.unpack(order + ("Q" if big else "I"), f.read(8 if big else 4))
            tags = {}
            for i in range(count):
                entry = raw[i * size:(i + 1) * size]
                tag, kind = struct.unpack(order + "HH", entry[:4])
                n = struct.unpack(order + ("Q" if big else "I"), entry[4:12 if big else 8])[0]
                fmt, width = TIFF_TYPES.get(kind, ("B", 1))
                length = n * width
                inline = entry[12:] if big else entry[8:]
                if length <= len(inline):
                    data = inline[:length]
                else:
                    pointer = struct.unpack(order + ("Q" if big else "I"), inline[:8 if big else 4])[0]
                    if tag not in (256, 257, 258, 259, 262, 277, 322, 323, 339, 33550, 33922, 34264,
                                   34735, 34736, 34737, 42113):
                        continue
                    here = f.tell()
                    f.seek(pointer)
                    data = f.read(length)
                    f.seek(here)
                if kind == 2:
                    tags[tag] = data.rstrip(b"\x00").decode("latin-1")
                elif kind in (5, 10):
                    values = struct.unpack(order + fmt[0] * (2 * n), data)
                    tags[tag] = [a / b if b else 0 for a, b in zip(values[::2], values[1::2])]
                else:
                    tags[tag] = list(struct.unpack(order + fmt * n, data))
            return tags, next_at

        first, next_at = ifd(offset)
        overviews = 0
        while next_at and overviews < 64:
            _, next_at = ifd(next_at)
            overviews += 1

    info = {"width": first.get(256, [0])[0], "height": first.get(257, [0])[0],
            "bands": first.get(277, [1])[0], "bits": first.get(258, [8])[0],
            "compression": COMPRESSION.get(first.get(259, [1])[0], str(first.get(259, ["?"])[0])),
            "tiled": 322 in first, "overviews": overviews, "bigtiff": big,
            "nodata": first.get(42113), "sample_format": first.get(339, [1])[0]}
    if 33550 in first and 33922 in first:
        sx, sy = first[33550][:2]
        _, _, _, x, y, _ = first[33922][:6]
        info["pixel"] = (sx, sy)
        info["extent"] = [x, y - sy * info["height"], x + sx * info["width"], y]
    elif 34264 in first:
        matrix = first[34264]
        info["pixel"] = (matrix[0], -matrix[5])
        info["extent"] = [matrix[3], matrix[7] + matrix[5] * info["height"], matrix[3] + matrix[0] * info["width"], matrix[7]]
    keys = first.get(34735)
    if keys:
        for i in range(4, len(keys), 4):
            key, location, _, value = keys[i:i + 4]
            if location == 0 and key in (3072, 2048) and value not in (0, 32767):
                info["crs"] = f"EPSG:{value}"
                break
            if location == 0 and key in (3072, 2048) and value == 32767:
                info["crs"] = "definito dall'utente (non EPSG)"
    return info


def _size(path: Path) -> str:
    size = path.stat().st_size
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return str(size)


def describe_raster(path: Path) -> list[str]:
    """A raster file and what to do with it for the WebGIS."""

    suffix = path.suffix.lower()
    lines = [f"  raster, {_size(path)}"]
    advice: list[str] = []
    if suffix in (".tif", ".tiff"):
        info = read_tiff(path)
        kind = "DEM / dati (1 banda, valori)" if info["bands"] == 1 and (info["sample_format"] == 3 or info["bits"] > 16) \
            else f"immagine ({info['bands']} bande, {info['bits']} bit)"
        lines.append(f"    {info['width']} x {info['height']} px, {kind}, compressione {info['compression']}"
                     f"{', BigTIFF' if info['bigtiff'] else ''}")
        if "pixel" in info:
            lines.append(f"    pixel {info['pixel'][0]:.4g} x {info['pixel'][1]:.4g}, sistema {info.get('crs', 'non indicato')}")
            e = info["extent"]
            lines.append(f"    estensione E {e[0]:.2f}–{e[2]:.2f}  N {e[1]:.2f}–{e[3]:.2f}")
        else:
            world = world_file(path)
            lines.append(f"    georeferenziazione: {'world file ' + world.name if world else 'ASSENTE'}")
            if not world:
                advice.append("non georeferenziato: esportalo da QGIS come GeoTIFF")
        cog = info["tiled"] and info["overviews"] > 0
        lines.append(f"    a tile: {'sì' if info['tiled'] else 'no'}, overview: {info['overviews']}"
                     f"{'  -> pronto per il web (COG)' if cog else ''}")
        if kind.startswith("DEM"):
            advice.append("è un DEM: nel WebGIS serve come immagine; esporta da QGIS un hillshade o una "
                          "rappresentazione a colori (GeoTIFF RGB), oppure lascialo fuori")
        if not cog:
            advice.append("convertilo in Cloud Optimized GeoTIFF, il browser leggerà solo la parte visibile: "
                          f"gdal_translate -of COG -co COMPRESS=JPEG -co QUALITY=85 \"{path.name}\" \"{path.stem}_cog.tif\"")
        elif info["compression"] in ("nessuna", "LZW", "Deflate") and info["bands"] >= 3 and info["bits"] == 8:
            advice.append(f"compressione {info['compression']}: con -co COMPRESS=JPEG il file diventa molto più piccolo")
        if info.get("crs", "").startswith("EPSG:") and info["crs"] not in PROJ4:
            advice.append(f"sistema {info['crs']} non tra quelli noti: riproiettalo in EPSG:3004 (gdalwarp -t_srs EPSG:3004)")
        if path.stat().st_size > 1024 ** 3:
            advice.append("oltre 1 GB: valuta una risoluzione minore per il web (gdal_translate -tr 0.02 0.02 ...)")
    elif suffix in (".jpg", ".jpeg", ".png"):
        world = world_file(path)
        width, height = image_size(path)
        lines.append(f"    {width} x {height} px, world file: {world.name if world else 'ASSENTE'}")
        if world:
            e = image_extent(path, world)
            lines.append(f"    estensione E {e[0]:.2f}–{e[2]:.2f}  N {e[1]:.2f}–{e[3]:.2f} (sistema: quello di crs:)")
            if width * height > 40_000_000:
                advice.append("immagine molto grande, il browser la carica intera: meglio un COG")
        else:
            advice.append("senza world file non si può posizionare")
    elif suffix == ".gpkg":
        lines.append("    GeoPackage: vedi i layer sopra")
    else:
        advice.append(f"formato {suffix} non letto: esportalo da QGIS come GeoTIFF (gdal_translate -of COG ...)")
    lines += [f"    -> {a}" for a in advice] or ["    -> si può usare così"]
    return lines


def describe_folder(folder: Path) -> str:
    """lynx gis --mostra on a folder: every GIS file inside it."""

    files = sorted(p for p in folder.rglob("*") if p.is_file()
                   and p.suffix.lower() in RASTER_SUFFIXES | {".shp", ".geojson"})
    if not files:
        return f"{folder}: nessun file GIS (.tif, .gpkg, .shp, .jpg/.png con world file ...)"
    out = []
    for path in files:
        try:
            out.append(describe(path))
        except (GisError, OSError, struct.error, sqlite3.DatabaseError) as exc:
            out.append(f"{path}\n  ERRORE: {exc}")
    return "\n".join(out)


def describe(path: Path) -> str:
    """What a GIS file contains: layers, reference system, fields with an example value (lynx gis --mostra)."""

    lines = [str(path)]

    def fields(features: list[dict]) -> None:
        names: dict[str, object] = {}
        for feature in features:
            for key, value in feature["properties"].items():
                if names.get(key) in (None, "") and value not in (None, ""):
                    names[key] = value
                names.setdefault(key, value)
        kinds = sorted({f["geometry"]["type"] for f in features})
        lines.append(f"    {len(features)} elementi ({', '.join(kinds) or '-'})")
        for key, value in names.items():
            lines.append(f"    campo {key:20} es. {value!r}")

    suffix = path.suffix.lower()
    if suffix == ".gpkg":
        for table, kind in gpkg_layers(path):
            if kind == "features":
                features, crs = read_geopackage(path, table)
                lines.append(f"  layer: {table}   (vettoriale, {crs or 'sistema non indicato'})")
                fields(features)
            else:
                with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
                    (srs,) = db.execute("SELECT srs_id FROM gpkg_tile_matrix_set WHERE table_name = ?", (table,)).fetchone()
                    crs = _gpkg_crs(db, srs)
                lines.append(f"  layer: {table}   (raster a tile, {crs or 'sistema non indicato'})")
    elif suffix == ".shp":
        prj = path.with_suffix(".prj")
        lines.append(f"  shapefile{' (con .prj)' if prj.is_file() else ' (senza .prj: indica crs:)'}")
        fields(read_shapefile(path))
    elif suffix in (".geojson", ".json"):
        fields(json.loads(path.read_text(encoding="utf-8")).get("features", []))
    if suffix in RASTER_SUFFIXES and suffix != ".gpkg":
        lines += describe_raster(path)
    elif suffix not in (".gpkg", ".shp", ".geojson", ".json"):
        lines.append("  formato non letto da lynx gis (usa .shp, .gpkg, .geojson, .tif, .jpg/.png con world file)")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lynx gis", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("datasets", nargs="*", help="dataset con after.gis (default: tutti quelli che lo hanno)")
    parser.add_argument("--mostra", nargs="+", metavar="FILE", type=Path,
                        help="mostra layer, campi e raster di file o cartelle (.gpkg, .shp, .tif, .jpg ...) "
                             "e cosa conviene fare per il WebGIS; non scrive nulla")
    return parser
