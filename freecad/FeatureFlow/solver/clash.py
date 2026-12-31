# SPDX-License-Identifier: LGPL-2.1-or-later
"""Whether bodies that move on given ways run into each other.

VTK, which comes with FreeCAD, finds triangles that cross. Every surface is moved inside by a
small skin first, so that parts which only touch, such as a part on a table, do not count.
Units: mm. Poses are 4 x 4 matrices.
"""
import numpy as np

HOP = 8.  # mm that a body moves at most between two looks


def available():
    try:
        from vtk import vtkCollisionDetectionFilter  # noqa: F401
        from vtk.util import numpy_support  # noqa: F401
    except ImportError:
        return False
    return True


def moved_out(points, triangles, way):
    """The surface moved outward by the way, or inward if it is negative."""
    corners = points[triangles]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    size = np.linalg.norm(normals, axis=1)
    good = size > 1e-12
    normals, where = normals[good] / size[good, None], triangles[good]
    # The shift of a corner that moves all faces around it by the same way.
    owner, normals = where.ravel(), np.repeat(normals, 3, axis=0)
    _same, once = np.unique(np.column_stack([owner, np.round(normals * 50)]), axis=0,
                            return_index=True)
    matrix, wanted = np.zeros((len(points), 3, 3)), np.zeros((len(points), 3))
    np.add.at(matrix, owner[once], normals[once, :, None] * normals[once, None, :])
    np.add.at(wanted, owner[once], normals[once])
    shift = np.einsum("bij,bj->bi", np.linalg.pinv(matrix, rcond=.05, hermitian=True), wanted)
    length = np.linalg.norm(shift, axis=1)
    return points + way * shift * np.minimum(1, 2 / np.maximum(length, 1e-12))[:, None]


class Body:
    """A surface. Points at the same place become one, so that faces stay joined."""

    def __init__(self, points, triangles, gap=0.):
        points, triangles = np.asarray(points, float), np.asarray(triangles, int)
        _same, first, which = np.unique(np.round(points, 5), axis=0, return_index=True,
                                        return_inverse=True)
        self.points, triangles = points[first], which.ravel()[triangles]
        self.triangles = triangles[(triangles[:, 0] != triangles[:, 1])
                                   & (triangles[:, 1] != triangles[:, 2])
                                   & (triangles[:, 2] != triangles[:, 0])]
        size = float(np.linalg.norm(np.ptp(self.points, axis=0)))
        self.skin = min(max(.001 * size, .01), .1)
        self.hull = moved_out(self.points, self.triangles, gap - self.skin)
        low, high = self.hull.min(axis=0), self.hull.max(axis=0)
        self.middle, self.half = (low + high) / 2, (high - low) / 2
        self._data = None

    def corners(self):
        signs = np.array(np.meshgrid(*[(-1, 1)] * 3)).reshape(3, -1).T
        return self.middle + signs * self.half

    def data(self):
        if self._data is None:
            import vtk
            from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

            self._data, place, cells = vtk.vtkPolyData(), vtk.vtkPoints(), vtk.vtkCellArray()
            place.SetData(numpy_to_vtk(self.hull, deep=True))
            cells.SetCells(len(self.triangles), numpy_to_vtkIdTypeArray(np.column_stack(
                [np.full(len(self.triangles), 3), self.triangles]).astype(np.int64).ravel(),
                deep=True))
            self._data.SetPoints(place)
            self._data.SetPolys(cells)
        return self._data


class Pairs:
    """Looks at pairs of bodies; what is needed for a pair is kept for the next look."""

    _kept = {}  # also for the next search, because VTK takes long to sort the triangles

    def __init__(self, bodies):
        self.bodies = bodies

    def meet(self, i, j, one, two):
        """Whether the surfaces cross with the bodies in these poses."""
        import vtk

        key = self.bodies[i], self.bodies[j]
        if key not in self._kept:
            if len(self._kept) >= 400:
                self._kept.clear()
            look, places = vtk.vtkCollisionDetectionFilter(), []
            for side, k in enumerate((i, j)):
                places.append(vtk.vtkMatrix4x4())
                look.SetInputData(side, self.bodies[k].data())
                look.SetMatrix(side, places[side])
            look.SetCollisionModeToFirstContact()
            look.SetBoxTolerance(0.)
            look.SetCellTolerance(0.)
            look.SetNumberOfCellsPerNode(2)
            look.GenerateScalarsOff()
            self._kept[key] = look, places
        look, places = self._kept[key]
        for place, now in zip(places, (one, two)):
            place.DeepCopy(np.asarray(now, float).ravel())
        look.Update()
        return look.GetNumberOfContacts() > 0


def boxes_meet(one, two, first, second):
    """For each moment, whether the boxes around two bodies meet. Poses: moments x 4 x 4."""
    middle, half = [], []
    for body, poses in ((one, first), (two, second)):
        middle.append(poses[:, :3, :3] @ body.middle + poses[:, :3, 3])
        half.append(np.abs(poses[:, :3, :3]) @ body.half)
    if not (np.abs(middle[0] - middle[1]) <= half[0] + half[1]).all(axis=1).any():
        return np.zeros(len(first), bool)
    # Also with the boxes turned as each of the bodies is.
    good = (np.abs(middle[0] - middle[1]) <= half[0] + half[1]).all(axis=1)
    for a, b, p, q in ((one, two, first, second), (two, one, second, first)):
        back = np.swapaxes(p[:, :3, :3], 1, 2)
        turn = back @ q[:, :3, :3]
        at = np.einsum("nij,nj->ni", back, q[:, :3, 3] - p[:, :3, 3]) + turn @ b.middle - a.middle
        good &= (np.abs(at) <= a.half + np.abs(turn) @ b.half).all(axis=1)
    return good


def poses(chain, axes):
    """For each link of an arm, the foot first, its poses: links x moments x 4 x 4."""
    now = np.broadcast_to(np.eye(4), (len(axes), 4, 4))
    out = [now]
    for i in range(chain.count):
        way, q = chain.way[i], axes[:, i]
        move = np.tile(np.eye(4), (len(axes), 1, 1))
        if chain.turn[i]:
            k = np.array([[0, -way[2], way[1]], [way[2], 0, -way[0]], [-way[1], way[0], 0]])
            move[:, :3, :3] += np.sin(q)[:, None, None] * k + (
                1 - np.cos(q))[:, None, None] * (k @ k)
            move[:, :3, 3] = chain.point[i] - move[:, :3, :3] @ chain.point[i]
        else:
            move[:, :3, 3] = q[:, None] * way
        now = now @ move
        out.append(now)
    return np.array(out)


def between(ways, most=12):
    """How many looks each step between two moments needs. ways: [(body, poses)]."""
    far = np.max([hops(body, way) for body, way in ways], axis=0)
    return np.clip(np.ceil(far / HOP), 1, most).astype(int)


def hops(body, poses):
    """How far the body moves at most between one moment and the next."""
    at = np.einsum("nij,kj->nki", poses[:, :3, :3], body.corners()) + poses[:, None, :3, 3]
    return np.linalg.norm(np.diff(at, axis=0), axis=2).max(axis=1)


def search(pairs, ways, watch):
    """Yields (share done, None), and at last (1, {(i, j): moments that clash as bools}).

    ways: {body number: poses}; watch: [(i, j, moments to look at as bools)].
    """
    out, todo = {}, []
    for i, j, wanted in watch:
        near = np.flatnonzero(wanted & boxes_meet(pairs.bodies[i], pairs.bodies[j], ways[i], ways[j]))
        todo.append((i, j, near))
    whole, done = max(sum(len(n) for _i, _j, n in todo), 1), 0
    for i, j, near in todo:
        found = np.zeros(len(ways[i]), bool)
        last = None
        for k in near:
            # Both stand as they stood at the last look: the same answer.
            if last is not None and np.array_equal(ways[i][k], ways[i][last]) and (
                    np.array_equal(ways[j][k], ways[j][last])):
                found[k] = found[last]
            else:
                found[k] = pairs.meet(i, j, ways[i][k], ways[j][k])
                yield done / whole, None
            last = k
            done += 1
        if found.any():
            out[i, j] = found
    yield 1., out
