# SPDX-License-Identifier: LGPL-2.1-or-later
"""Topology optimization on a voxel grid. Used by simsolver.py, without FreeCAD.

Classic density method (SIMP): the material goes where it carries the load best, until
the wanted share is left. The equations are solved without a matrix, by conjugate
gradients with a multigrid preconditioner. The kept material becomes a smooth surface
that lies exactly on the faces of the part where it touches them.
"""
import numpy as np
from scipy import linalg, ndimage, sparse
from scipy.sparse import csgraph
from scipy.spatial import cKDTree

OFFSETS = np.array([(i, j, k) for i in (0, 1) for j in (0, 1) for k in (0, 1)])
PENALTY = 3.0
SOFT = 1e-6  # stiffness of empty cells, as a share of the material's


def elasticity(poisson):
    """Stress from strain for a Young's modulus of 1; order xx yy zz xy yz zx."""
    c = np.zeros((6, 6))
    c[:3, :3] = poisson
    c[range(3), range(3)] = 1 - poisson
    c[range(3, 6), range(3, 6)] = (1 - 2 * poisson) / 2
    return c / ((1 + poisson) * (1 - 2 * poisson))


def cell_stiffness(poisson, size):
    """24 x 24 stiffness of a cell with the three edge lengths for a modulus of 1."""
    size = np.broadcast_to(np.asarray(size, float), 3)
    signs = OFFSETS * 2 - 1
    c, out = elasticity(poisson), np.zeros((24, 24))
    for point in signs / np.sqrt(3):
        f = 1 + signs * point
        grad = np.stack([signs[:, 0] * f[:, 1] * f[:, 2], signs[:, 1] * f[:, 0] * f[:, 2],
                         signs[:, 2] * f[:, 0] * f[:, 1]]) / 4 / size[:, None]
        b = np.zeros((6, 24))
        for n in range(8):
            x, y, z = grad[:, n]
            b[:, 3 * n:3 * n + 3] = (
                (x, 0, 0), (0, y, 0), (0, 0, z), (y, x, 0), (0, z, y), (z, 0, x))
        out += b.T @ c @ b * np.prod(size) / 8
    return out


def _corner(offset, shape):
    return tuple(slice(o, n + o) for o, n in zip(offset, shape))


def _children(halve):
    """The small cells in a big one: (place, its movements from the big one's)."""
    out = []
    for place in OFFSETS:
        if (place > halve).any():
            continue
        move = np.zeros((24, 24), np.float32)
        for n, offset in enumerate(OFFSETS):
            at = np.where(halve, (place + offset) / 2, offset)
            weight = np.prod(np.where(OFFSETS, at, 1 - at), axis=1)
            for axis in range(3):
                move[3 * n + axis, axis::3] = weight
        out.append((place, move))
    return out


class Level:
    """The elastic equations on one grid, only where there are cells.

    The finest grid has one stiffness times a factor per cell, the coarser ones a
    stiffness of their own per cell, collected from the smaller cells in it.
    """

    def __init__(self, shape, cells, stiffness=None, kind=np.float32, sizes=(1, 1, 1)):
        self.sizes = np.asarray(sizes, float)
        self.shape, self.cells, self.kind = shape, cells, kind
        self.ke = None if stiffness is None else stiffness.astype(kind)
        box = tuple(n + 1 for n in shape)
        ids = np.stack([np.ravel_multi_index(tuple((cells + o).T), box) for o in OFFSETS], axis=1)
        self.used, corners = np.unique(ids, return_inverse=True)
        self.corners = corners.reshape(-1, 8)
        self.places = np.stack(np.unravel_index(self.used, box), axis=1)
        self.count = len(self.used)
        flat = self.corners.ravel()
        self.gather = sparse.csr_matrix(
            (np.ones(len(flat), kind), (flat, np.arange(len(flat)))), (self.count, len(flat)))

    def hold(self, fixed):
        """fixed marks the nodes of this grid that cannot move."""
        self.fixed = fixed
        self.free = (~fixed).astype(self.kind)[:, None]

    def set(self, factors):
        """Factors per cell, or a stiffness per cell."""
        if self.ke is not None:
            self.factors = factors.astype(self.kind).reshape(-1, 1)
            own = np.diag(self.ke) * self.factors
        else:
            self.stiffness = factors
            own = np.einsum("cii->ci", factors)
        diagonal = self.gather @ own.reshape(-1, 3)
        if self.ke is None:  # nodes between held ones only have nothing to do
            self.free = (diagonal > 1e-9 * diagonal.max()).astype(self.kind)
        self.inverse = self.free / np.maximum(diagonal, 1e-30)

    def at_cells(self, u):
        return np.take(u, self.corners, axis=0, mode="clip").reshape(-1, 24)

    def apply(self, u):
        if self.ke is not None:
            f = (self.at_cells(u) @ self.ke) * self.factors
        else:
            f = np.matmul(self.stiffness, self.at_cells(u)[..., None])
        return (self.gather @ f.reshape(-1, 3)) * self.free

    def find_peak(self):
        """The largest stiffness in relation to the diagonal, which limits the steps."""
        if self.ke is not None:  # no part of a sum exceeds the worst of its terms
            root = 1 / np.sqrt(np.diag(self.ke).astype(float))
            self.peak = float(np.linalg.eigvalsh(self.ke * root[:, None] * root)[-1])
            return
        u = np.random.default_rng(1).standard_normal((self.count, 3)).astype(self.kind)
        for _ in range(10):
            u = self.inverse * self.apply(u)
            size = float(np.linalg.norm(u))
            u /= size or 1
        self.peak = 1.15 * size

    def smooth(self, u, f, times):
        """Chebyshev steps against the short waves. Without u they start from zero."""
        high, low = self.peak, self.peak / 10
        middle, half = (high + low) / 2, (high - low) / 2
        rest = f if u is None else f - self.apply(u)
        step = self.kind(1 / middle) * self.inverse * rest
        u = step if u is None else u + step
        factor = half / middle
        for _ in range(times - 1):
            after = 1 / (2 * middle / half - factor)
            step = (self.kind(after * factor) * step + self.kind(2 * after / half)
                    * self.inverse * (f - self.apply(u)))
            u = u + step
            factor = after
        return u

    def coarser(self):
        """The next grid with half as many cells per direction, or None."""
        halve = np.array([n % 2 == 0 for n in self.shape])
        if halve.any():  # first the directions in which the cells are small
            halve &= self.sizes < 1.5 * self.sizes[halve].min()
        if self.count <= 400 or not halve.any():
            return None
        step = np.where(halve, 2, 1)
        shape = tuple(int(n) for n in np.array(self.shape) // step)
        parents = self.cells // step
        ids, first, self.parent = np.unique(np.ravel_multi_index(tuple(parents.T), shape),
                                            return_index=True, return_inverse=True)
        coarse = Level(shape, parents[first], sizes=self.sizes * step)
        child = self.cells - parents * step
        self.children = [(np.nonzero((child == place).all(axis=1))[0], move)
                         for place, move in _children(halve)]
        box, rows, columns = tuple(n + 1 for n in shape), [], []
        for up in OFFSETS:  # each node lies between up to 8 coarser ones
            node = np.where(halve, (self.places + up) // 2, self.places)
            columns.append(np.searchsorted(coarse.used, np.ravel_multi_index(tuple(node.T), box)))
            rows.append(np.arange(self.count))
        rows, columns = np.concatenate(rows), np.concatenate(columns)
        self.refine = sparse.csr_matrix(
            (np.full(len(rows), .125, np.float32), (rows, columns)), (self.count, coarse.count))
        self.coarsen = self.refine.T.tocsr()
        coarse.hold(np.zeros(coarse.count, bool))  # collect() brings in what is held here
        return coarse

    def collect(self, count):
        """The stiffness of the cells of the next coarser grid."""
        out = np.zeros((count, 24, 24), np.float32)
        held = self.fixed[self.corners].any(axis=1)
        for which, p in self.children:
            if self.ke is not None and held[which].any():
                move = np.repeat(~self.fixed[self.corners[which]], 3, axis=1)[..., None]
                part = self.ke * self.factors[which][..., None] * move * move.transpose(0, 2, 1)
                part = p.T @ part.astype(np.float32) @ p
            elif self.ke is not None:
                own = (p.T @ self.ke.astype(np.float32) @ p).ravel()
                part = (self.factors[which].astype(np.float32) * own).reshape(-1, 24, 24)
            else:
                part = p.T @ self.stiffness[which] @ p
            out[self.parent[which]] += part  # a cell has one child of each kind
        return out

    def factor(self):
        size = 3 * self.count
        dofs = (self.corners[..., None] * 3 + np.arange(3)).reshape(-1, 24)
        full = np.zeros((size, size))
        own = self.stiffness if self.ke is None else self.ke * self.factors[..., None]
        np.add.at(full, (dofs[:, :, None], dofs[:, None, :]), own)
        fixed = self.free.ravel() == 0 if self.ke is None else np.repeat(self.fixed, 3)
        full[fixed] = 0
        full[:, fixed] = 0
        full[fixed, fixed] = 1
        self._scale = 1 / np.sqrt(full.diagonal())
        full *= self._scale[:, None] * self._scale
        full[range(size), range(size)] += 1e-5
        self._factor = linalg.cho_factor(full, check_finite=False)

    def direct(self, f):
        out = linalg.cho_solve(self._factor, f.ravel() * self._scale, check_finite=False)
        return (out * self._scale).reshape(-1, 3).astype(self.kind) * self.free


class Solver:
    """cells are the places of the cells, fixed marks the nodes of the whole grid."""

    def __init__(self, shape, cells, stiffness, fixed, sizes=(1, 1, 1)):
        self.exact = Level(shape, cells, stiffness, np.float64)
        self.levels = [Level(shape, cells, stiffness, sizes=sizes)]
        for level in (self.exact, self.levels[0]):
            level.hold(fixed.ravel()[level.used])
        while True:
            following = self.levels[-1].coarser()
            if following is None:
                break
            self.levels.append(following)

    def set(self, factors):
        self.exact.set(factors)
        for level, after in zip(self.levels, self.levels[1:] + [None]):
            level.set(factors)
            if after is not None:
                level.find_peak()
                factors = level.collect(len(after.cells))
        self.levels[-1].factor()

    def _cycle(self, f, depth=0):
        level = self.levels[depth]
        if depth == len(self.levels) - 1:
            return level.direct(f)
        u = level.smooth(None, f, 2)
        rest = (level.coarsen @ (f - level.apply(u))) * self.levels[depth + 1].free
        u = u + (level.refine @ self._cycle(rest, depth + 1)) * level.free
        return level.smooth(u, f, 2)

    def solve(self, f, u, tolerance, limit=400):
        top = self.exact
        f = f * top.free
        r = f - top.apply(u)
        goal = tolerance * np.linalg.norm(f)
        p, old, count = None, 0, 0
        for count in range(limit):
            if np.linalg.norm(r) <= goal:
                break
            z = self._cycle(r.astype(np.float32)).astype(float)
            now = np.vdot(r, z)
            p = z if p is None else z + now / old * p
            old = now
            q = top.apply(p)
            step = now / np.vdot(p, q)
            u = u + step * p
            r = r - step * q
        self.count = count
        return u


# --- geometry ---------------------------------------------------------------------------

def inside(vertices, triangles, axes):
    """Which grid points lie in the closed surface, by counting crossings along z."""
    xs, ys, zs = axes
    out = np.zeros((len(xs), len(ys), len(zs)), bool)
    a, b, c = (vertices[triangles[:, i]] for i in range(3))
    # Beside the exact place, so that no line runs along an edge.
    xs, ys = xs + (xs[1] - xs[0]) * 1.7e-4, ys + (ys[1] - ys[0]) * 2.3e-4
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    low, high = np.minimum(np.minimum(a, b), c), np.maximum(np.maximum(a, b), c)
    for t in np.nonzero(np.abs(area) > 1e-12)[0]:
        i = slice(*np.searchsorted(xs, (low[t, 0], high[t, 0])))
        j = slice(*np.searchsorted(ys, (low[t, 1], high[t, 1])))
        x, y = xs[i][:, None], ys[j][None, :]
        if not x.size or not y.size:
            continue
        u = ((b[t, 0] - x) * (c[t, 1] - y) - (b[t, 1] - y) * (c[t, 0] - x)) / area[t]
        v = ((c[t, 0] - x) * (a[t, 1] - y) - (c[t, 1] - y) * (a[t, 0] - x)) / area[t]
        w = 1 - u - v
        hit = (u >= 0) & (v >= 0) & (w >= 0)
        z = u * a[t, 2] + v * b[t, 2] + w * c[t, 2]
        out[i, j] ^= hit[..., None] & (zs > z[..., None])
    return out


def surface_samples(vertices, triangles, size):
    """Points on the surface at most about a size apart, with outward normal and area."""
    corners = vertices[triangles]
    points, normals, areas = [], [], []
    for _ in range(24):
        edges = np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2)
        big = edges.max(axis=1) > size
        done = corners[~big]
        cross = np.cross(done[:, 1] - done[:, 0], done[:, 2] - done[:, 0])
        length = np.linalg.norm(cross, axis=1)
        good = length > 1e-12
        points.append(done[good].mean(axis=1))
        normals.append(cross[good] / length[good, None])
        areas.append(length[good] / 2)
        if not big.any():
            break
        rest, longest = corners[big], edges[big].argmax(axis=1)
        # Edge i runs from corner i - 1 to corner i; split it in the middle.
        row = np.arange(len(rest))
        p, q = rest[row, longest - 1], rest[row, longest]
        o, middle = rest[row, (longest + 1) % 3], (p + q) / 2
        corners = np.concatenate([np.stack([p, middle, o], 1), np.stack([middle, q, o], 1)])
    return np.concatenate(points), np.concatenate(normals), np.concatenate(areas)


def _even(count):
    """The nearest number that can be halved often enough for a fast solution."""
    count, step = max(count, 4), 1
    while count > 6 * step:
        step *= 2
    return int(np.rint(count / step) * step)


class Grid:
    """Cells of nearly cubic shape that fill the bounding box exactly."""

    def __init__(self, vertices, triangles, cells):
        low, high = vertices.min(axis=0), vertices.max(axis=0)
        extent = high - low
        size = (np.prod(extent) / cells) ** (1 / 3)
        thin = extent < 4 * size
        if thin.any() and not thin.all():  # four cells across, so the others must be larger
            wide = extent[~thin]
            size = (np.prod(wide) * 4 ** thin.sum() / cells) ** (1 / len(wide))
        self.shape = tuple(_even(n) for n in np.rint(extent / size).astype(int))
        self.origin = low
        self.sizes = extent / self.shape
        self.size = float(self.sizes.mean())
        self.axes = [low[i] + (np.arange(self.shape[i]) + .5) * self.sizes[i] for i in range(3)]
        self.active = inside(vertices, triangles, self.axes)
        self.index = np.argwhere(self.active)
        self.tree = cKDTree(self.centers(self.index))

    def centers(self, index):
        return self.origin + (index + .5) * self.sizes

    def near_cells(self, points):
        return self.index[self.tree.query(points)[1]]

    def spread(self, points, forces):
        """Nodal forces for forces at points."""
        out = np.zeros(tuple(n + 1 for n in self.shape) + (3,))
        cell = self.near_cells(points)
        local = np.clip((points - self.origin) / self.sizes - cell, 0, 1)
        for offset in OFFSETS:
            weight = np.prod(np.where(offset, local, 1 - local), axis=1)
            np.add.at(out, tuple((cell + offset).T), forces * weight[:, None])
        return out

    def nodes_at(self, points):
        """Marks the nodes of the body that lie at the points."""
        out = np.zeros(tuple(n + 1 for n in self.shape), bool)
        cell = self.near_cells(points)
        for offset in OFFSETS:
            node = cell + offset
            place = self.origin + node * self.sizes
            close = np.linalg.norm(place - points, axis=1) < .8 * self.size
            out[tuple(node[close].T)] = True
        if not out.any():
            out[tuple(cell.T)] = True
        return out

    def cells_at(self, points, depth):
        """The cells of the body up to a depth from the points."""
        out = np.zeros(self.shape, bool)
        distance = cKDTree(points).query(self.centers(self.index), workers=-1)[0]
        out[tuple(self.index[distance <= depth].T)] = True
        return out

    def layer(self, points, depth):
        """How much of each cell of the body lies within a depth of the points, 0 to 1."""
        out = np.zeros(self.shape)
        distance = cKDTree(points).query(self.centers(self.index), workers=-1)[0]
        out[tuple(self.index.T)] = np.clip((depth - distance) / self.size + .5, 0, 1)
        return out


# --- optimization -----------------------------------------------------------------------

def optimize(grid, force, fixed, keep, share, poisson, radius, steps, report=lambda *a: None):
    """Densities of the cells, 0 to 1. share is the part of the body's volume to keep.

    keep has the least density of each cell, 1 for those that have to stay.
    """
    active = grid.active
    ke = cell_stiffness(poisson, grid.sizes)
    solver = Solver(grid.shape, grid.index, ke, fixed, grid.sizes)
    force = force.reshape(-1, 3)[solver.exact.used]
    reach = int(np.ceil(radius))
    ball = np.stack(np.meshgrid(*[np.arange(-reach, reach + 1)] * 3, indexing="ij"))
    kernel = np.maximum(0, radius - np.sqrt((ball ** 2).sum(axis=0)))
    kernel /= kernel.sum()

    def blur(field):
        return ndimage.convolve(field, kernel, mode="constant")

    weight = np.maximum(blur(active.astype(float)), 1e-9)
    solid = keep >= 1
    design = active & ~solid
    goal = share * active.sum()
    if keep.sum() > .9 * goal:  # the faces to keep need nearly everything
        goal = min(active.sum(), keep.sum() + .1 * active.sum())
    x = np.where(active, goal / active.sum(), 0.)
    x[solid] = 1
    u = np.zeros_like(force)
    sharp = 1.0

    def project(field, sharp):
        low = np.tanh(sharp * .5)
        return (low + np.tanh(sharp * (field - .5))) / (2 * low)

    def physical(x, sharp):
        soft = blur(x) / weight
        rho = np.where(active, project(soft, sharp), 0)
        return soft, np.maximum(rho, keep)

    for step in range(1, steps + 1):
        soft, rho = physical(x, sharp)
        solver.set(SOFT + rho[active] ** PENALTY * (1 - SOFT))
        u = solver.solve(force, u, 1e-2 if step < steps else 1e-5)
        cells = solver.exact.at_cells(u)
        energy = np.zeros(grid.shape)
        energy[active] = np.einsum("ij,ij->i", cells @ ke, cells)
        slope = sharp * (1 - np.tanh(sharp * (soft - .5)) ** 2) / (2 * np.tanh(sharp * .5))
        gain = blur(PENALTY * rho ** (PENALTY - 1) * energy * slope * design / weight)
        cost = np.maximum(blur(slope * design / weight), 1e-12)
        ratio = np.sqrt(np.maximum(gain, 0) / cost)
        ratio /= ratio[design].max() or 1
        low, high = 0., 1e6
        move = .2
        for _ in range(60):
            middle = (low + high) / 2 if low else high / 10
            new = np.clip(x * ratio * middle, np.maximum(x - move, 0), np.minimum(x + move, 1))
            new = np.where(design, new, x)
            total = physical(new, sharp)[1].sum()
            if total > goal:
                high = middle
            else:
                low = middle
            if low and high - low < 1e-4 * high:
                break
        change = float(np.abs(new - x).max())
        x = new
        report(step, steps, float((force * u).sum()), solver.count)
        if step % 10 == 0 and step > steps * .3:
            sharp = min(sharp * 2, 16)
    return physical(x, sharp)[1]


# --- shape ------------------------------------------------------------------------------

def _clear_cells():
    """For each of the 256 kinds of cells: whether one sheet of surface can cut it."""
    near = np.abs(OFFSETS[:, None] - OFFSETS[None]).sum(axis=2) == 1

    def joined(corners):
        if not corners:
            return True
        seen, todo = {corners[0]}, [corners[0]]
        while todo:
            here = todo.pop()
            for other in corners:
                if near[here, other] and other not in seen:
                    seen.add(other)
                    todo.append(other)
        return len(seen) == len(corners)

    return np.array([joined([i for i in range(8) if kind >> i & 1])
                     and joined([i for i in range(8) if not kind >> i & 1])
                     for kind in range(256)])


def untangle(material, depth):
    """Takes away the few grid points where the surface would touch or cross itself."""
    clear = _clear_cells()
    material = material.copy()
    shape = tuple(n - 1 for n in material.shape)
    corners = [_corner(o, shape) for o in OFFSETS]
    for _ in range(60):
        value = np.minimum(material, depth)
        kind = sum((value[c] > 0).astype(int) << i for i, c in enumerate(corners))
        bad = np.argwhere(~clear[kind])
        if not len(bad):
            break
        around = np.stack([value[tuple((bad + o).T)] for o in OFFSETS], axis=1)
        weakest = np.where(around > 0, around, np.inf).argmin(axis=1)
        point = tuple((bad + OFFSETS[weakest]).T)
        material[point] = -.02 * np.abs(material).max()
    return material


def surface(material, body, axes, depth, slope):
    """The surface around the places where both the material and the depth are positive.

    Dual contouring: one point in each cell that the surface crosses, placed where the
    planes of the crossings meet. So edges stay sharp. slope are the material's
    derivatives. Returns points, squares facing outwards, and which points are free,
    which means away from the faces of the body.
    """
    solid = np.minimum(material, depth) > 0
    shape = tuple(n - 1 for n in solid.shape)
    origin, step = np.array([a[0] for a in axes]), np.array([a[1] - a[0] for a in axes])
    cells, places, normals, from_body, quads = [], [], [], [], []
    for axis in range(3):
        first = tuple(slice(None, -1) if i == axis else slice(None) for i in range(3))
        second = tuple(slice(1, None) if i == axis else slice(None) for i in range(3))
        cross = np.argwhere(solid[first] != solid[second])
        start = tuple(cross.T)
        begins = solid[first][start]  # from inside to outside

        def leave(field):
            """Where the way from the inner to the outer end leaves the field, 0 to 1."""
            a, b = field[first][start], field[second][start]
            inner, outer = np.where(begins, a, b), np.where(begins, b, a)
            return np.where(outer <= 0, inner / np.maximum(inner - outer, 1e-12), 2.)

        way_material, way_body = leave(material), leave(depth)
        own = way_body <= way_material
        way = np.clip(np.where(own, way_body, way_material), 0, 1)
        at = cross.astype(float)
        at[:, axis] += np.where(begins, way, 1 - way)
        place = origin + at * step
        normal = -np.stack([ndimage.map_coordinates(g, at.T, order=1) for g in slope], axis=1)
        normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-12)[:, None]
        move, normal[own] = body.crossed(place[own], axis)
        place[own, axis] += np.where(np.abs(move) < .6 * step[axis], move, 0)
        one, two = (axis + 1) % 3, (axis + 2) % 3
        around = []
        for i, j in ((0, 0), (1, 0), (1, 1), (0, 1)):
            cell = cross.copy()
            cell[:, one] -= i
            cell[:, two] -= j
            around.append(np.ravel_multi_index(tuple(cell.T), shape))
        quad = np.stack(around, axis=1)
        quad[begins] = quad[begins][:, ::-1]
        quads.append(quad[:, ::-1])
        cells.append(quad.ravel())
        for data, target in ((place, places), (normal, normals), (own, from_body)):
            target.append(np.repeat(data, 4, axis=0))
    quads = np.concatenate(quads)
    used, inverse = np.unique(np.concatenate(cells), return_inverse=True)
    place, normal, own = (np.concatenate(x) for x in (places, normals, from_body))
    number = np.bincount(inverse)

    def total(values):
        return np.stack([np.bincount(inverse, v) for v in values.reshape(len(values), -1).T],
                        axis=1)

    middle = total(place) / number[:, None]
    gap = np.einsum("ij,ij->i", normal, place - middle[inverse])
    matrix = total(normal[:, :, None] * normal[:, None, :]).reshape(-1, 3, 3)
    # Only along directions that the planes really fix; elsewhere the point stays central.
    size, way = np.linalg.eigh(matrix / number[:, None, None])
    size = np.where(size > .04, 1 / np.maximum(size, .04), 0)
    pull = np.einsum("cij,ci->cj", way, total(normal * gap[:, None]) / number[:, None])
    move = np.einsum("cij,cj->ci", way, size * pull)
    low = origin + np.stack(np.unravel_index(used, shape), axis=1) * step
    points = np.clip(middle + move, low, low + step)
    free = np.bincount(inverse, own) == 0
    return points, np.searchsorted(used, quads), free


def split(points, quads):
    """Triangles from squares, along the shorter diagonal."""
    a, b, c, d = (points[quads[:, i]] for i in range(4))
    short = np.linalg.norm(a - c, axis=1) <= np.linalg.norm(b - d, axis=1)
    p, q, r, t = quads.T
    return np.concatenate([
        np.stack([p, q, r], 1)[short], np.stack([p, r, t], 1)[short],
        np.stack([p, q, t], 1)[~short], np.stack([q, r, t], 1)[~short]])


def volume(points, triangles):
    a, b, c = (points[triangles[:, i]] for i in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


class Body:
    """The surface of the original part, for keeping the new shape's faces on it."""

    def __init__(self, vertices, triangles, size):
        self.vertices, self.triangles = vertices, triangles
        samples, normals, _areas = surface_samples(vertices, triangles, size)
        # Slim triangles give far too many places; one per spot and direction is enough.
        spots = np.concatenate([np.floor(samples / size), np.rint(normals * 5)], axis=1)
        spots = spots.astype(np.int32)
        _u, first = np.unique(np.ascontiguousarray(spots).view(
            np.dtype((np.void, spots.dtype.itemsize * 6))).ravel(), return_index=True)
        self.samples, self.normals = samples[first], normals[first]
        self.size = size
        self.tree = cKDTree(self.samples)

    def height(self, points):
        """Distance to the plane of the nearest place, and its normal."""
        _d, i = self.tree.query(points, workers=-1)
        return np.einsum("ij,ij->i", points - self.samples[i], self.normals[i]), self.normals[i]

    def crossed(self, points, axis):
        """The face that a line along an axis crosses here: way to it, and its normal."""
        near, i = self.tree.query(points, min(24, len(self.samples)), workers=-1)
        normals = self.normals[i]
        slope = normals[..., axis]
        slope = np.where(np.abs(slope) < .25, np.nan, slope)  # nearly along the line
        way = -np.einsum("pkj,pkj->pk", points[:, None] - self.samples[i], normals) / slope
        cost = np.where(np.isnan(way), np.inf, np.abs(way) + .3 * near)
        row, best = np.arange(len(points)), cost.argmin(axis=1)
        return np.nan_to_num(way[row, best]), normals[row, best]

    def depth(self, axes):
        """How far grid points lie inside; negative outside. Exact only near the surface."""
        within = inside(self.vertices, self.triangles, axes)
        cube = np.ones((5, 5, 5), bool)
        near = ndimage.binary_dilation(within, cube) & ~ndimage.binary_erosion(within, cube)
        index = np.argwhere(near)
        points = np.stack([axes[i][index[:, i]] for i in range(3)], axis=1)
        out = np.full(within.shape, 10 * self.size)
        out[near] = np.abs(self.height(points)[0]) + 1e-6
        return np.where(within, out, -out)


def without_crumbs(grid, rho, wanted):
    """Loose pieces that carry nothing go away."""
    solid = rho > .5
    labels, number = ndimage.label(solid)
    if number < 2:
        return rho
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    keep = [n for n in np.unique(labels[wanted & solid]) if sizes[n] > .02 * sizes.max()]
    return np.where(np.isin(labels, keep or [sizes.argmax()]) | ~solid, rho, 0)


def smooth_shape(grid, rho, body, parts, shift=.5):
    """A smooth closed surface around the kept material; faces of the body stay exact.

    shift places the grid points between the outer faces, so that no thin skin is cut off.
    """
    # Beyond the body's surface the material goes on, so that the body alone cuts it there.
    nearest = ndimage.distance_transform_edt(~grid.active, return_distances=False,
                                             return_indices=True)
    rho = np.pad(rho[tuple(nearest)], 2, mode="edge")
    rho = ndimage.gaussian_filter(rho, .9, mode="nearest")
    step = grid.sizes / parts
    axes = [grid.origin[i] + (np.arange(grid.shape[i] * parts + 3) - 1 - shift) * step[i]
            for i in range(3)]
    places = np.meshgrid(*[(axes[i] - grid.origin[i]) / grid.sizes[i] + 1.5 for i in range(3)],
                         indexing="ij")
    field = (ndimage.map_coordinates(rho, places, order=1, mode="nearest") - .5) * 2 * grid.size
    slope = np.gradient(field, *step)
    depth = body.depth(axes)
    points, quads, free = surface(untangle(field, depth), body, axes, depth, slope)
    points = _relax(points, quads, free, 30)
    return _unfold(*_without_specks(points, split(points, quads), 8 * grid.size ** 3))


def shells(triangles, count):
    """The number of the closed surface that each triangle belongs to."""
    a, b, c = triangles.T
    links = sparse.csr_matrix((np.ones(2 * len(a)), (np.r_[a, b], np.r_[b, c])), (count, count))
    return np.unique(csgraph.connected_components(links, directed=False)[1][a],
                     return_inverse=True)[1]


def _without_specks(points, triangles, least):
    """Fills tiny cavities and takes away pieces that hang on nothing."""
    number = shells(triangles, len(points))
    size = np.array([volume(points, triangles[number == i]) for i in range(number.max() + 1)])
    good = (size < -least) | (size == size.max())
    triangles = triangles[good[number]]
    used, triangles = np.unique(triangles, return_inverse=True)
    return points[used], triangles.reshape(-1, 3)


def _unfold(points, triangles, rounds=40):
    """Evens out the few places where neighboring triangles lie on top of each other."""
    ends = np.concatenate([triangles[:, (i, (i + 1) % 3)] for i in range(3)])
    owner = np.tile(np.arange(len(triangles)), 3)
    ends = np.sort(ends, axis=1)
    order = np.lexsort((ends[:, 1], ends[:, 0]))
    pairs = owner[order].reshape(-1, 2)  # each edge has two triangles
    links = np.unique(np.concatenate([ends, ends[:, ::-1]]), axis=0)
    links = sparse.csr_matrix((np.ones(len(links)), tuple(links.T)), (len(points),) * 2)
    number = links.getnnz(axis=1)[:, None]
    points = points.copy()
    for _ in range(rounds):
        a, b, c = (points[triangles[:, i]] for i in range(3))
        normal = np.cross(b - a, c - a)
        area = np.linalg.norm(normal, axis=1)
        normal /= np.maximum(area, 1e-30)[:, None]
        longest = np.max([((p - q) ** 2).sum(axis=1) for p, q in ((a, b), (b, c), (c, a))], axis=0)
        flat = area < 1e-3 * longest
        folded = np.einsum("ij,ij->i", normal[pairs[:, 0]], normal[pairs[:, 1]]) < -.9
        bad = np.union1d(np.nonzero(flat)[0], pairs[folded].ravel())
        if not len(bad):
            break
        which = np.unique(triangles[bad])
        points[which] += .5 * ((links[which] @ points) / number[which] - points[which])
    return points, triangles


def _relax(points, quads, movable, rounds):
    """Smooths without shrinking (Taubin)."""
    ends = np.concatenate([quads[:, (i, (i + 1) % 4)] for i in range(4)])
    ends = np.unique(np.concatenate([ends, ends[:, ::-1]]), axis=0)
    number = np.bincount(ends[:, 0], minlength=len(points))[:, None]
    for _ in range(rounds):
        for factor in (.5, -.53):
            middle = np.stack([np.bincount(ends[:, 0], points[ends[:, 1], i], len(points))
                               for i in range(3)], axis=1) / number
            points = points + factor * (middle - points) * movable[:, None]
    return points
