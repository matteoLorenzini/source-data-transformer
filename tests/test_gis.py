"""lynx gis: shapefile reader and WebGIS layers."""

import json
import struct
import zlib
from pathlib import Path

import pytest

from lynx.gis import Gis, GisError, Layer, build, image_extent, read_shapefile


def write_dbf(path: Path, fields: list[tuple[str, str, int]], rows: list[list]) -> None:
    header_size = 32 + 32 * len(fields) + 1
    record_size = 1 + sum(size for _, _, size in fields)
    out = bytearray(struct.pack("<BBBBIHH20x", 3, 126, 1, 1, len(rows), header_size, record_size))
    for name, kind, size in fields:
        out += name.encode().ljust(11, b"\x00") + kind.encode() + b"\x00" * 4 + bytes([size, 0]) + b"\x00" * 14
    out += b"\x0d"
    for row in rows:
        out += b" "
        for (name, kind, size), value in zip(fields, row):
            text = str(value).encode("utf-8")
            out += text.rjust(size) if kind == "N" else text.ljust(size)
    out += b"\x1a"
    path.write_bytes(bytes(out))


def write_shp(path: Path, shape_type: int, records: list[bytes]) -> None:
    body = b""
    for i, content in enumerate(records, 1):
        body += struct.pack(">2i", i, len(content) // 2) + content
    header = struct.pack(">7i", 9994, 0, 0, 0, 0, 0, (100 + len(body)) // 2)
    header += struct.pack("<2i4d4d", 1000, shape_type, 0, 0, 0, 0, 0, 0, 0, 0)
    path.write_bytes(header + body)


def polygon(rings: list[list[tuple[float, float]]], shape_type: int = 5) -> bytes:
    points = [p for ring in rings for p in ring]
    parts, start = [], 0
    for ring in rings:
        parts.append(start)
        start += len(ring)
    content = struct.pack("<i4d2i", shape_type, 0, 0, 0, 0, len(rings), len(points))
    content += struct.pack(f"<{len(parts)}i", *parts)
    content += b"".join(struct.pack("<2d", *p) for p in points)
    if shape_type == 15:
        content += struct.pack("<2d", 0, 10) + b"".join(struct.pack("<d", 5.0) for _ in points)
    return content


def point(x: float, y: float) -> bytes:
    return struct.pack("<i2d", 1, x, y)


SQUARE = [(0, 0), (0, 10), (10, 10), (10, 0), (0, 0)]          # clockwise: outer ring
HOLE = [(2, 2), (4, 2), (4, 4), (2, 4), (2, 2)]                 # counter-clockwise: hole
OTHER = [(20, 0), (20, 5), (25, 5), (25, 0), (20, 0)]


def test_polygons_holes_and_attributes(tmp_path):
    shp = tmp_path / "us.shp"
    write_shp(shp, 5, [polygon([SQUARE, HOLE]), polygon([SQUARE, OTHER])])
    write_dbf(shp.with_suffix(".dbf"), [("US", "N", 6), ("DESCR", "C", 20)], [[1043, "Crollo"], [1044, "Città"]])
    features = read_shapefile(shp)
    assert [f["geometry"]["type"] for f in features] == ["Polygon", "MultiPolygon"]
    assert len(features[0]["geometry"]["coordinates"]) == 2                  # outer ring and hole
    assert features[0]["properties"] == {"US": 1043, "DESCR": "Crollo"}
    assert features[1]["properties"]["DESCR"] == "Città"


def test_polygon_z_and_latin1(tmp_path):
    shp = tmp_path / "saggi.shp"
    write_shp(shp, 15, [polygon([SQUARE], 15)])
    dbf = shp.with_suffix(".dbf")
    write_dbf(dbf, [("SAGGIO", "C", 10)], [["SAS 1"]])
    data = dbf.read_bytes().replace(b"SAS 1", "SAS è".encode("latin-1") + b" ")
    dbf.write_bytes(data)
    feature = read_shapefile(shp)[0]
    assert feature["geometry"]["coordinates"][0][0] == [0, 0, 5.0]
    assert feature["properties"]["SAGGIO"] == "SAS è"


def test_build_layers(tmp_path):
    us = tmp_path / "us.shp"
    write_shp(us, 5, [polygon([SQUARE])])
    write_dbf(us.with_suffix(".dbf"), [("US", "N", 6)], [[1043]])
    points = tmp_path / "punti.shp"
    write_shp(points, 1, [point(30, 40)])
    write_dbf(points.with_suffix(".dbf"), [("US", "C", 6)], [["1043 "]])
    image = tmp_path / "orto.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 200, 100) + b"\x08\x02\x00\x00\x00"
                      + struct.pack(">I", zlib.crc32(b"IHDR")))
    image.with_suffix(".pgw").write_text("0.5\n0\n0\n-0.5\n2520000.25\n4570000.25\n")
    gis = Gis(site="site/2", layers=[Layer("Unità stratigrafiche", us, "us", "US"),
                                     Layer("Punti", points, "punti", "US"),
                                     Layer("Ortofoto", image, "raster")])
    manifest = build(gis, tmp_path / "out")
    assert manifest["site"] == "http://www.lynx.com/resource/site/2"
    assert manifest["crs"] == "EPSG:3004" and "+proj=tmerc" in manifest["proj4"]
    assert [l["id"] for l in manifest["layers"]] == ["unita-stratigrafiche", "punti", "ortofoto"]
    collection = json.loads((tmp_path / "out" / "unita-stratigrafiche.geojson").read_text())
    assert collection["features"][0]["properties"]["_us"] == "1043"
    assert json.loads((tmp_path / "out" / "punti.geojson").read_text())["features"][0]["properties"]["_us"] == "1043"
    raster = manifest["layers"][2]
    assert raster["type"] == "image" and raster["extent"] == [2520000.0, 4569950.5, 2520100.0, 4570000.5]
    assert (tmp_path / "out" / "ortofoto.png").is_file()
    assert json.loads((tmp_path / "out" / "layers.json").read_text())["layers"][0]["count"] == 1


def test_wrong_field_and_crs(tmp_path):
    us = tmp_path / "us.shp"
    write_shp(us, 5, [polygon([SQUARE])])
    write_dbf(us.with_suffix(".dbf"), [("NUM", "N", 6)], [[1]])
    with pytest.raises(GisError, match="campo US non trovato; campi: NUM"):
        build(Gis(layers=[Layer("US", us, "us", "US")]), tmp_path / "a")
    with pytest.raises(GisError, match="sconosciuto"):
        build(Gis(crs="EPSG:9999", layers=[]), tmp_path / "b")


def test_image_extent_rejects_rotation(tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 10, 10))
    world = tmp_path / "a.pgw"
    world.write_text("1\n0.1\n0\n-1\n0\n0\n")
    with pytest.raises(GisError, match="ruotata"):
        image_extent(image, world)


def test_config(tmp_path, monkeypatch):
    from lynx.pipeline.project import ConfigError, load_gis

    class Project:
        def path(self, value):
            return tmp_path / value

    gis = load_gis(Project(), "x", {"site": "site/2", "layers": [{"name": "Saggi", "file": "s.shp", "kind": "saggi",
                                                                    "field": "SAGGIO"}]})
    assert gis.crs == "EPSG:3004" and gis.layers[0].file == tmp_path / "s.shp"
    with pytest.raises(ConfigError, match="kind"):
        load_gis(Project(), "x", {"layers": [{"file": "a.shp", "kind": "poligoni"}]})
    with pytest.raises(ConfigError, match="unknown key"):
        load_gis(Project(), "x", {"layers": [{"file": "a.shp", "colore": "red"}]})


# --- GeoPackage ---------------------------------------------------------------------------------------

import sqlite3  # noqa: E402

from lynx.gis import read_geopackage  # noqa: E402


def gpkg_blob(wkb: bytes, srs: int = 3004) -> bytes:
    return b"GP" + bytes([0, 0b00000011]) + struct.pack("<i", srs) + struct.pack("<4d", 0, 10, 0, 10) + wkb


def wkb_polygon(rings, z=False) -> bytes:
    out = struct.pack("<BI", 1, 1003 if z else 3) + struct.pack("<I", len(rings))
    for ring in rings:
        out += struct.pack("<I", len(ring)) + b"".join(struct.pack("<3d" if z else "<2d", *p, *((1.5,) if z else ()))
                                                       for p in ring)
    return out


def wkb_multipoint(points) -> bytes:
    return struct.pack("<BI", 1, 4) + struct.pack("<I", len(points)) + b"".join(
        struct.pack("<BI2d", 1, 1, *p) for p in points)


def make_gpkg(path: Path, srs: int = 3004) -> None:
    db = sqlite3.connect(path)
    db.executescript(f"""
        CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT, srs_id INTEGER PRIMARY KEY, organization TEXT,
            organization_coordsys_id INTEGER, definition TEXT, description TEXT);
        INSERT INTO gpkg_spatial_ref_sys VALUES ('Monte Mario', {srs}, 'EPSG', {srs}, '', '');
        CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, data_type TEXT, identifier TEXT, description TEXT,
            last_change TEXT, min_x REAL, min_y REAL, max_x REAL, max_y REAL, srs_id INTEGER);
        CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, geometry_type_name TEXT,
            srs_id INTEGER, z INTEGER, m INTEGER);
        CREATE TABLE us (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB, US INTEGER, DESCR TEXT);
        CREATE TABLE saggi (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom BLOB, SAGGIO TEXT);
        INSERT INTO gpkg_contents (table_name, data_type) VALUES ('us', 'features'), ('saggi', 'features'),
            ('ortofoto', 'tiles');
        INSERT INTO gpkg_geometry_columns VALUES ('us', 'geom', 'POLYGON', {srs}, 1, 0),
            ('saggi', 'geom', 'MULTIPOINT', {srs}, 0, 0);
        CREATE TABLE gpkg_tile_matrix_set (table_name TEXT, srs_id INTEGER, min_x REAL, min_y REAL, max_x REAL, max_y REAL);
        CREATE TABLE gpkg_tile_matrix (table_name TEXT, zoom_level INTEGER, matrix_width INTEGER, matrix_height INTEGER,
            tile_width INTEGER, tile_height INTEGER, pixel_x_size REAL, pixel_y_size REAL);
        CREATE TABLE ortofoto (id INTEGER PRIMARY KEY, zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);
        INSERT INTO gpkg_tile_matrix_set VALUES ('ortofoto', {srs}, 0, 0, 512, 512);
        INSERT INTO gpkg_tile_matrix VALUES ('ortofoto', 3, 1, 1, 256, 256, 2.0, 2.0),
            ('ortofoto', 4, 2, 2, 256, 256, 1.0, 1.0), ('ortofoto', 9, 4, 4, 256, 256, 0.5, 0.5);
    """)
    db.execute("INSERT INTO us (geom, US, DESCR) VALUES (?, 1043, 'Crollo')", (gpkg_blob(wkb_polygon([SQUARE], z=True)),))
    db.execute("INSERT INTO us (geom, US, DESCR) VALUES (NULL, 1044, 'senza geometria')")
    db.execute("INSERT INTO saggi (geom, SAGGIO) VALUES (?, 'SAS 1')", (gpkg_blob(wkb_multipoint([(1, 2), (3, 4)])),))
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    for zoom, col, row in ((3, 0, 0), (4, 0, 0), (4, 1, 1)):
        db.execute("INSERT INTO ortofoto (zoom_level, tile_column, tile_row, tile_data) VALUES (?, ?, ?, ?)",
                   (zoom, col, row, png))
    db.commit()
    db.close()


def test_geopackage_vector(tmp_path):
    path = tmp_path / "scavo.gpkg"
    make_gpkg(path)
    features, crs = read_geopackage(path, "us")
    assert crs == "EPSG:3004"
    assert len(features) == 1 and features[0]["properties"] == {"US": 1043, "DESCR": "Crollo"}
    assert features[0]["geometry"]["type"] == "Polygon"
    assert features[0]["geometry"]["coordinates"][0][0] == [0, 0, 1.5]
    multipoint, _ = read_geopackage(path, "saggi")
    assert multipoint[0]["geometry"] == {"type": "MultiPoint", "coordinates": [[1, 2], [3, 4]]}
    with pytest.raises(GisError, match="2 layer vettoriali .*saggi, us.*layer:"):
        read_geopackage(path)
    with pytest.raises(GisError, match="layer strade non trovato"):
        read_geopackage(path, "strade")


def test_geopackage_in_build_with_tiles_and_other_crs(tmp_path):
    path = tmp_path / "scavo.gpkg"
    make_gpkg(path, srs=32633)
    gis = Gis(layers=[Layer("US", path, "us", "US", layer="us"),
                      Layer("Ortofoto", path, "raster", transparent_white=240)])
    manifest = build(gis, tmp_path / "out")
    us, orto = manifest["layers"]
    assert orto["transparent_white"] == 240 and "transparent_white" not in us
    assert us["crs"] == "EPSG:32633" and "EPSG:32633" in manifest["proj4_defs"]
    assert us["count"] == 1
    feature = json.loads((tmp_path / "out" / "us.geojson").read_text())["features"][0]
    assert feature["properties"]["_us"] == "1043"
    assert orto["type"] == "tiles" and orto["url"] == "ortofoto/{z}/{x}/{y}.png"
    assert orto["resolutions"] == [2.0, 1.0]           # only the levels with tiles; level 9 is empty
    assert orto["origin"] == [0, 512] and orto["tile_size"] == [256, 256] and orto["tiles"] == 3
    assert (tmp_path / "out" / "ortofoto" / "1" / "1" / "1.png").is_file()
    assert manifest["extent"] is None                    # all layers in another crs than crs:


def test_not_a_geopackage(tmp_path):
    path = tmp_path / "x.gpkg"
    path.write_bytes(b"not sqlite at all" * 10)
    with pytest.raises(GisError, match="non è un GeoPackage"):
        read_geopackage(path)


def test_describe(tmp_path):
    from lynx.gis import describe

    path = tmp_path / "scavo.gpkg"
    make_gpkg(path)
    text = describe(path)
    assert "layer: us   (vettoriale, EPSG:3004)" in text and "campo US" in text and "1043" in text
    assert "layer: ortofoto   (raster a tile, EPSG:3004)" in text


def test_prefix(tmp_path):
    path = tmp_path / "scavo.gpkg"
    make_gpkg(path)
    build(Gis(layers=[Layer("Saggi", path, "saggi", "SAGGIO", layer="saggi", prefix="Saggio ")]), tmp_path / "out")
    feature = json.loads((tmp_path / "out" / "saggi.geojson").read_text())["features"][0]
    assert feature["properties"]["_saggio"] == "Saggio SAS 1"


# --- raster inspection ---------------------------------------------------------------------------------

def write_tiff(path: Path, width=1000, height=500, bands=3, bits=8, sample_format=1, tiled=False, overviews=0,
               epsg=3004, georef=True, compression=1) -> None:
    """A little-endian TIFF with the tags read by read_tiff (no real pixel data)."""

    def ifd(tags, next_offset, start):
        entries, extra = b"", b""
        data_start = start + 2 + 12 * len(tags) + 4
        for tag, kind, values in sorted(tags):
            fmt = {3: "H", 4: "I", 12: "d"}[kind]
            data = struct.pack("<" + fmt * len(values), *values)
            if len(data) <= 4:
                field = data.ljust(4, b"\0")
            else:
                field = struct.pack("<I", data_start + len(extra))
                extra += data
            entries += struct.pack("<HHI", tag, kind, len(values)) + field
        return struct.pack("<H", len(tags)) + entries + struct.pack("<I", next_offset) + extra

    def tags(w, h):
        t = [(256, 4, [w]), (257, 4, [h]), (258, 3, [bits] * bands), (259, 3, [compression]), (277, 3, [bands]),
             (339, 3, [sample_format] * bands)]
        t += [(322, 3, [256]), (323, 3, [256])] if tiled else [(273, 4, [0]), (278, 4, [h])]
        return t

    main = tags(width, height)
    if georef:
        main += [(33550, 12, [0.05, 0.05, 0.0]), (33922, 12, [0, 0, 0, 2536000.0, 4570100.0, 0]),
                 (34735, 3, [1, 1, 0, 2, 1024, 0, 1, 1, 3072, 0, 1, epsg])]
    out = bytearray(b"II*\0" + struct.pack("<I", 8))
    levels = [main] + [tags(width >> (i + 1), height >> (i + 1)) for i in range(overviews)]
    blocks, position = [], 8
    for i, level in enumerate(levels):
        size = len(ifd(level, 0, position))
        blocks.append((level, position))
        position += size
    for i, (level, start) in enumerate(blocks):
        next_offset = blocks[i + 1][1] if i + 1 < len(blocks) else 0
        out += ifd(level, next_offset, start)
    path.write_bytes(bytes(out))


def test_read_tiff_cog(tmp_path):
    from lynx.gis import describe, read_tiff

    path = tmp_path / "orto_cog.tif"
    write_tiff(path, tiled=True, overviews=3, compression=7)
    info = read_tiff(path)
    assert info["width"] == 1000 and info["bands"] == 3 and info["tiled"] and info["overviews"] == 3
    assert info["crs"] == "EPSG:3004" and info["compression"] == "JPEG"
    assert info["extent"] == pytest.approx([2536000.0, 4570075.0, 2536050.0, 4570100.0])
    text = describe(path)
    assert "pronto per il web (COG)" in text and "si può usare così" in text


def test_describe_dem_and_plain_tiff(tmp_path):
    from lynx.gis import describe_folder

    write_tiff(tmp_path / "02_250925_s1_dem.tif", bands=1, bits=32, sample_format=3)
    write_tiff(tmp_path / "02_250925_s1_plan.tif")
    write_tiff(tmp_path / "vecchio.tif", georef=False)
    (tmp_path / "note.txt").write_text("x")
    text = describe_folder(tmp_path)
    assert "DEM / dati" in text and "hillshade" in text
    assert text.count("gdal_translate -of COG") == 3
    assert "georeferenziazione: ASSENTE" in text and "note.txt" not in text
