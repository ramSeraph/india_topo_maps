"""Catalog the outputs from verified CMPDI fields and create small sheet previews."""

import argparse
import csv
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree

import numpy as np
from osgeo import gdal
from PIL import Image

from georeference import BASE, auranga_index, field_name, project_index, save


def preview(source, target):
    # Read the full-sheet overview so even a very small coalfield intersection
    # can be seen in the context of the original topography.
    target.parent.mkdir(exist_ok=True, parents=True)
    if target.exists() and target.stat().st_mtime_ns >= source.stat().st_mtime_ns:
        return
    with gdal.Open(str(source)) as ds:
        factor = min(1, 1024 / max(ds.RasterXSize, ds.RasterYSize))
        size = tuple(round(n * factor) for n in (ds.RasterXSize, ds.RasterYSize))
        rgb = ds.ReadAsArray(
            buf_xsize=size[0], buf_ysize=size[1], resample_alg=gdal.GRIORA_Average
        )
        mask = (
            ds.GetRasterBand(1)
            .GetMaskBand()
            .ReadAsArray(buf_xsize=size[0], buf_ysize=size[1])
        )
        rgb[:, mask == 0] = 255
    with NamedTemporaryFile(dir=target.parent, delete=False) as f:
        Image.fromarray(np.moveaxis(rgb, 0, -1)).save(
            f, format="JPEG", quality=84, optimize=True
        )
    os.replace(f.name, target)


def inventory(output, listing):
    with listing.open() as f:
        groups = defaultdict(list)
        for row in csv.DictReader(f):
            groups[row["name"].rsplit("_", 1)[0].lower()].append(row)
    seen = set()
    hashes = {}
    for prefix, rows in sorted(groups.items()):
        folder = output / prefix
        reports = {}
        names = {r["name"] for r in rows}
        expected_sources = {str(Path(n).with_suffix(".tif")) for n in names}
        for clip in ("sheet", "coalfield"):
            verification = json.loads((folder / clip / "verification.json").read_text())
            reports[clip] = {v["sheet"]: v for v in verification}
            vrt = ElementTree.parse(folder / clip / "mosaic.vrt")
            sources = vrt.findall(".//SourceFilename")
            if (
                set(reports[clip]) != names
                or len(verification) != len(rows)
                or {node.text for node in sources} != expected_sources
                or any(node.get("relativeToVRT") != "1" for node in sources)
            ):
                raise ValueError(f"Incomplete {prefix}/{clip} verification")
        rows.sort(key=lambda r: int(Path(r["name"]).stem.rsplit("_", 1)[1]))
        for row in rows:
            name = row["name"]
            stem = Path(name).stem
            number = int(stem.rsplit("_", 1)[1])
            entry = json.loads((folder / "controls" / (stem + ".json")).read_text())
            field = field_name(name)
            indexed = (
                auranga_index()[number]
                if field == "AURANGA"
                else project_index()[field, number]
            )
            cell = (field, *entry["bounds"])
            if (
                entry["name"] != name
                or entry["field"] != field
                or entry["bounds"] != indexed
                or cell in seen
            ):
                raise ValueError(f"Unexpected indexed cell for {name}")
            seen.add(cell)
            record = {
                "field": field,
                "project_sheet": number,
                "source": name,
                "source_url": row["url"],
                "source_sha256": entry["source_sha256"],
                "sheet_id": entry["code"],
                **dict(zip(("west", "south", "east", "north"), indexed, strict=True)),
                "registration": entry.get("registration", "Printed graticule"),
                "geopdf_difference_pt": entry["geopdf_max_difference_pt"],
                "coalfield_fraction": entry["kmz_fraction"],
                "preview": f"previews/{prefix}/{stem}.jpg",
            }
            for clip, checks in reports.items():
                path = folder / clip / (stem + ".tif")
                record[clip] = path.relative_to(output).as_posix()
                stat = path.stat()
                identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
                record[clip + "_bytes"] = stat.st_size
                if identity not in hashes:
                    with path.open("rb") as f:
                        hashes[identity] = hashlib.file_digest(f, "sha256").hexdigest()
                record[clip + "_sha256"] = hashes[identity]
                record[clip + "_image_tiles_decoded"] = checks[name][
                    "image_tiles_decoded"
                ]
                record[clip + "_max_mask_error_px"] = checks[name][
                    "max_edge_difference_px"
                ]
            yield record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("export"))
    parser.add_argument(
        "--listing",
        type=Path,
        default=BASE / "source_sheets.csv",
    )
    parser.add_argument(
        "--check-published",
        action="store_true",
        help="Compare source and masked TIFF SHA-256 values with the pinned publication",
    )
    args = parser.parse_args()
    rows = list(inventory(args.output, args.listing))
    if args.check_published:
        with (BASE / "source_sheets.csv").open() as f:
            expected = {
                r["name"]: (r["sha256"], r["masked_sha256"]) for r in csv.DictReader(f)
            }
        actual = {
            r["source"]: (r["source_sha256"], r["coalfield_sha256"]) for r in rows
        }
        if expected != actual:
            changed = sorted(
                n
                for n in expected.keys() | actual.keys()
                if expected.get(n) != actual.get(n)
            )
            raise ValueError(f"Published source or masked TIFF differs: {changed}")
    for row in rows:
        preview(args.output / row["sheet"], args.output / row["preview"])
    with NamedTemporaryFile(mode="w", dir=args.output, newline="", delete=False) as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    os.replace(f.name, args.output / "release.csv")
    fields = sorted({r["sheet"].split("/")[0] for r in rows})
    for field in fields:
        mosaic = args.output / field / "coalfield/mosaic.vrt"
        target = args.output / field / "overview.png"
        with gdal.config_option("GDAL_PAM_ENABLED", "NO"):
            with gdal.Open(str(mosaic)) as source:
                size = (
                    "1600 0" if source.RasterXSize >= source.RasterYSize else "0 1600"
                )
                with gdal.Translate(
                    str(target),
                    source,
                    options=f"-of PNG -outsize {size} -r average -b 1 -b 2 -b 3 -b mask -colorinterp red,green,blue,alpha",
                ):
                    pass
    for layer in ("sheets", "coalfields"):
        features = []
        for field in fields:
            features.extend(
                json.loads((args.output / field / (layer + ".geojson")).read_text())[
                    "features"
                ]
            )
        if len(features) != (len(rows) if layer == "sheets" else len(fields)):
            raise ValueError(f"Incomplete {layer} layer")
        save(
            args.output / (layer + ".geojson"),
            {"type": "FeatureCollection", "features": features},
        )
    print(f"{len(rows)} sheets in {len(fields)} fields", flush=True)


if __name__ == "__main__":
    main()
