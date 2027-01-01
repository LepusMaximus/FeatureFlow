# SPDX-License-Identifier: LGPL-2.1-or-later
"""Finds what a filament printer cannot make well: pure geometry on a triangle mesh.

Lengths are mm. "up" is the direction in which the layers grow. Overhangs and bridges are
judged on a grid seen from above: from each place under a ceiling, the way to the next
support is measured in many directions, as a slicer would lay its bridges.
"""
import math
from dataclasses import dataclass

import numpy as np

MOST = 2200  # about this many squares cover the surface
GRID = 480  # cells of the grid along the longer side
WAYS = 12  # directions in which a bridge may run


@dataclass
class Limits:
    """What the printer can do with a nozzle, a layer height and a material."""
    nozzle: float = .4
    layer: float = .2
    angle: float = 50.  # of an overhang, from the vertical
    bridge: float = 15.
    gap: float = .2  # between two walls, so that they do not fuse
    play: float = .3  # of a shaft in a hole, on the diameter

    @property
    def wall(self):
        return 2.25 * self.nozzle  # two lines

    @property
    def good_wall(self):
        return 3 * self.nozzle

    @property
    def floor(self):
        return 3 * self.layer

    @property
    def good_floor(self):
        return 5 * self.layer

    @property
    def lip(self):
        return 2 * self.nozzle  # what may stick out without anything below

    @property
    def round(self):
        return 5 * self.nozzle  # the smallest hole or pin that comes out well

    @property
    def arch(self):
        return self.bridge / 2  # a ceiling that is round has no straight lines to hang on


@dataclass(eq=False)  # each is itself; comparing its arrays would fail
class Finding:
    kind: str  # overhang, bridge, wall, floor, gap, hole, pin, fit, tips, foot
    bad: bool  # the print will fail there; else it may turn out poorly
    value: float  # length in mm
    limit: float
    triangles: np.ndarray  # numbers of the triangles of the model
    faces: list  # numbers of the faces of the shape
    center: np.ndarray
    normal: np.ndarray
    flat: bool = False
    angle: float = 0.
    area: float = 0.
    low: float = 0.  # height above the bed
    note: str = ""


def frame(up):
    """A matrix that turns the direction up to z."""
    up = np.asarray(up, float) / np.linalg.norm(up)
    if up[2] > .999999:
        return np.eye(3)
    x = np.cross(np.eye(3)[np.abs(up).argmin()], up)
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(up, x), up])


def refine(corners, owner, step):
    """Triangles without a side longer than the step. Neighbors stay joined."""
    done, owners = [], []
    for _i in range(40):
        sides = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2)
        k = sides.argmax(axis=1)
        long = sides.max(axis=1) > step
        done.append(corners[~long])
        owners.append(owner[~long])
        if not long.any():
            break
        corners, owner, k = corners[long], owner[long], k[long]
        rows = np.arange(len(corners))
        a, b, c = (corners[rows, (k + i) % 3] for i in range(3))
        middle = (a + b) / 2
        corners = np.concatenate([np.stack([a, middle, c], 1), np.stack([middle, b, c], 1)])
        owner = np.concatenate([owner, owner])
    return np.concatenate(done), np.concatenate(owners)


class Model:
    """The surface of a part, with how thick it is and how near its walls are."""

    def __init__(self, corners, owner):
        size = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0],
                                       corners[:, 2] - corners[:, 0]), axis=1)
        corners, owner = corners[size > 1e-10], owner[size > 1e-10]
        step = max(math.sqrt(size.sum() / 2 / MOST), 1.2)
        self.corners, self.owner = refine(corners, owner, step)
        cross = np.cross(self.corners[:, 1] - self.corners[:, 0],
                         self.corners[:, 2] - self.corners[:, 0])
        size = np.linalg.norm(cross, axis=1)
        self.normals, self.areas = cross / np.maximum(size, 1e-15)[:, None], size / 2
        self.centers = self.corners.mean(axis=1)
        self.low, self.high = self.corners.min(axis=(0, 1)), self.corners.max(axis=(0, 1))
        self.size = float(np.linalg.norm(self.high - self.low))
        _points, ids = np.unique(np.round(self.corners.reshape(-1, 3), 4), axis=0,
                                 return_inverse=True)
        self.points = ids.reshape(-1, 3)
        volumes = np.einsum("ij,ij->i", self.corners[:, 0], cross) / 6
        self.volume = float(volumes.sum())
        self.mass_center = (volumes[:, None] * self.corners.sum(axis=1) / 4).sum(axis=0) / (
            self.volume or 1)
        self._locator = None
        self._reached = {}

    def _find(self):
        if self._locator is None:
            import vtk
            from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

            count = len(self.corners)
            data, place, cells = vtk.vtkPolyData(), vtk.vtkPoints(), vtk.vtkCellArray()
            place.SetData(numpy_to_vtk(self.corners.reshape(-1, 3), deep=True))
            cells.SetCells(count, numpy_to_vtkIdTypeArray(np.column_stack(
                [np.full(count, 3), np.arange(3 * count).reshape(-1, 3)]
            ).astype(np.int64).ravel(), deep=True))
            data.SetPoints(place)
            data.SetPolys(cells)
            self._locator = vtk.vtkStaticCellLocator()
            self._locator.SetDataSet(data)
            self._locator.BuildLocator()
            self._data, self._vtk = data, vtk
        return self._locator

    def hit(self, start, end):
        """(share of the way, triangle) where a line first meets the surface, else None."""
        locator = self._find()
        share, where, inside = self._vtk.reference(0.), [0.] * 3, [0.] * 3
        part, cell = self._vtk.reference(0), self._vtk.reference(0)
        if locator.IntersectWithLine(start, end, 1e-9, share, where, inside, part, cell):
            return float(share), int(cell)
        return None

    def reach(self, sign, length):
        """How far it is from each triangle to the wall across, straight on: inside for -1,
        outside for 1. Infinite if there is none within the length or it is not parallel."""
        if (sign, length) not in self._reached:
            skin = 1e-4 * min(1, length)
            starts = (self.centers + sign * skin * self.normals).tolist()
            ends = (self.centers + sign * length * self.normals).tolist()
            far, other = np.full(len(starts), np.inf), np.full(len(starts), -1)
            for i, (start, end) in enumerate(zip(starts, ends)):
                found = self.hit(start, end)
                if found and self.normals[i] @ self.normals[found[1]] < -.9:
                    far[i], other[i] = skin + found[0] * (length - skin), found[1]
            self._reached[sign, length] = far, other
        return self._reached[sign, length]

    def groups(self, chosen, pairs=None):
        """Chosen triangles that hang together, as lists of numbers; pairs are joined too."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        ids = np.flatnonzero(chosen)
        if not len(ids):
            return []
        count = len(self.corners)
        rows, columns = np.repeat(ids, 3), self.points[ids].ravel() + count
        if pairs is not None:
            both = ids[(pairs[ids] >= 0) & chosen[pairs[ids]]]
            rows, columns = np.append(rows, both), np.append(columns, pairs[both])
        total = count + int(self.points.max()) + 1
        _n, label = connected_components(
            coo_matrix((np.ones(len(rows)), (rows, columns)), (total, total)), False)
        label = label[ids]
        order = np.argsort(label, kind="stable")
        return np.split(ids[order], np.flatnonzero(np.diff(label[order])) + 1)

    def finding(self, kind, bad, value, limit, ids, **more):
        weights = self.areas[ids]
        middle = (self.centers[ids] * weights[:, None]).sum(axis=0) / weights.sum()
        near = ids[np.linalg.norm(self.centers[ids] - middle, axis=1).argmin()]
        more.setdefault("area", float(weights.sum()))
        return Finding(kind, bool(bad), float(value), float(limit), ids,
                       sorted({int(i) for i in self.owner[ids]}), self.centers[near],
                       self.normals[near], **more)


class Columns:
    """The part cut into upright columns: where each one is solid."""

    def __init__(self, model, up):
        self.model, self.turn = model, frame(up)
        corners = model.corners @ self.turn.T
        self.bottom = float(corners[:, :, 2].min())
        self.height = float(corners[:, :, 2].max()) - self.bottom
        low = corners[:, :, :2].min(axis=(0, 1))
        size = corners[:, :, :2].max(axis=(0, 1)) - low
        self.cell = cell = max(float(size.max()) / GRID, .05)
        self.origin = low - cell * np.array([1.3819, 1.2361])  # not on an edge of the part
        self.shape = tuple(int(n) for n in np.ceil(size / cell) + 4)
        self._raster(corners)

    def _raster(self, corners):
        """The heights at which the middle of each column meets the surface."""
        flat = (corners[:, :, :2] - self.origin) / self.cell
        a, b, c = flat[:, 0], flat[:, 1], flat[:, 2]
        double = ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1])
                  - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
        first = np.ceil(flat.min(axis=1)).astype(int)
        count = np.floor(flat.max(axis=1)).astype(int) - first + 1
        many = np.where(np.abs(double) > 1e-9, count.clip(0).prod(axis=1), 0)
        ids = np.repeat(np.arange(len(corners)), many)
        nth = np.arange(len(ids)) - np.repeat(np.cumsum(many) - many, many)
        x = first[ids, 0] + nth // np.maximum(count[ids, 1], 1)
        y = first[ids, 1] + nth % np.maximum(count[ids, 1], 1)
        u = ((x - a[ids, 0]) * (c[ids, 1] - a[ids, 1])
             - (y - a[ids, 1]) * (c[ids, 0] - a[ids, 0])) / double[ids]
        v = ((b[ids, 0] - a[ids, 0]) * (y - a[ids, 1])
             - (b[ids, 1] - a[ids, 1]) * (x - a[ids, 0])) / double[ids]
        keep = (u >= 0) & (v >= 0) & (u + v <= 1)
        ids, u, v = ids[keep], u[keep], v[keep]
        z = corners[ids, :, 2]
        self.triangles = ids
        self.columns = x[keep] * self.shape[1] + y[keep]
        self.z = z[:, 0] + u * (z[:, 1] - z[:, 0]) + v * (z[:, 2] - z[:, 0])
        self._scale = .9 / (self.height + 2)
        rising = np.where(double[ids] < 0, 1, -1)  # into the material, or out of it
        key = self.columns + (self.z - self.bottom + 1) * self._scale
        order = np.argsort(key)
        self._key, self._sum = key[order], np.append(0, np.cumsum(rising[order]))

    def solid(self, columns, z):
        """Whether there is material in these columns at these heights."""
        z = np.clip(z - self.bottom + 1, 0, self.height + 2)
        at = np.searchsorted(self._key, columns + z * self._scale)
        return self._sum[at] - self._sum[np.searchsorted(self._key, columns)] > 0


def _exits(label):
    """For each cell of a ceiling (1), (cells, supported?) to its edge in many directions.

    label: 0 nothing, 1 ceiling, 2 support beside it.
    """
    xs, ys = np.nonzero(label == 1)
    far = np.zeros((2 * WAYS, len(xs)))
    held = np.zeros((2 * WAYS, len(xs)), bool)
    for way in range(2 * WAYS):
        turn = math.pi * way / WAYS
        dx, dy = math.cos(turn), math.sin(turn)
        going, step = np.arange(len(xs)), 0
        while len(going):
            step += 1
            found = label[np.rint(xs[going] + step * dx).astype(int),
                          np.rint(ys[going] + step * dy).astype(int)]
            out = found != 1
            far[way, going[out]] = step
            held[way, going[out]] = found[out] == 2
            going = going[~out]
    return far, held


def _spans(columns, x, y, z, limits, fine):
    """(span of the best bridge or None, how far it sticks out, area) of one ceiling."""
    from scipy import ndimage

    cell = columns.cell
    left, low = x.min() - 2, y.min() - 2
    shape = (x.max() - left + 3, y.max() - low + 3)
    heights = np.full(shape, np.inf)
    np.minimum.at(heights, (x - left, y - low), z)
    mask = np.isfinite(heights)
    near = ndimage.minimum_filter(heights, 3, mode="constant", cval=np.inf)
    ex, ey = np.nonzero(np.isfinite(near) & ~mask)
    beside = near[ex, ey]
    inside = ((ex + left >= 0) & (ey + low >= 0) & (ex + left < columns.shape[0])
              & (ey + low < columns.shape[1]))
    ex, ey, beside = ex[inside], ey[inside], beside[inside]
    names = (ex + left) * columns.shape[1] + ey + low
    held = columns.solid(names, beside - .02 * cell)
    bed = columns.bottom
    held |= (beside < bed + 1.5 * limits.layer) & columns.solid(
        names, beside + .2 * limits.layer)
    label = mask.astype(np.int8)
    label[ex[held], ey[held]] = 2
    # Coarser cells for large ceilings; a support in one of them counts.
    k = max(1, math.ceil(max(shape) / fine))
    if k > 1:
        label = np.pad(label, [(0, -n % k) for n in label.shape])
        label = label.reshape(label.shape[0] // k, k, -1, k).max(axis=(1, 3))
    label = np.pad(label, 1)
    area = float(mask.sum()) * cell ** 2
    if not (label == 1).any():
        return 0., 0., area
    far, held = _exits(label)
    unit, lost = cell * k, cell * (k - 1)  # what the supports took from the ceiling
    reach = np.where(held, far - .5, np.inf).min(axis=0) * unit + lost / 2
    both = held[:WAYS] & held[WAYS:]
    span = np.where(both, far[:WAYS] + far[WAYS:] - 1, np.inf) * unit + lost
    span[:, reach <= limits.lip + lost / 2] = 0
    widest = np.percentile(span, 98, axis=1, method="lower")
    best = float(widest.min())
    out = float(np.percentile(reach, 99.5, method="higher"))
    if not math.isfinite(out):
        out = float(max(shape)) * cell
    return (best if math.isfinite(best) else None), out, area


def overhangs(model, up, limits, fine=90):
    """(findings, area that needs supports, columns)."""
    columns = Columns(model, up)
    up = columns.turn[2]
    down = -(model.normals @ up)
    height = model.centers @ up - columns.bottom
    chosen = (down > math.sin(math.radians(limits.angle + 1))) & (height > .5 * limits.layer)
    found, total = [], 0.
    groups = model.groups(chosen)
    label = np.full(len(model.corners), -1)
    for i, ids in enumerate(groups):
        label[ids] = i
    which = label[columns.triangles]
    order = np.argsort(which, kind="stable")
    first = np.searchsorted(which[order], np.arange(len(groups) + 1))
    for i, ids in enumerate(groups):
        at = order[first[i]:first[i + 1]]
        if len(at) < 4:
            continue
        x, y = np.divmod(columns.columns[at], columns.shape[1])
        span, out, area = _spans(columns, x, y, columns.z[at], limits, fine)
        weights = model.areas[ids]
        flat = float(weights[down[ids] > .98].sum() / weights.sum()) > .5
        steep = math.degrees(math.asin(min(1, float((down[ids] * weights).sum()
                                                    / weights.sum()))))
        more = {"flat": flat, "angle": steep, "area": area,
                "low": float(height[ids].min())}
        limit = limits.bridge if flat else limits.arch
        if span is not None:
            if span <= limit:
                continue
            found.append(model.finding("bridge", span > 2 * limit, span, limit, ids, **more))
        elif out <= limits.lip:
            continue
        else:
            found.append(model.finding("overhang", steep > 65 and out > 2.5 * limits.lip, out,
                                       limits.lip, ids, **more))
        total += area
    return found, total, columns


def standing(columns, limits):
    """How the part stands: (area on the bed, whether it tips over, narrowest width)."""
    from scipy.spatial import ConvexHull, QhullError

    chosen = columns.z < columns.bottom + .5 * limits.layer
    names = np.unique(columns.columns[chosen])
    area = len(names) * columns.cell ** 2
    if len(names) < 3:
        return area, True, 0.
    x, y = np.divmod(names, columns.shape[1])
    points = np.column_stack([x, y]) * columns.cell + columns.origin
    middle = (columns.turn @ columns.model.mass_center)[:2]
    try:
        hull = ConvexHull(points)
    except QhullError:  # a line
        return area, True, 0.
    outside = hull.equations[:, :2] @ middle + hull.equations[:, 2]
    corners = points[hull.vertices]
    across = corners @ hull.equations[:, :2].T
    return area, bool(outside.max() > -.25 * columns.cell), float(np.ptp(across, axis=0).min())


def thin(model, up, limits):
    """Walls, floors and gaps that are too thin."""
    found, up = [], np.asarray(up, float) / np.linalg.norm(up)
    lying = np.abs(model.normals @ up) > .7
    most = max(limits.wall, limits.floor)
    far, other = model.reach(-1, most)
    for kind, here, limit, good, least in (
            ("wall", ~lying, limits.wall, limits.good_wall, .95 * limits.nozzle),
            ("floor", lying, limits.floor, limits.good_floor, 1.5 * limits.layer)):
        for ids in model.groups(here & (far < .985 * limit), other):
            if model.areas[ids].sum() < 4 * limit ** 2:
                continue
            value = float(np.percentile(far[ids], 5))
            found.append(model.finding(kind, value < least, value, good, ids))
    far, other = model.reach(1, limits.gap)
    for ids in model.groups(far < .985 * limits.gap, other):
        if model.areas[ids].sum() < 1:
            continue
        value = float(np.percentile(far[ids], 5))
        found.append(model.finding("gap", value < .6 * limits.gap, value, 1.5 * limits.gap, ids))
    return found


def check(model, up, limits):
    """(findings, area that needs supports, area on the bed) for one way to print."""
    found, supports, columns = overhangs(model, up, limits)
    area, tips, width = standing(columns, limits)
    lowest = np.flatnonzero(model.centers @ columns.turn[2] - columns.bottom
                            < max(.5 * limits.layer, .01 * columns.height))
    if len(lowest):
        if tips:
            found.append(model.finding("tips", True, width, 0, lowest, area=area))
        elif area < max(20, .02 * columns.height ** 2) or columns.height > 8 * width:
            found.append(model.finding("foot", area < 5, width, 0, lowest, area=area))
    return found + thin(model, up, limits), supports, area


def positions(model, limits, directions, now):
    """The best way to lay the part down: (up, supports, supports now) or None.

    directions: outward normals of faces that could lie on the bed.
    """
    ways = [np.asarray(d, float) / -np.linalg.norm(d) for d in directions]
    ways += [sign * axis for axis in np.eye(3) for sign in (1, -1)]
    now = np.asarray(now, float) / np.linalg.norm(now)
    different = []
    for way in ways:
        if all(way @ other < .9998 for other in different + [now]):
            different.append(way)

    def rough(way):
        down = -(model.normals @ way)
        height = model.centers @ way
        height = height - (model.corners @ way).min()
        steep = down > math.sin(math.radians(limits.angle + 1))
        lies = height < .5 * limits.layer
        foot = float(model.areas[steep & lies].sum())
        return (float((model.areas * down)[steep & ~lies].sum()) + .15 * float(height.max()) ** 2
                + (1e9 if foot < 5 else 0))

    def cost(way):
        _found, supports, columns = overhangs(model, way, limits, 45)
        area, tips, _width = standing(columns, limits)
        poor = tips or area < max(20, .02 * columns.height ** 2)
        whole = float(np.prod(model.high - model.low)) ** (2 / 3)
        return supports + .02 * columns.height ** 2 + (whole if poor else 0), supports, poor

    before, supports_now, poor = cost(now)
    different.sort(key=rough)
    tried = [(cost(way), i) for i, way in enumerate(different[:7])]
    if not tried:
        return None
    (after, supports, _poor), i = min(tried)
    if after > .7 * before or before - after < 15 or (
            supports_now - supports < 15 and not poor):
        return None
    return different[i], supports, supports_now
