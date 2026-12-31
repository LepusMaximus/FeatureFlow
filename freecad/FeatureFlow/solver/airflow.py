# SPDX-License-Identifier: LGPL-2.1-or-later
"""How air or a liquid flows around a part, or through it. Used by simsolver.py.

The flow is followed step by step on a grid of boxes that are small near the part and grow
away from it. Boxes at the surface are cut: only the open share of each side lets something
through. The equations are those of Navier and Stokes for a constant density. Eddies smaller
than a box are left to the damping of the scheme (outside) or to Nikuradse's mixing length
(in a pipe), and the layer at the wall to the law of the wall. Each step solves one equation
for the pressure, by conjugate gradients; the box without the part, which can be solved
directly, leads the way.

Units are m, s and kg. Speeds are stored on the sides of the boxes, pressures in the middle,
divided by the density.
"""
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy import linalg, ndimage, sparse
from scipy.sparse import csgraph

from femcore import Failed, say

RAYS = 7  # rays per box and direction that measure the open share of its sides
CELLS = {"fast": 90000, "normal": 260000, "fine": 800000}
FRAMES = 60  # stored pictures of the moving flow
STEPS = 150  # stored places on each path
F = np.float32


# --- the grid -----------------------------------------------------------------------------

def _crossings(triangles, axis, first, second):
    """Where rays along the axis meet the triangles: (number of the ray, place), sorted."""
    a, b = [k for k in range(3) if k != axis]
    p, q, deep = triangles[:, :, a], triangles[:, :, b], triangles[:, :, axis]
    twice = (p[:, 1] - p[:, 0]) * (q[:, 2] - q[:, 0]) - (p[:, 2] - p[:, 0]) * (q[:, 1] - q[:, 0])
    good = np.abs(twice) > 1e-30
    p, q, deep, twice = p[good], q[good], deep[good], twice[good]
    i0, i1 = np.searchsorted(first, p.min(1)), np.searchsorted(first, p.max(1))
    j0, j1 = np.searchsorted(second, q.min(1)), np.searchsorted(second, q.max(1))
    wide, high = i1 - i0, j1 - j0
    count = wide * high
    rays, places = [], []
    order = np.flatnonzero(count)
    ends = np.cumsum(count[order])
    start = 0
    while start < len(order):  # in portions that fit into memory
        stop = max(np.searchsorted(ends, (ends[start - 1] if start else 0) + 4_000_000), start + 1)
        some = order[start:stop]
        start = stop
        which = np.repeat(some, count[some])
        n = np.arange(len(which)) - np.repeat(np.cumsum(count[some]) - count[some], count[some])
        i, j = i0[which] + n // high[which], j0[which] + n % high[which]
        x, y = first[i], second[j]
        w = []
        for k in range(3):
            l, m = (k + 1) % 3, (k + 2) % 3
            w.append(((p[which, l] - x) * (q[which, m] - y) - (p[which, m] - x) * (q[which, l] - y))
                     / twice[which])
        hit = (w[0] >= 0) & (w[1] >= 0) & (w[2] >= 0)
        rays.append((i * len(second) + j)[hit])
        places.append(sum(w[k] * deep[which, k] for k in range(3))[hit])
    if not rays:
        return np.zeros(0, int), np.zeros(0)
    rays, places = np.concatenate(rays), np.concatenate(places)
    order = np.lexsort((places, rays))
    return rays[order], places[order]


def _inside(bodies, axis, first, second):
    """The stretches of the rays that are inside of the bodies: (ray, begin, end)."""
    found = []
    for triangles in bodies:
        rays, places = _crossings(triangles, axis, first, second)
        new = np.append(True, rays[1:] != rays[:-1]) if len(rays) else np.zeros(0, bool)
        begins = np.flatnonzero(new)
        number = np.arange(len(rays)) - np.repeat(begins, np.diff(np.append(begins, len(rays))))
        enter = np.flatnonzero(number % 2 == 0)
        enter = enter[enter + 1 < len(rays)]
        enter = enter[rays[enter + 1] == rays[enter]]
        found.append(np.stack([rays[enter], places[enter], places[enter + 1]]))
    rays, begin, end = np.concatenate(found, axis=1) if found else np.zeros((3, 0))
    return rays.astype(int), begin, end


def _jitter(edges, count=RAYS):
    """Places of the rays in each box, a hair off the middle so that none runs in an edge."""
    share = (np.arange(count) + .5) / count + 3.7e-4
    return (edges[:-1, None] + np.diff(edges)[:, None] * share).ravel()


class Grid:
    def __init__(self, edges, bodies, filled):
        """edges: for x, y and z. bodies: triangles of closed surfaces, each (n, 3, 3).

        filled: whether the bodies are the solid part; otherwise they are the room that flows.
        """
        self.edges = [np.asarray(e, float) for e in edges]
        self.d = [np.diff(e) for e in self.edges]
        self.mid = [(e[1:] + e[:-1]) / 2 for e in self.edges]
        self.shape = tuple(len(d) for d in self.d)
        self.volume = np.einsum("i,j,k->ijk", *self.d).astype(F)
        self.h = min(d.min() for d in self.d)
        self.open = [None] * 3
        self.share = None
        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(self._cut, axis, bodies, filled) for axis in range(3)]
            for job in jobs:
                job.result()
        self.area = []
        for axis in range(3):
            one, two = [self.d[k] for k in range(3) if k != axis]
            self.area.append(np.expand_dims(np.outer(one, two), axis).astype(F))

    def _cut(self, axis, bodies, filled):
        """The open share of the sides across this axis, and with it that of the boxes."""
        a, b = [k for k in range(3) if k != axis]
        first, second = _jitter(self.edges[a]), _jitter(self.edges[b])
        rays, begin, end = _inside(bodies, axis, first, second)
        planes, count = self.edges[axis], len(first) * len(second)
        low, high = np.searchsorted(planes, begin), np.searchsorted(planes, end)
        n = len(planes)
        local = np.interp(begin, self.mid[axis], self.d[axis])
        inside = np.zeros((count, n + 1), np.int16)
        np.add.at(inside, (rays, low), 1)
        np.add.at(inside, (rays, high), -1)
        inside = np.cumsum(inside, axis=1)[:, :n] > 0
        thin = None
        if filled:  # a wall between two planes closes the nearer one
            slim = end - begin < 1.5 * local
            between = slim & (low == high)
            near = np.clip(low[between], 1, n - 1)
            middle = (begin + end)[between] / 2
            near -= middle - planes[near - 1] < planes[near] - middle
            inside[rays[between], near] = True
            thin = np.zeros((count, n), bool)
            for step in (-1, 0, 1):
                thin[rays[slim], np.clip(low[slim] + step, 0, n - 1)] = True
        cells = (len(self.d[a]), RAYS, len(self.d[b]), RAYS, n)
        inside = inside.reshape(cells)
        share = inside.mean(axis=(1, 3), dtype=F)
        if filled and thin.any():
            # Where walls are thinner than a box, a side is open or closed as a whole. So no
            # gaps remain in a slanting wall.
            slim = thin.reshape(cells).any(axis=(1, 3))
            share = np.where(slim, inside[:, RAYS // 2, :, RAYS // 2] | (share > .7), share)
        free = 1 - share if filled else share
        free = np.where(free < .02, 0, free)
        self.open[axis] = np.ascontiguousarray(np.moveaxis(free, 2, axis)).astype(F)
        if axis == 0:
            length = np.zeros((count, n), F)
            full = np.zeros((count, n + 1), F)
            np.add.at(full, (rays, low), 1)
            np.add.at(full, (rays, high), -1)
            np.add.at(length, (rays, np.minimum(low, n - 1)), -(begin - planes[0]) * (low < n))
            np.add.at(length, (rays, np.minimum(high, n - 1)), (end - planes[0]) * (high < n))
            length = np.cumsum(length, axis=1) + np.cumsum(full, axis=1)[:, :n] * (
                planes - planes[0]).astype(F)
            part = np.diff(length, axis=1).reshape(cells[:4] + (n - 1,)).mean(axis=(1, 3))
            part = np.clip(np.moveaxis(part, 2, 0) / self.d[0][:, None, None], 0, 1)
            self.share = (1 - part if filled else part).astype(F)

    def index(self, points):
        """Places as numbers of boxes with fractions, for ndimage."""
        return np.stack([np.interp(points[..., k], self.mid[k], np.arange(self.shape[k]))
                         for k in range(3)])


def _side(array, axis, start, stop):
    at = [slice(None)] * 3
    at[axis] = slice(start, stop)
    return array[tuple(at)]


def grown(low, high, size, before, after, rate=1.2):
    """Edges of boxes: even from low to high, then growing until the ends are reached."""
    count = max(int(np.ceil((high - low) / size)), 1)
    middle = (low + high) / 2
    core = middle + (np.arange(count + 1) - count / 2) * size

    def steps(length):
        out, step = [], size
        while sum(out) < length:
            step *= rate
            out.append(step)
        return np.cumsum(out)

    return np.concatenate([core[0] - steps(before)[::-1], core, core[-1] + steps(after)])


# --- pressure ------------------------------------------------------------------------------

class Pressure:
    """Solves div(open grad p) = source."""

    def __init__(self, grid, wet, given, hold):
        """wet: boxes that flow; given: per axis, sides with a given speed.

        hold: boxes outside in which the pressure is zero, or None if it is zero behind the
        last side in x.
        """
        self.grid, self.wet = grid, wet
        self.weights = []
        outer = wet if hold is None else wet | hold
        diagonal = np.zeros(grid.shape, F)
        for axis in range(3):
            gaps = np.diff(grid.mid[axis])
            shape = [1, 1, 1]
            shape[axis] = -1
            inner = _side(grid.open[axis], axis, 1, -1) * grid.area[axis] / gaps.reshape(shape)
            inner = inner * _side(outer, axis, 1, None) * _side(outer, axis, 0, -1)
            inner = np.where(_side(given[axis], axis, 1, -1), 0, inner).astype(F)
            self.weights.append(inner)
            _side(diagonal, axis, 1, None)[...] += inner
            _side(diagonal, axis, 0, -1)[...] += inner
        self.last = None
        if hold is None:
            self.last = (grid.open[0][-1] * grid.area[0][0] / (grid.d[0][-1] / 2) * wet[-1]).astype(F)
            diagonal[-1] += self.last
        self.diagonal = np.where(wet, diagonal, 1)
        self.modes, values = [], []
        for axis in range(3):
            width, gaps = grid.d[axis], np.diff(grid.mid[axis])
            stiff = np.zeros((len(width),) * 2)
            i = np.arange(len(gaps))
            stiff[i, i] += 1 / gaps
            stiff[i + 1, i + 1] += 1 / gaps
            stiff[i, i + 1] -= 1 / gaps
            stiff[i + 1, i] -= 1 / gaps
            if axis == 0 and hold is None:
                stiff[-1, -1] += 2 / width[-1]
            value, mode = linalg.eigh(stiff, np.diag(width))
            values.append(np.maximum(value, 0))
            self.modes.append(mode.astype(F))
        total = values[0][:, None, None] + values[1][:, None] + values[2]
        if hold is not None:  # the box alone has no zero anywhere
            total += 1 / sum(np.ptp(e) ** 2 for e in grid.edges)
        self.inverse = (1 / total).astype(F)

    def apply(self, p):
        out = self.diagonal * p
        for axis, weight in enumerate(self.weights):
            _side(out, axis, 1, None)[...] -= weight * _side(p, axis, 0, -1)
            _side(out, axis, 0, -1)[...] -= weight * _side(p, axis, 1, None)
        return out * self.wet

    def lead(self, r):
        """The solution for the box without the part."""
        x, y, z = self.modes
        n = r.shape
        t = (x.T @ r.reshape(n[0], -1)).reshape(n)
        t = np.matmul(y.T, t)
        t = np.matmul(t, z) * self.inverse
        t = np.matmul(y, np.matmul(t, z.T))
        return (x @ t.reshape(n[0], -1)).reshape(n) * self.wet

    def solve(self, source, limit, most=40):
        """The pressure for minus the source; limit is how much of it may remain in a box."""
        p, r = np.zeros_like(source), source * self.wet
        z = self.lead(r)
        way, now = z, float(np.vdot(r, z))
        for self.rounds in range(1, most + 1):
            if now <= 0:
                break
            ahead = self.apply(way)
            step = now / float(np.vdot(way, ahead))
            p += F(step) * way
            r -= F(step) * ahead
            if np.sqrt(np.mean(r * r)) < limit:
                break
            z = self.lead(r)
            new = float(np.vdot(r, z))
            way = z + F(new / now) * way
            now = new
        return p


# --- flow ------------------------------------------------------------------------------------

def _carry(q, flux, axis):
    """What the flux carries across: the value from upstream, limited, of third order.

    q along the axis has one entry more than the flux.
    """
    d = np.diff(q, axis=axis)
    zero = np.zeros_like(_side(d, axis, 0, 1))
    ahead = np.concatenate([_side(d, axis, 1, None), zero], axis)
    behind = np.concatenate([zero, _side(d, axis, 0, -1)], axis)
    forward = flux > 0
    one = np.where(forward, behind, ahead)
    # The correction has the sign of both slopes, or is nothing where they differ.
    size, other = np.abs(d), np.abs(one)
    fix = np.minimum(np.minimum(other, size), (2 * size + other) / 6)
    fix = np.where(one * d > 0, np.copysign(fix, d), F(0))
    return flux * np.where(forward, _side(q, axis, 0, -1) + fix, _side(q, axis, 1, None) - fix)


def _near(q):
    """The sum over each box and its neighbors."""
    for axis in range(3):
        more = q.copy()
        _side(more, axis, 1, None)[...] += _side(q, axis, 0, -1)
        _side(more, axis, 0, -1)[...] += _side(q, axis, 1, None)
        q = more
    return q


class Flow:
    care = 1.  # share of the longest step that is taken

    def __init__(self, grid, viscosity, wet, inlet, hold=None, mixing=None, slip=True):
        """inlet: per axis (sides, speeds there). mixing: length for the eddies in each box."""
        self.grid, self.nu, self.mixing = grid, viscosity, mixing
        self.wet = wet
        self.given = [m for m, _v in inlet]
        self.outer = wet if hold is None else wet | hold
        self.hold = hold
        self.pressure = Pressure(grid, wet, self.given, hold)
        self.p = np.zeros(grid.shape, F)
        self.speed, self.free, self.shut, self.room, self.gap = [], [], [], [], []
        for axis in range(3):
            shape = [1, 1, 1]
            shape[axis] = -1
            free = np.zeros(grid.open[axis].shape, bool)
            _side(free, axis, 1, -1)[...] = (_side(self.outer, axis, 1, None)
                                              & _side(self.outer, axis, 0, -1)
                                              & (_side(wet, axis, 1, None) | _side(wet, axis, 0, -1)))
            if axis == 0 and hold is None:
                free[-1] = wet[-1]
            free &= (grid.open[axis] > 0) & ~self.given[axis]
            self.free.append(free)
            self.speed.append(np.array(inlet[axis][1], F) * np.ones(free.shape, F))
            self.shut.append(~free & (self.speed[-1] == 0))
            gaps = np.diff(grid.mid[axis])
            gaps = np.concatenate([grid.d[axis][:1] / 2, gaps, grid.d[axis][-1:] / 2])
            self.gap.append(gaps.reshape(shape).astype(F))
            # Room of the box around each side: half of each neighbor.
            most = np.maximum(grid.share, np.maximum(_side(grid.open[axis], axis, 1, None),
                                                     _side(grid.open[axis], axis, 0, -1)))
            half = most * grid.volume / 2
            room = np.zeros(free.shape, F)
            _side(room, axis, 1, None)[...] += half
            _side(room, axis, 0, -1)[...] += half
            self.room.append(np.where(room > 0, room, 1))
        self._walls(slip)
        self.old = None
        self.passing = [np.zeros_like(u) for u in self.speed]
        self.drag = np.zeros(grid.shape, F)
        self.eddy = None
        self.pool = ThreadPoolExecutor(3)

    def _walls(self, slip):
        """Surface in each box: its area vector into the wall, its size, and its distance."""
        grid, self.wall = self.grid, []
        for axis in range(3):
            open_ = grid.open[axis]
            self.wall.append((_side(open_, axis, 0, -1) - _side(open_, axis, 1, None))
                             * grid.area[axis] * self.wet)
            if slip and axis:  # the sides of the tunnel do not slow anything down
                _side(self.wall[-1], axis, 0, 1)[...] = 0
                _side(self.wall[-1], axis, -1, None)[...] = 0
        self.surface = np.sqrt(sum(w * w for w in self.wall))
        room = np.maximum(grid.share, .1) * grid.volume
        self.filled = room * self.wet
        self.band = np.maximum(_near(self.filled), 1e-30)
        near = _near(self.surface)
        self.at_band = near > .02 * grid.volume ** (2 / 3)
        self.far = np.where(self.at_band, .5 * self.band / np.maximum(near, 1e-30), 1)
        self.far = np.clip(self.far, .5 * grid.h, 2 * grid.h).astype(F)
        self.at_wall = self.surface > .02 * grid.volume ** (2 / 3)
        self.off = np.where(self.at_wall, .5 * room / np.maximum(self.surface, 1e-30), 1)
        self.off = np.clip(self.off, .1 * grid.h, grid.h).astype(F)
        self.per_room = np.where(self.at_wall, self.surface / room, 0).astype(F)

    def middle(self):
        """The speeds in the middle of the boxes, from the open sides."""
        out = []
        for axis, u in enumerate(self.speed):
            open_ = self.grid.open[axis] * (self.free[axis] | self.given[axis])
            a, b = _side(open_, axis, 0, -1), _side(open_, axis, 1, None)
            total = a + b
            out.append((a * _side(u, axis, 0, -1) + b * _side(u, axis, 1, None))
                       / np.where(total > 0, total, 1))
        return out

    def _friction(self):
        """How fast the wall slows each box down, by the law of the wall (Werner, Wengle).

        Where the layer at the wall is thinner than a box, the boxes near the wall share the
        friction. Otherwise the steps of a slanting wall would act like a rough one.
        """
        u = self.middle()
        size = np.sqrt(sum(v * v for v in u))
        smooth = self.nu * size / self.off
        rate = self.per_room * smooth / np.maximum(size, 1e-12)
        if self.top * self.grid.h / self.nu > 300:
            size = np.sqrt(sum(_near(v * self.filled) ** 2 for v in u)) / self.band
            rough = (self.nu / self.far) ** .25 * size ** 1.75 / 8.3 ** 1.75
            stress = np.maximum(self.nu * size / self.far, rough)
            share = _near(self.surface * stress / np.maximum(size, 1e-12) / self.band)
            thick = np.where(self.at_band, size * self.far / self.nu > 139, False)
            rate = np.where(thick, share, rate)
        self.drag = rate.astype(F)

    def _eddies(self):
        """Viscosity of the eddies in each box after Prandtl's mixing length."""
        grid, u = self.grid, self.middle()
        total = 0
        slope = {}
        for a in range(3):
            for b in range(3):
                slope[a, b] = self._slope(u[a], b)
        for a in range(3):
            for b in range(3):
                s = (slope[a, b] + slope[b, a]) / 2
                total = total + 2 * s * s
        eddy = (self.mixing ** 2 * np.sqrt(total)).astype(F)
        # A few boxes at sharp corners would make the steps of all others short.
        self.eddy = np.minimum(eddy, np.percentile(eddy[self.wet], 99))

    def _slope(self, q, axis):
        """Difference to the neighbors that flow, over their distance."""
        d = np.diff(q, axis=axis) / _side(self.gap[axis], axis, 1, -1)
        both = _side(self.outer, axis, 1, None) & _side(self.outer, axis, 0, -1) & (
            _side(self.grid.open[axis], axis, 1, -1) > 0)
        d, out, count = d * both, np.zeros_like(q), np.zeros(q.shape, F)
        for part, number in ((_side(out, axis, 1, None), _side(count, axis, 1, None)),
                             (_side(out, axis, 0, -1), _side(count, axis, 0, -1))):
            part += d
            number += both
        return out / np.maximum(count, 1)

    def _around(self, axis, flux):
        """The fluxes through the sides of the boxes around the speeds of one axis."""
        out = []
        for b in range(3):
            f = flux[b]
            if b == axis:
                out.append((_side(f, b, 0, -1) + _side(f, b, 1, None)) / 2)
            else:
                inner = _side(f, b, 1, -1)
                wide = np.zeros([n + (k == axis) for k, n in enumerate(inner.shape)], F)
                _side(wide, axis, 1, None)[...] += inner / 2
                _side(wide, axis, 0, -1)[...] += inner / 2
                out.append(wide)
        return out

    def _change(self, axis, q, around):
        """What inflow and friction in the fluid change in the speeds of one axis."""
        out, own = np.zeros_like(q), np.zeros_like(q)
        for b in range(3):
            flux = around[b]
            moved = _carry(q, flux, b)
            if self.rub is not None:
                moved = moved - self.rub[axis][b] * np.diff(q, axis=b)
            _side(out, b, 1, None)[...] += moved
            _side(out, b, 0, -1)[...] -= moved
            _side(own, b, 1, None)[...] += flux
            _side(own, b, 0, -1)[...] -= flux
        return (out - q * own) / self.room[axis] * self.free[axis]

    def _pass(self, axis, q, around):
        """Puts a speed on the closed sides: that of what flows past them, mixed.

        Else what comes from beside a wall would have lost its momentum there.
        """
        shut = self.shut[axis]
        q = np.where(shut, self.passing[axis], q)
        total, weight = np.zeros_like(q), np.zeros_like(q)
        for b in range(3):
            for sign, into, out in ((1, (1, None), (0, -1)), (-1, (0, -1), (1, None))):
                flux = np.maximum(sign * around[b], 0)
                _side(total, b, *into)[...] += flux * _side(q, b, *out)
                _side(weight, b, *into)[...] += flux
        self.passing[axis] = np.where(shut & (weight > 0), total / np.maximum(weight, 1e-30), 0
                                      ).astype(F)
        return np.where(shut, self.passing[axis], q)

    def _rub(self):
        """Friction between neighboring boxes: viscosity times area over distance."""
        if self.eddy is None and self.nu < 2e-4 * self.top * self.grid.h:
            self.rub = None
            return
        grid, self.rub = self.grid, []
        tough = self.nu + (0 if self.eddy is None else self.eddy)
        tough = np.broadcast_to(np.asarray(tough, F), grid.shape)
        for axis in range(3):
            row = []
            can = self.free[axis] | self.given[axis]
            for b in range(3):
                both = _side(can, b, 1, None) & _side(can, b, 0, -1)
                if b == axis:
                    open_ = np.maximum(_side(grid.open[b], b, 1, None), _side(grid.open[b], b, 0, -1))
                    width = grid.d[b].reshape([-1 if k == b else 1 for k in range(3)])
                    row.append((both * open_ * tough * grid.area[b] / width).astype(F))
                    continue
                wide = [grid.d[k] for k in range(3)]
                wide[axis] = np.convolve(grid.d[axis], [.5, .5])
                wide[b] = 1 / np.diff(grid.mid[b])
                piece = np.einsum("i,j,k->ijk", *wide)
                inner = (_side(tough, b, 1, None) + _side(tough, b, 0, -1)) / 2 * _side(
                    grid.open[b], b, 1, -1)
                edge = np.zeros(both.shape, F)
                _side(edge, axis, 1, None)[...] += inner / 2
                _side(edge, axis, 0, -1)[...] += inner / 2
                _side(edge, axis, 0, 1)[...] *= 2
                _side(edge, axis, -1, None)[...] *= 2
                row.append((both * piece * edge).astype(F))
            self.rub.append(row)

    def fluxes(self, speed=None):
        return [u * a * o for u, a, o in zip(speed or self.speed, self.grid.area, self.grid.open)]

    def step_size(self, share):
        """The longest step in which nothing passes more than this share of a box."""
        rate = sum(np.abs(u) / d.reshape([-1 if k == axis else 1 for k in range(3)])
                   for axis, (u, d) in enumerate(zip(self.middle(), self.grid.d)))
        self.top = float(np.sqrt(sum(u * u for u in self.middle())).max())
        tough = self.nu + (0 if self.eddy is None else float(self.eddy.max()))
        return self.care / (float(rate.max()) / share + tough / (.16 * self.grid.h ** 2))

    def step(self, dt, number):
        if number % 4 == 0:
            if self.mixing is not None:
                self._eddies()
            self._rub()
        self._friction()
        flux = self.fluxes()
        now = flux if self.old is None else [1.5 * f - .5 * g for f, g in zip(flux, self.old)]
        self.old = flux
        half = [self._half_drag(axis) for axis in range(3)]

        def move(axis):
            around = self._around(axis, now)
            q = self._pass(axis, self.speed[axis], around)
            push = np.zeros_like(q)
            _side(push, axis, 1, -1)[...] = -np.diff(self.p, axis=axis)
            if axis == 0 and self.hold is None:
                push[-1] = self.p[-1]
            push *= self.free[axis] / self.gap[axis]
            one = self._change(axis, q, around)
            two = self._change(axis, q + F(dt) * one, around)
            new = (q + F(dt) * ((one + two) / 2 + push)) / (1 + F(dt) * half[axis])
            return np.where(self.shut[axis], 0, new)

        self.speed = list(self.pool.map(move, range(3)))
        self._project(dt)

    def _half_drag(self, axis):
        out, half = np.zeros_like(self.speed[axis]), self.drag * self.filled / 2
        _side(out, axis, 1, None)[...] += half
        _side(out, axis, 0, -1)[...] += half
        return out / self.room[axis] * self.free[axis]

    def _project(self, dt):
        """The pressure that keeps what flows in and out of each box equal."""
        flux = self.fluxes()
        gain = sum(np.diff(f, axis=axis) for axis, f in enumerate(flux))
        limit = 2e-4 * self.top * self.grid.h ** 2 / dt
        fix = self.pressure.solve(-gain / F(dt), limit)
        self.p += fix
        for axis in range(3):
            slope = np.zeros_like(self.speed[axis])
            _side(slope, axis, 1, -1)[...] = np.diff(fix, axis=axis)
            if axis == 0 and self.hold is None:
                slope[-1] = -fix[-1]
            self.speed[axis] = self.speed[axis] - F(dt) * slope * self.free[axis] / self.gap[axis]

    def force(self):
        """(from the pressure, from friction) on the surface, for a density of 1."""
        push = np.array([float((self.p * w).sum(dtype=float)) for w in self.wall])
        rub = np.array([float((self._half_drag(axis) * self.room[axis] * self.speed[axis])
                              .sum(dtype=float)) for axis in range(3)])
        return push, rub


def connected(grid, start, blocked=None):
    """The boxes that can be reached from these through open sides."""
    number = np.arange(np.prod(grid.shape)).reshape(grid.shape)
    ones, twos = [], []
    for axis in range(3):
        way = _side(grid.open[axis], axis, 1, -1) > 0
        ones.append(_side(number, axis, 0, -1)[way])
        twos.append(_side(number, axis, 1, None)[way])
    ones, twos = np.concatenate(ones), np.concatenate(twos)
    size = number.size
    graph = sparse.coo_matrix((np.ones(len(ones), np.int8), (ones, twos)), (size, size))
    _n, label = csgraph.connected_components(graph, directed=False)
    label = label.reshape(grid.shape)
    return np.isin(label, np.unique(label[start]))


def resample(old, new, flow_old, flow_new):
    """Takes over the state of a coarser grid."""
    for axis in range(3):
        places = [new.edges[k] if k == axis else new.mid[k] for k in range(3)]
        base = [old.edges[k] if k == axis else old.mid[k] for k in range(3)]
        at = np.meshgrid(*[np.interp(p, b, np.arange(len(b))) for p, b in zip(places, base)],
                         indexing="ij")
        u = ndimage.map_coordinates(flow_old.speed[axis], at, order=1, mode="nearest")
        flow_new.speed[axis] = np.where(flow_new.free[axis], u, flow_new.speed[axis]).astype(F)
    at = np.meshgrid(*[np.interp(p, b, np.arange(len(b)))
                       for p, b in zip(new.mid, old.mid)], indexing="ij")
    flow_new.p = np.where(flow_new.wet, ndimage.map_coordinates(
        flow_old.p, at, order=1, mode="nearest"), 0).astype(F)
    flow_new.top = flow_old.top
    flow_new._project(flow_new.step_size(.7))


# --- around a part --------------------------------------------------------------------------

def tunnel(bodies, cells):
    """The grid for a flow along x around the bodies, about this many boxes."""
    points = np.concatenate([b.reshape(-1, 3) for b in bodies])
    low, high = points.min(0), points.max(0)
    size = high - low
    wide = max(np.sqrt(size[1] * size[2]), .25 * max(size[1:]), .1 * size[0])

    def edges(h):
        out = [grown(low[0] - .4 * wide, high[0] + 1.6 * wide, h, 4 * wide, 7 * wide)]
        for k in (1, 2):
            out.append(grown(low[k] - .35 * wide, high[k] + .35 * wide, h, 4 * wide, 4 * wide))
        return out

    small, large = wide / 400, wide
    for _i in range(40):
        h = np.sqrt(small * large)
        if np.prod([len(e) - 1. for e in edges(h)]) > cells:
            small = h
        else:
            large = h
    return edges(large), wide


def shadow(bodies, count=400):
    """Area that the bodies cover, seen along x."""
    points = np.concatenate([b.reshape(-1, 3) for b in bodies])
    low, high = points.min(0), points.max(0)
    y, z = (_jitter(np.linspace(low[k], high[k], count + 1), 1) for k in (1, 2))
    rays, _b, _e = _inside(bodies, 0, y, z)
    return len(np.unique(rays)) * (high[1] - low[1]) * (high[2] - low[2]) / count ** 2


def passing(wide, speed, viscosity):
    """The time that counts as one passage. Thick and slow flows settle sooner."""
    return min(wide / speed, wide ** 2 / viscosity / 20)


def around(bodies, speed, viscosity, cells, periods=(10, 3, 12), each=None, tell=None):
    """The flow around bodies along x. Returns (flow, reference length).

    periods: how often the flow passes the part on a coarse grid, on the fine one until it
    is settled, and while it is measured. each(flow, time, step) is called while measuring.
    """
    flow = before = None
    turn = passing(tunnel(bodies, cells)[1], speed, viscosity)
    levels = [(cells / 6, 0, periods[0]), (cells, 1, periods[1] + periods[2])]
    for amount, last, length in levels:
        edges, wide = tunnel(bodies, amount)
        grid = Grid(edges, bodies, True)
        start = np.zeros(grid.shape, bool)
        start[0] = True
        wet = connected(grid, start)
        inlet = []
        for axis in range(3):
            mask = np.zeros(grid.open[axis].shape, bool)
            if axis == 0:
                mask[0] = True
            inlet.append((mask, mask * speed))
        for axis in (1, 2):  # nothing passes the sides
            _side(grid.open[axis], axis, 0, 1)[...] = 0
            _side(grid.open[axis], axis, -1, None)[...] = 0
        flow = Flow(grid, viscosity, wet, inlet)
        if before is None:
            flow.speed[0] = np.where(flow.free[0], speed, flow.speed[0]).astype(F)
            # A little disorder, so that the wake can begin to swing.
            chance = np.random.default_rng(1)
            for axis in range(3):
                shape = flow.speed[axis].shape
                noise = ndimage.zoom(chance.uniform(-.2, .2, (7, 6, 6)) * speed,
                                     np.divide(shape, (7, 6, 6)), order=1)
                flow.speed[axis] += (noise * flow.free[axis]).astype(F)
            flow.top = speed
            flow._project(.5 * grid.h / speed)
            flow.p[...] = 0
        else:
            resample(before.grid, grid, before, flow)
        begin_top = speed
        time, end, number = 0., length * turn, 0
        dt = flow.step_size(.4)
        while time < end:
            if number % 5 == 0:
                dt = flow.step_size(.75)
            flow.step(dt, number)
            time += dt
            number += 1
            if not flow.top < 1e3 * begin_top:
                raise Failed("flow")
            if last and each and time > periods[1] * turn:
                each(flow, time - periods[1] * turn, dt)
            if tell:
                tell(last, min(time / end, 1))
        flow.steps = number
        before = flow
    return flow, wide


# --- through a part --------------------------------------------------------------------------

class Port:
    """An opening through which something flows in or out."""

    def __init__(self, data, amount=None):
        """data: middle, normal (outwards), area, length of the rim, and stub: triangles of a
        short piece in front of it. amount: what flows in, in m3/s; None at an outlet."""
        self.middle, self.normal = np.array(data["middle"]), np.array(data["normal"])
        self.area, self.stub, self.amount = data["area"], np.asarray(data["stub"], float), amount
        self.size = 4 * self.area / data["rim"]  # hydraulic diameter

    def find(self, grid):
        """The boxes that lie in front of the opening, outside of the part."""
        y, z = grid.mid[1] + 1e-4 * grid.h, grid.mid[2] + 1e-4 * grid.h
        rays, begin, end = _inside([self.stub], 0, y, z)
        inside = np.zeros((len(y) * len(z), grid.shape[0]), bool)
        for ray, a, b in zip(rays, begin, end):
            inside[ray] |= (grid.mid[0] > a) & (grid.mid[0] < b)
        inside = np.moveaxis(inside.reshape(len(y), len(z), -1), 2, 0)
        inside = ndimage.binary_dilation(inside, np.ones((3, 3, 3)))
        away = sum((grid.mid[k] - self.middle[k]).reshape([-1 if i == k else 1 for i in range(3)])
                   * self.normal[k] for k in range(3))
        self.boxes = inside & (away > 0)

    def sides(self, grid, inner):
        """Per axis the open area of the sides between the part and the boxes in front of it.

        Positive where what leaves the part goes along the axis.
        """
        self.through = []
        for axis in range(3):
            area = np.zeros(grid.open[axis].shape, F)
            one, two = _side(self.boxes, axis, 0, -1), _side(self.boxes, axis, 1, None)
            low, high = _side(inner, axis, 0, -1), _side(inner, axis, 1, None)
            way = (low & two).astype(F) - (high & one)
            _side(area, axis, 1, -1)[...] = way
            self.through.append(area * grid.open[axis] * grid.area[axis])


def exchange(room, amount, size, viscosity):
    """The time in which the content is exchanged. Thick and slow flows settle sooner."""
    return min(room / amount, .2 * min(size) ** 2 / viscosity)


def through(bodies, ports, viscosity, cells, periods=(3, 1), each=None, tell=None):
    """The flow through a room (bodies: its closed surfaces). Returns the flow.

    periods: how often the content is exchanged before and while it is measured.
    """
    points = np.concatenate([b.reshape(-1, 3) for b in bodies])
    low, high = points.min(0), points.max(0)
    amount = sum(p.amount for p in ports if p.amount)
    room = abs(sum(np.einsum("ij,ij->", b[:, 0], np.cross(b[:, 1], b[:, 2])) / 6 for b in bodies))
    source = max((p for p in ports if p.amount), key=lambda p: p.amount)
    narrow = min(p.size for p in ports)
    reynolds = source.amount / source.area * source.size / viscosity
    before = None
    for number_of, part in enumerate((cells / 6, cells)):
        h = (np.prod(high - low + .1 * narrow) / part) ** (1 / 3)
        if h > narrow / 6 and number_of == 0:
            continue
        edges = [np.arange(a - 1.013 * h, b + 2 * h, h) for a, b in zip(low, high)]
        grid = Grid(edges, bodies + [p.stub for p in ports], False)
        flows = grid.share > .02
        for port in ports:
            port.find(grid)
        front = np.any([p.boxes for p in ports], axis=0)
        inner = flows & ~front
        hold = np.any([p.boxes for p in ports if not p.amount], axis=0) & flows
        # Only what is connected to an outlet; sides between two openings are closed.
        for port in ports:
            port.sides(grid, inner)
        keep = [np.zeros(o.shape, bool) for o in grid.open]
        for axis in range(3):
            a, b = _side(inner, axis, 0, -1), _side(inner, axis, 1, None)
            _side(keep[axis], axis, 1, -1)[...] = a & b
        full = [o.copy() for o in grid.open]
        for axis in range(3):
            grid.open[axis] = grid.open[axis] * (keep[axis] | np.any(
                [p.through[axis] != 0 for p in ports if not p.amount], axis=0))
        wet = connected(grid, hold) & inner
        for axis in range(3):
            grid.open[axis] = full[axis] * (keep[axis] | np.any(
                [p.through[axis] != 0 for p in ports], axis=0))
        if not wet.any() or any(not any(t.any() for t in p.through) for p in ports):
            raise Failed("closed")
        deep = ndimage.distance_transform_edt(np.pad(flows, 1, mode="edge"))[1:-1, 1:-1, 1:-1]
        deep = np.maximum(deep - .5, .25) * h
        inlet = [[np.zeros(o.shape, bool), np.zeros(o.shape, F)] for o in grid.open]
        for port in ports:
            if port.amount:
                _blow(port, grid, deep, reynolds, inlet)
        radius = source.size / 2
        inward = 1 - np.minimum(deep / radius, 1)
        mixing = None
        if reynolds > 2300:
            mixing = radius * (.14 - .08 * inward ** 2 - .06 * inward ** 4)
            mixing = (mixing * min((reynolds - 2300) / 1700, 1)).astype(F)
        flow = Flow(grid, viscosity, wet, inlet, hold, mixing, slip=False)
        flow.top = amount / source.area
        if before is None:
            flow._project(h / flow.top)
            flow.p[...] = 0
        else:
            resample(before.grid, grid, before, flow)
        last = number_of == 1
        time, turn, number, dt = 0., exchange(room, amount, high - low, viscosity), 0, 0.
        end = (periods[0] if before is None else 1) * turn + periods[1] * turn
        begin_top = amount / min(p.area for p in ports)
        old, then, calm = None, 0., False
        while time < end:
            if number % 40 == 0 and not calm:  # does it still change?
                now = flow.speed
                if old is not None:
                    change = max(float(np.sqrt(np.mean((a - b)[m] ** 2)))
                                 for a, b, m in zip(now, old, flow.free) if m.any())
                    calm = change / flow.top < .01 * (time - then) / turn
                old, then = now, time
                if calm and not last:
                    break
                if calm:  # then a short look is enough
                    end = min(end, max(time, end - periods[1] * turn) + .25 * turn)
            if number % 5 == 0:
                dt = flow.step_size(.75)
            flow.step(dt, number)
            time += dt
            number += 1
            if not flow.top < 1e3 * begin_top:
                raise Failed("flow")
            begin = end - (.25 if calm else periods[1]) * turn
            if last and each and time > begin:
                each(flow, time - begin, dt)
            if tell:
                tell(last, min(time / end, 1))
        flow.steps, flow.reynolds, before = number, reynolds, flow
    return flow


def _blow(port, grid, deep, reynolds, inlet):
    """Puts the speeds of a flow that comes from a long pipe on the sides of an inlet."""
    inward = 1 - np.minimum(deep / (port.size / 2), 1)
    size = 1 - inward ** 2 if reynolds < 2300 else (1 - inward) ** (1 / 7)
    size = size * port.boxes  # in the boxes in front of the opening
    pieces, total = [], 0.
    for axis in range(3):
        one, two = _side(size, axis, 0, -1), _side(size, axis, 1, None)
        speed = np.zeros(grid.open[axis].shape, F)
        # Also between these boxes, so that the flow comes in at the right angle.
        _side(speed, axis, 1, -1)[...] = -np.maximum(one, two) * port.normal[axis]
        total += float((speed * port.through[axis]).sum())  # what leaves the part: negative
        pieces.append(speed)
    for axis, speed in enumerate(pieces):
        inlet[axis][0] |= port.through[axis] != 0
        inlet[axis][1] += speed * F(port.amount / -total)


def loss(flow, ports, viscosity):
    """The pressure lost on the way, for a density of 1: energy that enters minus what leaves."""
    out = 0.
    for port in ports:
        for axis in range(3):
            area = port.through[axis]
            at = area != 0
            if not at.any():
                continue
            u = flow.speed[axis]
            size = sum(v * v for v in flow.middle()) / 2 + flow.p
            wide = np.zeros(u.shape, F)
            _side(wide, axis, 1, -1)[...] = np.where(
                _side(flow.wet, axis, 1, None), _side(size, axis, 1, None), _side(size, axis, 0, -1))
            out -= float((wide * u * area)[at].sum(dtype=float))
    return out / sum(p.amount for p in ports if p.amount)


# --- what is shown ----------------------------------------------------------------------------

WAYS = {  # the direction of the flow: what x, y and z of the calculation are in the model
    "x": ((1, 0, 0), (0, 1, 0), (0, 0, 1)), "-x": ((-1, 0, 0), (0, -1, 0), (0, 0, 1)),
    "y": ((0, 1, 0), (-1, 0, 0), (0, 0, 1)), "-y": ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    "z": ((0, 0, 1), (0, 1, 0), (-1, 0, 0)), "-z": ((0, 0, -1), (0, 1, 0), (1, 0, 0))}


class Picture:
    """A plane through the flow, taken again and again while it is measured."""

    def __init__(self, grid, wet, axis, place, low, high):
        self.axis = axis
        one, two = [k for k in range(3) if k != axis]
        step = max(high[one] - low[one], high[two] - low[two]) / 200
        self.size = [max(int((high[k] - low[k]) / step), 2) for k in (one, two)]
        lines = [np.linspace(low[k], high[k], n) for k, n in zip((one, two), self.size)]
        points = np.empty((*self.size, 3))
        points[..., one], points[..., two] = np.meshgrid(*lines, indexing="ij")
        points[..., axis] = place
        self.corners = points[[0, -1, -1, 0], [0, 0, -1, -1]]
        self.at = grid.index(points)
        self.wet = wet.astype(F)
        self.share = ndimage.map_coordinates((wet * grid.share).astype(F), self.at, order=1)
        self.weight = np.maximum(ndimage.map_coordinates(self.wet, self.at, order=1), .3)
        self.frames, self.times = [], []

    def take(self, speeds, time):
        size = np.sqrt(sum(ndimage.map_coordinates(u * self.wet, self.at, order=1) ** 2
                           for u in speeds))
        self.frames.append(size / self.weight)
        self.times.append(time)


class Mean:
    """The mean of the flow over the time in which it is measured, with pictures of it."""

    def __init__(self, length, picture, watch):
        self.length, self.picture, self.watch = length, picture, watch
        self.time, self.sum, self.p, self.values = 0., None, 0., []

    def add(self, flow, time, dt):
        now = flow.middle()
        if self.sum is None:
            self.sum = [np.zeros_like(u) for u in now]
            self.shot = self.picture(flow)
        for total, u in zip(self.sum, now):
            total += F(dt) * u
        self.p = self.p + F(dt) * flow.p
        self.time += dt
        self.values.append((dt, *np.atleast_1d(self.watch(flow))))
        if time >= len(self.shot.frames) * self.length / FRAMES and len(self.shot.frames) < FRAMES:
            self.shot.take(now, time)
            self.shot.values = getattr(self.shot, "values", []) + [self.values[-1][1]]

    def done(self):
        values = np.array(self.values)
        mean = (values[:, 1:] * values[:, :1]).sum(0) / self.time
        return [u / F(self.time) for u in self.sum], self.p / F(self.time), mean


def paths(flow, speeds, seeds, step, low, high):
    """Follows the mean flow from the seeds: (places, speeds there, number of places)."""
    grid = flow.grid
    solid = ~(flow.wet if flow.hold is None else flow.wet | flow.hold)
    share = np.where(solid, 0, 1).astype(F)

    def look(at):
        index = grid.index(at)
        weight = ndimage.map_coordinates(share, index, order=1, mode="nearest")
        u = np.stack([ndimage.map_coordinates(v, index, order=1, mode="nearest")
                      for v in speeds], -1)
        return u / np.maximum(weight, .3)[:, None], weight

    at = np.array(seeds, float)
    places, sizes = [at.copy()], [np.linalg.norm(look(at)[0], axis=1)]
    alive, count = np.ones(len(at), bool), np.ones(len(at), int)
    parts = 6
    for _i in range(STEPS - 1):
        for _j in range(parts):
            one, _w = look(at)
            two, weight = look(at + one * step / parts / 2)
            alive &= (weight > .25) & (at > low).all(1) & (at < high).all(1)
            at = at + two * (step / parts) * alive[:, None]
        count += alive
        places.append(at.copy())
        sizes.append(np.linalg.norm(two, axis=1))
    return np.stack(places, 1), np.stack(sizes, 1), count


def fine_surface(points, triangles, solid, step):
    """The surface with triangles no longer than the step: (points, triangles, solid, normals)."""
    corners, owner, done = points[triangles], solid[triangles[:, 0]], []
    for _i in range(12):
        sides = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2)
        long, k = sides.max(1) > step, sides.argmax(1)
        done.append((corners[~long], owner[~long]))
        if not long.any() or sum(len(c) for c, _o in done) + long.sum() > 150000:
            done.append((corners[long], owner[long]))
            break
        corners, owner, k = corners[long], owner[long], k[long]
        rows = np.arange(len(corners))
        a, b, c = (corners[rows, (k + i) % 3] for i in range(3))
        middle = (a + b) / 2
        corners = np.concatenate([np.stack([a, middle, c], 1), np.stack([middle, b, c], 1)])
        owner = np.concatenate([owner, owner])
    else:
        done.append((corners, owner))
    corners, owner = (np.concatenate(x) for x in zip(*done))
    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    every = np.column_stack([corners.reshape(-1, 3).round(8), np.repeat(owner, 3)])
    unique, which = np.unique(every, axis=0, return_inverse=True)
    which = which.ravel()
    out = np.zeros((len(unique), 3))
    np.add.at(out, which, np.repeat(normal, 3, axis=0))
    out /= np.maximum(np.linalg.norm(out, axis=1), 1e-30)[:, None]
    return unique[:, :3], which.reshape(-1, 3), unique[:, 3].astype(int), out


def on_surface(flow, p, points, normals):
    """The pressure just outside of these places of the surface."""
    out = np.zeros(len(points), F)
    found = np.zeros(len(points), bool)
    share = flow.wet.astype(F)
    for far in (.9, 1.5, 2.2, 3.):
        at = flow.grid.index(points + normals * far * flow.grid.h)
        weight = ndimage.map_coordinates(share, at, order=1, mode="nearest")
        value = ndimage.map_coordinates((p * share).astype(F), at, order=1, mode="nearest")
        new = ~found & (weight > .3)
        out[new] = value[new] / weight[new]
        found |= new
    return out


def study(job, folder):
    """Calculates what job.json asks for and writes part_result.npz, in mm, m/s, Pa and N."""
    say("PHASE mesh")
    data = np.load(os.path.join(folder, "body.npz"))
    outside = job["mode"] == "around"
    turn = np.array(WAYS[job["way"] if outside else "x"], float)
    points, triangles = data["points"] @ turn.T / 1000, data["triangles"]
    solid, cells = data["solid"], CELLS[job["fine"]]
    density, viscosity = job["density"], job["viscosity"] / job["density"]
    say("PHASE flow")
    try:
        _study(job, folder, data, turn, points, triangles, solid, cells, density, viscosity)
    except Failed as error:
        if error.args[0] != "flow":
            raise
        Flow.care = .45  # once more, with shorter steps
        _study(job, folder, data, turn, points, triangles, solid, cells, density, viscosity)


def _study(job, folder, data, turn, points, triangles, solid, cells, density, viscosity):
    outside, chance = job["mode"] == "around", np.random.default_rng(3)

    def tell(last, share):
        now = int(1000 * (.12 + .86 * share if last else .12 * share))
        if now > tell.last + 4:
            tell.last = now
            say("STEP", now, 1000)
    tell.last = 0

    if outside:
        bodies = [points[triangles[solid[triangles[:, 0]] == i]] for i in range(solid.max() + 1)]
        low, high = points.min(0), points.max(0)
        speed, size = job["speed"], high - low
        wide = tunnel(bodies, cells)[1]
        begin = low - np.array([1.1, .9, .9]) * wide
        end = high + np.array([3.4, .9, .9]) * wide
        axis = 2 if size[2] > 1.3 * size[1] else 1
        periods = (30, 5, 12)
        mean = Mean(periods[2] * passing(wide, speed, viscosity), lambda flow: Picture(
            flow.grid, flow.wet, axis, (low + high)[axis] / 2, begin, end),
            lambda flow: sum(flow.force()))
        flow, wide = around(bodies, speed, viscosity, cells, periods, mean.add, tell)
        u, p, force = mean.done()
        area = shadow(bodies)
        count = 13
        y, z = (np.linspace(low[k] - .3 * wide, high[k] + .3 * wide, count) for k in (1, 2))
        seeds = np.stack(np.meshgrid(y, z, indexing="ij"), -1).reshape(-1, 2)
        seeds = seeds + chance.uniform(-.4, .4, seeds.shape) * (size[1:] + .6 * wide) / count
        seeds = np.column_stack([np.full(len(seeds), begin[0] + 1e-6), seeds])
        behind = chance.uniform(0, 1, (45, 3)) * [wide, *size[1:]] + [high[0], *low[1:]]
        seeds = np.concatenate([seeds, behind])
        step = (end[0] - begin[0]) / speed / 100
        extra = {"force": force @ turn * density, "area": area * 1e6,
                 "drag": force[0] / (.5 * speed ** 2 * area),
                 "reynolds": speed * np.sqrt(area) / viscosity,
                 "history_force": np.array(mean.shot.values) * density}
        across = wide / flow.grid.h
    else:
        room = data["room"] / 1000
        ports = [Port({"middle": np.array(q["middle"]) / 1000, "normal": q["normal"],
                       "area": q["area"] * 1e-6, "rim": q["rim"] / 1000,
                       "stub": data[f"stub{i}"] / 1000}, q["amount"])
                 for i, q in enumerate(job["ports"])]
        volume = abs(np.einsum("ij,ij->", room[:, 0], np.cross(room[:, 1], room[:, 2])) / 6)
        amount = sum(q.amount for q in ports if q.amount)
        begin, end = room.reshape(-1, 3).min(0), room.reshape(-1, 3).max(0)
        axis = int(np.argmin(end - begin))
        first = next(q for q in ports if q.amount)
        mean = Mean(exchange(volume, amount, end - begin, viscosity), lambda flow: Picture(
            flow.grid, flow.wet, axis, first.middle[axis], begin, end),
            lambda flow: loss(flow, ports, viscosity))
        flow = through([room], ports, viscosity, cells, (3, 1), mean.add, tell)
        u, p, lost = mean.done()
        seeds = []
        grid = flow.grid
        for port in ports:
            if port.amount:
                near = ndimage.binary_dilation(port.boxes, iterations=2) & flow.wet & (
                    grid.share > .6)
                index = np.argwhere(near)
                index = index[chance.permutation(len(index))[:int(170 * port.amount / amount) + 6]]
                seeds.append(np.stack([grid.mid[k][index[:, k]] for k in range(3)], -1))
        seeds = np.concatenate(seeds)
        seeds = seeds + chance.uniform(-.4, .4, seeds.shape) * grid.h
        step = volume / amount / 100
        begin, end = begin - grid.h, end + grid.h
        extra = {"loss": float(lost[0]) * density, "reynolds": flow.reynolds}
        across = min(q.size for q in ports) / grid.h
    lines, sizes, count = paths(flow, u, seeds, step, begin, end)
    good = count > 3
    skin, corners, owner, normals = fine_surface(points, triangles, solid, 1.6 * flow.grid.h)
    if not outside:  # the flow is on the inner side
        normals = -normals
    shot = mean.shot
    top = max(float(np.percentile(np.stack(shot.frames)[:, shot.share > .6], 99.8)),
              float(np.percentile(sizes[good], 99)), 1e-9)
    frames = np.stack(shot.frames) / top * 254 + 1
    frames = np.where(shot.share > .5, np.clip(frames, 1, 255), 0).astype(np.uint8)
    size = np.sqrt(sum(v * v for v in u))
    np.savez_compressed(
        os.path.join(folder, "part_result.npz"),
        points=(skin @ turn * 1000).astype(F), triangles=corners.astype(np.int32),
        solid=owner.astype(np.int16), pressure=on_surface(flow, p, skin, normals) * F(density),
        paths=(lines[good] @ turn * 1000).astype(F), path_speed=sizes[good].astype(F),
        path_count=count[good].astype(np.int16), path_step=step,
        frames=frames, frame_top=top, corners=(shot.corners @ turn * 1000).astype(F),
        times=np.array(shot.times), top=float(size[flow.wet & (flow.grid.share > .9)].max()),
        cells=int(flow.wet.sum()), across=across, **extra)
