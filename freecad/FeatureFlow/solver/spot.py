# SPDX-License-Identifier: LGPL-2.1-or-later
"""Finds an even rectangle in a gray picture, to a small part of a pixel."""
import numpy as np

COARSE = 8  # pixels per field in the first, rough look
LIKE = 14.  # gray levels that count as the same surface


def _grown(mask, seed):
    """The connected fields around the seed."""
    now = np.zeros_like(mask)
    now[seed] = mask[seed]
    while True:
        more = now.copy()
        more[1:] |= now[:-1]
        more[:-1] |= now[1:]
        more[:, 1:] |= now[:, :-1]
        more[:, :-1] |= now[:, 1:]
        more &= mask
        if (more == now).all():
            return now
        now = more


def _sample(gray, x, y):
    """Gray levels between the pixels; the middle of the first pixel is at .5, .5."""
    x, y = np.clip(x - .5, 0, gray.shape[1] - 1.001), np.clip(y - .5, 0, gray.shape[0] - 1.001)
    i, j = x.astype(int), y.astype(int)
    a, b = x - i, y - j
    return ((gray[j, i] * (1 - a) + gray[j, i + 1] * a) * (1 - b)
            + (gray[j + 1, i] * (1 - a) + gray[j + 1, i + 1] * a) * b)


def _edge(gray, middle, along, out, length, far):
    """(point, direction) of the edge at about the distance far from the middle, or None."""
    at = np.linspace(-.42, .42, 90) * length
    way = np.arange(-7., 7.01, .5)
    base = middle + out * far
    x = base[0] + along[0] * at[:, None] + out[0] * way
    y = base[1] + along[1] * at[:, None] + out[1] * way
    seen = _sample(gray, x, y)
    inside, outside = seen[:, :6].mean(1), seen[:, -6:].mean(1)
    level = (inside + outside) / 2
    sign = np.sign(inside - outside)
    below = (seen - level[:, None]) * sign[:, None] < 0
    first = below.argmax(1)
    good = (np.abs(inside - outside) > 12) & (first > 0)
    if good.sum() < 30:
        return None
    k, row = first[good], np.flatnonzero(good)
    one, two = seen[row, k - 1], seen[row, k]
    off = way[k - 1] + .5 * (one - level[row]) / (one - two)
    at = at[good]
    for _round in range(3):  # a line without the points that do not belong to it
        slope, shift = np.polyfit(at, off, 1)
        miss = np.abs(off - slope * at - shift)
        keep = miss <= max(.15, 2.5 * float(np.sqrt(np.mean(miss ** 2))))
        if keep.all() or keep.sum() < 30:
            break
        at, off = at[keep], off[keep]
    direction = along + slope * out
    return base + out * shift, direction / np.linalg.norm(direction)


def _cross(one, two):
    (p, a), (q, b) = one, two
    s = np.linalg.solve(np.column_stack([a, -b]), q - p)
    return p + a * s[0]


def rectangle(gray):
    """Four corners in pixels, in order around it, the first side being a long one; or None."""
    gray = np.asarray(gray, float)
    high, wide = gray.shape
    h, w = high // COARSE, wide // COARSE
    rough = gray[:h * COARSE, :w * COARSE].reshape(h, COARSE, w, COARSE).mean((1, 3))
    left, seed = np.ones(rough.shape, bool), (h // 2, w // 2)
    for _try in range(8):  # what is in the middle, or else the brightest that is left
        level = np.median(rough[max(seed[0] - 2, 0):seed[0] + 3, max(seed[1] - 2, 0):seed[1] + 3])
        body = _grown(np.abs(rough - level) < LIKE, seed)
        whole = not (body[0].any() or body[-1].any() or body[:, 0].any() or body[:, -1].any())
        if whole and body.sum() >= 50:
            break
        left &= ~body
        left[seed] = False
        if not left.any():
            return None
        seed = np.unravel_index(np.where(left, rough, -1).argmax(), rough.shape)
    else:
        return None  # nothing there, or not all of it in the picture
    y, x = np.nonzero(body)
    points = np.column_stack([x + .5, y + .5]) * COARSE
    middle = points.mean(0)
    _size, ways = np.linalg.eigh(np.cov((points - middle).T))
    along, out = ways[:, 1], ways[:, 0]
    for _round in range(3):
        sides = []
        for way, other in ((out, along), (along, out), (-out, along), (-along, out)):
            if not sides and _round == 0:
                flat = points - middle
                size = {0: np.ptp(flat @ along), 1: np.ptp(flat @ out)}
                reach = {0: size[1] / 2 + COARSE / 2, 1: size[0] / 2 + COARSE / 2}
                half = [_reach(gray, middle, v, level, reach[n % 2]) for n, v in enumerate(
                    (out, along, -out, -along))]
            length = size[0] if len(sides) % 2 == 0 else size[1]
            found = _edge(gray, middle, other, way, length, half[len(sides)])
            if found is None:
                return None
            sides.append(found)
        corners = np.array([_cross(sides[a], sides[b]) for a, b in ((3, 0), (0, 1), (1, 2), (2, 3))])
        middle = corners.mean(0)
        long, short = corners[1] - corners[0], corners[2] - corners[1]
        size = {0: np.linalg.norm(long), 1: np.linalg.norm(short)}
        along = long / size[0]
        out = np.array([-along[1], along[0]]) * np.sign(np.dot([-along[1], along[0]], out))
        half = [size[1] / 2, size[0] / 2] * 2
    return corners


def _reach(gray, middle, way, level, about):
    """How far the surface goes from the middle, along a few lines; robust, to a pixel."""
    side, out = np.array([-way[1], way[0]]), []
    at = np.arange(.6 * about, 1.3 * about, 1.)
    for shift in (-.3, -.15, 0., .15, .3):
        start = middle + side * shift * about * .5
        line = _sample(gray, start[0] + way[0] * at, start[1] + way[1] * at)
        gone = np.abs(line - level) > LIKE
        out.append(at[gone.argmax()] if gone.any() else about)
    return float(np.median(out))
