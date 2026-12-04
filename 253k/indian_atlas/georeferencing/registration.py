"""Evaluate fitted inverse registration from reference pixel centres to native pixel centres."""

import base64
import io
import cv2
import numpy as np
from scipy import sparse
from scipy.interpolate import BSpline, RegularGridInterpolator

SIDES = ("north", "east", "south", "west")


def smooth(v):
    v = np.clip(v, 0, 1)
    return v * v * (3 - 2 * v)


def hom(points, H):
    return cv2.perspectiveTransform(
        np.ascontiguousarray(points, dtype="d").reshape(-1, 1, 2), H
    ).reshape(-1, 2)


def knots(n):
    return np.r_[[0.0] * 3, np.linspace(0, 1, n + 1), [1.0] * 3]


def basis(points, size, nx, ny):
    u = np.clip((points + 0.5) / size, 0, 1)
    a = BSpline.design_matrix(u[:, 0], knots(nx), 3).tocsr()
    b = BSpline.design_matrix(u[:, 1], knots(ny), 3).tocsr()
    ii = (
        a.indices.reshape(-1, 4)[:, None, :]
        + (nx + 3) * b.indices.reshape(-1, 4)[:, :, None]
    ).reshape(-1, 16)
    vv = (
        a.data.reshape(-1, 4)[:, None, :] * b.data.reshape(-1, 4)[:, :, None]
    ).reshape(-1, 16)
    return sparse.csr_matrix(
        (vv.ravel(), ii.ravel(), np.arange(0, 16 * len(u) + 1, 16)),
        shape=(len(u), (nx + 3) * (ny + 3)),
    )


def basewarp(x, z):
    return hom(x, z["H"]) + basis(x, z["size"], int(z["nx"]), int(z["ny"])) @ z["coef"]


def coords(ll, gt):
    a = np.deg2rad(ll)
    return np.c_[
        (6378137 * a[:, 0] - gt[0]) / gt[1] - 0.5,
        (6378137 * np.arcsinh(np.tan(a[:, 1])) - gt[3]) / gt[5] - 0.5,
    ]


def exact(x, z, ed):
    a = basewarp(x, z)
    W, H = z["size"]
    weights = []
    for j, s in enumerate(SIDES):
        d = ed[s + "_ref"]
        de = ed[s + "_delta"]
        ax = j % 2
        ay = 1 - ax
        if d[0, ax] > d[-1, ax]:
            d = d[::-1]
            de = de[::-1]
        t = x[:, ax]
        other = np.interp(t, d[:, ax], d[:, ay])
        w = smooth(1 - abs(x[:, ay] - other) / ((H if ax == 0 else W) * 0.055))
        weights.append(w)
        for n in range(2):
            a[:, n] += w * np.interp(t, d[:, ax], de[:, n])
    for i in range(4):
        a -= ed["corner_delta"][i] * ((weights[i] * weights[(i - 1) % 4])[:, None])
    return a


def adjust(x, fields, reverse=False):
    result = np.asarray(x, dtype=float).copy()
    for s, field in fields.items():
        axis = SIDES.index(s) % 2
        other = 1 - axis
        along = x[:, axis]
        active = (along >= field[0, 0]) & (along <= field[-1, 0])
        z = x[active]
        delta = np.interp(z[:, axis], field[:, 0], field[:, 2])
        edge = np.interp(z[:, axis], field[:, 0], field[:, 1])
        weight = smooth(1 - abs(z[:, other] - (edge + delta if reverse else edge)) / 96)
        result[active, other] += (-delta if reverse else delta) * weight
    return result


def unpack(value):
    with np.load(
        io.BytesIO(base64.b64decode(value, validate=True)), allow_pickle=False
    ) as archive:
        return dict(archive)


def render(recipe, source, grid, raw):
    arrays = recipe["arrays"]
    surface = unpack(arrays["final-surface"])
    edges = unpack(arrays["final-edges"])
    fields = (
        unpack(arrays["shared-edge-correction"])
        if "shared-edge-correction" in arrays
        else {}
    )
    width, height = grid["size"]
    gx, gy = [np.unique(np.r_[np.arange(0, n, 16), n - 1]) for n in (width, height)]
    xx, yy = np.meshgrid(gx, gy)
    points = np.stack([xx.ravel(), yy.ravel()], axis=1)
    if fields:
        points = adjust(points, fields, reverse=True)
    if "book-native-mesh" in arrays:
        mesh = unpack(arrays["book-native-mesh"])
        field = RegularGridInterpolator(
            (mesh["gy"], mesh["gx"]), mesh["uv"], bounds_error=False, fill_value=None
        )(points[:, ::-1])
    else:
        field = exact(points, surface, edges)
    field = field.reshape(*xx.shape, 2)
    ring = coords(np.array(recipe["reference_ring"]), grid["gt"])
    if fields:
        ring = adjust(ring, fields)
    mask = np.zeros((height, width), np.uint8)
    for y in range(0, height, 128):
        h = min(128, height - y)
        high = np.zeros((4 * h, 4 * width), np.uint8)
        coords_hi = (ring - [0, y] + 0.5) * 4 - 0.5
        cv2.fillPoly(high, [np.rint(coords_hi * 256).astype("int32")], 255, shift=8)
        mask[y : y + h] = cv2.resize(high, (width, h), interpolation=cv2.INTER_AREA)
    for y in range(0, height, 72):
        h = min(72, height - y)
        xv = np.interp(np.arange(width), gx, np.arange(len(gx)))
        yv = np.interp(np.arange(y, y + h), gy, np.arange(len(gy)))
        xi = np.minimum(xv.astype(int), len(gx) - 2)
        yi = np.minimum(yv.astype(int), len(gy) - 2)
        xt = (xv - xi)[None, :, None]
        yt = (yv - yi)[:, None, None]
        rows = (1 - yt) * field[yi] + yt * field[yi + 1]
        uv = ((1 - xt) * rows[:, xi] + xt * rows[:, xi + 1]).astype("float32")
        left, top = np.maximum(0, np.floor(uv.min(axis=(0, 1))).astype(int) - 2)
        right, bottom = np.minimum(
            [source.RasterXSize, source.RasterYSize],
            np.ceil(uv.max(axis=(0, 1))).astype(int) + 3,
        )
        rgb = source.ReadAsArray(
            int(left),
            int(top),
            int(right - left),
            int(bottom - top),
            band_list=[1, 2, 3],
        ).transpose(1, 2, 0)
        uv -= [left, top]
        block = cv2.remap(rgb, uv, None, cv2.INTER_LINEAR)
        alpha = mask[y : y + h]
        block[alpha == 0] = 0
        raw.WriteArray(np.dstack([block, alpha]).transpose(2, 0, 1), yoff=y)
