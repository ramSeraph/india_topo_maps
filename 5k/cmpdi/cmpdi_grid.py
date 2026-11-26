"""Read the printed 1:5,000 sheet identifier and measure its 15-second graticule."""

import re
import subprocess

import cv2
import numpy as np
import pymupdf

SHEET = re.compile(
    r"([A-H]\s*\d{2}\s*[A-X]\s*(?:1[0-6]|[1-9])\s*[A-Y]\s*[1-4])(?![A-Za-z0-9])", re.I
)


def read_sheet_id(page):
    # Restrict the search to the large blue title above the legend.
    crop = pymupdf.Rect(0, 0, page.rect.width * 0.38, page.rect.height * 0.25)
    text = page.get_text("text", clip=crop)
    ids = {re.sub(r"\s+", "", m.upper()) for m in SHEET.findall(text)}
    if len(ids) == 1:
        return ids.pop(), "PDF text"
    pix = page.get_pixmap(clip=crop, matrix=pymupdf.Matrix(1.5, 1.5), alpha=False)
    rgb = np.frombuffer(pix.samples_mv, np.uint8).reshape(pix.height, pix.width, 3)
    r, g, b = cv2.split(rgb)
    blue = (b > 120) & (g < 150) & (r < 150)
    bw = np.where(blue, 0, 255).astype(np.uint8)
    text = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "6"],
        input=cv2.imencode(".png", bw)[1].tobytes(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
    ).stdout.decode()
    ids = {re.sub(r"\s+", "", m.upper()) for m in SHEET.findall(text)}
    if len(ids) != 1:
        raise ValueError(f"Read sheet title manually: {text.strip()!r}")
    return ids.pop(), "OCR"


def sheet_bounds(code):
    band, zone, degree, quarter, letter, sub = re.fullmatch(
        r"([A-H])(\d{2})([A-X])(1[0-6]|[1-9])([A-Y])([1-4])", code
    ).groups()
    # SOI Open Series: 6 x 4 degree block, then a 4 x 4 column-major grid,
    # a 5 x 5 row-major grid and a final 2 x 2 column-major grid.
    deg = ord(degree) - ord("A")
    q, cell, s = int(quarter) - 1, ord(letter) - ord("A"), int(sub) - 1
    west = (
        (int(zone) - 31) * 6 + deg % 6 + (q // 4) / 4 + (cell % 5) / 20 + (s // 2) / 40
    )
    north = (
        (ord(band) - ord("A") + 1) * 4
        - deg // 6
        - (q % 4) / 4
        - (cell // 5) / 20
        - (s % 2) / 40
    )
    return [
        round(west, 6),
        round(north - 0.025, 6),
        round(west + 0.025, 6),
        round(north, 6),
    ]


def code_for_bounds(bounds):
    """Inverse of the SOI hierarchy, evaluated at the centre of the grid cell."""
    west, south, east, north = bounds
    col = round(west * 40)
    row = round(north * 40) - 1
    zone, sub_x = divmod(col, 240)
    band, sub_y = divmod(row, 160)
    degree_x, xx = divmod(sub_x, 40)
    degree_y, yy = divmod(159 - sub_y, 40)
    qx, xx = divmod(xx, 10)
    qy, yy = divmod(yy, 10)
    cell_x, sx = divmod(xx, 2)
    cell_y, sy = divmod(yy, 2)
    code = (
        f"{chr(65+band)}{zone+31}{chr(65+degree_y*6+degree_x)}"
        f"{qx*4+qy+1}{chr(65+cell_y*5+cell_x)}{sx*2+sy+1}"
    )
    if sheet_bounds(code) != bounds:
        raise ValueError(f"Invalid project-index extent {bounds}")
    return code


def strip_grid(ink, vertical, prior=None):
    # Each strip sees all seven graticule lines. Recover their centres separately
    # so that tilted MicroStation pages and broken/faint lines can contribute.
    image = ink if vertical else ink.T
    length, width = image.shape
    starts = np.arange(
        int(width * (0.09 if vertical else 0)),
        int(width * (0.34 if vertical else 0.17)),
        0.75,
    )
    pitches = np.arange(
        width * (0.097 if vertical else 0.12),
        width * (0.153 if vertical else 0.17),
        0.35,
    )
    lattice = starts[:, None, None] + pitches[None, :, None] * np.arange(7)
    allowed = lattice[:, :, -1] < width
    idx = np.clip(np.rint(lattice).astype(int), 0, width - 1)
    locations = []
    for pos in np.linspace(length * (0.18 if vertical else 0.30), length * 0.91, 11):
        span = int(length * 0.018)
        profile = image[int(pos) - span : int(pos) + span + 1].mean(axis=0)
        broad = cv2.dilate(profile.reshape(1, -1), np.ones((1, 3), np.uint8))[0]
        if prior is None:
            scores = np.minimum(broad[idx], 100).sum(axis=2)
            scores[~allowed] = -1
            i, j = np.unravel_index(scores.argmax(), scores.shape)
            peaks = idx[i, j]
        else:
            top, bottom = (
                (prior[[0, 3]], prior[[1, 2]])
                if vertical
                else (prior[[0, 1], ::-1], prior[[3, 2], ::-1])
            )
            ends = top[:, 0] + (pos - top[:, 1]) * (bottom[:, 0] - top[:, 0]) / (
                bottom[:, 1] - top[:, 1]
            )
            peaks = np.rint(np.linspace(*ends, 7) - 0.5).astype(int)
        for line, peak in enumerate(peaks):
            a, b = max(0, peak - 3), min(width, peak + 4)
            x = a + np.argmax(profile[a:b])
            if profile[x] < 13:
                continue
            a, b = max(0, x - 2), min(width, x + 3)
            w = np.maximum(profile[a:b] - np.min(profile[a:b]), 0)
            if w.sum():
                locations.append(
                    (line, int(pos) + 0.5, 0.5 + np.average(np.arange(a, b), weights=w))
                )
    samples = np.array(locations)
    if len(samples) < 30:
        raise ValueError("Too few visible graticule lines")
    # All seven meridians (or parallels) in a strip have the same nominal
    # spacing. Reject observations outside that lattice, then fit each edge.
    grid, along, measured = samples.T
    design = np.column_stack(
        [np.ones(len(grid)), grid, along / length, grid * along / length]
    )
    fit = np.linalg.lstsq(design, measured, rcond=None)[0]
    for limit in [20, 8, 3, 1.6]:
        ok = np.abs(design @ fit - measured) < limit
        if sum(ok) < 30:
            raise ValueError("Inconsistent graticule spacing")
        fit = np.linalg.lstsq(design[ok], measured[ok], rcond=None)[0]
    lines = []
    for i in range(7):
        hits = ok & (grid == i)
        if hits.sum() >= 4 and np.ptp(along[hits]) > 0.30 * length:
            slope, intercept = np.polyfit(along[hits], measured[hits], 1)
            lines.append((slope, intercept))
        else:
            lines.append(None)
    if sum(x is not None for x in lines) < 5:
        raise ValueError("Fewer than five measured lines in one direction")
    for i in [0, 6]:
        if lines[i] is None:
            lines[i] = ((fit[2] + i * fit[3]) / length, fit[0] + i * fit[1])
    err = measured[ok] - design[ok] @ fit
    return lines, {
        "observations": int(ok.sum()),
        "rms_pt": round(float(np.mean(err**2) ** 0.5), 3),
    }


def graticule(page, prior=None):
    pix = page.get_pixmap(alpha=False)
    rgb = np.frombuffer(pix.samples_mv, np.uint8).reshape(pix.height, pix.width, 3)
    # The lightest channel retains black grid strokes over yellow forest tint.
    ink = 255 - rgb.max(axis=2)
    xs, xqa = strip_grid(ink, True, prior)
    ys, yqa = strip_grid(ink, False, prior)

    def cross(x, y):
        a, b = xs[x]
        c, d = ys[y]
        col = (a * d + b) / (1 - a * c)
        return [round(col, 4), round(c * col + d, 4)]

    return [cross(0, 0), cross(0, 6), cross(6, 6), cross(6, 0)], [xqa, yqa]


def vector_frame(page, bounds, prior):
    """Intersect long inked border segments spaced one 90-second sheet apart."""
    from pyproj import Geod
    from itertools import combinations

    w, s, e, n = bounds
    geo = Geod(ellps="WGS84")
    metres_per_point = 5000 * 0.0254 / 72
    width = geo.inv(w, (n + s) / 2, e, (n + s) / 2)[2] / metres_per_point
    height = geo.inv(w, s, w, n)[2] / metres_per_point
    centre = np.array([page.rect.width * 0.57, page.rect.height * 0.50])
    axes = [[], []]
    for path in page.get_cdrawings():
        color = path.get("color")
        if not color or max(color) > 0.25:
            continue
        for item in path["items"]:
            if item[0] != "l":
                continue
            a, b = item[1:3]
            dx, dy = b[0] - a[0], b[1] - a[1]
            axis = int(abs(dx) > abs(dy))  # 0 for x(y), 1 for y(x)
            along = (dy, dx)[axis]
            across = (dx, dy)[axis]
            if (
                abs(along) < (height, width)[axis] * 0.6
                or abs(across) > abs(along) * 0.04
            ):
                continue
            slope = across / along
            offset = a[axis] - slope * a[1 - axis]
            mid = offset + slope * centre[1 - axis]
            axes[axis].append((mid, slope, offset, abs(along)))
    qa = []
    sides = []
    for axis, expected in enumerate([width, height]):
        pairs = []
        if prior is not None:
            prior = np.asarray(prior)
            edges = ((0, 1), (3, 2)) if axis == 0 else ((0, 3), (1, 2))
        for left, right in combinations(sorted(axes[axis]), 2):
            separation = right[0] - left[0]
            error = abs(separation - expected)
            # Some PDFs are scaled slightly differently from nominal 1:5,000.
            # Allow for this only when four independently fitted corners are available.
            if (
                error > (expected * 0.025 if prior is not None else 6)
                or abs(left[1] - right[1]) > 0.004
            ):
                continue
            if (
                not (
                    -0.02 * expected
                    < left[0]
                    < (0.40 * page.rect.width if axis == 0 else 0.22 * page.rect.height)
                )
                or right[0] < 0.73 * (page.rect.width, page.rect.height)[axis]
            ):
                continue
            score = error
            if prior is not None:
                residual = max(
                    abs(line[1] * prior[i, 1 - axis] + line[2] - prior[i, axis])
                    for line, indices in zip((left, right), edges)
                    for i in indices
                )
                if residual > 8:
                    continue
                score = residual
            pairs.append((score, left, right))
        if not pairs:
            raise ValueError(
                "No pair of printed border segments at the indexed sheet scale"
            )
        _, left, right = min(pairs)
        if any(
            max(abs(lo[0] - left[0]), abs(hi[0] - right[0])) > 4 for _, lo, hi in pairs
        ):
            raise ValueError("Ambiguous vector-frame pairs")
        sides.append([left, right])
        qa.append(
            {
                "frame_span_pt": round(right[0] - left[0], 3),
                "scale_difference_pt": round(right[0] - left[0] - expected, 3),
            }
        )
    corners = []
    for xi, yi in [(0, 0), (0, 1), (1, 1), (1, 0)]:
        _, a, b, _ = sides[0][xi]
        _, c, d, _ = sides[1][yi]
        x = (b + a * d) / (1 - a * c)
        corners.append([round(x, 4), round(c * x + d, 4)])
    return corners, qa
