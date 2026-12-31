# SPDX-License-Identifier: LGPL-2.1-or-later
"""Calculates a simulation. Runs as a program of its own, so FreeCAD stays usable.

    python simsolver.py folder

The folder holds job.json, part.brep and body.npz, and receives the results. Gmsh makes
the mesh, CalculiX solves it. Units are mm, N and MPa. Prints "PHASE name" and
"STEP i n" for the progress, "ERROR code" when it fails, and "DONE" at the end. It stops
when its standard input is closed.
"""
import json
import os
import subprocess
import sys
import threading
import traceback

import numpy as np
from scipy.spatial import cKDTree

import toposolver as topo

_running = []


class Failed(Exception):
    pass


def say(*words):
    print(*words, flush=True)


def _watch():
    """Stop with the program that started this one, or when it closes the input."""
    sys.stdin.buffer.read()
    for process in _running:
        process.kill()
    os._exit(2)


def run(command, folder, **settings):
    environment = dict(os.environ, OMP_NUM_THREADS=str(os.cpu_count() or 1), **settings)
    flags = {"creationflags": 0x08000000} if os.name == "nt" else {}  # no console window
    process = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, env=environment,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **flags)
    _running.append(process)
    out = process.communicate()[0].decode(errors="replace")
    _running.remove(process)
    with open(os.path.join(folder, "log.txt"), "a", encoding="utf-8") as log:
        log.write(f"--- {' '.join(command)}\n{out}\n")
    return out


# --- mesh -------------------------------------------------------------------------------

class Mesh:
    """Second order tetrahedra: nodes, cells (10 nodes), faces (6 nodes) and their tags."""

    def __init__(self, path):
        with open(path, "rb") as file:
            lines = file.read().split(b"\n")
        start = lines.index(b"$Nodes")
        count = int(lines[start + 1])
        table = np.array(b" ".join(lines[start + 2:start + 2 + count]).split(), float)
        table = table.reshape(count, 4)
        start = lines.index(b"$Elements")
        count = int(lines[start + 1])
        cells, faces, tags = [], [], []
        for line in lines[start + 2:start + 2 + count]:
            data = line.split()
            if data[1] == b"11":
                cells.append(data[-10:])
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
    return _gmsh(job, folder, "part", [
        'Merge "part.brep";', f"Mesh.MeshSizeMax = {size};", f"Mesh.MeshSizeMin = {size / 6};",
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


def outward(mesh):
    """Turns the faces so that their normals point out of the material."""
    first = np.sort(mesh.faces[:, :3], axis=1)
    sides = np.concatenate([mesh.cells[:, s] for s in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))])
    across = np.concatenate([mesh.cells[:, i] for i in (3, 2, 1, 0)])
    size = len(mesh.nodes)

    def key(rows):
        return (rows[:, 0] * size + rows[:, 1]) * size + rows[:, 2]

    keys = key(np.sort(sides, axis=1))
    order = np.argsort(keys)
    inner = across[order[np.minimum(np.searchsorted(keys[order], key(first)), len(keys) - 1)]]
    a, b, c = (mesh.nodes[mesh.faces[:, i]] for i in range(3))
    turn = np.einsum("ij,ij->i", np.cross(b - a, c - a), mesh.nodes[inner] - a) > 0
    mesh.faces[turn] = mesh.faces[turn][:, [0, 2, 1, 5, 4, 3]]


# --- solution ---------------------------------------------------------------------------

def solve(job, folder, name, mesh):
    outward(mesh)
    forces = nodal_loads(mesh, job["loads"])
    fixed = np.unique(mesh.faces[np.isin(mesh.tags, job["fixed"])])
    if not len(fixed):
        raise Failed("fixed")
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        file.write("*NODE, NSET=ALL\n")
        for i, (x, y, z) in enumerate(mesh.nodes, 1):
            file.write(f"{i}, {x:.10g}, {y:.10g}, {z:.10g}\n")
        file.write("*ELEMENT, TYPE=C3D10, ELSET=PART\n")
        # The last two middle nodes are the other way round in Gmsh.
        for i, row in enumerate((mesh.cells[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]] + 1).tolist(), 1):
            file.write(f"{i}, {', '.join(map(str, row))}\n")
        file.write(f"*MATERIAL, NAME=M\n*ELASTIC\n{job['young']}, {job['poisson']}\n"
                   "*SOLID SECTION, ELSET=PART, MATERIAL=M\n*STEP\n*STATIC\n*BOUNDARY\n")
        for i in fixed + 1:
            file.write(f"{i}, 1, 3\n")
        file.write("*CLOAD\n")
        for i in np.nonzero(np.abs(forces).max(axis=1) > 0)[0]:
            for axis in range(3):
                if forces[i, axis]:
                    file.write(f"{i + 1}, {axis + 1}, {forces[i, axis]:.10g}\n")
        file.write("*NODE FILE\nU\n*EL FILE\nS\n*END STEP\n")
    frd = os.path.join(folder, name + ".frd")
    if os.path.exists(frd):
        os.remove(frd)
    run([job["ccx"], "-i", name], folder)
    move, stress = read_frd(frd, len(mesh.nodes))
    if move is None or stress is None or not np.isfinite(move).all():
        raise Failed("solve")
    x, y, z, xy, yz, zx = stress.T
    mises = np.sqrt(.5 * ((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2)
                    + 3 * (xy ** 2 + yz ** 2 + zx ** 2))
    # Each face with 6 nodes becomes 4 triangles.
    parts = np.concatenate([mesh.faces[:, t] for t in ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5))])
    used, triangles = np.unique(parts, return_inverse=True)
    np.savez(os.path.join(folder, name + "_result.npz"), points=mesh.nodes[used],
             triangles=triangles.reshape(-1, 3).astype(np.int32), move=move[used],
             mises=mises[used], fixed=np.isin(used, fixed), cells=len(mesh.cells),
             force=forces.sum(axis=0), energy=float((forces * move).sum()))


def read_frd(path, count):
    """(movements, stresses) of the nodes from CalculiX's result file."""
    if not os.path.exists(path):
        return None, None
    with open(path, "rb") as file:
        lines = file.read().split(b"\n")
    found = {}
    for start, line in enumerate(lines):
        if not line.startswith(b" -4"):
            continue
        name = line.split()[1]
        number = {b"DISP": 3, b"STRESS": 6}.get(name)
        if number is None:
            continue
        first = start + 1
        while lines[first].startswith(b" -5"):
            first += 1
        last = first
        while lines[last].startswith(b" -1"):
            last += 1
        width = 13 + 12 * number
        text = np.frombuffer(b"".join(x[:width].ljust(width) for x in lines[first:last]), "S1")
        text = text.reshape(-1, width)
        ids = np.ascontiguousarray(text[:, 3:13]).view("S10").ravel().astype(int)
        values = np.ascontiguousarray(text[:, 13:]).view("S12").reshape(-1, number).astype(float)
        out = np.zeros((count, number))
        out[ids - 1] = values
        found[name] = out
    return found.get(b"DISP"), found.get(b"STRESS")


def solve_part(job, folder):
    say("PHASE mesh")
    mesh = mesh_part(job, folder)
    say("PHASE solve")
    try:
        solve(job, folder, "part", mesh)
    except Failed as error:
        if error.args[0] != "solve":
            raise
        # Bent elements can be turned inside out in tight corners; straight ones cannot.
        solve(job, folder, "part", mesh_part(job, folder, True))


# --- lighter shape ----------------------------------------------------------------------

def optimize(job, folder):
    say("PHASE optimize")
    data = np.load(os.path.join(folder, "body.npz"))
    vertices, triangles, face = data["vertices"], data["triangles"], data["face"]
    task = job["optimize"]
    box = np.prod(np.ptp(vertices, axis=0))
    part = topo.volume(vertices, triangles)
    grid = topo.Grid(vertices, triangles, task["cells"] * min(box / part, 6))
    fine = grid.size * .4

    def on(faces):
        return topo.surface_samples(vertices, triangles[np.isin(face, faces)], fine)

    force = 0
    ends = [on(job["fixed"])[0]]
    for load in job["loads"]:
        points, normals, areas = on(load["faces"])
        if load["type"] == "pressure":
            values = -load["value"] * normals * areas[:, None]
        else:
            values = areas[:, None] / areas.sum() * np.array(load["vector"], float)
        force = force + grid.spread(points, values)
        ends.append(points)
    fixed = grid.nodes_at(ends[0])
    if not np.abs(force).max():
        raise Failed("load")
    force = force / np.abs(force).max()
    keep = np.zeros(grid.shape)
    for faces in job["keep"]:
        keep = np.maximum(keep, grid.layer(on(faces)[0], task["layers"] * grid.size))
    rho = topo.optimize(grid, force, fixed, keep, task["share"], job["poisson"], task["radius"],
                        task["steps"], lambda step, steps, *_rest: say("STEP", step, steps))
    say("PHASE shape")
    rho = topo.without_crumbs(grid, rho, grid.cells_at(np.concatenate(ends), grid.size))
    body = topo.Body(vertices, triangles, fine)
    points, faces = topo.smooth_shape(grid, rho, body, 2)
    np.savez(os.path.join(folder, "shape.npz"), points=points, triangles=faces.astype(np.int32),
             share=topo.volume(points, faces) / part)
    say("PHASE check")
    try:
        for shift in (.5, .35, .65):  # where thin walls touch, another grid may do better
            try:
                mesh = mesh_shape(job, folder, *topo.smooth_shape(grid, rho, body, 1, shift))
                break
            except Failed:
                if shift == .65:
                    raise
        mesh.tags = tags_from_body(mesh, vertices, triangles, face, grid.size)
        solve(job, folder, "shape", mesh)
    except Failed as error:
        say("UNCHECKED", error.args[0])


def tags_from_body(mesh, vertices, triangles, face, size):
    """Which face of the part each face of the new shape lies on; 0 for new faces."""
    points, normals, tags = [], [], []
    for number in np.unique(face):
        p, n, _a = topo.surface_samples(vertices, triangles[face == number], size * .3)
        points.append(p)
        normals.append(n)
        tags.append(np.full(len(p), number))
    points, normals, tags = (np.concatenate(x) for x in (points, normals, tags))
    a, b, c = (mesh.nodes[mesh.faces[:, i]] for i in range(3))
    normal = np.cross(b - a, c - a)
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-30)[:, None]
    middle = (a + b + c) / 3
    distance, i = cKDTree(points).query(middle)
    height = np.abs(np.einsum("ij,ij->i", middle - points[i], normals[i]))
    fits = ((height < .15 * size) & (distance < size)
            & (np.abs(np.einsum("ij,ij->i", normal, normals[i])) > .85))
    return np.where(fits, tags[i], 0)


def main(folder):
    with open(os.path.join(folder, "job.json"), encoding="utf-8") as file:
        job = json.load(file)
    threading.Thread(target=_watch, daemon=True).start()
    try:
        solve_part(job, folder)
        if job.get("optimize"):
            optimize(job, folder)
    except Failed as error:
        say("ERROR", error.args[0])
        os._exit(1)
    except Exception:  # the watching thread would block an ordinary end
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    say("DONE")
    os._exit(0)  # the watching thread still waits for input


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
