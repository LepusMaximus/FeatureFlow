# SPDX-License-Identifier: LGPL-2.1-or-later
"""Where rigid parts touch each other.

VTK, which comes with FreeCAD, measures how far points on one part are from the surface of
another one. The points are moved into their part by a small skin first. So they are still
outside the other part when the parts touch, and the direction of the contact stays clear.
"""
import numpy as np
from scipy.linalg import solve_triangular
from scipy.optimize import nnls


def available():
    try:
        import vtk  # noqa: F401
        from vtk.util import numpy_support  # noqa: F401
    except ImportError:
        return False
    return True


def samples(points, triangles, step, skin):
    """Points all over a surface, not further apart than the step, moved inside by the skin.

    Returns (points, outward directions, how far a contact may lean from them, as a cosine).
    """
    corners = points[triangles]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    size = np.linalg.norm(normals, axis=1)
    corners, normals = corners[size > 1e-12], normals[size > 1e-12] / size[size > 1e-12, None]
    done, done_normals = [], []
    for _i in range(40):
        sides = np.linalg.norm(corners - np.roll(corners, -1, axis=1), axis=2)
        long, k = sides.max(axis=1) > step, sides.argmax(axis=1)
        done.append(corners[~long])
        done_normals.append(normals[~long])
        if not long.any():
            break
        corners, normals, k = corners[long], normals[long], k[long]
        rows = np.arange(len(corners))
        a, b, c = (corners[rows, (k + i) % 3] for i in range(3))
        middle = (a + b) / 2
        corners = np.concatenate([np.stack([a, middle, c], 1), np.stack([middle, b, c], 1)])
        normals = np.concatenate([normals, normals])
    corners, normals = np.concatenate(done), np.concatenate(done_normals)
    every, normals = corners.reshape(-1, 3), np.repeat(normals, 3, axis=0)
    _same, first, which = np.unique(np.round(every, 5), axis=0, return_index=True,
                                    return_inverse=True)
    which = which.ravel()
    # The shift that brings a point the skin deep under each of the faces around it.
    matrix, wanted = np.zeros((len(first), 3, 3)), np.zeros((len(first), 3))
    _faces, once = np.unique(np.column_stack([which, np.round(normals * 50)]), axis=0,
                             return_index=True)
    np.add.at(matrix, which[once], normals[once, :, None] * normals[once, None, :])
    np.add.at(wanted, which[once], normals[once])
    shift = np.einsum("bij,bj->bi", np.linalg.pinv(matrix, rcond=.05, hermitian=True), wanted)
    length = np.linalg.norm(shift, axis=1)
    shift *= np.minimum(1, 2 / np.maximum(length, 1e-12))[:, None]
    out = shift / np.maximum(np.linalg.norm(shift, axis=1), 1e-12)[:, None]
    lean = np.ones(len(first))
    np.minimum.at(lean, which[once], np.einsum("ij,ij->i", normals[once], out[which[once]]))
    # One point in each cell of a grid is enough, sharp ones first; corners always stay.
    points, order = every[first], np.argsort(lean, kind="stable")
    cells = np.floor(points[order] / (step / 4)).astype(int)
    _cells, chosen = np.unique(cells, axis=0, return_index=True)
    keep = lean < .65
    keep[order[chosen]] = True
    return (points[keep] - skin * shift[keep], out[keep], np.maximum(lean[keep], 0) - .06)


class Surface:
    """One part, in coordinates that start in its center of mass."""

    def __init__(self, points, triangles):
        import vtk
        from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

        self.low, self.high = points.min(axis=0), points.max(axis=0)
        self.size = float(np.linalg.norm(self.high - self.low))
        self.reach = float(np.linalg.norm(points, axis=1).max())
        self.skin = min(max(.002 * self.size, .01), .2)
        self.points, self.out, self.lean = samples(points, triangles, max(self.size / 25, 5 * self.skin), self.skin)
        data, place, cells = vtk.vtkPolyData(), vtk.vtkPoints(), vtk.vtkCellArray()
        place.SetData(numpy_to_vtk(points, deep=True))
        cells.SetCells(len(triangles), numpy_to_vtkIdTypeArray(np.column_stack(
            [np.full(len(triangles), 3), triangles]).astype(np.int64).ravel(), deep=True))
        data.SetPoints(place)
        data.SetPolys(cells)
        clean = vtk.vtkCleanPolyData()  # one point where faces meet, so that sides are clear
        clean.SetInputData(data)
        clean.SetAbsoluteTolerance(1e-6)
        clean.ToleranceIsAbsoluteOn()
        clean.Update()
        self._distance = vtk.vtkImplicitPolyDataDistance()
        self._distance.SetInput(clean.GetOutput())
        self._vtk, self._turn = vtk, numpy_to_vtk

    def distances(self, at):
        """Distances from the surface, negative inside."""
        from vtk.util.numpy_support import vtk_to_numpy

        out = self._vtk.vtkDoubleArray()
        self._distance.EvaluateFunction(self._turn(np.ascontiguousarray(at), deep=True), out)
        return vtk_to_numpy(out).copy()

    def closest(self, at):
        """(distance, direction away from the surface) for one point."""
        near = [0., 0., 0.]
        away = self._distance.EvaluateFunctionAndGetClosestPoint(at, near)
        way = np.subtract(at, near) * (1 if away >= 0 else -1)
        size = np.linalg.norm(way)
        if size < 1e-9:
            self._distance.EvaluateGradient(at, near)
            way = np.array(near)
            size = np.linalg.norm(way) or 1.
        return away, way / size


class Contacts:
    """Finds the points where the parts of an assembly touch, or soon will."""

    def __init__(self, surfaces, pairs):
        self.surfaces, self.pairs = surfaces, list(pairs)
        self._last = None
        self._seen = {}  # where the points were measured, and what was found

    def _side(self, x, turned, i, j, reach):
        """Points of part i near part j: (numbers, gaps, places as seen from j)."""
        one, two = self.surfaces[i], self.surfaces[j]
        at = (one.points @ turned[i].T + x[i] - x[j]) @ turned[j]
        far = reach + one.skin
        # A point is not nearer than it was, less the way that it has moved since then.
        if (i, j) not in self._seen:
            self._seen[i, j] = at.copy(), np.full(len(at), -np.inf)
        before, known = self._seen[i, j]
        moved = at - before
        ids = np.flatnonzero((known - np.sqrt(np.einsum("ij,ij->i", moved, moved)) < far)
                             & ((at > two.low - far) & (at < two.high + far)).all(axis=1))
        if not len(ids):
            return ids, np.zeros(0), at[ids]
        found = two.distances(at[ids])
        before[ids], known[ids] = at[ids], found
        gaps = found - one.skin
        near = gaps < reach
        return ids[near], gaps[near], at[ids][near]

    def pair(self, x, turned, i, j, reach):
        """The few points that stand for the contact of two parts: (gap, place, direction)."""
        out = []
        for a, b, sign in ((i, j, 1), (j, i, -1)):
            ids, gaps, places = self._side(x, turned, a, b, reach)
            one, two = self.surfaces[a], self.surfaces[b]
            out_ways = one.out[ids] @ (turned[a].T @ turned[b])
            if len(gaps) > 60:  # the deepest ones, and of these some far from each other
                close = np.flatnonzero(gaps < gaps.min() + max(.3 * reach, .1 * one.skin))
                close = close[list(self._spread(gaps[close], places[close], 30))]
                tries = (close, np.arange(len(gaps)))
            else:
                tries = (np.arange(len(gaps)),)
            for some in tries:
                # Only where the surfaces face each other; else a flat face would stop at
                # every point of the face that it slides on.
                ways = np.array([two.closest(p)[1] for p in places[some]]).reshape(-1, 3)
                good = -np.einsum("ij,ij->i", ways, out_ways[some]) > one.lean[ids[some]]
                if good.any():
                    break
            gaps, places, ways = gaps[some][good], places[some][good], ways[good]
            for k in self._spread(gaps, places, 12):
                way = ways[k]
                at = places[k] - way * (gaps[k] + one.skin)
                out.append((gaps[k], turned[b] @ at + x[b], sign * (turned[b] @ way)))
        kept = []
        while out:  # for each direction up to four points
            deepest = min(out, key=lambda c: c[0])
            same = [c for c in out if c[2] @ deepest[2] > .95]
            ids = {id(c) for c in same}
            out = [c for c in out if id(c) not in ids]
            kept += [same[k] for k in self._spread(np.array([c[0] for c in same]),
                                                   np.array([c[1] for c in same]), 4)]
        return kept

    @staticmethod
    def _spread(gaps, places, most):
        if len(gaps) <= most:
            return range(len(gaps))
        found = [int(gaps.argmin())]

        def away(k):
            step = places - places[k]
            return np.einsum("ij,ij->i", step, step)

        far = away(found[0])
        while len(found) < most:
            found.append(int(far.argmax()))
            far = np.minimum(far, away(found[-1]))
        return found

    def close(self, x, reach):
        """Numbers of the pairs whose parts may be nearer than the reach (one for each part)."""
        if not self.pairs:
            return ()
        i, j = np.array(self.pairs).T
        size = np.array([s.reach for s in self.surfaces]) + reach
        step = x[i] - x[j]
        return np.flatnonzero(np.einsum("ij,ij->i", step, step) < (size[i] + size[j]) ** 2)

    def nearest(self, x, turned, reach):
        """The smallest gap for each pair, or the reach where nothing is nearer."""
        out = np.full(len(self.pairs), float(reach))
        for k in self.close(x, reach):
            i, j = self.pairs[k]
            for a, b in ((i, j), (j, i)):
                _ids, gaps, _places = self._side(x, turned, a, b, reach)
                out[k] = min(out[k], gaps.min(initial=reach))
        return out

    def clear(self, x, turned, ways):
        """Whether all pairs are further apart than the parts can move (one way for each)."""
        found = sorted(self.close(x, ways), key=lambda k: k != self._last)
        for k in found:
            i, j = self.pairs[k]
            reach = ways[i] + ways[j]
            for a, b in ((i, j), (j, i)):
                if len(self._side(x, turned, a, b, reach)[0]):
                    self._last = k  # most likely the one that is near the next time, too
                    return False
        return True


def _pressing(matrix, speed):
    """Pushes that are never negative and leave no speed below zero."""
    size = np.sqrt(np.diag(matrix))
    matrix = matrix / size[:, None] / size
    for extra in (1e-7, 1e-4, 1e-1, 10.):
        try:
            root = np.linalg.cholesky((matrix + matrix.T) / 2 + extra * np.eye(len(size)))
            break
        except np.linalg.LinAlgError:
            continue
    try:
        push, _left = nnls(root.T, -solve_triangular(root, speed / size, lower=True))
    except RuntimeError:  # it goes round in circles; the next round will do
        push = np.maximum(-speed / size, 0) / len(size)
    return push / size


def impulses(matrix, loose, speed, wanted, friction):
    """The pushes in contacts: rows are (normal, across, across) for one after the other.

    Speeds are speed + matrix * push. Normal pushes only press, and bring the speed to at
    least the wanted one; friction is at most the given share of them. Loose is the diagonal
    of the matrix without joints: a contact that the joints hold completely is left out.
    """
    push = np.zeros(len(speed))
    own = np.diag(matrix)
    good = np.flatnonzero(own[::3] > 1e-6 * loose[::3])
    if not len(good):
        return push
    flat = 3 * good
    side = np.stack([flat + 1, flat + 2], 1).ravel()
    up, across, mixed = (matrix[np.ix_(flat, flat)], matrix[np.ix_(side, side)],
                         matrix[np.ix_(side, flat)])
    press, rub = np.zeros(len(flat)), np.zeros(len(side))
    small = 1e-6 * max(np.abs(speed).max(), 1e-3)
    if friction:
        stick = np.linalg.pinv(across, rcond=1e-9, hermitian=True)
        # A step that is short enough for all of them at once.
        gain = 1 / max(np.linalg.norm(across, 2), 1e-300)
    for _i in range(25 if friction else 1):
        old = press
        press = _pressing(up, speed[flat] - wanted[good] + rub @ mixed)
        if not friction:
            break
        slip, most = speed[side] + mixed @ press, friction * press
        hold = -stick @ slip
        if (np.hypot(hold[::2], hold[1::2]) <= most + 1e-12).all():
            rub = hold
        else:
            ahead, pace = rub, 1.
            for _k in range(60):  # projected gradient with momentum
                new = ahead - gain * (slip + across @ ahead)
                size = np.hypot(new[::2], new[1::2])
                new *= np.repeat(np.minimum(1, most / np.maximum(size, 1e-300)), 2)
                change = new - rub
                quick = (1 + (1 + 4 * pace * pace) ** .5) / 2
                ahead, rub = new + (pace - 1) / quick * change, new
                pace = quick
                if np.abs(change).max() < small * gain * .1:
                    break
        if np.abs(up @ (press - old)).max() < small:
            break
    push[flat], push[side] = press, rub
    return push
