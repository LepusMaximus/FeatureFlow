# SPDX-License-Identifier: LGPL-2.1-or-later
"""Image processing from building blocks: a list of steps finds a part in a gray picture.

Each step takes what the steps before it found and adds something: a better picture, surfaces, the
chosen surface, points on its edges, its corners, and at last its place in mm. What a step finds is
kept, so that it can be looked at. Pixels count from the upper left corner of the picture; the
middle of the first pixel is at .5, .5.
"""
import math

import numpy as np

FIELD = 8  # pixels per field in the rough picture in which surfaces are looked for
SIDES = 4
CLEAR = .8  # with so much of the outline found, there is no need to look for another one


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


# --- parts of any form -------------------------------------------------------------------------------
# These also know form (see forms.py), base (the height of its lower side), eye (where the camera is)
# and project (pixels of places in mm).

def _on(now, s):
    """What interrupts an even surface: the holes in the most common levels of brightness."""
    small = rough(now["gray"])
    area = _inside(now, small.shape)
    left, bodies, grounds, around = area.copy(), [], 0, ~area
    for _try in range(12):
        if left.sum() < .03 * area.sum() or grounds == 8:
            break
        count = np.convolve(np.histogram(small[left], 256, (0, 256))[0], np.ones(5), "same")
        level = float(count.argmax()) + .5
        level = float(np.median(small[left & (abs(small - level) < 4)]))
        same = (abs(small - level) < s["like"]) & area
        left &= ~same
        fields = apart(same)
        many = np.bincount(fields.ravel())
        many[0] = 0
        for n in np.argsort(-many, kind="stable")[:2]:
            if many[n] < .03 * area.sum():
                continue
            grounds += 1
            ground = fields == n
            if not whole(ground):
                around |= ground
            bodies += _pieces(filled(ground) & ~ground & area)
    # What touches the edge of a belt is inside of several surfaces, with thin lines between them.
    thin = _wider(~_wider(around))
    bodies += [b for b in _pieces(thin & ~around) if whole(b) and not any(
        (b ^ other).sum() < .2 * b.sum() for other in bodies)]
    if not bodies:
        raise Lost("lies", ())
    return _numbered(bodies)


def _wider(mask):
    out = mask.copy()
    for axis in (0, 1):
        out = out | np.roll(out, 1, axis) | np.roll(out, -1, axis)
    return out


def _pieces(mask):
    """The largest separate surfaces, each with its holes."""
    fields = apart(mask)
    sizes = np.bincount(fields.ravel())
    sizes[0] = 0
    return [filled(fields == k) for k in np.argsort(-sizes, kind="stable")[:20] if sizes[k] >= 6]


def _cam(now, pose_):
    """(the camera, and the way from places to pixels, both in the frame of the part)"""
    x, y, angle = pose_
    c, s = math.cos(angle), math.sin(angle)
    turn = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.]])
    at = np.array([x, y, now["base"]])
    return (now["eye"] - at) @ turn, lambda p: now["project"](p @ turn.T + at)


def _match(now, s):
    """Lays the form over each surface, turned in all ways. Keeps the ways that suit best."""
    form, found = now["form"], []
    inner = form.under[::max(1, len(form.under) // 700)].copy()
    inner[:, 2] = form.height(*inner[:, :2].T)
    nearest = None
    for body in _need(now, "bodies"):
        y, x = np.nonzero(body)
        middle = np.array([x.min() + x.max() + 1, y.min() + y.max() + 1]) * FIELD / 2
        place = now["place"](middle[None])[0][:2]
        rim, _out = form.outline(*_cam(now, (*place, 0.)), 300)
        drawn = _cam(now, (*place, 0.))[1](rim)
        one, two = _cam(now, (*place, 0.))[1](np.array([[0, 0, form.high[2]], [10, 0, form.high[2]]]))
        size = form.area * float(np.linalg.norm(two - one) / 10) ** 2
        share = len(x) * FIELD * FIELD / max(size, 1.)
        if nearest is None or abs(math.log(share)) < abs(math.log(nearest)):
            nearest = share
        blur = np.ptp(drawn, axis=0).sum() * 2 * .8 * FIELD / max(size, 1.)  # the fields are coarse
        if abs(share - 1) > s["tolerance"] / 100 + blur:
            continue
        angles = np.radians(np.arange(0., 360., 360. if form.turns == 0 else 3.))
        marks, spots, zero = [], [], np.array([[0, 0, form.high[2]]])
        for angle in angles:
            _eye, to = _cam(now, (*place, angle))
            at = to(inner)
            shift = middle - _middle_of(to(rim))
            spots.append(now["place"](to(zero) + shift)[0][:2])
            at += shift
            i, j = np.floor(at / FIELD).astype(int).T
            good = (i >= 0) & (j >= 0) & (i < body.shape[1]) & (j < body.shape[0])
            marks.append(body[j[good], i[good]].sum() / len(at))
        marks = np.array(marks)
        for n in np.argsort(-marks, kind="stable"):
            if marks[n] < max(marks.max() - .12, .6):
                break
            if all(abs((angles[n] - a + math.pi) % (2 * math.pi) - math.pi) > .3
                   for b, _m, (_x, _y, a) in found if b is body):
                found.append((body, float(marks[n]), (*map(float, spots[n]), float(angles[n]))))
    if not found:
        raise Lost("form", (100 * (nearest or 0.),))
    found.sort(key=lambda f: -f[1])
    best = found[0]
    return {"body": best[0], "poses": [f[2] for f in found[:10]],
            "drawn": _drawn(now, best[2]), "fits": best[1]}


def _middle_of(points):
    return (points.min(0) + points.max(0)) / 2


def _drawn(now, pose_, upper=False):
    """The outline at a place, in pixels."""
    eye, to = _cam(now, pose_)
    return to(now["form"].outline(eye, to, 400, upper=upper)[0])


def _probe(gray, at, out, reach, contrast):
    """Where the edge is along lines from outside in: (how far out it is, where one was found)."""
    way = np.arange(reach, -reach - .01, -.5)
    seen = _sample(gray, at[:, :1] + out[:, :1] * way, at[:, 1:] + out[:, 1:] * way)
    n = max(3, len(way) // 8)
    outside = seen[:, :n].mean(1)
    off = abs(seen - outside[:, None])
    first = (off > contrast).argmax(1)
    row = np.arange(len(at))
    good = (off[row, first] > contrast) & (first >= n) & (first < len(way) - 2)
    # the brightness just inside: the next pixels after the first change
    near = np.minimum(first[:, None] + np.arange(0, 4), len(way) - 1)
    inside = off[row[:, None], near].max(1)
    k = (off >= inside[:, None] / 2).argmax(1)
    good &= k > 0
    k = np.maximum(k, 1)
    one, two = off[row, k - 1], off[row, k]
    step = np.clip((inside / 2 - one) / np.where(two > one, two - one, 1.), 0, 1)
    return way[k - 1] - .5 * step, good


def _settle(now, s, start, upper=False):
    """Moves and turns the outline until it lies on the edges of the picture."""
    form, gray, here = now["form"], now["gray"], np.array(start, float)
    for number, reach in enumerate((3. * FIELD, 2. * FIELD, s["reach"], s["reach"], s["reach"])):
        eye, to = _cam(now, here)
        places, out = form.outline(eye, to, int(s["count"]), upper=upper)
        if len(places) < 12:
            return None
        at = to(places)
        off, good = _probe(gray, at, out, reach, s["contrast"])
        if good.sum() < .3 * len(at):
            return None
        rows = []
        for n, much in enumerate((.1, .1, 1e-3)):
            other = here.copy()
            other[n] += much
            rows.append(((_cam(now, other)[1](places) - at) * out).sum(1) / much)
        rows = np.column_stack(rows[:2] if form.turns == 0 else rows)
        keep, move = good.copy(), None
        for _round in range(6):
            move = np.linalg.lstsq(rows[keep], off[keep], rcond=None)[0]
            miss = abs(off - rows @ move)
            limit = max(.3, 2.5 * 1.4826 * float(np.median(miss[good])))
            near = good & (miss < limit)
            if near.sum() < .3 * len(at) or (near == keep).all():
                break
            keep = near
        here[:len(move)] += move
        if number > 2 and abs(move[:2]).max() < 1e-4:
            break
    fit = float(np.sqrt(np.mean(miss[keep] ** 2)))
    return here, at + out * off[:, None], keep, good, fit, float(keep.sum() / len(at)), upper


def _upper_tells(now, pose_):
    """Whether the edge of what faces up is most of the outline. A bent sheet has too little of it."""
    eye, to = _cam(now, pose_)
    zero = to(np.zeros((1, 3)))
    a, b = (np.ptp(np.vstack([to(now["form"].outline(eye, to, 300, upper=u)[0]), zero]), axis=0)
            for u in (False, True))
    return bool((b > a - 2 * FIELD).all())


def _fit(now, s):
    poses = _need(now, "poses")
    found = [f for f in (_settle(now, s, p) for p in poses) if f is not None]
    if max((f[5] for f in found), default=0.) < max(s["least"] / 100, CLEAR):
        found += [f for f in (_settle(now, s, p, True) for p in poses if _upper_tells(now, p))
                  if f is not None]
    if not found:
        raise Lost("weak", ())
    mark = lambda f: f[5] - .15 * f[4]  # noqa: E731, as much of the outline as possible, near by
    found.sort(key=lambda f: -mark(f))
    here, points, keep, good, fit, share, upper = found[0]
    if share < s["least"] / 100:
        raise Lost("fit", (100 * share,))
    turns = now["form"].turns
    for other in found[1:]:
        turn = (other[0][2] - here[2]) * (turns or 0) / (2 * math.pi)
        if mark(found[0]) - mark(other) < .02 and turns and abs(turn - round(turn)) > .1 * turns / 2 and (
                np.linalg.norm(other[0][:2] - here[:2]) < 20):
            raise Lost("same", ())
    angle = (here[2] + math.pi) % (2 * math.pi) - math.pi
    return {"found": (float(here[0]), float(here[1]), float(angle)), "edge": points[good],
            "kept": keep[good], "drawn": _drawn(now, here, upper), "fits": share, "miss": fit}


DO = {"crop": _crop, "smooth": _smooth, "stretch": _stretch, "even": _even, "part": _part,
      "holes": _holes, "clean": _clean, "choose": _choose, "edges": _edges, "lines": _lines,
      "middle": _middle, "measure": _measure, "on": _on, "match": _match, "fit": _fit}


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
