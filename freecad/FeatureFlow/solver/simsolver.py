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
import sys
import threading
import traceback

import numpy as np
from scipy.spatial import cKDTree

import airflow
import femcore
import multibody
import studies
import toposolver as topo
from femcore import (Failed, check_held, mesh_part, mesh_shape, mises, nodal_loads, on_faces,
                     outward, say, solve_file, surface, write_fixed, write_forces, write_model)


def _watch():
    """Stop with the program that started this one, or when it closes the input."""
    sys.stdin.buffer.read()
    for process in femcore.running:
        process.kill()
    os._exit(2)


def solve(job, folder, name, mesh):
    outward(mesh)
    forces = nodal_loads(mesh, job["loads"])
    fixed = on_faces(mesh, job["fixed"])
    if not len(fixed):
        raise Failed("fixed")
    check_held(mesh, fixed, "loose")
    with open(os.path.join(folder, name + ".inp"), "w", encoding="utf-8") as file:
        write_model(file, job, mesh)
        file.write("*STEP\n*STATIC\n")
        write_fixed(file, fixed)
        write_forces(file, forces)
        file.write("*NODE FILE\nU\n*EL FILE\nS\n*END STEP\n")
    frames = solve_file(job, folder, name, len(mesh.nodes))
    if not frames or "STRESS" not in frames[0] or not np.isfinite(frames[0]["DISP"]).all():
        raise Failed("solve")
    move = frames[0]["DISP"]
    used, shown = surface(mesh, job)
    np.savez(os.path.join(folder, name + "_result.npz"), move=move[used],
             mises=mises(frames[0]["STRESS"][used]), force=forces.sum(axis=0),
             energy=float((forces * move).sum()), **shown)


def solve_part(job, folder):
    if job.get("study") == "motion":
        return multibody.motion(job, folder)
    if job.get("study") == "flow":
        return airflow.study(job, folder)
    task = studies.TASKS.get(job.get("study"), solve)
    say("PHASE mesh")
    mesh = mesh_part(job, folder)
    say("PHASE solve")
    try:
        task(job, folder, "part", mesh)
    except Failed as error:
        if error.args[0] != "solve":
            raise
        # Bent elements can be turned inside out in tight corners; straight ones cannot.
        task(job, folder, "part", mesh_part(job, folder, True))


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
        say("UNCHECKED", *error.args)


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
        say("ERROR", *error.args)
        os._exit(1)
    except Exception:  # the watching thread would block an ordinary end
        traceback.print_exc()
        sys.stderr.flush()
        os._exit(1)
    say("DONE")
    os._exit(0)  # the watching thread still waits for input


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
