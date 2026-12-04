"""Rebuild an Indian Atlas COG from an accepted edition's saved native raster."""

import argparse
import base64
import gzip
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import cv2
from osgeo import gdal, osr
from georeferencing import registration
import render_atlas_book_edges as walker

ROOT = Path(__file__).resolve().parent
DEFLATE = [
    "BLOCKSIZE=512",
    "COMPRESS=DEFLATE",
    "PREDICTOR=YES",
    "OVERVIEW_RESAMPLING=AVERAGE",
]
WEBP = [
    "BLOCKSIZE=512",
    "COMPRESS=WEBP",
    "QUALITY=100",
    "OVERVIEW_QUALITY=100",
    "OVERVIEW_RESAMPLING=AVERAGE",
    "NUM_THREADS=2",
]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checked(path, spec):
    if path is None:
        raise ValueError(f"Supply the input with SHA-256 {spec['sha256']} at {spec}")
    if digest(path) != spec["sha256"]:
        raise ValueError(f"Wrong SHA-256 for {path}. Expected {spec['sha256']}")
    return path.resolve()


def dataset(path, grid, options):
    ds = gdal.GetDriverByName("GTiff").Create(
        str(path), *grid["size"], 4, gdal.GDT_Byte, options=options
    )
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(3857)
    ds.SetProjection(crs.ExportToWkt())
    ds.SetGeoTransform(grid["gt"])
    for band, color in enumerate(
        [gdal.GCI_RedBand, gdal.GCI_GreenBand, gdal.GCI_BlueBand, gdal.GCI_AlphaBand], 1
    ):
        ds.GetRasterBand(band).SetColorInterpretation(color)
    if grid.get("metadata"):
        ds.SetMetadata(
            {k: v for k, v in grid["metadata"].items() if k != "AREA_OR_POINT"}
        )
    return ds


def book(recipe, source, tmp):
    model = dict(
        recipe["model"], source=str(source), source_sha256=recipe["input"]["sha256"]
    )
    for name in ("table", "affine_reference", "dataset", "frame_config"):
        model[name] = name + ".json"
        (tmp / model[name]).write_text(json.dumps(recipe[name]))
    # Some distributed native repairs are lossless WebP TIFFs that OpenCV cannot decode.
    # Decode with GDAL and feed the same native RGB samples to the Walker renderer.
    native = gdal.Open(str(source))
    if native.GetMetadata("IMAGE_STRUCTURE").get("COMPRESSION") == "WEBP":
        if native.GetDriver().ShortName == "GTiff":
            readable = tmp / "native.tif"
            gdal.Translate(
                str(readable),
                native,
                format="GTiff",
                bandList=list(range(1, 5 if model.get("preserve_source_alpha") else 4)),
                creationOptions=["TILED=YES", "INTERLEAVE=PIXEL"],
            )
            model["source"] = str(readable)
            model["source_sha256"] = digest(readable)
    native = None
    directory = tmp / "model" / "sheet"
    directory.mkdir(parents=True)
    (directory / "model.json").write_text(json.dumps(model))
    walker.ROOT = tmp
    walker.OUT = directory.parent
    walker.REVIEW = tmp / "out"
    walker.render(
        "sheet", raster_metadata=recipe.get("main_grid", recipe["grid"]).get("metadata")
    )
    return walker.REVIEW / "sheet" / "all-edges-3857.cog.tif"


def registered(recipe, source, tmp):
    grid = recipe.get("main_grid", recipe["grid"])
    src = gdal.Open(str(source))
    if src.GetDriver().ShortName == "JPEG":
        src = gdal.Translate(
            str(tmp / "native.tif"),
            src,
            format="GTiff",
            creationOptions=["TILED=YES", "INTERLEAVE=PIXEL"],
        )
    rawpath = tmp / "registration.tif"
    ds = dataset(
        rawpath,
        grid,
        [
            "TILED=YES",
            "BLOCKXSIZE=256",
            "BLOCKYSIZE=256",
            "INTERLEAVE=PIXEL",
            "PHOTOMETRIC=RGB",
        ],
    )
    registration.render(recipe, src, grid, ds)
    ds.FlushCache()
    ds = None
    dest = tmp / "registered.tif"
    gdal.Translate(str(dest), str(rawpath), format="COG", creationOptions=WEBP)
    return dest


def load_recipe(edition, bounds):
    if bounds is None:
        if Path(edition).name != edition:
            raise ValueError("Expected an edition ID")
        with gzip.open(
            ROOT / "georeferencing" / "editions" / (edition + ".json.gz"), "rt"
        ) as f:
            return json.load(f)
    with bounds.open() as f:
        features = json.load(f)["features"]
    feature = next(
        (f for f in features if f["properties"].get("edition_id") == edition), None
    )
    if feature is None:
        raise ValueError(f"{edition} is absent from {bounds}")
    metadata = feature["properties"]["georef_model"]
    blob = base64.b64decode(metadata["config_gzip_base64"], validate=True)
    if hashlib.sha256(blob).hexdigest() != metadata["config_sha256"]:
        raise ValueError("Invalid configuration checksum")
    recipe = json.loads(gzip.decompress(blob))
    if (
        recipe["edition_id"] != edition
        or recipe["cog_sha256"] != feature["properties"]["digest"]
    ):
        raise ValueError("Edition mismatch")
    return recipe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edition")
    parser.add_argument("--bounds", type=Path)
    parser.add_argument(
        "--source", type=Path, help="Native repaired asset or original scan"
    )
    parser.add_argument(
        "--reference",
        type=Path,
        help="Secondary raster listed by --inputs for a composite edition",
    )
    parser.add_argument(
        "--inputs",
        action="store_true",
        help="Print required source locations and checksums",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    r = load_recipe(args.edition, args.bounds)
    extra = r.get("reference_cog")
    if "inset" in r:
        extra = r["inset"].get("mask_reference", r["inset"]["input"])
    if args.inputs:
        print(
            json.dumps(
                {"input": r["input"], **({"reference": extra} if extra else {})},
                indent=2,
            )
        )
        return
    if args.output is None:
        parser.error("supply --output or --inputs")
    if args.output.exists():
        parser.error("output already exists")
    source = checked(args.source, r["input"])
    ref = (
        checked(args.reference if extra and extra != r["input"] else source, extra)
        if extra
        else None
    )
    gdal.UseExceptions()
    cv2.setNumThreads(1)
    with TemporaryDirectory(dir=args.output.resolve().parent) as directory:
        tmp = Path(directory)
        if r["method"] == "walker-tps":
            dst = book(r, source, tmp)
        elif r["method"] == "reference-registration":
            dst = registered(r, source, tmp)
        else:
            from georeferencing.components import eastern_columns

            dst = eastern_columns(r, source, ref, tmp)
        if "inset" in r:
            from georeferencing.components import mosaic_inset

            dst = mosaic_inset(r, source, ref, dst, tmp)
        actual = digest(dst)
        if actual != r["cog_sha256"]:
            raise ValueError(
                f"Rendered SHA-256 {actual}; expected {r['cog_sha256']}. Check the recorded GDAL, OpenCV and numerical library versions."
            )
        os.link(dst, args.output)
        print(actual, args.output)


if __name__ == "__main__":
    main()
