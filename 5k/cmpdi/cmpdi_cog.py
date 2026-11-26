"""Font-aware page rendering and a tiled COG on the shared Web Mercator grid."""

import hashlib
import json
import math
import os
import shlex
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
import pymupdf
from osgeo import gdal
from pyproj import Transformer
from shapely import distance, from_wkb, points, transform
from shapely.geometry import box, mapping
from topo_map_processor.processor import TopoMapProcessor

DPI = 300
QUALITY = 85
WORLD = math.pi * 6378137
RES = 2 * WORLD / (256 * 2**18)
# macOS ImageIO requires at least one decoded 256 × 256 RGB tile's worth of
# file bytes, even when JPEG compression makes the whole COG smaller.
MIN_PREVIEW_BYTES = 256 * 256 * 3


def pad_small_cog(path):
    if path.stat().st_size < MIN_PREVIEW_BYTES:
        with path.open("r+b") as stream:
            stream.truncate(MIN_PREVIEW_BYTES)


@lru_cache
def font_files(soi):
    fonts = {p.stem: p for p in soi.iterdir() if p.suffix.lower() == ".ttf"}
    for name in ("DGNSymbols", "DGNSymbols_new"):
        fonts[name] = Path(__file__).parent / "fonts" / (name + ".ttf")
    for name in ("SOI", "DGNSymbols", "DGNSymbols_new"):
        if not fonts[name].is_file():
            raise FileNotFoundError(name)
    return fonts


def render(path, points, fonts, ppm):
    # Attach the exact same-named font programs to missing resources in memory.
    # Reload the PDF after substitution so MuPDF discards its font caches.
    installed = {}
    with pymupdf.open(path) as original:
        for xref, ext, kind, name, *_ in original[0].get_fonts(full=True):
            if ext != "n/a" or name not in fonts or xref in installed:
                continue
            key, value = original.xref_get_key(xref, "FontDescriptor")
            if key != "xref" or kind != "TrueType":
                raise ValueError(f"Unsupported missing {name} font descriptor")
            data = fonts[name].read_bytes()
            stream = original.get_new_xref()
            original.update_object(stream, "<<>>")
            original.update_stream(stream, data)
            original.xref_set_key(stream, "Length1", str(len(data)))
            descriptor = original.get_new_xref()
            original.update_object(
                descriptor, original.xref_object(int(value.split()[0]))
            )
            original.xref_set_key(descriptor, "FontFile2", f"{stream} 0 R")
            original.xref_set_key(xref, "FontDescriptor", f"{descriptor} 0 R")
            installed[xref] = (name, hashlib.sha256(data).hexdigest())
        copy = original.tobytes()
    with pymupdf.open(stream=copy, filetype="pdf") as doc:
        for xref, (name, expected) in installed.items():
            if hashlib.sha256(doc.extract_font(xref)[3]).hexdigest() != expected:
                raise ValueError(f"Incorrect font program for {name}")
        xy = np.array(points)
        lo, hi = xy.min(axis=0) - 2, xy.max(axis=0) + 2
        scale = DPI / 72
        pix = doc[0].get_pixmap(
            matrix=pymupdf.Matrix(scale, scale),
            clip=pymupdf.Rect(*lo, *hi),
            colorspace=pymupdf.csRGB,
            alpha=False,
        )
        pix.save(str(ppm))
        return (xy * scale - [pix.x, pix.y]).tolist(), dict(installed.values())


class CMPDIProcessor(TopoMapProcessor):
    def __init__(self, path, corners, ring):
        super().__init__(path, {}, ring)
        self.mapbox_corners = corners
        self.export_resampling_method = "nearest"

    def get_corners(self):
        return self.mapbox_corners

    def run_external(self, cmd):
        # The parent export uses shell strings. It receives only fixed temporary
        # basenames in the subprocess working directory below.
        subprocess.run(
            shlex.split(cmd), cwd=self.scratch, check=True, stdout=subprocess.DEVNULL
        )


def cog(path, entry, coverage, args, *, masked_from=None):
    dest = args.output / args.clip / (path.stem + ".tif")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not args.redo:
        pad_small_cog(dest)
        return
    if coverage.is_empty or coverage.area == 0:
        raise ValueError("Empty coalfield intersection")
    clip = args.clip
    if clip == "coalfield" and masked_from == "sheet":
        # These published masked assets used the full-sheet COG, including its metadata.
        frame = box(*entry["bounds"])
        if not coverage.equals(frame):
            raise ValueError(f"Published full-sheet mask no longer covers {path.name}")
        coverage = frame
        clip = "sheet"
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != entry["source_sha256"]:
            raise ValueError("Source changed since graticule measurement")
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        scratch = Path(folder).resolve()
        full = args.output / "sheet" / dest.name
        control = args.output / "controls" / (path.stem + ".json")
        if (
            args.clip == "coalfield"
            and masked_from != "coalfield"
            and not args.redo
            and coverage.equals(box(*entry["bounds"]))
            and full.is_file()
            and full.stat().st_mtime_ns >= control.stat().st_mtime_ns
        ):
            with gdal.Open(str(full)) as ds:
                if (
                    ds.GetMetadataItem("SOURCE_SHA256") != entry["source_sha256"]
                    or ds.GetMetadataItem("SHEET_ID") != entry["code"]
                    or ds.GetMetadataItem("CLIP") != "sheet"
                ):
                    raise ValueError(f"Full sheet has incompatible metadata: {full}")
            # The two products have exactly the same footprint and raster.
            # Replacing a product later leaves the other directory entry valid.
            try:
                os.link(full, scratch / "result.tif")
            except OSError:
                shutil.copyfile(full, scratch / "result.tif")
            os.replace(scratch / "result.tif", dest)
            return
        pixels, used = render(
            path, entry["corners_pt"], font_files(args.soi_fonts), scratch / "page.ppm"
        )
        w, s, e, n = entry["bounds"]
        ring = [[w, n], [w, s], [e, s], [e, n], [w, n]]
        processor = CMPDIProcessor(path, pixels, ring)
        processor.scratch = scratch
        gcps = [
            gdal.GCP(lon, lat, 0, x, y) for (x, y), (lon, lat) in processor.get_gcps()
        ]
        ds = gdal.Translate(
            str(scratch / "source.vrt"),
            str(scratch / "page.ppm"),
            format="VRT",
            GCPs=gcps,
            outputSRS="EPSG:4326",
        )
        ds = None
        (scratch / "cut.geojson").write_text(
            json.dumps(
                {"type": "Feature", "properties": {}, "geometry": mapping(coverage)}
            )
        )
        merc = Transformer.from_crs(4326, 3857, always_xy=True)
        projected = transform(
            coverage, lambda xy: np.column_stack(merc.transform(xy[:, 0], xy[:, 1]))
        )
        x0, y0, x1, y1 = projected.bounds
        tile = RES * 256
        # A positive-area sliver can fit between pixel centres. For these tiny
        # cutlines retain touched source pixels, then verify against the actual
        # projected boundary at output resolution.
        subpixel = projected.area < RES**2
        bounds = [
            math.floor((x0 + WORLD) / tile) * tile - WORLD,
            WORLD - math.ceil((WORLD - y0) / tile) * tile,
            math.ceil((x1 + WORLD) / tile) * tile - WORLD,
            WORLD - math.floor((WORLD - y1) / tile) * tile,
        ]
        ds = gdal.Warp(
            str(scratch / "warp.vrt"),
            str(scratch / "source.vrt"),
            format="VRT",
            dstSRS="EPSG:3857",
            outputBounds=bounds,
            xRes=RES,
            yRes=RES,
            tps=True,
            dstAlpha=True,
            resampleAlg="bilinear",
            errorThreshold=0,
            cutlineDSName=str(scratch / "cut.geojson"),
            warpOptions=["CUTLINE_ALL_TOUCHED=TRUE"] if subpixel else [],
        )
        ds.SetMetadata(
            {
                "SOURCE_SHEET": path.name,
                "SOURCE_SHA256": entry["source_sha256"],
                "SHEET_ID": entry["code"],
                "CLIP": clip,
                "RENDER_DPI": str(DPI),
                "FONT_SHA256": json.dumps(used, sort_keys=True),
                "PROCESSOR": "topo_map_processor",
                **({"SUBPIXEL_CUTLINE": "ALL_TOUCHED"} if subpixel else {}),
            }
        )
        ds = None
        processor.export_gtiff("warp.vrt", "result.tif", QUALITY)
        with gdal.Open(str(scratch / "result.tif")) as result:
            if (
                result.GetMetadata("IMAGE_STRUCTURE").get("LAYOUT") != "COG"
                or result.GetSpatialRef().GetAuthorityCode(None) != "3857"
                or abs(result.GetGeoTransform()[1] - RES) > 1e-7
                or result.GetRasterBand(1).GetMaskFlags() & gdal.GMF_PER_DATASET == 0
            ):
                raise ValueError("Invalid COG grid or internal mask")
        pad_small_cog(scratch / "result.tif")
        os.replace(scratch / "result.tif", dest)


def verify_cog(path, entry, coverage, args):
    from osgeo import ogr, osr

    with gdal.Open(str(path)) as ds:
        band = ds.GetRasterBand(1)
        gt = ds.GetGeoTransform()
        clip = ds.GetMetadataItem("CLIP")
        matches_clip = clip == args.clip or (
            args.clip == "coalfield"
            and clip == "sheet"
            and coverage.equals(box(*entry["bounds"]))
        )
        if (
            path.stat().st_size < MIN_PREVIEW_BYTES
            or not matches_clip
            or ds.GetMetadata("IMAGE_STRUCTURE").get("LAYOUT") != "COG"
            or ds.GetSpatialRef().GetAuthorityCode(None) != "3857"
            or not np.allclose(
                [gt[1], gt[2], gt[4], gt[5]], [RES, 0, 0, -RES], atol=1e-8, rtol=0
            )
            or (
                max(ds.RasterXSize, ds.RasterYSize) > 256
                and not band.GetOverviewCount()
            )
            or not band.GetMaskFlags() & gdal.GMF_PER_DATASET
            or any(
                ds.GetMetadataItem(k) != v
                for k, v in {
                    "SOURCE_SHA256": entry["source_sha256"],
                    "SOURCE_SHEET": entry["name"],
                    "SHEET_ID": entry["code"],
                }.items()
            )
        ):
            raise ValueError(f"Invalid COG or source metadata: {path}")
        fonts = json.loads(ds.GetMetadataItem("FONT_SHA256"))
        local = font_files(args.soi_fonts)
        with pymupdf.open(args.raw / entry["name"]) as pdf:
            expected_fonts = {
                name
                for _, ext, _, name, *_ in pdf[0].get_fonts(full=True)
                if ext == "n/a" and name in local
            }
        if set(fonts) != expected_fonts or any(
            hashlib.sha256(local[k].read_bytes()).hexdigest() != v
            for k, v in fonts.items()
        ):
            raise ValueError(f"Font digest mismatch: {path}")
        geo = osr.SpatialReference()
        geo.ImportFromEPSG(4326)
        geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        geom = ogr.CreateGeometryFromWkb(coverage.wkb)
        geom.AssignSpatialReference(geo)
        geom.TransformTo(ds.GetSpatialRef())
        vector = ogr.GetDriverByName("Memory").CreateDataSource("")
        layer = vector.CreateLayer("expected", ds.GetSpatialRef())
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(geom)
        layer.CreateFeature(feature)
        raster = gdal.GetDriverByName("MEM").Create(
            "", ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte
        )
        raster.SetGeoTransform(gt)
        raster.SetProjection(ds.GetProjection())
        gdal.RasterizeLayer(raster, [1], layer, burn_values=[255])
        expect = raster.ReadAsArray()
        actual = band.GetMaskBand().ReadAsArray()
        # At thin polygon tips the nearest valid raster cell can be several
        # pixels away. Measure disagreements against the actual vector edge.
        projected = from_wkb(bytes(geom.ExportToWkb()))
        left, bottom, right, top = projected.bounds
        if (
            left < gt[0] - 1e-6
            or right > gt[0] + ds.RasterXSize * RES + 1e-6
            or top > gt[3] + 1e-6
            or bottom < gt[3] - ds.RasterYSize * RES - 1e-6
            or not actual.any()
        ):
            raise ValueError(f"Missing footprint in {path}")
        rows, cols = np.nonzero(expect != actual)
        furthest = 0.0
        if len(rows):
            centres = points(gt[0] + (cols + 0.5) * RES, gt[3] - (rows + 0.5) * RES)
            furthest = float(np.max(distance(centres, projected.boundary)) / RES)
        if furthest > 1:
            raise ValueError(
                f"{path.name}: mask differs {furthest:.2f} pixels from vector edge"
            )
        # Reading a scanline from every tile row forces GDAL to decode each
        # compressed image tile. Include the overview levels used by GIS viewers.
        image_tiles = 0
        for level in range(-1, band.GetOverviewCount()):
            channels = [ds.GetRasterBand(i) for i in (1, 2, 3)]
            if level >= 0:
                channels = [channel.GetOverview(level) for channel in channels]
            first = channels[0]
            width, height = first.GetBlockSize()
            for y in range(0, first.YSize, height):
                for channel in channels:
                    if len(channel.ReadRaster(0, y, first.XSize, 1)) != first.XSize:
                        raise ValueError(f"Incomplete image tile row in {path}")
            image_tiles += math.ceil(first.XSize / width) * math.ceil(
                first.YSize / height
            )
        return {
            "sheet": entry["name"],
            "valid_pixels": int(np.count_nonzero(actual)),
            "edge_pixels_differ": len(rows),
            "max_edge_difference_px": round(furthest, 4),
            "fonts": sorted(fonts),
            "image_tiles_decoded": image_tiles,
        }
