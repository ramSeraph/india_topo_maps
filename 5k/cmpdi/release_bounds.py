"""Build the release's masked sheet footprints using the published TIFF download URLs."""

import argparse
import csv
import json
from pathlib import Path

from shapely.geometry import box, mapping, shape

from coalfields import polygonal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, default=Path("export"))
    parser.add_argument(
        "--listing",
        type=Path,
        required=True,
        help="Consolidated GeoTIFF listing_files.csv",
    )
    parser.add_argument("--output", type=Path, default=Path("export/bounds.geojson"))
    args = parser.parse_args()
    with args.listing.open() as f:
        listing = list(csv.DictReader(f))
    published = {r["name"]: r for r in listing}
    with (args.export / "release.csv").open() as f:
        rows = sorted(csv.DictReader(f), key=lambda r: Path(r["coalfield"]).name)
    names = {Path(r["coalfield"]).name for r in rows}
    if (
        len(rows) != len(names)
        or len(listing) != len(names)
        or names != published.keys()
    ):
        raise ValueError("The release listing and verified TIFF inventory differ")
    fields = {
        f["properties"]["field"]: shape(f["geometry"])
        for f in json.loads((args.export / "coalfields.geojson").read_bytes())[
            "features"
        ]
    }
    features = []
    for row in rows:
        path = Path(row["coalfield"])
        asset = published[path.name]
        cell = box(*(float(row[k]) for k in ("west", "south", "east", "north")))
        clipped = polygonal(cell.intersection(fields[row["field"]]))
        if (
            not clipped.is_valid
            or clipped.is_empty
            or int(asset["size"]) != int(row["coalfield_bytes"])
            or abs(clipped.area / cell.area - float(row["coalfield_fraction"])) > 1e-8
        ):
            raise ValueError(f"Invalid footprint or file size for {path.name}")
        props = dict(
            id=path.stem,
            filename=path.name,
            crs="EPSG:4326",
            raster_crs="EPSG:3857",
            digest=row["coalfield_sha256"],
            url=asset["url"],
            field=row["field"],
            project_sheet=int(row["project_sheet"]),
            sheet_id=row["sheet_id"],
            source_url=row["source_url"],
        )
        features.append(
            dict(type="Feature", geometry=mapping(clipped), properties=props)
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            dict(type="FeatureCollection", features=features),
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
