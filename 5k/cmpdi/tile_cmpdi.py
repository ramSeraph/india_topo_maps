"""Build a sparse WebP pyramid from the release's coalfield-masked COGs."""

import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
import fcntl
from functools import partial
import hashlib
from importlib.metadata import version
import json
from io import BytesIO
import mmap
import tempfile
import math
from multiprocessing import Pool
import os
from pathlib import Path

import mercantile
import numpy as np
from osgeo import gdal
from PIL import Image
from pmtiles.reader import Reader, all_tiles
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer
from osgeo_utils.gdal2tiles import TileDetail, TileJobInfo
from topo_map_processor.tools.retile import (
    AttrDict,
    Tiler,
    base_tile_batches,
    render_base_tile,
)

NATIVE_ZOOM = 18
TILE_SIZE = 256
QUALITY = 85
WORLD = math.pi * 6378137
SPAN = 2 * WORLD / (1 << NATIVE_ZOOM)
NAME = "CMPDI-5k-masked"
METADATA = {
    "name": "CMPDI 1:5,000 coalfields",
    "description": "Released CMPDI topographic sheets clipped to the supplied coalfield boundaries.",
    "type": "overlay",
    "attribution": "Survey of India · Central Mine Planning & Design Institute",
    "format": "webp",
    "minzoom": 0,
    "maxzoom": NATIVE_ZOOM,
    "version": "1",
}


def input_files(export):
    with (export / "release.csv").open() as f:
        rows = list(csv.DictReader(f))
    sources = {}
    for row in rows:
        p = Path(row["coalfield"])
        if (
            p.is_absolute()
            or len(p.parts) != 3
            or p.parts[1] != "coalfield"
            or p.name != Path(row["source"]).with_suffix(".tif").name
        ):
            raise ValueError(f"Unexpected clipped COG path {p}")
        file = (export / p).resolve()
        if file in sources or file.stat().st_size != int(row["coalfield_bytes"]):
            raise ValueError(f"Duplicate or incomplete input {p}")
        sources[file] = row["coalfield_sha256"]
    if not sources:
        raise ValueError("Empty release")
    return sources


def origin(ds):
    x, dx, rx, y, ry, dy = ds.GetGeoTransform()
    tx, ty = (x + WORLD) / SPAN, (WORLD - y) / SPAN
    if (
        ds.GetSpatialRef().GetAuthorityCode(None) != "3857"
        or not np.allclose(
            [dx, dy, rx, ry], [SPAN / 256, -SPAN / 256, 0, 0], rtol=0, atol=1e-7
        )
        or max(abs(tx - round(tx)), abs(ty - round(ty))) > 1e-5
        or ds.RasterXSize % 256
        or ds.RasterYSize % 256
    ):
        raise ValueError(f"Raster is off the native XYZ grid: {ds.GetDescription()}")
    return round(tx), round(ty)


def mask_plan(sources):
    # None stands for fully opaque. Edge tiles retain every source mask bit,
    # including slivers and contributions from adjacent sheets in the same tile.
    masks = {}
    for path, expected in sources.items():
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"COG digest mismatch: {path}")
        with gdal.Open(str(path)) as ds:
            tx, ty = origin(ds)
            mask = ds.GetRasterBand(1).GetMaskBand().ReadAsArray()
            ny, nx = ds.RasterYSize // 256, ds.RasterXSize // 256
            blocks = mask.reshape(ny, 256, nx, 256)
            minimum = blocks.min(axis=(1, 3))
            maximum = blocks.max(axis=(1, 3))
            for j, i in zip(*np.nonzero(maximum), strict=True):
                key = mercantile.Tile(tx + int(i), ty + int(j), NATIVE_ZOOM)
                if minimum[j, i] == 255:
                    masks[key] = None
                elif key not in masks or masks[key] is not None:
                    bits = np.packbits(blocks[j, :, i, :])
                    if key in masks:
                        bits |= masks[key]
                    masks[key] = None if bits.min() == 255 else bits
    if not masks:
        raise ValueError("All source masks are empty")
    return masks


def save_json(file, data):
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(file)


def fingerprint(sources):
    text = "\n".join(
        f"{p.parent.parent.name}/{p.name} {v}" for p, v in sorted(sources.items())
    )
    settings = f"native-webp-v1/{NATIVE_ZOOM}/{QUALITY}/{version('topo-map-processor')}/{gdal.VersionInfo()}"
    return hashlib.sha256((text + "\n" + settings).encode()).hexdigest()


def render(work, sources, masks, jobs):
    xyz = work / "xyz"
    gdal.SetCacheMax(96 * 1024**2)
    with Pool(jobs) as pool:
        tiler = Tiler(xyz, work, None, "webp", QUALITY, pool)
        tiler.disk_handler.init()
        vrt = tiler.create_vrt_file(sources)
        with gdal.Open(str(vrt)) as ds:
            tx, ty = origin(ds)
        # Native pixels already coincide with XYZ. Pass aligned windows to the
        # processor's base-tile worker to avoid resampling the binary masks.
        conf = TileJobInfo(
            src_file=str(vrt),
            nb_data_bands=3,
            output_file_path=str(xyz),
            tile_size=256,
            tile_driver="WEBP",
            tile_extension="webp",
            kml=False,
            exclude_transparent=False,
            options=AttrDict(
                verbose=False,
                resampling="near",
                tiledriver="WEBP",
                **tiler.get_tiler_options(),
            ),
        )
        batches = base_tile_batches(masks)
        for n, batch in enumerate(batches, 1):
            sample = next(iter(batch))
            done = work / f"base-{sample.x//32}-{sample.y//32}.done"
            if done.exists() and all(
                tiler.disk_handler.get_tile_file(t).is_file() for t in batch
            ):
                continue
            for x in {t.x for t in batch}:
                (xyz / str(NATIVE_ZOOM) / str(x)).mkdir(parents=True, exist_ok=True)
            details = (
                TileDetail(
                    tx=t.x,
                    ty=t.y,
                    tz=t.z,
                    rx=(t.x - tx) * 256,
                    ry=(t.y - ty) * 256,
                    rxsize=256,
                    rysize=256,
                    wx=0,
                    wy=0,
                    wxsize=256,
                    wysize=256,
                    querysize=256,
                )
                for t in sorted(batch)
            )
            for _ in pool.imap_unordered(
                partial(render_base_tile, conf), details, chunksize=8
            ):
                pass
            done.touch()
            if n % 15 == 0 or n == len(batches):
                print(f"Native batches {n}/{len(batches)}", flush=True)
        level = set(masks)
        for z in range(NATIVE_ZOOM - 1, -1, -1):
            level = {mercantile.parent(t) for t in level}
            done = work / f"zoom-{z}.done"
            if not done.exists() or not all(
                tiler.disk_handler.get_tile_file(t).is_file() for t in level
            ):
                tiler.create_upper_tiles(z, level)
                done.touch()
        tiler.disk_handler.save_metadata(METADATA)


def read_tile(tile, xyz, masks, levels):
    file = xyz / str(tile.z) / str(tile.x) / f"{tile.y}.webp"
    data = file.read_bytes()
    with Image.open(BytesIO(data)) as image:
        if image.format != "WEBP" or image.size != (TILE_SIZE, TILE_SIZE):
            raise ValueError(f"Invalid WebP tile: {file}")
        image.load()
        alpha = image.getchannel("A") if "A" in image.getbands() else None
        if tile.z == NATIVE_ZOOM:
            bits = masks[tile]
            if bits is None:
                valid = alpha is None or alpha.getextrema() == (255, 255)
            else:
                expected = (np.unpackbits(bits) * 255).reshape(TILE_SIZE, TILE_SIZE)
                valid = alpha is not None and np.array_equal(
                    np.asarray(alpha), expected
                )
            if not valid:
                raise ValueError(
                    f"Native tile alpha differs from the union of COG masks: {tile}"
                )
        else:
            for child in mercantile.children(tile):
                if child in levels[tile.z + 1]:
                    continue
                x, y = (child.x % 2) * 128, (child.y % 2) * 128
                # Leave three samples for the Lanczos filter at the shared edge.
                if (
                    alpha is None
                    or alpha.crop((x + 3, y + 3, x + 125, y + 125)).getbbox()
                ):
                    raise ValueError(
                        f"Overview paints outside the source coverage: {tile}, {child}"
                    )
    return data


def package(export, work, sources, masks, signature, jobs):
    levels = {NATIVE_ZOOM: masks.keys()}
    for z in range(NATIVE_ZOOM - 1, -1, -1):
        levels[z] = {mercantile.parent(t) for t in levels[z + 1]}
    plan = sorted(
        (zxy_to_tileid(t.z, t.x, t.y), t) for level in levels.values() for t in level
    )
    west, _, _, north = mercantile.bounds(
        min(t.x for t in masks), min(t.y for t in masks), NATIVE_ZOOM
    )
    _, south, east, _ = mercantile.bounds(
        max(t.x for t in masks), max(t.y for t in masks), NATIVE_ZOOM
    )
    bounds = [west, south, east, north]
    header = {
        "tile_type": TileType.WEBP,
        "tile_compression": Compression.NONE,
        "min_lon_e7": round(west * 1e7),
        "min_lat_e7": round(south * 1e7),
        "max_lon_e7": round(east * 1e7),
        "max_lat_e7": round(north * 1e7),
        "center_zoom": 6,
    }
    metadata = dict(
        METADATA, source_cogs=len(sources), source_fingerprint=signature, bounds=bounds
    )
    target = export / (NAME + ".pmtiles")
    checksums = {}
    with tempfile.NamedTemporaryFile(
        dir=export, suffix=".pmtiles.part", delete=False
    ) as f:
        temp = Path(f.name)
    try:
        with temp.open("wb") as f, ThreadPoolExecutor(jobs) as pool:
            writer = Writer(f)
            read = partial(read_tile, xyz=work / "xyz", masks=masks, levels=levels)
            for start in range(0, len(plan), 512):
                group = plan[start : start + 512]
                for (tid, t), data in zip(
                    group, pool.map(read, (t for _, t in group)), strict=True
                ):
                    writer.write_tile(tid, data)
                    checksums[(t.z, t.x, t.y)] = hashlib.sha256(data).digest()
                if start % 65536 == 0:
                    print(
                        f"Validated {start+len(group):,}/{len(plan):,} pyramid tiles",
                        flush=True,
                    )
            writer.finalize(header, metadata)
        with (
            temp.open("rb") as f,
            mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm,
        ):

            def read_bytes(offset, length):
                return mm[offset : offset + length]

            reader = Reader(read_bytes)
            h = reader.header()
            if (
                h["addressed_tiles_count"] != len(checksums)
                or h["min_zoom"] != 0
                or h["max_zoom"] != NATIVE_ZOOM
                or h["tile_type"] != TileType.WEBP
                or reader.metadata() != metadata
            ):
                raise ValueError("Archive header or metadata mismatch")
            for coords, data in all_tiles(read_bytes):
                if hashlib.sha256(data).digest() != checksums.pop(coords):
                    raise ValueError(f"Archive changed tile {coords}")
            if checksums:
                raise ValueError("Missing tiles in PMTiles directory")
            digest = hashlib.sha256(mm).hexdigest()
        temp.chmod(0o644)
        temp.replace(target)
        report = dict(
            archive=target.name,
            bytes=target.stat().st_size,
            sha256=digest,
            source_cogs=len(sources),
            source_fingerprint=signature,
            processor=version("topo-map-processor"),
            bounds=bounds,
            minzoom=0,
            maxzoom=NATIVE_ZOOM,
            tiles_by_zoom={z: len(levels[z]) for z in range(NATIVE_ZOOM + 1)},
            total_tiles=h["addressed_tiles_count"],
            native_zoom=NATIVE_ZOOM,
            native_masks_verified=len(masks),
            partial_native_tiles=sum(v is not None for v in masks.values()),
        )
        save_json(export / (NAME + ".json"), report)
        print(
            f"Verified {target}: {report['total_tiles']:,} tiles, {report['bytes']:,} bytes",
            flush=True,
        )
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, default=Path("export"))
    parser.add_argument("--work", type=Path, default=Path("work/masked-tiles"))
    parser.add_argument("-j", "--jobs", type=int, default=12)
    parser.add_argument(
        "--pack-only",
        action="store_true",
        help="Validate and package the existing XYZ pyramid",
    )
    args = parser.parse_args()
    os.environ.update(
        GDAL_PAM_ENABLED="NO",
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_MAX_DATASET_POOL_SIZE="32",
        GDAL_NUM_THREADS="1",
    )
    gdal.UseExceptions()
    sources = input_files(args.export)
    signature = fingerprint(sources)
    work = (args.work / signature[:16]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    with (work / "build.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        masks = mask_plan(sources)
        print(
            f"{len(sources):,} masked COGs, {len(masks):,} nonempty native tiles",
            flush=True,
        )
        if not args.pack_only:
            render(work, sources, masks, args.jobs)
        package(args.export, work, sources, masks, signature, args.jobs)


if __name__ == "__main__":
    main()
