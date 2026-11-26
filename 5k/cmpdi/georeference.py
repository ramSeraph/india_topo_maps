"""Register CMPDI maps to their printed graticules and export masked Web Mercator COGs."""

import argparse
import csv
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import tempfile

import cv2
import numpy as np
import pymupdf
from shapely.geometry import box, mapping
from pyproj import Transformer
from osgeo import gdal
from cmpdi_cog import cog, verify_cog
from coalfields import boundaries, polygonal

from cmpdi_grid import (
    code_for_bounds,
    graticule,
    read_sheet_id,
    sheet_bounds,
    vector_frame,
)

gdal.UseExceptions()
cv2.setNumThreads(1)
BASE = Path(__file__).resolve().parent
FIELD_NAMES = {"HASDO": "HASDO_ARAND", "TATAPANI": "TATAPANI_RAMKOLA"}


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(data, f, allow_nan=False)
        f.write("\n")
    os.replace(f.name, path)


@lru_cache
def auranga_index():
    # Transcribed from the red project-sheet numbers in AURANGA_INDEX.pdf.
    with (BASE / "auranga_index.csv").open() as f:
        rows = csv.reader(f)
        west_values = list(map(float, next(rows)[1:]))
        cells = {}
        for north, *numbers in rows:
            for west, number in zip(west_values, numbers, strict=True):
                if number:
                    cells[int(number)] = [
                        west,
                        round(float(north) - 0.025, 6),
                        round(west + 0.025, 6),
                        float(north),
                    ]
    if set(cells) != set(range(1, 66)):
        raise ValueError("Incomplete Auranga index")
    return cells


@lru_cache
def project_index():
    cells = {}
    with (BASE / "project_index_rows.csv").open() as f:
        for row in csv.DictReader(f):
            north = float(row["north"])
            for col, number in enumerate(row["sheet_numbers_west_to_east"].split()):
                if number == "-":
                    continue
                west = float(row["west"]) + col / 40
                key = (row["field"], int(number))
                if key in cells:
                    raise ValueError(f"Duplicate project index entry {key}")
                cells[key] = [
                    round(west, 6),
                    round(north - 0.025, 6),
                    round(west + 0.025, 6),
                    north,
                ]
    return cells


def pdf_grid(path, bounds, page):
    ds = gdal.OpenEx(str(path), open_options=["DPI=72"])
    if not ds.GetSpatialRef() or not ds.GetMetadataItem("NEATLINE"):
        return None
    if page.rotation or page.mediabox.x0 or page.mediabox.y0:
        return None
    to_pdf = Transformer.from_crs(4326, ds.GetProjection(), always_xy=True)
    inverse = gdal.InvGeoTransform(ds.GetGeoTransform())
    w, s, e, n = bounds
    pts = [
        gdal.ApplyGeoTransform(inverse, *to_pdf.transform(lon, lat))
        for lon, lat in [(w, n), (w, s), (e, s), (e, n)]
    ]
    # GDAL rasterizes the MediaBox, MuPDF displays the CropBox.
    return np.array(pts) - [page.cropbox.x0, page.cropbox.y0]


def inspect_sheet(path, field, args):
    with pymupdf.open(path) as doc:
        if len(doc) != 1:
            raise ValueError("Expected one map page")
        page = doc[0]
        number = int(path.stem.rsplit("_", 1)[1])
        indexed = (
            auranga_index()[number]
            if field == "AURANGA"
            else project_index().get((field, number))
        )
        if field == "UMRER" and indexed is not None:
            # Outlined titles confuse I, L, 1 and 0. The combined Bhander/Umrer
            # index explicitly labels each released cell with its Open Series code.
            bounds = indexed
            code = code_for_bounds(bounds)
            method = "Bhander and Umrer project index"
        else:
            try:
                code, method = read_sheet_id(page)
                bounds = sheet_bounds(code)
            except ValueError:
                if indexed is None:
                    raise
                bounds = indexed
                code = code_for_bounds(bounds)
                method = f"{field} project index"
            if indexed is not None and bounds != indexed:
                raise ValueError(
                    f"Printed title {code} disagrees with {field} project index: {indexed}"
                )
        prior = pdf_grid(path, bounds, page)

        def geo_error(corners):
            if prior is not None:
                return round(
                    float(np.linalg.norm(np.asarray(corners) - prior, axis=1).max()), 3
                )

        try:
            corners, quality = graticule(page, prior)
            error = geo_error(corners)
            if error is not None and error > 3:
                raise ValueError("Raster fit displaced from the GeoPDF")
            registration = "Printed graticule"
        except ValueError:
            corners, quality = vector_frame(page, bounds, prior)
            registration = "Printed vector frame"
            error = geo_error(corners)
            if error is not None and error > 3:
                raise ValueError(
                    f"Measured vector frame differs from GeoPDF by {error} pt"
                )
        else:
            # A faint outer line may be extrapolated from the interior lattice.
            # Check the physical border at nominal scale first, then allow a
            # scaled PDF if its vector lines pass through the fitted corners.
            if prior is None:
                for reference in (None, corners):
                    try:
                        frame, frame_quality = vector_frame(page, bounds, reference)
                    except ValueError:
                        continue
                    difference = np.linalg.norm(
                        np.asarray(frame) - corners, axis=1
                    ).max()
                    if difference > 8:
                        raise ValueError("Independent frame displaced from graticule")
                    if difference > 2:
                        corners, quality = frame, frame_quality
                        registration = "Printed vector frame"
                    break
        size = [page.rect.width, page.rect.height]
    region = box(*bounds)
    covered = region.intersection(boundaries(args.kmz)[field])
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    return {
        "name": path.name,
        "source_sha256": digest,
        "field": field,
        "code": code,
        "title_source": method,
        "bounds": bounds,
        "corners_pt": corners,
        "page_size_pt": size,
        "graticule": quality,
        "registration": registration,
        "kmz_fraction": round(covered.area / region.area, 9),
        "geopdf_max_difference_pt": error,
    }


def field_name(name):
    prefix = Path(name).stem.rsplit("_", 1)[0].upper()
    return FIELD_NAMES.get(prefix, prefix)


def process(job):
    row, args = job
    name = row["name"]
    try:
        path = args.raw / name
        if path.stat().st_size != int(row["size"]):
            raise ValueError("Source size differs from release listing")
        stem = path.stem
        field = field_name(name)
        control = args.output / "controls" / (stem + ".json")
        if args.action == "detect":
            if not control.exists() or args.redo:
                save(control, inspect_sheet(path, field, args))
        else:
            entry = json.loads(control.read_text())
            coverage = box(*entry["bounds"])
            if args.clip == "coalfield":
                coverage = polygonal(coverage.intersection(boundaries(args.kmz)[field]))
            if args.action == "export":
                cog(path, entry, coverage, args, masked_from=row.get("masked_from"))
            else:
                return (
                    name,
                    verify_cog(
                        args.output / args.clip / (stem + ".tif"), entry, coverage, args
                    ),
                    None,
                )
        return name, None, None
    except Exception as exc:
        return name, None, f"{type(exc).__name__}: {exc}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["detect", "export", "verify", "catalog"])
    parser.add_argument(
        "names", nargs="*", help="Release filenames or stems (default: Auranga)"
    )
    parser.add_argument(
        "--field",
        type=str.upper,
        default="AURANGA",
        help="Release filename prefix to process when no filenames are given",
    )
    parser.add_argument("--raw", type=Path, default=Path("data/raw"))
    parser.add_argument(
        "--listing",
        type=Path,
        default=BASE / "source_sheets.csv",
    )
    parser.add_argument(
        "--kmz", type=Path, default=Path("data/CMPDI_INDEX/CMPDI_INDEX.kmz")
    )
    parser.add_argument("--soi-fonts", type=Path, default=Path("data/SOI_FONTS"))
    parser.add_argument("--output", type=Path, default=Path("export"))
    parser.add_argument("--clip", choices=["coalfield", "sheet"], default="coalfield")
    parser.add_argument("--jobs", "-j", type=int, default=1)
    parser.add_argument("--redo", action="store_true")
    args = parser.parse_args()
    with args.listing.open() as f:
        rows = list(csv.DictReader(f))
    wanted = {Path(n).stem for n in args.names}
    jobs = [
        (row, args)
        for row in rows
        if (
            Path(row["name"]).stem in wanted
            if wanted
            else row["name"].rsplit("_", 1)[0].upper() == args.field
        )
    ]
    if not jobs:
        parser.error("No matching release sheets")
    if wanted - {Path(row["name"]).stem for row, _ in jobs}:
        parser.error("Unknown sheet name")
    if args.action == "catalog":
        fields = {field_name(row["name"]) for row, _ in jobs}
        features = [
            {"type": "Feature", "properties": {"field": k}, "geometry": mapping(v)}
            for k, v in boundaries(args.kmz).items()
            if k in fields
        ]
        save(
            args.output / "coalfields.geojson",
            {"type": "FeatureCollection", "features": features},
        )
        features = []
        for row, _ in jobs:
            name = row["name"]
            control = args.output / "controls" / (Path(name).stem + ".json")
            if control.exists():
                entry = json.loads(control.read_text())
                features.append(
                    {
                        "type": "Feature",
                        "properties": entry,
                        "geometry": mapping(box(*entry["bounds"])),
                    }
                )
        save(
            args.output / "sheets.geojson",
            {"type": "FeatureCollection", "features": features},
        )
        print(f"{len(features)}/{len(jobs)} sheets")
        return int(len(features) != len(jobs))
    errors = {}
    verified = []
    with ProcessPoolExecutor(args.jobs) as pool:
        for i, (name, record, error) in enumerate(pool.map(process, jobs), 1):
            if error:
                errors[name] = error
                print(name, error, flush=True)
            if record:
                verified.append(record)
            if i % 50 == 0:
                print(f"{i}/{len(jobs)}, {len(errors)} errors", flush=True)
    print(f"{len(jobs)-len(errors)}/{len(jobs)} {args.action}", flush=True)
    if not wanted and not errors and args.action == "verify":
        save(args.output / args.clip / "verification.json", verified)
        files = [
            (args.output / args.clip / Path(row["name"]).with_suffix(".tif")).resolve()
            for row, _ in jobs
        ]
        mosaic = args.output / args.clip / "mosaic.vrt"
        with gdal.BuildVRT(str(mosaic.resolve()), [str(p) for p in files]) as ds:
            if ds.RasterCount != 3:
                raise ValueError("Expected an RGB mosaic")
    if not wanted:
        save(args.output / f"{args.action}-{args.clip}-errors.json", errors)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
