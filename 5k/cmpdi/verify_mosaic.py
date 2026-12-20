"""Check every tile in the two CMPDI mosaic parts against the single-file archive."""

import argparse
from contextlib import ExitStack
import hashlib
from heapq import merge
import json
import mmap
from pathlib import Path

from pmtiles.reader import Reader, all_tiles
from pmtiles.tile import zxy_to_tileid


def open_archive(stack, path):
    f = stack.enter_context(path.open("rb"))
    mm = stack.enter_context(mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ))

    def read(offset, length):
        return mm[offset : offset + length]

    return Reader(read).header(), all_tiles(read), hashlib.sha256(mm).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("mosaic", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.mosaic.read_bytes())
    source_report = json.loads(args.source.with_suffix(".json").read_bytes())
    parts = []
    if len(manifest["slices"]) != 2:
        raise ValueError("Expected two mosaic parts")
    with ExitStack() as stack:
        original, tiles, digest = open_archive(stack, args.source)
        if digest != source_report["sha256"]:
            raise ValueError("Source archive differs from its verification report")
        if (manifest["header"]["min_zoom"], manifest["header"]["max_zoom"]) != (0, 18):
            raise ValueError("Expected zooms 0–18")
        streams = []
        for name, entry in manifest["slices"].items():
            if Path(name).name != name:
                raise ValueError(f"Expected a local archive filename: {name}")
            part = args.mosaic.parent / name
            header, stream, sha = open_archive(stack, part)
            for k in ("min_zoom", "max_zoom"):
                if header[k] != entry["header"][k]:
                    raise ValueError(f"{name}: incorrect {k} in manifest")
            if (
                part.stat().st_size >= 2**31
                or header["tile_type"] != original["tile_type"]
            ):
                raise ValueError(f"Unexpected mosaic part size or format: {name}")
            parts.append(
                dict(
                    file=name,
                    bytes=part.stat().st_size,
                    sha256=sha,
                    tiles=header["addressed_tiles_count"],
                    minzoom=header["min_zoom"],
                    maxzoom=header["max_zoom"],
                )
            )
            streams.append(stream)
        count = 0
        combined = merge(*streams, key=lambda tile: zxy_to_tileid(*tile[0]))
        for src, split in zip(tiles, combined, strict=True):
            if src != split:
                raise ValueError(f"Tile address or bytes differ at {src[0]}")
            count += 1
        if (
            count != original["addressed_tiles_count"]
            or count != source_report["total_tiles"]
        ):
            raise ValueError("Incomplete archive")
    print(
        json.dumps(
            dict(source_sha256=digest, tiles_verified=count, parts=parts), indent=2
        )
    )


if __name__ == "__main__":
    main()
