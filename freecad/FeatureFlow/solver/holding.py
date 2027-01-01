# SPDX-License-Identifier: LGPL-2.1-or-later
"""Supports of every kind, and how the parts of an assembly hold together.

Each condition becomes a row: a sum of coefficients times movements equals a number. All rows
are solved for one movement each, so that none of them depends on another one. CalculiX gets
the result as plain boundary conditions and equations.
"""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from femcore import Failed, separate

LOOSE = .08  # a row with less than this left over says nothing new
JOINED = ("bonded", "slide")  # hold without searching for the contact step by step


class Rows:
    """Conditions that do not depend on each other. Movement 3 * node + axis is a number."""

    def __init__(self):
        self.solved = {}  # movement: ({other movement: coefficient}, number)
        self._uses = {}  # movement: the solved ones that need it

    def fix(self, movement, number=0.):
        self.add({movement: 1.}, number)

    def add(self, row, number=0., pick=None):
        """pick: the movements that may be solved for. Returns whether it says something new."""
        left = {}
        for movement, factor in row.items():
            known = self.solved.get(movement)
            if known is None:
                left[movement] = left.get(movement, 0.) + factor
                continue
            number -= factor * known[1]
            for other, share in known[0].items():
                left[other] = left.get(other, 0.) + factor * share
        left = {k: v for k, v in left.items() if abs(v) > 1e-9}
        open_ = [k for k in left if pick is None or k in pick] or list(left)
        if not open_:
            return False
        main = max(open_, key=lambda k: abs(left[k]))
        if abs(left[main]) < LOOSE:
            return False
        factor = left.pop(main)
        terms, number = {k: -v / factor for k, v in left.items()}, number / factor
        for user in self._uses.pop(main, ()):
            old, known = self.solved[user]
            share = old.pop(main, 0.)
            if share:
                for k, v in terms.items():
                    old[k] = old.get(k, 0.) + share * v
                    self._uses.setdefault(k, set()).add(user)
                self.solved[user] = old, known + share * number
        self.solved[main] = terms, number
        for k in terms:
            self._uses.setdefault(k, set()).add(main)
        return True


def normals(mesh, rows):
    """{node: unit normal} over these faces, one dictionary for each face of the part."""
    out = []
    for tag in np.unique(mesh.tags[rows]):
        out.append(mean_normals(mesh.nodes, mesh.faces[rows[mesh.tags[rows] == tag]]))
    return out


def mean_normals(points, faces):
    a, b, c = (points[faces[:, i]] for i in range(3))
    cross = np.cross(b - a, c - a)
    used, index = np.unique(faces, return_inverse=True)
    index = index.reshape(faces.shape)
    total = np.zeros((len(used), 3))
    for k in range(6):
        np.add.at(total, index[:, k], cross)
    size = np.linalg.norm(total, axis=1)
    good = size > 1e-12 * max(size.max(), 1e-300)
    return dict(zip(used[good].tolist(), total[good] / size[good, None]))


def _round(mesh, nodes, point, axis):
    """Directions outward, around and along an axis, for each node."""
    along = np.array(axis, float) / np.linalg.norm(axis)
    out = mesh.nodes[nodes] - np.array(point, float)
    out = out - np.outer(out @ along, along)
    size = np.linalg.norm(out, axis=1)
    out = out / np.maximum(size, 1e-12)[:, None]
    return out, np.cross(along, out), np.broadcast_to(along, out.shape), size > 1e-9


class Holding:
    """All supports of a job and the joints between its parts, for one mesh.

    Needs outward(), and split() for an assembly. contacts lists the places for the search
    step by step: (rule, cells and sides of the first surface, of the second one).
    """

    def __init__(self, job, mesh, places=(), zero=False):
        self.mesh, self.job, self.zero = mesh, job, zero
        self.rows, self.springs, self.contacts = Rows(), [], []
        self._normal_of = []
        self.given = []  # (support number, its nodes), for the reactions
        self._links = []  # (solid, solid, node, node, directions) that join two parts
        supports = list(job.get("supports") or ())
        if job.get("fixed"):
            supports.insert(0, {"type": "fixed", "faces": job["fixed"]})
        if not supports:
            raise Failed("fixed")
        self._held = []  # (node, direction)
        order = {"fixed": 0, "shift": 1, "round": 2, "slide": 3, "elastic": 4}
        for number, one in sorted(enumerate(supports), key=lambda x: order[x[1]["type"]]):
            rows = np.flatnonzero(np.isin(mesh.tags, one["faces"]) & ~mesh.between)
            if not len(rows):
                raise Failed("fixed")
            nodes = np.unique(mesh.faces[rows])
            self.given.append((number, nodes))
            getattr(self, "_" + one["type"])(one, rows, nodes)
        for rule, first, second, faces, tags, twins in places:
            self._place(rule, first, second, faces, tags, twins)
        for gap in job.get("gaps") or ():
            self._gap(gap)
        for own, node, normal in self._normal_of:  # last, so that it follows all the others
            self.rows.add({3 * own: 1., **{3 * node + k: -float(v) for k, v in enumerate(normal)
                                           if abs(v) > 1e-9}}, 0., {3 * own})
            for axis in (1, 2):
                self.rows.fix(3 * own + axis)
        self._check()

    # --- supports ---------------------------------------------------------------------
    def _row(self, node, direction, number=0.):
        number = 0. if self.zero else number
        self.rows.add({3 * node + k: float(v) for k, v in enumerate(direction) if abs(v) > 1e-9},
                      number)
        self._held.append((node, direction))

    def _fixed(self, _one, _rows, nodes):
        for node in nodes.tolist():
            for axis in np.eye(3):
                self._row(node, axis)

    def _shift(self, one, _rows, nodes):
        """Moves the faces by given distances; None leaves a direction free."""
        for node in nodes.tolist():
            for axis, way in zip(np.eye(3), one["move"]):
                if way is not None:
                    self._row(node, axis, way)

    def _slide(self, _one, rows, _nodes):
        for found in normals(self.mesh, rows):
            for node, normal in found.items():
                self._row(node, normal)

    def _round(self, one, _rows, nodes):
        """A bearing: holds the directions outward, around and along its axis, as chosen."""
        out, around, along, far = _round(self.mesh, nodes, one["point"], one["axis"])
        for i, node in enumerate(nodes.tolist()):
            for name, way in (("radial", out), ("axial", along), ("turn", around)):
                if one.get(name) and (far[i] or name == "axial"):
                    self._row(node, way[i])

    def _elastic(self, one, rows, _nodes):
        """Stiffness in N/mm3 at right angles to the face and along it."""
        faces = self.mesh.faces[rows]
        a, b, c = (self.mesh.nodes[faces[:, i]] for i in range(3))
        area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
        found = {}
        for face, size in zip(faces, area):  # a quadratic face rests on its middle nodes
            for node in face[3:].tolist():
                found[node] = found.get(node, 0.) + size / 3
        normal = mean_normals(self.mesh.nodes, faces)
        for node, size in found.items():
            # A node of its own follows the movement along the normal and carries a spring.
            own = len(self.mesh.nodes) + len(self.springs)
            self.springs.append((node, own, (one["normal"] - one["along"]) * size,
                                 one["along"] * size))
            self._normal_of.append((own, node, normal[node]))
            for axis in np.eye(3) if one["along"] else [normal[node]]:
                self._held.append((node, axis))

    # --- joints between parts ------------------------------------------------------------
    def _link(self, first, second, pairs, ways):
        for (one, two), way in zip(pairs, ways):
            self._links.append((first, second, one, two, way))

    def _place(self, rule, first, second, faces, tags, twins):
        """Two parts that share a face but not its nodes: twins leads from the nodes of the
        first to those of the second one; first and second are (solid, cells and sides)."""
        kind = rule["kind"]
        if kind == "free":
            return
        if kind not in JOINED:
            self.contacts.append((rule, first[1], second[1]))
            return
        for tag in np.unique(tags):
            for node, normal in mean_normals(self.mesh.nodes, faces[tags == tag]).items():
                ways = np.eye(3) if kind == "bonded" else [normal]
                self._couple(first[0], second[0], twins[node], {node: 1.}, ways)

    def _couple(self, first, second, node, others, ways):
        """The movement of a node is the mean of the others, in some directions."""
        for way in ways:
            row = {3 * node + k: float(v) for k, v in enumerate(way) if abs(v) > 1e-9}
            own = set(row)
            for other, share in others.items():
                for k, v in enumerate(way):
                    if abs(v * share) > 1e-9:
                        row[3 * other + k] = row.get(3 * other + k, 0.) - float(v * share)
            self.rows.add(row, 0., own)
            self._links.append((second, first, node, max(others, key=others.get), way))

    def _gap(self, gap):
        """Parts that do not quite touch: solids, the widest gap between them, and the rule."""
        rule, mesh = gap["rule"], self.mesh
        if rule["kind"] == "free":
            return
        sides = []
        for one, other in (gap["solids"], gap["solids"][::-1]):
            mine, theirs = (np.flatnonzero((mesh.solids[mesh.side[:, 0]] == s) & ~mesh.between)
                            for s in (one, other))
            middle = mesh.nodes[mesh.faces[mine][:, :3]].mean(axis=1)
            at, _share, distance = project(mesh, middle, theirs)
            way = np.einsum("ij,ij->i", _normal(mesh, mine), _normal(mesh, theirs[at]))
            sides.append(mine[(distance < gap["width"] * 1.3 + 1e-6) & (way < -.5)])
        if not len(sides[0]) or not len(sides[1]):
            return
        if rule["kind"] not in JOINED:
            self.contacts.append((rule, mesh.side[sides[0]], mesh.side[sides[1]]))
            return
        fine = int(len(sides[1]) > len(sides[0]))  # the nodes of the finer side follow
        rows, theirs = sides[fine], sides[1 - fine]
        first, second = gap["solids"][1 - fine], gap["solids"][fine]
        nodes = np.unique(mesh.faces[rows])
        at, share, distance = project(mesh, mesh.nodes[nodes], theirs)
        normal = mean_normals(mesh.nodes, mesh.faces[rows])
        for i, node in enumerate(nodes.tolist()):
            if distance[i] > gap["width"] * 1.5 + 1e-6:
                continue
            r, s, t = share[i]
            weights = (r * (2 * r - 1), s * (2 * s - 1), t * (2 * t - 1), 4 * r * s, 4 * s * t,
                       4 * t * r)
            others = {}
            for other, weight in zip(mesh.faces[theirs[at[i]]].tolist(), weights):
                others[other] = others.get(other, 0.) + weight
            self._couple(first, second, node, others,
                         np.eye(3) if rule["kind"] == "bonded" else [normal[node]])

    # --- is everything held? ---------------------------------------------------------------
    def _check(self):
        """Every part must be held against all movements; else says which one and how.

        Parts that only contact holds are noted in self.soft; they get very soft springs.
        """
        mesh = self.mesh
        middle, size = mesh.nodes.mean(axis=0), float(np.ptp(mesh.nodes, axis=0).max())
        # Solids that share nodes move together.
        solids = int(mesh.solids.max()) + 1
        owner = np.full(len(mesh.nodes), -1)
        owner[mesh.cells] = mesh.solids[:, None]
        ends = np.repeat(mesh.solids, 10), owner[mesh.cells.ravel()]
        count, body = connected_components(
            coo_matrix((np.ones(len(ends[0]), bool), ends), (solids, solids)), directed=False)
        self.body = body

        def wrench(node, way):
            return np.concatenate([way, np.cross((mesh.nodes[node] - middle) / size, way)])

        matrix = np.zeros((6 * count, 6 * count))
        held = set()
        if self._held:
            nodes = np.array([n for n, _w in self._held])
            ways = np.array([w for _n, w in self._held])
            all_ = np.hstack([ways, np.cross((mesh.nodes[nodes] - middle) / size, ways)])
            where = body[owner[nodes]]
            held = set(where.tolist())
            for k in held:
                mine = all_[where == k]
                matrix[6 * k:6 * k + 6, 6 * k:6 * k + 6] += mine.T @ mine / len(mine)
        near = [(i, j) for i, j, *_x in self._links]
        touch = [(mesh.solids[a[0][0]], mesh.solids[b[0][0]]) for _r, a, b in self.contacts]
        # Without any way to a support?
        both = [(body[i], body[j]) for i, j in {*near, *touch}]
        group = connected_components(coo_matrix(
            (np.ones(len(both), bool), tuple(zip(*both)) if both else ((), ())),
            (count, count)), directed=False)[1]
        safe = {group[k] for k in held}
        for solid in range(solids):
            if group[body[solid]] not in safe:
                raise Failed("loose", solid)
        pairs = {}
        for i, j, one, _two, way in self._links:
            pairs.setdefault((body[i], body[j]), []).append(wrench(one, way))
        for (i, j), found in pairs.items():
            if i == j:
                continue
            found = np.array(found)
            part = found.T @ found / len(found)
            for a, b, sign in ((i, i, 1), (j, j, 1), (i, j, -1), (j, i, -1)):
                matrix[6 * a:6 * a + 6, 6 * b:6 * b + 6] += sign * part
        value, mode = np.linalg.eigh(matrix)
        free = mode[:, value < 1e-7]
        reach = np.linalg.norm(free.reshape(count, 6, -1), axis=(1, 2)) if free.size else (
            np.zeros(count))
        touched = {body[k] for pair in touch for k in pair}
        for k in np.argsort(-reach):
            if reach[k] > 1e-3 and not touched:
                way = free[:, np.argmax(np.linalg.norm(free.reshape(count, 6, -1)[k], axis=0))]
                way = way[6 * k:6 * k + 6]
                turns = np.linalg.norm(way[3:]) > .2 * np.linalg.norm(way[:3])
                axis = "xyz"[int(np.abs(way[3:] if turns else way[:3]).argmax())]
                solid = int(np.flatnonzero(body == k)[0])
                raise Failed("moves", f"{solid}|{'turn' if turns else 'move'}|{axis}")
        self.soft = [k for k in range(count) if reach[k] > 1e-3]

    # --- input file -----------------------------------------------------------------------
    def write(self, file, element):
        """Nodes, springs, equations and what stays still. element: first free number."""
        node = len(self.mesh.nodes) + len(self.springs)
        self._moving = []  # (node, axis, number) that the loads bring along
        fixed, equations, helpers = [], [], {}
        for movement, (terms, number) in self.rows.solved.items():
            at, axis = movement // 3 + 1, movement % 3 + 1
            terms = {k: v for k, v in terms.items() if abs(v) > 1e-9}
            if not terms:
                fixed.append((at, axis))
                if number:
                    self._moving.append((at, axis, number))
                continue
            row = [(at, axis, -1.)] + [(k // 3 + 1, k % 3 + 1, v) for k, v in terms.items()]
            if number:
                if number not in helpers:
                    node += 1
                    helpers[number] = node
                row.append((helpers[number], 1, 1.))
            equations.append(row)
        extra = [own + 1 for _n, own, *_s in self.springs] + list(helpers.values())
        if extra:
            file.write("*NODE\n" + "".join(f"{n}, 0., 0., 0.\n" for n in extra))
        for at, own, across, along in self.springs:
            element = self._spring(file, element, own, 1, across)
            for axis in (1, 2, 3) if along else ():
                element = self._spring(file, element, at, axis, along)
        for row in equations:
            file.write(f"*EQUATION\n{len(row)}\n")
            for start in range(0, len(row), 4):
                file.write(", ".join(f"{n}, {a}, {v:.10g}" for n, a, v in row[start:start + 4])
                           + "\n")
        file.write("*BOUNDARY\n")
        for at, axis in fixed:
            file.write(f"{at}, {axis}, {axis}\n")
        for number, at in helpers.items():
            file.write(f"{at}, 1, 3\n")
            self._moving.append((at, 1, number))
        return element

    @staticmethod
    def _spring(file, element, node, axis, stiff):
        file.write(f"*ELEMENT, TYPE=SPRING1, ELSET=E{element}\n{element}, {node + 1}\n"
                   f"*SPRING, ELSET=E{element}\n{axis}\n{stiff:.8e}\n")
        return element + 1

    def step(self, share=1.):
        """Given movements, as lines for a step."""
        if not self._moving:
            return ""
        return "*BOUNDARY\n" + "".join(f"{n}, {a}, {a}, {v * share:.10g}\n"
                                       for n, a, v in self._moving)

    def reactions(self, inner, outer):
        """Force of each support on the part and its moment about the middle of the support,
        six numbers each. inner: forces of the elements, outer: loads."""
        rest, points = inner - outer, self.mesh.nodes
        taken = np.zeros(len(rest), bool)
        out = {}
        for number, nodes in self.given:
            nodes = nodes[~taken[nodes]]
            taken[nodes] = True
            if not len(nodes):
                out[number] = np.zeros(6)
                continue
            arm = points[nodes] - points[nodes].mean(axis=0)
            reach = max(np.linalg.norm(arm, axis=1).max(), 1e-9)
            both = np.concatenate([rest[nodes].sum(axis=0),
                                   np.cross(arm, rest[nodes]).sum(axis=0)])
            # What is left of forces that cancel out is rounding.
            noise = 2e-5 * np.linalg.norm(rest[nodes], axis=1).sum()
            both[np.abs(both) < noise * np.repeat([1., reach], 3)] = 0.
            out[number] = both
        return np.array([out[k] for k in sorted(out)])


def _normal(mesh, rows):
    a, b, c = (mesh.nodes[mesh.faces[rows][:, i]] for i in range(3))
    found = np.cross(b - a, c - a)
    return found / np.maximum(np.linalg.norm(found, axis=1), 1e-300)[:, None]


def project(mesh, points, rows, near=12):
    """The closest place on these faces for each point: (number in rows, shares of the three
    corners, distance)."""
    from scipy.spatial import cKDTree

    corner = mesh.nodes[mesh.faces[rows][:, :3]]
    near = min(near, len(rows))
    _d, found = cKDTree(corner.mean(axis=1)).query(points, near)
    found = found.reshape(len(points), near)
    best = np.full(len(points), np.inf)
    at, share = np.zeros(len(points), int), np.zeros((len(points), 3))
    for k in range(near):
        a, b, c = corner[found[:, k]].transpose(1, 0, 2)
        weights = _closest(points, a, b, c)
        place = weights[:, :1] * a + weights[:, 1:2] * b + weights[:, 2:] * c
        distance = np.linalg.norm(points - place, axis=1)
        better = distance < best - 1e-12
        best[better], at[better] = distance[better], found[better, k]
        share[better] = weights[better]
    return at, share, best


def _closest(p, a, b, c):
    """Shares of the corners for the point of each triangle that is closest to p."""
    ab, ac = b - a, c - a
    dot = lambda u, v: np.einsum("ij,ij->i", u, v)  # noqa: E731
    d1, d2, d3, d4 = dot(ab, ab), dot(ab, ac), dot(ac, ac), dot(ab, p - a)
    d5 = dot(ac, p - a)
    low = np.maximum(d1 * d3 - d2 * d2, 1e-300)
    v, w = (d3 * d4 - d2 * d5) / low, (d1 * d5 - d2 * d4) / low
    out = np.column_stack([1 - v - w, v, w])
    outside = (out < 0).any(axis=1)
    if outside.any():
        tries, far = [], []
        for i, j, one, two in ((0, 1, a, b), (1, 2, b, c), (2, 0, c, a)):
            way = two - one
            t = np.clip(dot(p - one, way) / np.maximum(dot(way, way), 1e-300), 0, 1)
            share = np.zeros((len(p), 3))
            share[:, i], share[:, j] = 1 - t, t
            tries.append(share)
            far.append(np.linalg.norm(p - one - t[:, None] * way, axis=1))
        pick = np.argmin(far, axis=0)
        edge = np.array(tries)[pick, np.arange(len(p))]
        out[outside] = edge[outside]
    return out


def split(job, mesh):
    """Gives the parts of an assembly their own nodes where they are not simply joined.

    job["pairs"] holds (solid, solid, rule) for those that touch with another rule than
    "bonded". Returns the places for Holding. Needs outward().
    """
    count = int(mesh.solids.max()) + 1
    rules = {(min(i, j), max(i, j)): r for i, j, r in job.get("pairs") or ()
             if max(i, j) < count}
    if not rules:
        return []
    touch = meetings(mesh)
    group = np.arange(count)
    for i, j in touch:
        if (i, j) not in rules:
            group[group == group[j]] = group[i]
    if any(group[i] == group[j] for i, j in rules if (i, j) in touch):
        group = np.arange(count)  # joined by a detour: then equations join them
    return [(rules.get(key, {"kind": "bonded"}), *rest)
            for key, rest in separate(mesh, group).items()]


def meetings(mesh):
    """Pairs of solids that share faces."""
    pairs = np.unique(np.column_stack([np.repeat(mesh.solids, 4), mesh.cells[:, :4].ravel()]),
                      axis=0)
    inner = np.unique(mesh.faces[mesh.between][:, :3], axis=0)
    of = {}
    for solid, node in pairs.tolist():
        of.setdefault(node, []).append(solid)
    found = set()
    for a, b, c in inner.tolist():
        both = sorted(set(of[a]) & set(of[b]) & set(of[c]))
        if len(both) == 2:
            found.add(tuple(both))
    return found

