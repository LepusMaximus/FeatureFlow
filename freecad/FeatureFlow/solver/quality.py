# SPDX-License-Identifier: LGPL-2.1-or-later
"""How good a mesh is, how far its result can be trusted, and where it should be finer."""
import numpy as np

EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))  # with the middle nodes 4, 5, 6, 7, 9, 8
MIDDLE = (4, 5, 6, 7, 9, 8)
POOR, BAD = .2, .05  # shape quality below which an element counts as poor or bad
_A, _B = .5854101966249685, .1381966011250105
GAUSS = np.array([(_B, _B, _B), (_A, _B, _B), (_B, _A, _B), (_B, _B, _A)])  # weights 1/24 each
CORNERS = np.array([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)], float)


def shape(at):
    """(values, derivatives) of the 10 functions of an element of Gmsh at a local point."""
    x, y, z = at
    part = np.array([1 - x - y - z, x, y, z])
    by = np.array([(-1, -1, -1), (1, 0, 0), (0, 1, 0), (0, 0, 1)], float)
    value, slope = np.empty(10), np.empty((10, 3))
    value[:4] = part * (2 * part - 1)
    slope[:4] = (4 * part - 1)[:, None] * by
    for (i, j), k in zip(EDGES, MIDDLE):
        value[k] = 4 * part[i] * part[j]
        slope[k] = 4 * (part[i] * by[j] + part[j] * by[i])
    return value, slope


def jacobian(points, at):
    """Matrix and determinant of each cell; points has the shape (cells, 10, 3)."""
    matrix = np.einsum("nk,cnj->ckj", shape(at)[1], points)
    return matrix, np.linalg.det(matrix)


def measure(mesh):
    """Numbers for each cell: shape (1 is a regular tetrahedron, 0 a flat one), aspect (longest
    edge over shortest height, 1 is best), angle (smallest between two faces, in degrees) and
    bend (smallest over largest Jacobian: 1 for straight edges, 0 or less if folded)."""
    points = mesh.nodes[mesh.cells]
    p = points[:, :4]
    volume = np.abs(np.einsum("ij,ij->i", np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]),
                              p[:, 3] - p[:, 0])) / 6
    lengths = np.array([((p[:, i] - p[:, j]) ** 2).sum(axis=1) for i, j in EDGES])
    good = 12 * (3 * volume) ** (2 / 3) / np.maximum(lengths.sum(axis=0), 1e-300)
    normals = []
    for a, b, c, d in ((1, 2, 3, 0), (0, 2, 3, 1), (0, 1, 3, 2), (0, 1, 2, 3)):
        n = np.cross(p[:, b] - p[:, a], p[:, c] - p[:, a])
        n *= np.where(np.einsum("ij,ij->i", n, p[:, d] - p[:, a]) > 0, -1, 1)[:, None]
        normals.append(n)
    area = np.array([np.linalg.norm(n, axis=1) for n in normals]) / 2
    height = 3 * volume / np.maximum(area.max(axis=0), 1e-300)
    aspect = np.sqrt(lengths.max(axis=0)) / np.maximum(height, 1e-300) * np.sqrt(2 / 3)
    unit = [n / np.maximum(2 * a, 1e-300)[:, None] for n, a in zip(normals, area)]
    angle = np.min([np.pi - np.arccos(np.clip(np.einsum("ij,ij->i", unit[i], unit[j]), -1, 1))
                    for i in range(4) for j in range(i)], axis=0)
    found = np.array([jacobian(points, at)[1] for at in (*CORNERS, *GAUSS)])
    sign = np.where(found[4:].sum(axis=0) < 0, -1, 1)
    found = found * sign
    bend = found.min(axis=0) / np.maximum(found.max(axis=0), 1e-300)
    return {"shape": good, "aspect": aspect, "angle": np.degrees(angle), "bend": bend,
            "volume": volume}


def summary(mesh, found=None):
    """What is stored and shown about a mesh."""
    found = found or measure(mesh)
    good, bend = found["shape"], found["bend"]
    rank = np.minimum(good, np.clip(bend, 0, 1) ** .5)
    return {"quality_counts": np.histogram(np.clip(rank, 0, 1), 10, (0, 1))[0],
            "quality": np.array([rank.min(), rank.mean(), found["aspect"].max(),
                                 found["angle"].min(), bend.min()]),
            "poor": int((rank < POOR).sum()), "bad": int((rank < BAD).sum()),
            "nodes": len(mesh.nodes)}, rank


# --- error of the result ----------------------------------------------------------------

def _elastic(young, poisson):
    a = young / ((1 + poisson) * (1 - 2 * poisson))
    out = np.zeros((6, 6))
    out[:3, :3] = a * poisson
    out[range(3), range(3)] = a * (1 - poisson)
    out[range(3, 6), range(3, 6)] = young / 2 / (1 + poisson)
    return out


def error(mesh, move, data):
    """(error of each cell, strain energy): how much the stress jumps between elements,
    measured as energy (Zienkiewicz and Zhu). data: (modulus, Poisson) of each solid."""
    count, points, shift = len(mesh.cells), mesh.nodes[mesh.cells], move[mesh.cells]
    several = len(data) > 1
    stiff = np.array([_elastic(*d) for d in data])[mesh.solids if several else
                                                   np.zeros(count, int)]
    raw, weight = np.empty((count, 4, 6)), np.empty((count, 4))
    for k, at in enumerate(GAUSS):
        slope = shape(at)[1]
        matrix, size = jacobian(points, at)
        weight[:, k] = np.abs(size) / 24
        change = np.linalg.solve(matrix, np.einsum("nk,cnj->ckj", slope, shift))
        x, y, z = change[:, 0], change[:, 1], change[:, 2]  # derivative by x of (u, v, w) ...
        strain = np.stack([x[:, 0], y[:, 1], z[:, 2], x[:, 1] + y[:, 0], y[:, 2] + z[:, 1],
                           z[:, 0] + x[:, 2]], axis=1)
        raw[:, k] = np.einsum("cij,cj->ci", stiff, strain)
    # From the four points inside to the corners, then the mean of all cells around a node.
    inner = np.column_stack([1 - GAUSS.sum(axis=1), GAUSS])
    corner = np.einsum("kg,cgi->cki", np.linalg.inv(inner), raw)
    size = len(mesh.nodes)
    place = mesh.cells[:, :4] + (mesh.solids[:, None] * size if several else 0)
    _all, index = np.unique(place, return_inverse=True)
    index = index.reshape(-1, 4)
    share = weight.sum(axis=1)
    total = np.bincount(index.ravel(), np.repeat(share, 4))
    mean = np.column_stack([np.bincount(index.ravel(), (corner[:, :, i] * share[:, None]).ravel())
                            for i in range(6)]) / total[:, None]
    smooth = np.einsum("gk,cki->cgi", inner, mean[index])
    soft = np.linalg.inv(stiff)

    def energy(stress):
        return np.einsum("cgi,cij,cgj,cg->c", stress, soft, stress, weight)

    return np.sqrt(np.maximum(energy(smooth - raw), 0)), float(energy(raw).sum())


def finer(mesh, wrong, energy, target, least):
    """Edge length that each node of the next mesh should have, for a given relative error."""
    points = mesh.nodes[mesh.cells[:, :4]]
    now = np.mean([np.linalg.norm(points[:, i] - points[:, j], axis=1) for i, j in EDGES], axis=0)
    allowed = target * np.sqrt((energy + (wrong ** 2).sum()) / len(wrong))
    size = np.maximum(now * np.clip((allowed / np.maximum(wrong, 1e-30)) ** .5, .33, 1.6), least)
    out = np.full(len(mesh.nodes), np.inf)
    for k in range(4):
        np.minimum.at(out, mesh.cells[:, k], size)
    return out
