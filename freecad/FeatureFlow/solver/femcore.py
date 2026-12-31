# SPDX-License-Identifier: LGPL-2.1-or-later
"""What all calculations share: starting Gmsh and CalculiX, mesh, loads and results.

Units are mm, N, MPa, t, s and K, so heat flows in mW.
"""
import os
import subprocess
import threading

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

import toposolver as topo

running = []


class Failed(Exception):
    """A code for the panel's message, and what it is about."""


def say(*words):
    print(*words, flush=True)


def run(command, folder, watch=None):
    """The output of a program. watch is called twice a second meanwhile."""
    environment = dict(os.environ, OMP_NUM_THREADS=str(os.cpu_count() or 1))
    flags = {"creationflags": 0x08000000} if os.name == "nt" else {}  # no console window
    process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, env=environment,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **flags)
    running.append(process)
    ended = threading.Event()

    def look():
        while not ended.wait(.5):
            watch()

    if watch:
        threading.Thread(target=look, daemon=True).start()
    out = process.communicate()[0].decode(errors="replace")
    ended.set()
    running.remove(process)
    with open(os.path.join(folder, "log.txt"), "a", encoding="utf-8") as log:
        log.write(f"--- {' '.join(command)}\n{out}\n")
    return out


# --- mesh -------------------------------------------------------------------------------

class Mesh:
    """Second order tetrahedra: nodes, cells (10 nodes), faces (6 nodes) and their tags.

    solids holds the number of the solid for each cell, from 0.
    """

    def __init__(self, path):
        with open(path, "rb") as file:
            lines = file.read().split(b"\n")
        start = lines.index(b"$Nodes")
        count = int(lines[start + 1])
        table = np.array(b" ".join(lines[start + 2:start + 2 + count]).split(), float)
        table = table.reshape(count, 4)
        start = lines.index(b"$Elements")
        count = int(lines[start + 1])
        cells, solids, faces, tags = [], [], [], []
        for line in lines[start + 2:start + 2 + count]:
            data = line.split()
            if data[1] == b"11":
                cells.append(data[-10:])
                solids.append(data[4])
            elif data[1] == b"9":
                faces.append(data[-6:])
                tags.append(data[4])
        if not cells:
            raise Failed("mesh")
        cells, faces = np.array(cells, int), np.array(faces, int)
        used = np.unique(cells)  # number the nodes without gaps
        ids = table[:, 0].astype(int)
        order = np.argsort(ids)
        self.nodes = table[order[np.searchsorted(ids[order], used)], 1:]
        self.cells = np.searchsorted(used, cells)
        self.faces = np.searchsorted(used, faces)
        self.tags = np.array(tags, int)
        solids = np.array(solids, int)
        self.solids = solids - solids.min()


def _gmsh(job, folder, name, lines):
    path = os.path.join(folder, name + ".geo")
    with open(path, "w", encoding="utf-8") as file:
        file.write("\n".join(lines + ["Mesh.ElementOrder = 2;", "Mesh.MshFileVersion = 2.2;",
                                      "Mesh.SaveAll = 1;", ""]))
    target = os.path.join(folder, name + "_mesh.msh")
    if os.path.exists(target):
        os.remove(target)
    run([job["gmsh"], "-3", name + ".geo", "-o", target, "-format", "msh2"], folder)
    if not os.path.exists(target):
        raise Failed("mesh")
    return Mesh(target)


def mesh_part(job, folder, straight=False):
    size = job["size"]
    sizes = job.get("sizes") or [size]
    # Large solids first, so that a shared face gets the size of the smaller one.
    each = [f"MeshSize {{ PointsOf {{ Volume{{{i + 1}}}; }} }} = {sizes[i]};" for i in sorted(
        range(len(sizes)), key=lambda i: -sizes[i])] if len(sizes) > 1 else []
    return _gmsh(job, folder, "part", [
        'Merge "part.brep";', *each, f"Mesh.MeshSizeMax = {size};",
        f"Mesh.MeshSizeMin = {min(sizes) / 6};",
        "Mesh.MeshSizeFromCurvature = 14;", "Mesh.Optimize = 1;",
        f"Mesh.SecondOrderLinear = {int(straight)};"])


def mesh_shape(job, folder, points, triangles):
    number = topo.shells(triangles, len(points)) + 1  # the outside and closed cavities
    with open(os.path.join(folder, "shape.msh"), "w", encoding="utf-8") as file:
        file.write(f"$MeshFormat\n2.2 0 8\n$EndMeshFormat\n$Nodes\n{len(points)}\n")
        for i, (x, y, z) in enumerate(points, 1):
            file.write(f"{i} {x:.9g} {y:.9g} {z:.9g}\n")
        file.write(f"$EndNodes\n$Elements\n{len(triangles)}\n")
        for i, (shell, (a, b, c)) in enumerate(zip(number, triangles + 1), 1):
            file.write(f"{i} 2 2 {shell} {shell} {a} {b} {c}\n")
        file.write("$EndElements\n")
    count = int(number.max())
    loops = [f"Surface Loop({i}) = {{{i}}};" for i in range(1, count + 1)]
    outside = sorted(range(1, count + 1), reverse=True,
                     key=lambda i: topo.volume(points, triangles[number == i]))
    return _gmsh(job, folder, "shape", [
        'Merge "shape.msh";', *loops, f"Volume(1) = {{{', '.join(map(str, outside))}}};",
        "Mesh.Algorithm3D = 10;", "Mesh.SecondOrderLinear = 1;"])


# --- loads ------------------------------------------------------------------------------

_POINTS = np.array([(1 / 6, 1 / 6), (2 / 3, 1 / 6), (1 / 6, 2 / 3)])


def _shapes(r, s):
    t = 1 - r - s
    value = np.array([t * (2 * t - 1), r * (2 * r - 1), s * (2 * s - 1), 4 * r * t, 4 * r * s,
                      4 * s * t])
    by_r = np.array([1 - 4 * t, 4 * r - 1, 0, 4 * (t - r), 4 * s, -4 * s])
    by_s = np.array([1 - 4 * t, 0, 4 * s - 1, -4 * r, 4 * r, 4 * (t - s)])
    return value, by_r, by_s


def nodal_loads(mesh, loads):
    """Forces on the nodes that do the same work as the loads on the faces."""
    out = np.zeros_like(mesh.nodes)
    for load in loads:
        faces = mesh.faces[np.isin(mesh.tags, load["faces"])]
        if not len(faces):
            raise Failed("load")
        corner = mesh.nodes[faces]
        parts, area = [], 0
        for r, s in _POINTS:
            value, by_r, by_s = _shapes(r, s)
            normal = np.cross(np.einsum("n,fnj->fj", by_r, corner),
                              np.einsum("n,fnj->fj", by_s, corner)) / 6
            size = np.linalg.norm(normal, axis=1)
            area += size.sum()
            parts.append((value, normal, size))
        for value, normal, size in parts:
            if load["type"] == "pressure":  # onto the face, so against its outward normal
                force = -load["value"] * normal
            else:
                force = size[:, None] / area * np.array(load["vector"], float)
            np.add.at(out, faces, value[None, :, None] * force[:, None, :])
    return out


SIDES = ((0, 1, 2), (0, 1, 3), (1, 2, 3), (0, 2, 3))  # in the order of CalculiX


def outward(mesh):
    """Turns the faces so that their normals point out of the material.

    Also finds the cell and side of each face, and the faces between two solids.
    """
    first = np.sort(mesh.faces[:, :3], axis=1)
    sides = np.concatenate([mesh.cells[:, s] for s in SIDES])
    across = np.concatenate([mesh.cells[:, i] for i in (3, 2, 0, 1)])
    size = len(mesh.nodes)

    def key(rows):
        return (rows[:, 0] * size + rows[:, 1]) * size + rows[:, 2]

    keys = key(np.sort(sides, axis=1))
    order = np.argsort(keys)
    at = np.minimum(np.searchsorted(keys[order], key(first)), len(keys) - 1)
    found = order[at]
    mesh.side = np.column_stack([found % len(mesh.cells), found // len(mesh.cells)])
    after = np.minimum(at + 1, len(keys) - 1)
    mesh.between = (after > at) & (keys[order][after] == key(first))
    inner = across[found]
    a, b, c = (mesh.nodes[mesh.faces[:, i]] for i in range(3))
    turn = np.einsum("ij,ij->i", np.cross(b - a, c - a), mesh.nodes[inner] - a) > 0
    mesh.faces[turn] = mesh.faces[turn][:, [0, 2, 1, 5, 4, 3]]


def separate(mesh, group):
    """Gives each group of solids its own nodes where it touches another one.

    group holds a number for each solid. Returns the places of contact: a dictionary from
    two groups to (cells, sides) of the first and of the second one. Needs outward().
    """
    group = np.asarray(group, int)
    of = group[mesh.solids]
    size = len(mesh.nodes)
    pairs = np.unique(np.column_stack([np.repeat(of, 10), mesh.cells.ravel()]), axis=0)
    _nodes, first = np.unique(pairs[:, 1][np.argsort(pairs[:, 1], kind="stable")],
                              return_index=True)
    order = np.argsort(pairs[:, 1], kind="stable")
    again = np.ones(len(pairs), bool)
    again[order[first]] = False  # the first group keeps the node, the others get a copy
    new = pairs[:, 1].copy()
    new[again] = size + np.arange(again.sum())
    keys = pairs[:, 0] * size + pairs[:, 1]

    def own(groups, nodes):
        return new[np.searchsorted(keys, groups * size + nodes)]

    old = mesh.cells.copy()
    mesh.nodes = np.concatenate([mesh.nodes, mesh.nodes[pairs[again, 1]]])
    mesh.cells = own(np.repeat(of, 10), old.ravel()).reshape(-1, 10)
    # The other cell at each inner face.
    corners = np.sort(mesh.faces[:, :3], axis=1)
    sides = np.sort(np.concatenate([old[:, s] for s in SIDES]), axis=1)
    both = np.unique(np.concatenate([corners, sides]), axis=0, return_inverse=True)[1].ravel()
    mine, theirs = both[:len(corners)], both[len(corners):]
    order = np.argsort(theirs, kind="stable")
    at = np.searchsorted(theirs[order], mine)
    inner = np.flatnonzero(mesh.between)
    number = mesh.side[:, 1] * len(old) + mesh.side[:, 0]
    other = order[at[inner]]
    other = np.where(other == number[inner], order[np.minimum(at[inner] + 1, len(order) - 1)],
                     other)
    other = np.column_stack([other % len(old), other // len(old)])
    apart = of[mesh.side[inner, 0]] != of[other[:, 0]]
    inner, other = inner[apart], other[apart]
    before = mesh.faces.copy()
    mesh.faces = own(np.repeat(of[mesh.side[:, 0]], 6), before.ravel()).reshape(-1, 6)
    more = own(np.repeat(of[other[:, 0]], 6),
               before[inner][:, [0, 2, 1, 5, 4, 3]].ravel()).reshape(-1, 6)
    found = {}
    for a, b, one, two in zip(of[mesh.side[inner, 0]], of[other[:, 0]], mesh.side[inner], other):
        place = found.setdefault((min(a, b), max(a, b)), ([], []))
        place[0].append(tuple(one if a < b else two))
        place[1].append(tuple(two if a < b else one))
    mesh.between[inner] = False
    mesh.faces = np.concatenate([mesh.faces, more])
    mesh.tags = np.concatenate([mesh.tags, np.zeros(len(more), int)])
    mesh.side = np.concatenate([mesh.side, other])
    mesh.between = np.concatenate([mesh.between, np.zeros(len(more), bool)])
    return found


def on_faces(mesh, faces):
    """The nodes on these faces of the part."""
    return np.unique(mesh.faces[np.isin(mesh.tags, faces)])


def check_held(mesh, nodes, code):
    """Every connected piece needs one of the nodes; else fails with the solid's number."""
    ends = np.repeat(mesh.cells[:, :1], 9, axis=1).ravel(), mesh.cells[:, 1:].ravel()
    count = len(mesh.nodes)
    _n, piece = connected_components(
        coo_matrix((np.ones(len(ends[0]), bool), ends), (count, count)), directed=False)
    loose = ~np.isin(piece[mesh.cells[:, 0]], piece[nodes])
    if loose.any():
        raise Failed(code, int(mesh.solids[loose][0]))


# --- solution ---------------------------------------------------------------------------

def materials(job):
    """One entry for each solid; a job for a single material has it at the top."""
    return job.get("materials") or [job]


def write_model(file, job, mesh, heat=False):
    """Nodes, elements and materials."""
    file.write("*NODE, NSET=ALL\n")
    for i, (x, y, z) in enumerate(mesh.nodes, 1):
        file.write(f"{i}, {x:.10g}, {y:.10g}, {z:.10g}\n")
    # The last two middle nodes are the other way round in Gmsh.
    cells = mesh.cells[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]] + 1
    data = materials(job)
    of = mesh.solids if len(data) > 1 else np.zeros(len(cells), int)
    for number, one in enumerate(data):
        mine = np.nonzero(of == number)[0]
        if not len(mine):
            continue
        file.write(f"*ELEMENT, TYPE=C3D10, ELSET=P{number}\n")
        for i, row in zip((mine + 1).tolist(), cells[mine].tolist()):
            file.write(f"{i}, {', '.join(map(str, row))}\n")
        file.write(f"*MATERIAL, NAME=M{number}\n*ELASTIC\n{one['young']}, {one['poisson']}\n")
        if one.get("curve"):  # stress over plastic strain
            file.write("*PLASTIC\n" + "".join(f"{s:.8g}, {e:.8g}\n" for s, e in one["curve"]))
        if one.get("density"):
            file.write(f"*DENSITY\n{one['density']:.10g}\n")
        if heat:
            file.write(f"*CONDUCTIVITY\n{one['conductivity']:.10g}\n"
                       f"*SPECIFIC HEAT\n{one['capacity']:.10g}\n"
                       f"*EXPANSION, ZERO={job['start']:.10g}\n{one['expansion']:.10g}\n")
        file.write(f"*SOLID SECTION, ELSET=P{number}, MATERIAL=M{number}\n")


def write_fixed(file, nodes):
    file.write("*BOUNDARY\n")
    for i in nodes + 1:
        file.write(f"{i}, 1, 3\n")


def write_forces(file, forces, options=""):
    file.write(f"*CLOAD{options}\n")
    for i in np.nonzero(np.abs(forces).max(axis=1) > 0)[0]:
        for axis in range(3):
            if forces[i, axis]:
                file.write(f"{i + 1}, {axis + 1}, {forces[i, axis]:.10g}\n")


def solve_file(job, folder, name, count, watch=None):
    """Runs CalculiX on name.inp and returns its frames (see read_frd)."""
    frd = os.path.join(folder, name + ".frd")
    if os.path.exists(frd):
        os.remove(frd)
    run([job["ccx"], "-i", name], folder, watch)
    return read_frd(frd, count)


def reached(folder, name):
    """How far a step has come: the total time of its last finished increment."""
    try:
        with open(os.path.join(folder, name + ".sta"), encoding="utf-8") as file:
            rows = [line.split() for line in file]
        return float([r for r in rows if len(r) >= 7 and r[0].isdigit()][-1][4])
    except (OSError, IndexError, ValueError):
        return 0.


def mises(stress):
    x, y, z, xy, yz, zx = np.moveaxis(stress, -1, 0)
    return np.sqrt(.5 * ((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2)
                   + 3 * (xy ** 2 + yz ** 2 + zx ** 2))


def surface(mesh, job):
    """(numbers of the nodes on the outside, what every result file holds about them)."""
    faces = mesh.faces[~mesh.between]
    # Each face with 6 nodes becomes 4 triangles.
    parts = np.concatenate([faces[:, t] for t in ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5))])
    used, triangles = np.unique(parts, return_inverse=True)
    solid = np.zeros(len(mesh.nodes), np.int32)
    data = materials(job)
    if len(data) > 1:  # where two parts meet, the weaker one counts
        for number in sorted(range(len(data)), key=lambda i: -data[i].get("strength", 0)):
            solid[mesh.cells[mesh.solids == number]] = number
    held = on_faces(mesh, job["fixed"]) if job["fixed"] else []
    return used, {
        "points": mesh.nodes[used], "triangles": triangles.reshape(-1, 3).astype(np.int32),
        "fixed": np.isin(used, held), "solid": solid[used], "cells": len(mesh.cells)}


def read_frd(path, count):
    """The frames of CalculiX's result file: dictionaries with "value" (time or frequency)
    and the fields DISP, STRESS and NDTEMP for all nodes."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as file:
        lines = file.read().split(b"\n")
    frames, value, start = [], 0., 0
    while start < len(lines):
        line = lines[start]
        start += 1
        if line.startswith(b"  100C"):
            value = float(line[12:24])
        if not line.startswith(b" -4"):
            continue
        name = line.split()[1].decode()
        number = {"DISP": 3, "STRESS": 6, "NDTEMP": 1, "PE": 1}.get(name)
        if number is None:
            continue
        first = start
        while lines[first].startswith(b" -5"):
            first += 1
        last = first
        while lines[last].startswith(b" -1"):
            last += 1
        start = last
        width = 13 + 12 * number
        text = np.frombuffer(b"".join(x[:width].ljust(width) for x in lines[first:last]), "S1")
        text = text.reshape(-1, width)
        ids = np.ascontiguousarray(text[:, 3:13]).view("S10").ravel().astype(int)
        values = np.ascontiguousarray(text[:, 13:]).view("S12").reshape(-1, number).astype(float)
        out = np.zeros((count, number))
        out[ids - 1] = values
        if not frames or name in frames[-1]:
            frames.append({"value": value})
        frames[-1][name] = out
    return frames
