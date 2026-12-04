"""Replay the partial Sheet 26 and the separately surveyed continuation on Sheet 138."""

import json
import math
from pathlib import Path

import cv2
import numpy as np
from osgeo import gdal, ogr
from scipy.interpolate import RegularGridInterpolator

from render_atlas_book_edges import AtlasTPS, hist, mapping, SHIFT, RES, R
from georeferencing.registration import basewarp, unpack


def set_table(table):
    hist.LATS, hist.RADII, hist.ANGLES = [
        np.array(table[k])
        for k in (
            "latitudes",
            "radius_fathoms",
            "angle_arcseconds_per_longitude_degree",
        )
    ]
    hist.R0 = table["reference_radius_fathoms"]


def eastern_columns(recipe, assembly_path, refpath, staging):
    reg = recipe["registration"]
    origin = np.array(reg["assembly_origin"])
    A = np.array(reg["assembly_to_reference_affine"])
    warp = recipe["reference_warp"]
    model = warp["model"]
    set_table(warp["table"])
    tps = AtlasTPS(model["selected_model"], warp["affine_reference"])
    im = cv2.imread(str(assembly_path), cv2.IMREAD_UNCHANGED)
    height, width = im.shape[:2]
    del im

    def polygon(xy):
        return ogr.CreateGeometryFromJson(
            json.dumps({"type": "Polygon", "coordinates": [[*xy, xy[0]]]})
        )

    invA = np.linalg.inv(A[:, :2])

    def reference(xy):
        return (np.asarray(xy) + origin) @ A[:, :2].T + A[:, 2]

    def joined(xy):
        return (np.asarray(xy) - A[:, 2]) @ invA.T - origin

    def metric(ref):
        ll = hist.inverse(tps.forward(np.asarray(ref) + model["frame_offset"]))
        ll[:, 0] += SHIFT
        return R * np.column_stack(
            [np.deg2rad(ll[:, 0]), np.arcsinh(np.tan(np.deg2rad(ll[:, 1])))]
        )

    ref = gdal.Open(str(refpath))
    left, res, skew, top, rot, neg = ref.GetGeoTransform()
    assert (res, skew, rot, neg) == (RES, 0, 0, -RES)

    box = reference([[-1, -1], [width, -1], [width, height], [-1, height]]).tolist()
    clip = polygon(box).Intersection(polygon(model["crop_ring"]))
    assert clip.GetGeometryName() == "POLYGON" and not clip.IsEmpty()
    clip.Segmentize(12)
    coords = np.asarray(clip.GetGeometryRef(0).GetPoints())[:, :2]
    cloud = np.vstack(
        [metric(p) for p in np.array_split(coords, max(1, len(coords) // 512))]
    )
    cx = (cloud[:, 0] - left) / res
    cy = (top - cloud[:, 1]) / res
    x0 = max(0, math.floor(cx.min()) - 3)
    y0 = max(0, math.floor(cy.min()) - 3)
    x1 = min(ref.RasterXSize, math.ceil(cx.max()) + 3)
    y1 = min(ref.RasterYSize, math.ceil(cy.max()) + 3)
    w, h = x1 - x0, y1 - y0
    west = left + x0 * res
    north = top - y0 * res

    def exact(points):
        samples = []
        for start in range(0, len(points), 1500):
            y, x = points[start : start + 1500].T
            lon = np.rad2deg((west + (x + 0.5) * res) / R) - SHIFT
            lat = np.rad2deg(np.arctan(np.sinh((north - (y + 0.5) * res) / R)))
            refxy = tps.inverse(hist.project(np.c_[lon, lat])) - model["frame_offset"]
            samples.append(joined(refxy))
        return np.vstack(samples)

    sample, grid = mapping(exact, w, h)
    assert grid["max_accepted_check_error_pixels"] < 0.02
    im = cv2.cvtColor(
        cv2.imread(str(assembly_path), cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGBA
    )
    for i in range(0, len(im), 256):
        block = im[i : i + 256]
        block[:, :, :3] = np.rint(
            block[:, :, :3] * (block[:, :, 3:4].astype("float32") / 255)
        ).astype(np.uint8)

    tmp = staging
    rawpath = Path(tmp) / "warp.tif"
    ds = gdal.GetDriverByName("GTiff").Create(
        str(rawpath), w, h, 4, gdal.GDT_Byte, options=["TILED=YES", "INTERLEAVE=PIXEL"]
    )
    ds.SetGeoTransform((west, res, 0, north, 0, -res))
    ds.SetSpatialRef(ref.GetSpatialRef())
    ds.SetMetadata(
        {k: v for k, v in recipe["grid"]["metadata"].items() if k != "AREA_OR_POINT"}
    )
    for i, interp in enumerate(
        [gdal.GCI_RedBand, gdal.GCI_GreenBand, gdal.GCI_BlueBand, gdal.GCI_AlphaBand], 1
    ):
        ds.GetRasterBand(i).SetColorInterpretation(interp)
    bounds = [w, h, -1, -1]
    for y in range(0, h, 72):
        stop = min(y + 72, h)
        yy, xx = np.mgrid[y:stop, 0:w]
        xy = (
            sample(np.c_[yy.ravel(), xx.ravel()])
            .reshape(stop - y, w, 2)
            .astype("float32")
        )
        b = cv2.remap(im, xy, None, cv2.INTER_LINEAR)
        part = (b[:, :, 3] > 0) & (b[:, :, 3] < 255)
        b[:, :, :3][part] = (
            np.rint(b[:, :, :3][part] * (255.0 / b[:, :, 3][part, None]))
            .clip(0, 255)
            .astype("uint8")
        )
        refalpha = ref.GetRasterBand(4).ReadAsArray(x0, y0 + y, w, stop - y)
        # Published full-sheet alpha supplies the accepted engraved neatline on this exact grid.
        b[:, :, 3] = np.minimum(b[:, :, 3], refalpha)
        b[b[:, :, 3] == 0] = 0
        rr, cc = np.where(b[:, :, 3] > 0)
        if len(rr):
            bounds = [
                min(bounds[0], int(cc.min())),
                min(bounds[1], int(rr.min()) + y),
                max(bounds[2], int(cc.max())),
                max(bounds[3], int(rr.max()) + y),
            ]
        ds.WriteArray(b.transpose(2, 0, 1), yoff=y)
    ds.FlushCache()
    ds = None
    del im
    u, v, U, V = bounds
    sw, sh = U - u + 1, V - v + 1
    cog = Path(tmp) / "partial.tif"
    ds = gdal.Translate(
        str(cog),
        str(rawpath),
        format="COG",
        srcWin=[u, v, sw, sh],
        creationOptions=[
            "BLOCKSIZE=512",
            "COMPRESS=DEFLATE",
            "PREDICTOR=YES",
            "OVERVIEW_RESAMPLING=AVERAGE",
        ],
    )
    ds = None
    return cog


def mosaic_inset(recipe, source, reference, main, tmp):
    from replay_georeference import dataset, DEFLATE

    spec = recipe["inset"]
    grid = spec["grid"]
    set_table(spec["table"])
    coef = np.array(spec["plane_coefficients"])
    centre = np.array(spec["model_centre_pixels"])
    scale = spec["pixel_scale"]
    width, height = grid["size"]
    west, step, _, north, _, dy = grid["gt"]

    def native_xy(x, y):
        lon = np.rad2deg((west + (x + 0.5) * step) / R) - SHIFT
        lat = np.rad2deg(np.arctan(np.sinh((north + (y + 0.5) * dy) / R)))
        plane = hist.project(np.stack((lon, lat), axis=-1).reshape(-1, 2))
        return (plane - coef[0]) @ np.linalg.inv(coef[1:]) * scale + centre

    orig = cv2.imread(str(reference))
    mask = np.zeros(orig.shape[:2], np.uint8)
    cv2.fillPoly(mask, [np.rint(spec["crop_ring"]).astype("int32")], 255)
    rgba = cv2.cvtColor(orig, cv2.COLOR_BGR2RGBA)
    rgba[:, :, 3] = mask
    del orig, mask
    field = None
    if "gotha_surface" in spec:
        z = unpack(spec["gotha_surface"])
        xs, ys = [np.unique(np.r_[np.arange(0, n, 10), n - 1]) for n in (width, height)]
        x, y = np.meshgrid(xs, ys)
        uv = basewarp(native_xy(x, y) - z["origin"], z)
        field = RegularGridInterpolator(
            (ys, xs),
            uv.reshape(len(ys), len(xs), 2),
            bounds_error=False,
            fill_value=None,
        )
        rgb = gdal.Open(str(source)).ReadAsArray().transpose(1, 2, 0)
    inset = tmp / "continuation.tif"
    dest = dataset(inset, grid, ["TILED=YES", "INTERLEAVE=PIXEL"])
    for row in range(0, height, 64):
        x, y = np.meshgrid(np.arange(width), np.arange(row, min(row + 64, height)))
        uv = native_xy(x, y).reshape(*x.shape, 2).astype("float32")
        block = cv2.remap(rgba, uv, None, cv2.INTER_LINEAR)
        if field is not None:
            uv = (
                field(np.c_[y.ravel(), x.ravel()])
                .reshape(*x.shape, 2)
                .astype("float32")
            )
            block[:, :, :3] = cv2.remap(rgb, uv, None, cv2.INTER_LINEAR)
            block[block[:, :, 3] == 0] = 0
        dest.WriteArray(block.transpose(2, 0, 1), yoff=row)
    dest = None
    out = tmp / "combined-raw.tif"
    grid = recipe["grid"]
    ds = dataset(out, grid, ["TILED=YES", "SPARSE_OK=TRUE", "INTERLEAVE=PIXEL"])
    for path in (main, inset):
        layer = gdal.Open(str(path))
        gt = layer.GetGeoTransform()
        left = round((gt[0] - grid["gt"][0]) / 25)
        top = round((grid["gt"][3] - gt[3]) / 25)
        for y in range(0, layer.RasterYSize, 192):
            h = min(192, layer.RasterYSize - y)
            rgba = layer.ReadAsArray(0, y, layer.RasterXSize, h)
            dst = ds.ReadAsArray(left, y + top, layer.RasterXSize, h)
            visible = rgba[3] != 0
            if (visible & (dst[3] != 0)).any():
                raise ValueError("Overlapping inset and main sheet")
            np.copyto(dst, rgba, where=visible[None, :, :])
            ds.WriteArray(dst, xoff=left, yoff=top + y)
    ds = None
    final = tmp / "combined.tif"
    gdal.Translate(
        str(final), str(out), format="COG", creationOptions=[*DEFLATE, "NUM_THREADS=4"]
    )
    return final
