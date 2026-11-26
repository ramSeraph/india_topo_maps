"""Read the WGS84 coalfield cutlines used by the CMPDI sheets and export the full index."""

import argparse
from functools import lru_cache
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from shapely import make_valid
from shapely.geometry import Polygon, mapping
from shapely.ops import unary_union


def polygonal(geom):
    if geom.geom_type == "Polygon":
        return geom
    return unary_union(
        [
            polygonal(p)
            for p in getattr(geom, "geoms", [])
            if p.geom_type in ("Polygon", "MultiPolygon", "GeometryCollection")
        ]
    )


@lru_cache
def boundaries(path):
    with ZipFile(path) as z:
        root = ElementTree.fromstring(z.read("doc.kml"))
    fields = {}
    for mark in root.findall(".//{*}Placemark"):
        name = mark.findtext("{*}name").strip()
        polys = []
        for poly in mark.findall(".//{*}Polygon"):

            def ring(node):
                return [tuple(map(float, s.split(",")[:2])) for s in node.text.split()]

            shell = ring(poly.find("{*}outerBoundaryIs/{*}LinearRing/{*}coordinates"))
            holes = [
                ring(node)
                for node in poly.findall(
                    "{*}innerBoundaryIs/{*}LinearRing/{*}coordinates"
                )
            ]
            polys.append(polygonal(make_valid(Polygon(shell, holes))))
        if name in fields or not polys:
            raise ValueError(f"Expected one named polygonal placemark for {name!r}")
        fields[name] = unary_union(polys)
        if fields[name].is_empty or not fields[name].is_valid:
            raise ValueError(f"Invalid coalfield geometry for {name}")
    return fields


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--kmz", type=Path, default=Path("data/CMPDI_INDEX/CMPDI_INDEX.kmz")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("export/CMPDI-coalfields.geojson")
    )
    args = parser.parse_args()
    fields = boundaries(args.kmz)
    features = [
        {
            "type": "Feature",
            "properties": {"field": name},
            "geometry": mapping(fields[name]),
        }
        for name in sorted(fields)
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": features},
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    )
    print(f"{len(features)} coalfields in {args.output}")


if __name__ == "__main__":
    main()
