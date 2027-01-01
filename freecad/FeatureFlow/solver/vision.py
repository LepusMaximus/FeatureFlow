# SPDX-License-Identifier: LGPL-2.1-or-later
"""Image processing from building blocks: a list of steps finds a flat part in a gray picture.

Each step takes what the steps before it found and adds something: a better picture, surfaces, the
chosen surface, points on its edges, its corners, and at last its place in mm. What a step finds is
kept, so that it can be looked at. Pixels count from the upper left corner of the picture; the
middle of the first pixel is at .5, .5.
"""
import math

import numpy as np

FIELD = 8  # pixels per field in the rough picture in which surfaces are looked for
SIDES = 4


class Lost(Exception):
    """A step finds nothing: (reason, numbers for the text)."""


# --- pictures and surfaces ----------------------------------------------------------------------

def rough(gray):
    h, w = gray.shape[0] // FIELD, gray.shape[1] // FIELD
    return gray[:h * FIELD, :w * FIELD].reshape(h, FIELD, w, FIELD).mean((1, 3))


def _rows(mask):
    """Where each stretch of equal fields begins in the rows of a mask, and how long it is."""
    begins = np.ones(mask.shape, bool)
    begins[:, 1:] = mask[:, 1:] != mask[:, :-1]
    starts = np.flatnonzero(begins)
    return starts, np.diff(np.append(starts, mask.size))


def _spread(mask, now):
    """Carries the largest value to all connected fields of the mask."""
    lying, standing = _rows(mask), _rows(mask.T)
    while True:
        more = now
        for starts, long in (lying, standing):
            more = np.repeat(np.maximum.reduceat(more.ravel(), starts), long).reshape(more.shape).T
        if (more == now).all():
            return now
        now = more


def grown(mask, seed):
    """The connected fields around the seed."""
    now = np.zeros(mask.shape, np.uint8)
    now[seed] = mask[seed]
    return _spread(mask, now).astype(bool)


def apart(mask):
    """Numbers for the connected surfaces of a mask, from 1; 0 is none."""
    now = _spread(mask, np.where(mask, np.arange(1, mask.size + 1).reshape(mask.shape), 0))
    return np.unique(now, return_inverse=True)[1].reshape(mask.shape) + (0 if (now == 0).any() else 1)


def filled(body):
    """A surface with its holes."""
    return ~grown(np.pad(~body, 1, constant_values=True), (0, 0))[1:-1, 1:-1]


def whole(body):
    """Whether it does not touch the edge of the picture."""
    return not (body[0].any() or body[-1].any() or body[:, 0].any() or body[:, -1].any())


def extent(body):
    """(middle, long way, short way, length, width) of a surface, in pixels."""
    y, x = np.nonzero(body)
    points = np.column_stack([x + .5, y + .5]) * FIELD
    middle = points.mean(0)
    _size, ways = np.linalg.eigh(np.cov((points - middle).T))
    along, out = ways[:, 1], ways[:, 0]
    return (middle, along, out, *(float(np.ptp((points - middle) @ w)) + 2. for w in (along, out)))


def box_mean(gray, radius):
    """Each pixel becomes the mean of a square around it."""
    n = 2 * radius + 1
    for axis in (0, 1):
        pad = [(radius + 1, radius) if a == axis else (0, 0) for a in (0, 1)]
        total = np.cumsum(np.pad(gray, pad, mode="edge"), axis=axis, dtype=float)
        low, high = ((slice(None, -n), slice(n, None)) if axis == 0 else (
            (slice(None), slice(None, -n)), (slice(None), slice(n, None))))
        gray = (total[high] - total[low]) / n
    return gray


def between(gray):
    """The level that parts a picture best into dark and bright (after Otsu)."""
    count, _edges = np.histogram(gray, 256, (0, 256))
    level = np.arange(256) + .5
    below = np.cumsum(count)
    above, mean = below[-1] - below, np.cumsum(count * level)
    good = (below > 0) & (above > 0)
    gap = np.zeros(256)
    gap[good] = below[good] * above[good] * (
        mean[good] / below[good] - (mean[-1] - mean[good]) / above[good]) ** 2
    best = np.flatnonzero(gap >= gap.max() * (1 - 1e-9))
    return float(best.mean()) + 1.


# --- edges ------------------------------------------------------------------------------------------

def _sample(gray, x, y):
    """Gray levels between the pixels; the middle of the first pixel is at .5, .5."""
    x, y = np.clip(x - .5, 0, gray.shape[1] - 1.001), np.clip(y - .5, 0, gray.shape[0] - 1.001)
    i, j = x.astype(int), y.astype(int)
    a, b = x - i, y - j
    return ((gray[j, i] * (1 - a) + gray[j, i + 1] * a) * (1 - b)
            + (gray[j + 1, i] * (1 - a) + gray[j + 1, i + 1] * a) * b)


def _edge(gray, middle, along, out, length, far, s):
    """(points, looked lines, contrast) across one side."""
    at = np.linspace(-.42, .42, int(s["count"])) * length
    reach = float(s["reach"])
    way = np.arange(-reach, reach + .01, .5)
    base = middle + out * far
    x = base[0] + along[0] * at[:, None] + out[0] * way
    y = base[1] + along[1] * at[:, None] + out[1] * way
    seen, n = _sample(gray, x, y), max(3, len(way) // 5)
    inside, outside = seen[:, :n].mean(1), seen[:, -n:].mean(1)
    level = (inside + outside) / 2
    below = (seen - level[:, None]) * np.sign(inside - outside)[:, None] < 0
    first = below.argmax(1)
    good = (np.abs(inside - outside) > s["contrast"]) & (first > 0)
    k, row = first[good], np.flatnonzero(good)
    one, two = seen[row, k - 1], seen[row, k]
    off = way[k - 1] + .5 * (one - level[row]) / (one - two)
    lines = np.stack([base + along * at[:, None] + out * way[0],
                      base + along * at[:, None] + out * way[-1]], 1)
    return (base + along * at[good][:, None] + out * off[:, None], lines,
            float(np.median(np.abs(inside - outside))))


def line(points, strict):
    """(point, direction, which points belong to it) of a straight line through points."""
    keep = np.ones(len(points), bool)
    for _round in range(4):
        middle = points[keep].mean(0)
        _u, _s, ways = np.linalg.svd(points[keep] - middle, full_matrices=False)
        miss = np.abs((points - middle) @ ways[1])
        near = miss <= max(.15, strict * float(np.sqrt(np.mean(miss[keep] ** 2))))
        if near.sum() < .3 * len(points) or (near == keep).all():
            break
        keep = near
    return middle, ways[0], keep


def _cross(one, two):
    (p, a), (q, b) = one, two
    s = np.linalg.solve(np.column_stack([a, -b]), q - p)
    return p + a * s[0]


def _need(now, key):
    if now.get(key) is None:
        raise Lost("needs_" + key, ())
    return now[key]


# --- the steps -----------------------------------------------------------------------------------------
# Each takes (what is known, its settings) and returns what it adds. Known from the beginning: gray,
# size (length and width of the part in pixels, about), place (pixels to mm), part (length, width).

def _crop(now, s):
    gray = now["gray"]
    high, wide = gray.shape
    area = np.array([wide * s["left"] / 100, high * s["top"] / 100, wide * (1 - s["right"] / 100),
                     high * (1 - s["bottom"] / 100)])
    if area[2] - area[0] < 10 * FIELD or area[3] - area[1] < 10 * FIELD:
        raise Lost("area", ())
    return {"area": area}


def _smooth(now, s):
    return {"gray": box_mean(now["gray"], int(s["radius"]))}


def _stretch(now, s):
    low, high = np.percentile(rough(now["gray"]), [s["dark"], 100 - s["bright"]])
    if high - low < 1:
        raise Lost("gray", ())
    return {"gray": np.clip((now["gray"] - low) * 255 / (high - low), 0, 255), "levels": (low, high)}


def _inside(now, shape):
    """The fields that are in the chosen area."""
    out = np.ones(shape, bool)
    if now.get("area") is not None:
        left, top, right, bottom = now["area"] / FIELD
        out[:] = False
        out[int(math.ceil(top)):int(bottom), int(math.ceil(left)):int(right)] = True
    return out


def _even(now, s):
    """Surfaces of even brightness: from the middle on, then always from the brightest that is left."""
    small = rough(now["gray"])
    left = _inside(now, small.shape)
    bodies = []
    seed = tuple(np.argwhere(left).mean(0).astype(int))
    # Later seeds lie where it is even all around, not on an edge or a speck.
    around = np.stack([np.roll(small, (i, j), (0, 1)) for i in (-1, 0, 1) for j in (-1, 0, 1)])
    calm = left & (np.ptp(around, axis=0) < s["like"])
    calm[[0, -1]] = calm[:, [0, -1]] = False
    for _try in range(80):
        near = (slice(max(seed[0] - 2, 0), seed[0] + 3), slice(max(seed[1] - 2, 0), seed[1] + 3))
        body = grown((np.abs(small - np.median(small[near])) < s["like"]) & left, seed)
        if body.sum() >= 50:
            bodies.append(body)
        left = left & ~body
        left[seed] = False
        calm &= left
        if not calm.any():
            break
        seed = np.unravel_index(np.where(calm, small, -1).argmax(), small.shape)
    if not bodies:
        raise Lost("nothing", ())
    return _numbered(bodies)


def _part(now, s):
    small = rough(now["gray"])
    area = _inside(now, small.shape)
    level = between(small[area]) if s["auto"] else s["level"]
    surfaces = apart(((small > level) if s["bright"] else (small <= level)) & area)
    if not surfaces.any():
        raise Lost("nothing", ())
    many = np.bincount(surfaces.ravel())
    many[0] = 0
    large = [n for n in np.argsort(-many, kind="stable")[:200] if many[n]]
    return dict(_numbered([surfaces == n for n in large]), count=int((many > 0).sum()),
                level=level)


def _numbered(bodies):
    """Surfaces may lie in one another. The picture to look at has the small ones on top."""
    bodies = sorted(bodies, key=np.sum, reverse=True)
    out = np.zeros(bodies[0].shape, int)
    for n, body in enumerate(bodies, 1):
        out[body] = n
    return {"bodies": bodies, "surfaces": out, "count": len(bodies)}


def _holes(now, _s):
    bodies, more = [], 0
    for body in _need(now, "bodies"):  # a thin line around something is no surface with a hole
        full = filled(body) if whole(body) else body
        if full.sum() >= 4 * body.sum():
            full = body
        more += int(full.sum() - body.sum())
        bodies.append(full)
    out = dict(_numbered(bodies), more=more * FIELD * FIELD)
    if now.get("body") is not None:
        out["body"] = filled(now["body"])
    return out


def _clean(now, s):
    found = _need(now, "bodies")
    kept = [b for b in found if b.sum() * FIELD * FIELD >= s["least"] and (
        whole(b) or not s["edge"])]
    if not kept:
        raise Lost("nothing", ())
    return dict(_numbered(kept), gone=len(found) - len(kept))


def _choose(now, s):
    found = [b for b in _need(now, "bodies") if b.sum() >= 20 and whole(b)]
    if not found:
        raise Lost("whole", ())
    if s["rule"] == "size":
        want, share = now["size"], s["tolerance"] / 100
        off = [max(abs(a - b) - 2 * FIELD for a, b in zip(extent(b)[3:], want)) for b in found]
        good = [b for b, e in zip(found, off) if e < share * min(want) + FIELD]
        if not good:
            body = found[int(np.argmin(off))]
            raise Lost("size", tuple(float(x) / now["scale"] for x in extent(body)[3:]))
        found = good
    middle = np.array(found[0].shape) / 2
    rank = {"size": lambda b: np.linalg.norm(np.argwhere(b).mean(0) - middle),
            "middle": lambda b: np.linalg.norm(np.argwhere(b).mean(0) - middle),
            "large": lambda b: -b.sum()}[s["rule"]]
    return {"body": min(found, key=rank)}


def _edges(now, s):
    """Where the brightness is halfway between inside and outside, along lines across each side."""
    body, gray = _need(now, "body"), now["gray"]
    middle, along, out, long, short = extent(body)
    for _round in range(3):
        looked, points, steps = [], [], []
        for n, (way, other) in enumerate(((out, along), (along, out), (-out, along), (-along, out))):
            length, far = ((long, short) if n % 2 == 0 else (short, long))
            reach = dict(s, reach=max(s["reach"], 2. * FIELD)) if _round == 0 else s
            found = _edge(gray, middle, other, way, length, far / 2, reach)
            if len(found[0]) < .3 * s["count"]:
                raise Lost("edge", (found[2],))
            points.append(found[0])
            looked.append(found[1])
            steps.append(found[2])
        corners = _corners([line(p, 2.5) for p in points])
        middle = corners.mean(0)
        long, short = (float(np.linalg.norm(corners[n + 1] - corners[n])) for n in (0, 1))
        along = (corners[1] - corners[0]) / long
        across = np.array([-along[1], along[0]])
        out = across * np.sign(across @ out)
    return {"points": points, "looked": looked, "contrast": steps}


def _corners(lines):
    return np.array([_cross(lines[a][:2], lines[b][:2]) for a, b in ((3, 0), (0, 1), (1, 2), (2, 3))])


def _lines(now, s):
    points = _need(now, "points")
    found = [line(p, s["strict"]) for p in points]
    return {"corners": _corners(found), "kept": [f[2] for f in found]}


def _middle(now, _s):
    """Without edges: quick, but only to about a pixel."""
    middle, along, out, long, short = extent(_need(now, "body"))
    a, b = along * long / 2, out * short / 2
    return {"corners": np.array([middle - a + b, middle + a + b, middle + a - b, middle - a - b])}


def _measure(now, s):
    corners = _need(now, "corners")
    places = now["place"](corners)
    long, short = (float(np.linalg.norm(places[a] - places[b])) for a, b in ((0, 1), (1, 2)))
    if max(abs(long - now["part"][0]), abs(short - now["part"][1])) > s["tolerance"]:
        raise Lost("measure", (long, short, *now["part"][:2]))
    x, y = places.mean(0)[:2]
    way = (places[1] - places[0]) + (places[2] - places[3])
    angle = (math.atan2(way[1], way[0]) + math.pi / 2) % math.pi - math.pi / 2
    return {"found": (float(x), float(y), angle), "sizes": (long, short)}


DO = {"crop": _crop, "smooth": _smooth, "stretch": _stretch, "even": _even, "part": _part,
      "holes": _holes, "clean": _clean, "choose": _choose, "edges": _edges, "lines": _lines,
      "middle": _middle, "measure": _measure}


def work(known, steps):
    """[(what is known after the step, what it added, None or Lost)] up to the first that fails."""
    now, out = dict(known), []
    for step in steps:
        try:
            new = DO[step["kind"]](now, step)
        except Lost as lost:
            out.append((now, {}, lost))
            break
        except (np.linalg.LinAlgError, ValueError, IndexError, FloatingPointError):
            out.append((now, {}, Lost("odd", ())))
            break
        now = dict(now, **new)
        out.append((now, new, None))
    return out
