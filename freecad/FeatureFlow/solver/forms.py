# SPDX-License-Identifier: LGPL-2.1-or-later
"""The form of a thing that lies flat: its heights from above and below, what a camera over it sees
of its edge, after which turn it looks the same, and where a gripper can hold it.

The thing stands in its own frame: the origin in the middle of its lower side, Z up, mm.
"""
import copy
import math

import numpy as np

from . import vision

FINGER, THICK = 9., 8.5  # mm, half the width of a finger, and its thickness, both with some room
EVEN = .3  # mm by which a surface may be uneven where the fingers stand on it
LEAST, AIR = 8., 1.5  # mm that the fingers need to hold, and that they stay above a step
ROUND = 0  # the turn of a round thing


class Form:
    def __init__(self, points, triangles, cells=300):
        points = np.asarray(points, float)
        _same, first, to = np.unique(np.round(points, 4), axis=0, return_index=True,
                                     return_inverse=True)
        self.points, triangles = points[first], to.reshape(-1)[np.asarray(triangles, int)]
        a, b, c = self.points[triangles].transpose(1, 0, 2)
        out = np.cross(b - a, c - a)
        large = np.linalg.norm(out, axis=1)
        good = large > 1e-9
        self.triangles, self.out = triangles[good], out[good] / large[good, None]
        self.low, self.high = self.points.min(0), self.points.max(0)
        self.step = max(float((self.high - self.low)[:2].max()) / cells, .05)
        self._raster()
        self._edges()
        self.turns, self.middle = self._same_after()
        self.plain = self._is_plain()
        self.grips = {}  # found so far: {(room, deep): place to hold it}

    # --- heights ------------------------------------------------------------------------------
    def _raster(self):
        """Upper and lower side on a grid; the middle of field 0, 0 is half a step from the corner."""
        nx, ny = (int(math.ceil((h - l) / self.step - 1e-6)) for l, h in zip(
            self.low[:2], self.high[:2]))
        nx, ny = max(nx, 1), max(ny, 1)
        top, bottom = np.full((nx, ny), -np.inf), np.full((nx, ny), np.inf)
        for tri in self.triangles[abs(self.out[:, 2]) > 1e-6]:
            p = self.points[tri]
            flat = (p[:, :2] - self.low[:2]) / self.step - .5
            i0, j0 = np.maximum(np.ceil(flat.min(0) - 1e-6).astype(int), 0)
            i1, j1 = np.minimum(np.floor(flat.max(0) + 1e-6).astype(int), (nx - 1, ny - 1))
            if i1 < i0 or j1 < j0:
                continue
            x, y = np.arange(i0, i1 + 1)[:, None], np.arange(j0, j1 + 1)[None]
            (ax, ay), (bx, by), (cx, cy) = flat
            whole = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            u = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / whole
            v = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / whole
            inside = (u > -1e-9) & (v > -1e-9) & (u + v < 1 + 1e-9)
            z = u * p[0, 2] + v * p[1, 2] + (1 - u - v) * p[2, 2]
            part = slice(i0, i1 + 1), slice(j0, j1 + 1)
            top[part] = np.maximum(top[part], np.where(inside, z, -np.inf))
            bottom[part] = np.minimum(bottom[part], np.where(inside, z, np.inf))
        tall = self.high[2]  # facets of round things are a little off
        self.top = np.where(top > tall - .06, tall, top)
        self.bottom = np.where(bottom < .06, 0., bottom)
        self.cover = np.isfinite(top)
        self.area = float(vision.filled(self.cover).sum()) * self.step ** 2  # with its openings
        i, j = np.nonzero(self.cover)
        self.fields = self.low[:2] + (np.column_stack([i, j]) + .5) * self.step
        core = self.cover.copy()  # without the edge, so that things may stand side by side
        for axis in (0, 1):
            for way in (1, -1):
                core &= np.roll(self.cover, way, axis)
        core[[0, -1]] = core[:, [0, -1]] = False
        if not core.any():
            core = self.cover
        i, j = np.nonzero(core)
        every = max(1, len(i) // 6000)
        self.under = np.column_stack([
            self.low[0] + (i + .5) * self.step, self.low[1] + (j + .5) * self.step,
            self.bottom[i, j]])[::every]

    def height(self, x, y):
        """The upper side at places, -inf beside the thing."""
        u = (np.asarray(x, float) - self.low[0]) / self.step - .5
        v = (np.asarray(y, float) - self.low[1]) / self.step - .5
        nx, ny = self.top.shape
        i, j = np.round(u).astype(int), np.round(v).astype(int)
        good = (i >= 0) & (j >= 0) & (i < nx) & (j < ny)
        near = np.where(good, self.top[np.clip(i, 0, nx - 1), np.clip(j, 0, ny - 1)], -np.inf)
        a, b = (np.clip(np.floor(w).astype(int), 0, max(n - 2, 0)) for w, n in ((u, nx), (v, ny)))
        c, d = np.minimum(a + 1, nx - 1), np.minimum(b + 1, ny - 1)
        s, t = np.clip(u - a, 0, 1), np.clip(v - b, 0, 1)
        four = self.top[a, b], self.top[c, b], self.top[a, d], self.top[c, d]
        even = np.isfinite(near) & np.all(np.isfinite(four), axis=0)
        four = [np.where(even, f, 0.) for f in four]
        fine = (1 - s) * (1 - t) * four[0] + s * (1 - t) * four[1] + (1 - s) * t * four[2] + (
            s * t * four[3])
        return np.where(even, fine, near)

    def rests_on(self, place, other, there):
        """The height at which this thing, over a place, comes to lie on another one; or -inf."""
        move = np.linalg.inv(there) @ place
        x, y = (self.under[:, :2] @ move[:2, :2].T + move[:2, 3]).T
        return float((there[2, 3] + other.height(x, y) - self.under[:, 2]).max())

    def ahead(self, angle):
        """How far it reaches in the direction of X, turned by an angle about its origin."""
        return float((self.points[:, 0] * math.cos(angle) - self.points[:, 1] * math.sin(angle)).max())

    # --- what it looks like ----------------------------------------------------------------------
    def _edges(self):
        """The edges with the triangles on both sides."""
        t, many = self.triangles, len(self.triangles)
        ends = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
        owner = np.tile(np.arange(many), 3)
        order = np.lexsort((ends[:, 1], ends[:, 0]))
        ends, owner = ends[order], owner[order]
        pair = (ends[1:] == ends[:-1]).all(1)
        first = np.flatnonzero(pair)
        self.ends, self.sides = ends[first], np.column_stack([owner[first], owner[first + 1]])

    def outline(self, eye, to_picture, many=500, off=1.2, upper=False):
        """(places on its edge as seen from the eye, the way out in the picture as unit vectors).

        eye: where the camera is; to_picture: pixels of places, both in the frame of the thing.
        Also the edges of openings that one can look through count. upper: the edge of what faces
        up instead. In a stack of equal things, walls and openings go on below without an edge."""
        a = self.points[self.triangles[:, 0]]
        seen = ((eye - a) * self.out).sum(1) > 0
        if upper:
            seen &= self.out[:, 2] > .7
        on = seen[self.sides[:, 0]] != seen[self.sides[:, 1]]
        one, two = self.points[self.ends[on, 0]], self.points[self.ends[on, 1]]
        long = np.linalg.norm(two - one, axis=1)
        gap = max(long.sum() / many, .05)
        count = np.maximum(np.round(long / gap).astype(int), 1)
        which = np.repeat(np.arange(len(one)), count)
        number = np.arange(len(which)) - np.repeat(np.cumsum(count) - count, count)
        share = ((number + .5) / count[which])[:, None]
        places = one[which] * (1 - share) + two[which] * share
        p, q = to_picture(one), to_picture(two)
        way = (q - p)[which]
        good = np.linalg.norm(way, axis=1) > 1e-9
        places, which, way = places[good], which[good], way[good]
        out = np.column_stack([-way[:, 1], way[:, 0]]) / np.linalg.norm(way, axis=1)[:, None]
        at, corners = to_picture(places), to_picture(self.points)[self.triangles[seen]]
        left, right = _covered(at + off * out, corners), _covered(at - off * out, corners)
        edge = left != right
        return places[edge], np.where(left[edge, None], -out[edge], out[edge])

    def _rim(self):
        """Places on its edge seen from far above."""
        far = np.array([*self.points[:, :2].mean(0), 1e7])
        return self.outline(far, lambda p: p[:, :2] / self.step, 700)[0][:, :2]

    def _same_after(self):
        """(after which part of a full turn it is the same again from above, 0: round; around where)"""
        rim = self._rim()
        box, heavy = (self.low + self.high)[:2] / 2, self.fields.mean(0)
        reach = float(np.linalg.norm(rim - box, axis=1).max())
        loose = max(.004 * reach, 2.2 * self.step)
        inner = self.under[::max(1, len(self.under) // 800)].copy()
        inner[:, 2] = self.height(*inner[:, :2].T)

        def same(around, angle):
            c, s = math.cos(angle), math.sin(angle)
            moved = (rim - around) @ np.array([[c, s], [-s, c]]) + around
            if max(np.linalg.norm(rim - p, axis=1).min() for p in moved[::3]) >= loose:
                return False
            x, y = ((inner[:, :2] - around) @ np.array([[c, s], [-s, c]]) + around).T
            near = np.zeros(len(x), bool)  # a step may be a field further on
            for u, v in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2)):
                near |= abs(self.height(x + u * self.step, y + v * self.step) - inner[:, 2]) < 1.
            return near.mean() > .995

        for around in (box, heavy):
            if all(same(around, 2 * math.pi / n) for n in (7, 5, 4)):
                return ROUND, around
            best = next((n for n in range(12, 1, -1) if same(around, 2 * math.pi / n)), 1)
            if best > 1:
                return best, around
        return 1, box

    def _is_plain(self):
        """Whether it looks like a rectangle from above, longer than wide, with its top all along."""
        long, wide = (self.high - self.low)[:2]
        i, j = (slice(2, max(n - 2, 3)) for n in self.top.shape)
        rim = np.concatenate([self.top[2, j], self.top[-3, j], self.top[i, 2], self.top[i, -3]]) if (
            min(self.top.shape) > 6) else np.array([-np.inf])
        return bool(self.turns == 2 and long > 1.05 * wide and (rim > self.high[2] - .1).mean() > .97)

    # --- holding it ---------------------------------------------------------------------------------
    def grip(self, room, deep):
        """(x, y, height of the finger tips, angle, whether they stand beside it), or None.

        room: between the fingers, which stand apart in Y of the tool; deep: how far they reach out
        of the gripper. They stand on an even surface, beside something that fits between them, or
        beside what stands up from it, such as the hub of a flange."""
        return self._grip(room, deep) or self._above(room, deep)

    def _above(self, room, deep):
        top = float(self.high[2])
        highest = self.points[self.triangles][:, :, 2].max(1)
        for level in np.unique(np.round(self.points[:, 2], 2)):
            if level < .01 or top - level < LEAST + AIR:
                continue
            upper = copy.copy(self)  # only what is above the step
            on = highest > level + .1
            upper.triangles, upper.out = self.triangles[on], self.out[on]
            held = upper._beside(self.fields.mean(0), room)
            if held is not None:
                x, y, _z, angle, beside = held
                return x, y, max(float(level) + AIR, top - deep), angle, beside
        return None

    def _grip(self, room, deep):
        heavy = self.fields.mean(0)
        box = (self.low + self.high)[:2] / 2
        if np.linalg.norm(heavy - box) < 1.5 * self.step:
            heavy = box
        rest = self.fields[::max(1, len(self.fields) // 1500)]
        rest = rest[np.argsort(np.linalg.norm(rest - heavy, axis=1))]
        spots = np.vstack([heavy, rest])

        def even(share):
            hand = room / 2 + THICK
            x, y = np.meshgrid(np.linspace(-1, 1, 5) * FINGER * share, np.concatenate(
                [w * np.linspace(room / 2, hand, 4) for w in (-1, 1)]) * share)
            a, b = np.meshgrid(np.linspace(-3, 3, 9) * FINGER, np.linspace(-1, 1, 9) * (hand + 6))
            best = None
            for angle in (0., math.pi / 2):
                c, s = (1., 0.) if angle == 0 else (0., 1.)
                def over(u, v):
                    u, v = u.ravel(), v.ravel()
                    return self.height(spots[:, :1] + c * u - s * v, spots[:, 1:] + s * u + c * v)
                under, around = over(x, y), over(a, b)
                z = under.max(1)
                with np.errstate(invalid="ignore"):
                    good = np.isfinite(under).all(1) & (z - under.min(1) < EVEN) & (
                        around.max(1) < z + deep)
                if good.any():
                    n = int(good.argmax())
                    off = float(np.linalg.norm(spots[n] - heavy)) + (1. if angle else 0.)
                    if best is None or off < best[0]:
                        best = off, (*map(float, spots[n]), float(z[n]), angle, False)
            return best and best[1]

        return even(1.) or self._beside(heavy, room) or even(.4)

    def _beside(self, heavy, room):
        far = float(np.linalg.norm(self.high - self.low))
        along = np.arange(-far, far, .1)
        flat = self.points[self.triangles[abs(self.out[:, 2]) > 1e-6]][:, :, :2]
        best = None
        for angle in np.radians(np.arange(0, 180, 15)):
            c, s = math.cos(angle), math.sin(angle)
            ends = []
            for x in (-.8 * FINGER, 0., .8 * FINGER):
                line = heavy + np.column_stack([c * x - s * along, s * x + c * along])
                near = self._near(line, flat)
                if near.any():
                    ends += [along[near].min(), along[near].max()]
            if len(ends) < 6 or max(ends) - min(ends) > room - .8:
                continue
            middle, wide = (max(ends) + min(ends)) / 2, max(ends) - min(ends)
            if abs(middle) < .11:
                middle = 0.
            x, y = heavy + middle * np.array([-s, c])
            tall = float(np.max(self.height([x], [y])))
            tall = tall if math.isfinite(tall) else float(self.high[2])
            if best is None or wide < best[0] - .3:
                best = wide, (float(x), float(y), tall / 2 - min(1.5, .1 * tall), angle, True)
        return best and best[1]

    def _near(self, line, flat):
        """Which places of a line are in the thing, seen from above."""
        low, high = self.low[:2], self.high[:2]
        out = ((line >= low) & (line <= high)).all(1)
        if out.any():
            out[out] = _covered(line[out], flat)
        return out


def _covered(at, corners):
    """Which points are in at least one of the triangles of a picture."""
    out = np.zeros(len(at), bool)
    a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
    u, v = b - a, c - a
    area = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    good = abs(area) > 1e-12
    a, u, v, area = a[good], u[good], v[good], area[good]
    for n in range(0, len(at), 400):
        p = at[n:n + 400, None] - a
        s = (p[:, :, 0] * v[:, 1] - p[:, :, 1] * v[:, 0]) / area
        t = (u[:, 0] * p[:, :, 1] - u[:, 1] * p[:, :, 0]) / area
        out[n:n + 400] = ((s >= -1e-9) & (t >= -1e-9) & (s + t <= 1 + 1e-9)).any(1)
    return out
