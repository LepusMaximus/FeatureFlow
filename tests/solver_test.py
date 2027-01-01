# SPDX-License-Identifier: LGPL-2.1-or-later
"""Compares the strength calculations with formulas, without FreeCAD's window.

    python tests/solver_test.py [names ...]

Needs FreeCAD's Python (its bin folder holds gmsh and ccx as well).
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SOLVER = os.path.join(HERE, "..", "freecad", "FeatureFlow", "solver")
BIN = os.path.dirname(os.path.realpath(sys.executable))
sys.path[:0] = [os.path.join(BIN, "..", "lib")]

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402
import numpy as np  # noqa: E402

V = App.Vector
E, NU, RHO = 210000., .3, 7.85e-9
STEEL = {"young": E, "poisson": NU, "density": RHO, "strength": 235., "conductivity": 50.,
         "expansion": 12e-6, "capacity": 4.7e8}
fails = []


def tool(name):
    return shutil.which(name, path=BIN + os.pathsep + os.environ["PATH"]) or name


def faces(shape, test):
    found = [i for i, f in enumerate(shape.Faces, 1) if test(f.CenterOfMass, f)]
    assert found
    return found


def solve(shape, size, **job):
    """The result of a job; raises what the program says if it fails."""
    folder = tempfile.mkdtemp()
    shape.exportBrep(os.path.join(folder, "part.brep"))
    solids = len(shape.Solids) or 1
    job = {"size": size, "sizes": [size] * solids, "loads": [], "fixed": [], "least": size / 8,
           "materials": [STEEL] * solids, "gmsh": tool("gmsh"), "ccx": tool("ccx"), "keep": [],
           "study": "static", "large": False, **job}
    with open(os.path.join(folder, "job.json"), "w") as file:
        json.dump(job, file)
    done = _run(folder)
    path = os.path.join(folder, "part_result.npz")
    if "DONE" not in done or not os.path.exists(path):
        raise RuntimeError("\n".join(x for x in done.split("\n") if x[:4] != "STEP")[-1500:])
    data = dict(np.load(path))
    shutil.rmtree(folder, ignore_errors=True)
    return data


def _run(folder):
    process = subprocess.Popen([sys.executable, "-B", os.path.join(SOLVER, "simsolver.py"),
                                folder], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
    out = []
    for line in process.stdout:
        out.append(line)
    process.wait()
    process.stdin.close()
    return "".join(out)


def near(name, value, wanted, part=.03):
    ok = abs(value / wanted - 1) < part if wanted else abs(value) < part
    fails.extend([] if ok else [name])
    print("ok  " if ok else "FAIL", name, f"{value:.6g}", "formula", f"{wanted:.6g}", flush=True)


def far(data):
    return np.linalg.norm(data["move"], axis=1).max()


def bar(length=60., side=10.):
    return Part.makeBox(length, side, side)


def at_x(shape, x):
    return faces(shape, lambda c, f: abs(c.x - x) < 1e-6)


# --- supports ---------------------------------------------------------------------------

def test_slide():
    """Held only at right angles to three faces, turned askew: pure tension everywhere."""
    shape = bar()
    low = [faces(shape, lambda c, f, k=k: abs(c[k]) < 1e-6) for k in range(3)]
    end = at_x(shape, 60)
    turn = App.Rotation(V(1, 2, 3), 40)
    shape.Placement = App.Placement(V(5, 6, 7), turn)
    way = turn.multVec(V(20000, 0, 0))
    data = solve(shape, 5, supports=[{"type": "slide", "faces": sum(low, [])}],
                 loads=[{"type": "force", "faces": end, "vector": list(way)}])
    near("sliding supports, askew: highest stress", data["mises"].max(), 200, .002)
    near("sliding supports, askew: lowest stress", data["mises"].min(), 200, .002)
    near("sliding supports: reaction", np.linalg.norm(data["reactions"][:, :3].sum(axis=0)), 20000, .001)


def test_shift():
    shape = bar()
    data = solve(shape, 5, supports=[
        {"type": "slide", "faces": sum((faces(shape, lambda c, f, k=k: abs(c[k]) < 1e-6)
                                        for k in range(3)), [])},
        {"type": "shift", "faces": at_x(shape, 60), "move": [.06, None, None]}])
    near("given movement: stress", data["mises"].max(), E * .001, .002)
    near("given movement: reaction", abs(data["reactions"][1][0]), E * .1, .002)


def test_elastic():
    shape = bar()
    data = solve(shape, 5, supports=[
        {"type": "elastic", "faces": at_x(shape, 0), "normal": 1000., "along": 400.}],
        loads=[{"type": "force", "faces": at_x(shape, 60), "vector": [10000, 0, 0]}])
    near("elastic support, pulled", data["move"][:, 0].max(), .1 + 10000 * 60 / E / 100, .01)
    data = solve(shape, 5, supports=[
        {"type": "elastic", "faces": at_x(shape, 0), "normal": 1000., "along": 400.}],
        loads=[{"type": "force", "faces": at_x(shape, 0), "vector": [0, 10000, 0]}])
    middle = data["move"][:, 1][np.abs(data["points"][:, 0]) < 1e-6].mean()
    near("elastic support, pushed aside", middle, .25, .02)


def test_round():
    """A shaft in two bearings: a beam on two supports."""
    shape = Part.makeCylinder(5, 10).fuse([Part.makeCylinder(5, 180, V(0, 0, 10)),
                                           Part.makeCylinder(5, 10, V(0, 0, 190))])
    ring = [f for f in range(1, len(shape.Faces) + 1)
            if shape.Faces[f - 1].Surface.TypeId == "Part::GeomCylinder"]
    low = [f for f in ring if shape.Faces[f - 1].CenterOfMass.z < 11]
    high = [f for f in ring if shape.Faces[f - 1].CenterOfMass.z > 189]
    top = faces(shape, lambda c, f: abs(c.z - 200) < 1e-6)
    data = solve(shape, 4, supports=[
        {"type": "round", "faces": low, "point": [0, 0, 0], "axis": [0, 0, 1], "radial": True,
         "axial": True, "turn": True},
        {"type": "round", "faces": high, "point": [0, 0, 0], "axis": [0, 0, 1], "radial": True}],
        loads=[{"type": "remote", "faces": top, "moment": [0, 0, 20000]}])
    twist = 20000 * 190 / (E / 2.6 * math.pi * 5 ** 4 / 2)
    at = np.abs(data["points"][:, 2] - 200) < 1e-6
    arm = data["points"][at][:, :2]
    turned = (arm[:, 0] * data["move"][at][:, 1] - arm[:, 1] * data["move"][at][:, 0]).sum() / (
        arm ** 2).sum()
    near("bearings let a shaft turn: twist", turned, twist, .01)
    near("bearings: stress from the torque", np.median(data["mises"][np.abs(np.hypot(
        *data["points"][:, :2].T) - 5) < 1e-3]), math.sqrt(3) * 20000 * 5 / (
            math.pi * 5 ** 4 / 2), .02)


# --- loads ------------------------------------------------------------------------------

def test_body():
    shape = bar(100)
    data = solve(shape, 5, fixed=at_x(shape, 0),
                 loads=[{"type": "gravity", "vector": [0, 0, -9810.]}])
    near("weight bends a beam", far(data), RHO * 9810 * 100 * 100 ** 4 / (8 * E * 10 ** 4 / 12),
         .03)
    near("weight: reaction", data["reactions"][0][2], RHO * 9810 * 1e4, .001)
    ring = Part.makeCylinder(52, 4).cut(Part.makeCylinder(48, 4))
    flat = faces(ring, lambda c, f: abs(c.z) < 1e-6)
    data = solve(ring, 3, supports=[{"type": "slide", "faces": flat},
                                    {"type": "elastic", "faces": flat, "normal": 0., "along": 1e-4}],
                 loads=[{"type": "spin", "point": [0, 0, 0], "axis": [0, 0, 1], "omega": 1000.}])
    near("a turning ring: stress", data["mises"].max(),
         RHO * 1000 ** 2 / 4 * (3.3 * 52 ** 2 + .7 * 48 ** 2), .02)


def test_remote():
    shape = bar(100)
    end = at_x(shape, 100)
    data = solve(shape, 5, fixed=at_x(shape, 0), loads=[
        {"type": "remote", "faces": end, "vector": [0, 0, -100], "point": [150, 5, 5]}])
    stiff = E * 10 ** 4 / 12
    bend = 100 * 100 ** 3 / 3 / stiff + 100 * 50 * 100 ** 2 / 2 / stiff
    near("force from a distance", -data["move"][:, 2].min(), bend, .02)
    near("force from a distance: reaction", data["reactions"][0][2], 100, .001)
    near("force from a distance: moment", data["reactions"][0][4], -15000, .001)
    hole = Part.makeBox(40, 40, 10).cut(Part.makeCylinder(8, 10, V(20, 20, 0)))
    bore = faces(hole, lambda c, f: f.Surface.TypeId == "Part::GeomCylinder")
    data = solve(hole, 4, fixed=at_x(hole, 0),
                 loads=[{"type": "bearing", "faces": bore, "vector": [3000, 0, 0]}])
    near("bearing load: reaction", -data["reactions"][0][0], 3000, .001)
    near("bearing load: no force to the side", data["reactions"][0][1], 0, 30)


# --- studies ----------------------------------------------------------------------------

def test_buckling():
    shape = Part.makeBox(200, 10, 4)
    data = solve(shape, 4, study="buckling", modes=3, fixed=at_x(shape, 0),
                 loads=[{"type": "force", "faces": at_x(shape, 200), "vector": [-100, 0, 0]}])
    near("buckling of a column", data["factors"][0],
         math.pi ** 2 * E * 10 * 4 ** 3 / 12 / 400 ** 2 / 100, .02)
    near("second buckling shape", data["factors"][1] / data["factors"][0], 2.5 ** 2, .05)


def test_refine():
    """A plate with a hole: the peak from books, with a mesh that refines itself."""
    plate = Part.makeBox(100, 50, 2, V(-50, -25, 0)).cut(Part.makeCylinder(5, 2))
    data = solve(plate, 8, fixed=at_x(plate, -50), refine={"rounds": 5, "most": 60000},
                 mesh={"round": 6},
                 loads=[{"type": "force", "faces": at_x(plate, 50), "vector": [10000, 0, 0]}])
    net = 10000 / (40 * 2)
    hole = np.hypot(*data["points"][:, :2].T) < 5.2
    near("refined mesh: peak at a hole", data["mises"][hole].max(), 2.51 * net, .05)
    steps = data["history"]
    near("refined mesh: several rounds", len(steps), 4, .4)
    near("refined mesh: error gets smaller", steps[-1][3], 0, steps[0][3] * .6)
    print("     ", [[round(float(x), 4) for x in s] for s in steps])


def test_heat():
    shape = bar()
    data = solve(shape, 5, study="heat", start=20., temperatures=[], heat=[
        {"faces": at_x(shape, 0), "value": 5.}], convection=[], radiation=[
        {"faces": at_x(shape, 60), "emissivity": .8, "ambient": 20.}])
    hot = ((5 / 1e-4 / .8 / 5.670374e-8 + 293.15 ** 4) ** .25) - 273.15
    near("radiation: temperature of the end", data["temperature"].min(), hot, .01)
    near("radiation: temperature of the start", data["temperature"].max(), hot + 60, .01)
    rod = Part.makeCylinder(5, 200)
    area = np.pi * 25e-6
    hot = ((20 / area / .9 / 5.670374e-8 + 293.15 ** 4) ** .25) - 273.15
    glow = {"study": "heat", "start": 20., "temperatures": [], "convection": [], "radiation": [
        {"faces": [2], "emissivity": .9, "ambient": 20.}], "heat": [{"faces": [1], "value": 20.}]}
    data = solve(rod, 5, **glow)
    near("radiation: glowing rod", data["temperature"].min(), hot, .01)
    near("radiation: its other end", data["temperature"].max(), hot + 20 * .2 / 2 / 50 / area, .01)
    data = solve(rod, 5, fixed=[3], **glow)  # its end grows by 1.5 % in each direction
    near("radiation: the rod is held", data["temperature"].min(), hot, .02)
    data = solve(rod, 5, duration=40000., **glow)
    near("radiation: the same over time", data["temperature"].min(), hot, .02)
    data = solve(shape, 5, study="heat", start=20., heat=[], convection=[], temperatures=[
        {"faces": at_x(shape, 0), "value": 20.}], sources=[{"solids": [0], "value": 10.}])
    near("heat made inside", data["temperature"].max(), 20 + 10 * .06 / (2 * 50 * 1e-4), .01)


def test_net():
    data = solve(Part.makeBox(30, 20, 10), 5, study="net")
    near("mesh: elements counted", data["quality_counts"].sum(), data["cells"], .001)
    near("mesh: mean quality", data["quality"][1], .85, .15)
    near("mesh: edges", data["edges"].max() + 1, len(data["points"]), .8)


# --- contact ----------------------------------------------------------------------------

def beams(gap=0., length=100.):
    """Two beams on each other, held at one end and pressed down at the other."""
    one, two = Part.makeBox(length, 10, 5), Part.makeBox(length, 10, 5, V(0, 0, 5 + gap))
    shape = Part.makeCompound(one.generalFuse([two], 1e-5)[0].Solids) if not gap else (
        Part.makeCompound([one, two]))
    return shape


ALONE = 100 * 100 ** 3 / (3 * E * 10 * 5 ** 3 / 12)


def _beams(rule, gap=0., **more):
    shape = beams(gap)
    top = faces(shape, lambda c, f: abs(c.x - 100) < 1e-6 and c.z > 5)
    place = {"gaps": [{"solids": [0, 1], "width": gap, "rule": rule}]} if gap else {
        "pairs": [[0, 1, rule]]}
    step = "static" if rule["kind"] in ("bonded", "slide", "free") else "gradual"
    data = solve(shape, 4, study=step, fixed=at_x(shape, 0), **place, **more,
                 loads=[{"type": "force", "faces": top, "vector": [0, 0, -100]}])
    return far(data), data


def test_kinds():
    near("bonded beams", _beams({"kind": "bonded"})[0], ALONE / 8)
    near("sliding beams that stay together", _beams({"kind": "slide"})[0], ALONE / 2)
    near("beams that ignore each other", _beams({"kind": "free"})[0], ALONE)


def test_touch():
    near("beams without friction", _beams({"kind": "smooth"})[0], ALONE / 2)


def test_rough():
    """A block that is pressed on and pushed aside harder than friction could hold."""
    low, high = Part.makeBox(30, 30, 10), Part.makeBox(20, 20, 10, V(5, 5, 10))
    shape = Part.makeCompound(low.generalFuse([high], 1e-5)[0].Solids)
    top = faces(shape, lambda c, f: abs(c.z - 20) < 1e-6)
    job = {"study": "gradual", "fixed": faces(shape, lambda c, f: abs(c.z) < 1e-6), "loads": [
        {"type": "force", "faces": top, "vector": [300, 0, -1000]}]}
    data = solve(shape, 4, pairs=[[0, 1, {"kind": "rough"}]], **job)
    near("rough: holds against a push", data["reactions"][0][0], -300, .01)
    data = solve(shape, 4, pairs=[[0, 1, {"kind": "friction", "friction": .5}]], **job)
    near("friction: holds below its limit", data["reactions"][0][0], -300, .01)
    try:
        solve(shape, 4, pairs=[[0, 1, {"kind": "friction", "friction": .15}]], **job)
        said = ""
    except RuntimeError as error:
        said = str(error)
    fails.extend([] if "ERROR slides 1" in said else ["slides"])
    print("ok  " if "ERROR slides 1" in said else "FAIL", "friction: slides above its limit")


def test_gaps():
    near("bonded over a gap", _beams({"kind": "bonded"}, .05)[0], ALONE / 8)
    near("sliding over a gap", _beams({"kind": "slide"}, .05)[0], ALONE / 2)
    near("contact closes a gap", _beams({"kind": "smooth"}, .05)[0], ALONE / 2 + .025, .05)


def test_press_fit():
    """A ring pressed over another one: the pressure from Lame's formula."""
    inner = Part.makeCylinder(20, 5).cut(Part.makeCylinder(10, 5))
    outer = Part.makeCylinder(40, 5).cut(Part.makeCylinder(20, 5))
    cut = Part.makeBox(50, 50, 5)
    parts = [inner.common(cut), outer.common(cut)]
    shape = Part.makeCompound(parts[0].generalFuse([parts[1]], 1e-5)[0].Solids)
    flat = [faces(shape, lambda c, f, k=k: abs(c[k]) < 1e-6) for k in range(3)]
    data = solve(shape, 2.5, study="gradual", pairs=[[0, 1, {"kind": "friction", "friction": 0,
                                                            "overlap": .02}]],
                 supports=[{"type": "slide", "faces": sum(flat, [])}])
    b2, a2, c2 = 400, 100, 1600
    press = .02 / (20 / E * ((c2 + b2) / (c2 - b2) + NU + (b2 + a2) / (b2 - a2) - NU))
    at = np.abs(np.hypot(*data["points"][:, :2].T) - 20) < .05
    at &= data["contact"] > 0
    near("press fit: pressure", np.median(data["contact"][at]), press, .06)
    bore = np.abs(np.hypot(*data["points"][:, :2].T) - 10) < .02
    near("press fit: stress in the bore", np.median(data["mises"][bore]),
         2 * press * b2 / (b2 - a2), .04)


def test_says_why():
    shape = bar()
    for name, job, word in (
            ("free to turn", {"supports": [{"type": "slide", "faces": at_x(shape, 0)}]},
             "ERROR moves"),
            ("no support", {}, "ERROR fixed")):
        try:
            solve(shape, 5, **job, loads=[{"type": "force", "faces": at_x(shape, 60),
                                           "vector": [1, 0, 0]}])
            found = ""
        except RuntimeError as error:
            found = str(error)
        fails.extend([] if word in found else [name])
        print("ok  " if word in found else "FAIL", "says why:", name, found.strip()[-60:])


def main():
    wanted = sys.argv[1:]
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_")
             and (not wanted or n[5:] in wanted)]

    def one(test):
        try:
            test[1]()
        except Exception as error:  # noqa: BLE001
            fails.append(test[0])
            print("FAIL", test[0], type(error).__name__, error, flush=True)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, tests))
    print("ALL PASSED" if not fails else f"FAILED {len(fails)}: {fails}")
    return bool(fails)


if __name__ == "__main__":
    sys.exit(main())
