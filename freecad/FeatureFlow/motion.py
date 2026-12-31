# SPDX-License-Identifier: LGPL-2.1-or-later
"""How an assembly moves by itself: motors, springs, forces and weight act on its parts.

Reads FreeCAD's joints, which the mates are too, and writes them as conditions for
solver/multibody.py. The parts are rigid. Units there are mm, N, t and s.
"""
import json
import math
import os

import FreeCAD as App

from . import mates, simulation
from .catalog import N, tr
from .simulation import BOUNCE, COLLIDE, DRIVES, FRICTION, GRAVITY, SPAN

V = App.Vector
WAYS = {"": N("No gravity"), "-z": "−Z", "z": "+Z", "-y": "−Y", "y": "+Y", "-x": "−X", "x": "+X"}
# kind: (name, usual value and unit at a turning joint, the same at a sliding one)
KINDS = {
    "speed": (N("Motor"), 60., N("rpm"), 100., "mm/s"),
    "force": (N("Motor"), 1., "N·m", 100., "N"),
    "spring": (N("Spring"), 1., "N·m/rad", 1., "N/mm"),
    "damper": (N("Damper"), .1, "N·m·s/rad", .1, "N·s/mm"),
}
_TURNS, _SLIDES = ("Revolute", "Cylindrical"), ("Slider", "Cylindrical")
_LINES, _POINTS = ("line", "cylinder"), ("point", "sphere")


class Unknown(Exception):
    """A joint that cannot be calculated."""


# --- the assembly -------------------------------------------------------------------------

def grounded(assembly):
    """Names of the parts that stay where they are."""
    found = [getattr(j, "ObjectToGround", None) for j in mates._joint_list(assembly)]
    return {o.Name for o in found if o is not None}


def joints(assembly):
    return [j for j in mates._real_joints(assembly) if not getattr(j, "Suppressed", False)]


def drivable(assembly):
    """Joints that can turn or slide, those at a fixed part first."""
    held = grounded(assembly)
    found = [j for j in joints(assembly) if j.JointType in _TURNS + _SLIDES]
    return sorted(found, key=lambda j: not {j.Reference1[0].Name, j.Reference2[0].Name} & held)


def turns(joint):
    """Whether a motor turns the joint; else it slides."""
    return joint.JointType in _TURNS


def unit(kind, joint):
    return tr(KINDS[kind][2]) if joint is None or turns(joint) else KINDS[kind][4]


# --- motors, springs and dampers ------------------------------------------------------------

def drives(target):
    return [json.loads(text) for text in simulation.option(target, DRIVES)]


def set_drives(target, found):
    simulation.set_option(target, DRIVES, [json.dumps(d, sort_keys=True) for d in found])


def add_drive(target, kind, joint=None):
    """On the joint, else on the first one that has none of this kind yet."""
    now = drives(target)
    if joint is None:
        free = drivable(simulation.part(target))
        alike = ("speed", "force") if kind in ("speed", "force") else (kind,)
        used = {d["joint"] for d in now if d["kind"] in alike}
        joint = next((j for j in free if j.Name not in used), free[0] if free else None)
    if joint is None:
        return False
    set_drives(target, now + [{"kind": kind, "joint": joint.Name,
                               "value": KINDS[kind][1 if turns(joint) else 3]}])
    return True


def change_drive(target, number, **values):
    found = drives(target)
    old = dict(found[number])
    found[number].update(values)
    joint = target.Document.getObject(found[number]["joint"])
    before = target.Document.getObject(old["joint"])
    if "value" not in values and (old["kind"] != found[number]["kind"] or (
            joint and before and turns(joint) != turns(before))):
        found[number]["value"] = KINDS[found[number]["kind"]][1 if turns(joint) else 3]
    set_drives(target, found)


def remove_drive(target, number):
    set_drives(target, [d for i, d in enumerate(drives(target)) if i != number])


# --- before the calculation -----------------------------------------------------------------

def missing(target):
    owner = simulation.part(target)
    if not simulation.is_assembly(owner):
        return [tr("Only an assembly can move.")]
    names = {o.Name: o for o, _s in simulation.members(target)}
    if not names:
        return [tr("The assembly has no parts to be seen.")]
    out, found = [], joints(owner)
    if not grounded(owner) & set(names):
        out.append(tr("Fix one part of the assembly: Assembly tab, Fix / Float."))
    if not found and not simulation.option(target, COLLIDE):
        out.append(tr("The parts have no mates yet."))
    for joint in found:
        for ref in (joint.Reference1, joint.Reference2):
            if ref[0].Name not in names:
                out.append(tr("“{}” is hidden, but a mate needs it.").format(ref[0].Label))
    can = {j.Name for j in drivable(owner)}
    for drive in drives(target):
        if drive["joint"] not in can:
            out.append(tr("A motor, spring or damper has lost its mate. Choose another one."))
    if not simulation.option(target, GRAVITY) and not drives(target) and not (
            simulation.active(target, "force")):
        out.append(tr("Add a motor, a force or gravity."))
    if not out:
        try:
            describe(target)
        except Unknown as error:
            out.append(str(error))
    return out


def loners(target):
    """Labels of parts without any mate, which fall or stay where they are."""
    owner = simulation.part(target)
    held = grounded(owner) | {r[0].Name for j in joints(owner)
                              for r in (j.Reference1, j.Reference2)}
    return [o.Label for o, _s in simulation.members(target) if o.Name not in held]


def signature(target):
    """What only a motion depends on."""
    owner = simulation.part(target)
    parts = [sorted(grounded(owner)), simulation.option(target, GRAVITY),
             simulation.option(target, SPAN), drives(target)]
    if simulation.option(target, COLLIDE):
        parts += ["collide", simulation.option(target, FRICTION),
                  simulation.option(target, BOUNCE)]
    for joint in joints(owner):
        parts += [joint.Name, joint.JointType, [
            (r[0].Name, list(r[1])) for r in (joint.Reference1, joint.Reference2)],
            [round(x, 4) for p in (joint.Placement1, joint.Placement2) for x in p.toMatrix().A],
            [(n, str(getattr(joint, n, ""))) for n in (
                "Distance", "Distance2", "EnableLengthMin", "EnableLengthMax", "EnableAngleMin",
                "EnableAngleMax", "LengthMin", "LengthMax", "AngleMin", "AngleMax")]]
    return parts


# --- joints as conditions -------------------------------------------------------------------

def _number(value):
    return float(getattr(value, "Value", value))


def _across(axis):
    """Two directions at right angles to the axis."""
    other = V(1, 0, 0) if abs(axis.x) < .8 else V(0, 1, 0)
    one = axis.cross(other).normalize()
    return one, axis.cross(one).normalize()


class _Maker:
    """Collects the conditions of one joint after the other."""

    def __init__(self, target):
        self.utils = mates._modules()[1]
        self.owner = simulation.part(target)
        self.back = self.owner.getGlobalPlacement().inverse()
        self.number = {o.Name: i for i, (o, _s) in enumerate(simulation.members(target))}
        self.rows, self.axes = [], []

    def frame(self, placement, ref):
        return self.back * self.utils.getJcsGlobalPlc(placement, ref)

    def row(self, kind, p=V(), q=V(), n=V(), m=V(), swap=False, **more):
        i, j = (self.j, self.i) if swap else (self.i, self.j)
        self.rows.append(dict(more, kind=kind, i=i, j=j, joint=self.joint, p=tuple(p), q=tuple(q),
                              n=tuple(n), m=tuple(m)))

    def meet(self, p, q, ways, swap=False):
        """The points stay together, or as far apart as now, in these directions."""
        for way in ways:
            self.row("along", p, q, way, swap=swap)

    def parallel(self, axis, swap=False):
        for way in _across(axis):
            self.row("dot", n=axis, m=way, swap=swap)

    def axis(self, p, q, n, turn, place, low, high):
        self.axes.append({"kind": "drive", "i": self.i, "j": self.j, "joint": self.joint,
                          "p": tuple(p), "q": tuple(q), "n": tuple(n), "first": 0. if turn else 1.,
                          "second": 1. if turn else 0., "place": place,
                          **({"low": low} if low is not None else {}),
                          **({"high": high} if high is not None else {})})

    def add(self, number, joint):
        self.joint = number
        self.i = self.number[joint.Reference1[0].Name]
        self.j = self.number[joint.Reference2[0].Name]
        one = self.frame(joint.Placement1, joint.Reference1)
        two = self.frame(joint.Placement2, joint.Reference2)
        p, q = one.Base, two.Base
        n = one.Rotation.multVec(V(0, 0, 1)).normalize()
        m = two.Rotation.multVec(V(0, 0, 1)).normalize()
        kind = joint.JointType
        if kind in ("Fixed", "Slider", "Revolute", "Cylindrical", "Ball"):
            every = (*_across(n), n)
            self.meet(p, q, every[:2] if kind in ("Slider", "Cylindrical") else every)
            if kind != "Ball":
                self.parallel(n)
            if kind in ("Fixed", "Slider"):
                self.row("dot", n=every[0], m=every[1])
            self.travel(joint, one, two, n, m)
        elif kind == "Distance":
            self.distance(joint, p, q, n, m)
        elif kind == "Parallel":
            self.parallel(n)
        elif kind == "Perpendicular" or kind == "Angle" and n.cross(m).Length > .01:
            self.row("dot", n=n, m=m)
        elif kind == "Angle":
            self.parallel(n)
        elif kind in ("Gears", "Belt"):
            self.row("gear", n=n, m=m, first=_number(joint.Distance),
                     second=_number(joint.Distance2) * (1 if kind == "Gears" else -1))
        elif kind == "Screw":
            self.row("drive", p, q, n, first=1., second=-_number(joint.Distance) / 2 / math.pi)
        elif kind == "RackPinion":
            self.rack(joint, p, q, n, m)
        else:
            raise Unknown(tr("“{}” cannot be calculated as a movement.").format(joint.Label))

    def travel(self, joint, one, two, n, m):
        """What can turn or slide in the joint, and its end stops."""
        kind, seen = joint.JointType, one.inverse() * two

        def stop(name, factor=1.):
            return _number(getattr(joint, name)) * factor if getattr(
                joint, "Enable" + name, False) else None

        if kind in _TURNS:
            x = seen.Rotation.multVec(V(1, 0, 0))
            self.axis(one.Base, two.Base, n, True, math.atan2(x.y, x.x),
                      stop("AngleMin", math.pi / 180), stop("AngleMax", math.pi / 180))
        if kind in _SLIDES:
            self.axis(one.Base, two.Base, n, False, seen.Base.z, stop("LengthMin"),
                      stop("LengthMax"))

    def distance(self, joint, p, q, n, m):
        kinds = [mates._kind(self.utils, r) for r in (joint.Reference1, joint.Reference2)]
        swap = kinds[1] == "plane" and kinds[0] != "plane" or (
            kinds[1] in _LINES and kinds[0] in _POINTS)
        if swap:
            kinds, p, q, n, m = kinds[::-1], q, p, m, n
        first, second = kinds
        gap = q - p
        if first == "plane" and second in ("plane",) + _LINES + _POINTS:
            self.row("along", p, q, n, swap=swap)
            if second == "plane":
                self.parallel(n, swap)
            elif second in _LINES:
                self.row("dot", n=n, m=m, swap=swap)
        elif first in _LINES and second in _LINES + _POINTS:
            if second in _LINES:
                self.parallel(n, swap)
            if (gap - n * gap.dot(n)).Length > 1e-4:
                self.row("apart", p, q, n, swap=swap)
            else:
                self.meet(p, q, _across(n), swap)
        elif first in _POINTS and second in _POINTS:
            if gap.Length > 1e-4:
                self.row("apart", p, q)
            else:
                self.meet(p, q, (V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)))
        else:
            raise Unknown(tr("“{}” cannot be calculated as a movement.").format(joint.Label))

    def rack(self, joint, p, q, n, m):
        """The part with the slider is the rack; the other one rolls on it."""
        for swap, own in ((False, joint.Reference1[0]), (True, joint.Reference2[0])):
            for other in joints(self.owner):
                if other.JointType == "Slider" and own in (
                        other.Reference1[0], other.Reference2[0]):
                    way = self.frame(other.Placement1, other.Reference1).Rotation.multVec(
                        V(0, 0, 1)).normalize()
                    rack, wheel, axis = (q, p, n) if swap else (p, q, m)
                    side = way.dot(axis.cross(rack - wheel))
                    self.row("rack", n=way, m=axis, swap=swap,
                             first=_number(joint.Distance) * (-1 if side < 0 else 1))
                    return
        raise Unknown(tr("“{}” cannot be calculated as a movement.").format(joint.Label))


def describe(target):
    """(joints, conditions, axes) of the assembly as it stands."""
    maker, found = _Maker(target), joints(simulation.part(target))
    for number, joint in enumerate(found):
        maker.add(number, joint)
    return found, maker.rows, maker.axes


# --- the job for the solver -----------------------------------------------------------------

def job(target, folder):
    import numpy as np

    owner = simulation.part(target)
    held, items = grounded(owner), simulation.members(target)
    found, rows, axes = describe(target)
    numbers = {o.Name: i for i, (o, _s) in enumerate(items)}
    collide = simulation.option(target, COLLIDE)
    bodies, meshes = [], {"": ([], [], []), "hit_": ([], [], [])}
    for i, (item, shape) in enumerate(items):
        density = simulation.material(target, item)["density"] * 1e-12
        mass = sum(s.Volume for s in shape.Solids)
        center = sum((s.CenterOfMass * s.Volume for s in shape.Solids), V()) / mass
        inertia = np.zeros((3, 3))
        for one in shape.Solids:
            m = one.MatrixOfInertia
            off = np.array(one.CenterOfMass - center)
            inertia += np.array(m.A).reshape(4, 4)[:3, :3] + one.Volume * (
                off @ off * np.eye(3) - np.outer(off, off))
        bodies.append({"center": tuple(center), "mass": mass * density, "fixed": item.Name in held,
                       "inertia": (inertia * density).tolist()})
        for use, share in (("", 500), ("hit_", 3000)) if collide else (("", 500),):
            points, triangles, solid = meshes[use]
            own, corners = shape.copy().tessellate(
                max(shape.BoundBox.DiagonalLength / share, .01))
            triangles += [[k + len(points) for k in t] for t in corners]
            points += [tuple(x) for x in own]
            solid += [i] * len(own)
    np.savez(os.path.join(folder, "bodies.npz"), **{
        use + name: np.array(values, kind) for use, mesh in meshes.items() if mesh[0]
        for name, values, kind in zip(("points", "triangles", "solid"), mesh, (float, int, int))})

    span, fastest = simulation.option(target, SPAN), 0.
    names = [j.Name for j in found]
    signs = [-1. if j.Reference2[0].Name in held else 1. for j in found]
    motors = []
    for drive in drives(target):
        number = names.index(drive["joint"])
        turn, sign = turns(found[number]), signs[number]
        axis = next(a for a in axes if a["joint"] == number and bool(a["second"]) == turn)
        value = drive["value"]
        if drive["kind"] == "speed":
            goal = value * sign * (math.pi / 30 if turn else 1)
            motors.append({"row": len(rows), "joint": number, "turn": turn})
            rows.append({k: axis[k] for k in ("kind", "i", "j", "joint", "p", "q", "n", "first",
                                              "second")} | {"goal": goal, "motor": True})
            fastest = max(fastest, abs(goal) / (2 * math.pi) if turn else 0)
        else:
            name = {"force": "push"}.get(drive["kind"], drive["kind"])
            axis[name] = axis.get(name, 0) + value * (1000 if turn else 1) * (
                sign if name == "push" else 1)
            if name == "spring":  # it is relaxed where the assembly stands now
                axis["relaxed"] = axis["place"]
    way = simulation.option(target, GRAVITY)
    gravity = [0., 0., 0.]
    if way:
        gravity["xyz".index(way[-1])] = -9810. if way[0] == "-" else 9810.
    forces = []
    for obj, _kind in simulation.active(target, "force"):
        push = simulation.direction(target, obj) * simulation.value(obj)
        faces = [(n.split(".")[0], simulation.get_face(target, n)) for n in simulation.faces(obj)]
        area = sum(f.Area for _n, f in faces)
        for name, face in faces:
            forces.append({"body": numbers[name], "point": tuple(face.CenterOfMass),
                           "vector": tuple(push * (face.Area / area))})
    steps = int(min(max(200, 60 * span, 36 * fastest * span), 1500))
    out = {"study": "motion", "bodies": bodies, "rows": rows, "axes": axes, "joints": len(found),
           "gravity": gravity, "forces": forces, "duration": span, "steps": steps,
           "collide": collide, "friction": simulation.option(target, FRICTION),
           "bounce": simulation.option(target, BOUNCE), "members": [o.Name for o, _s in items],
           "names": names, "signs": signs, "motors": motors}
    with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as file:
        json.dump(out, file)
    return [o.Name for o, _s in items]


# --- what the panel shows ---------------------------------------------------------------------

def touches(data):
    """(number, names of the two parts) for each pair of parts that meets.

    The numbers follow those of the joints, so that curve() takes both.
    """
    if "contact" not in data:
        return []
    return [(len(data["names"]) + k, [str(data["members"][i]) for i in pair])
            for k, pair in enumerate(data["pairs"]) if data["contact"][:, k].any()]


def curve(data, field, joint):
    """(values over time, unit) for a joint, given by its number; None if there is none."""
    if field == "speed":
        return data["history_speed"] / 1000, "m/s"
    joints_ = len(data["names"])
    if joint >= joints_:  # two parts that collide
        if field != "force" or joint not in [number for number, _pair in touches(data)]:
            return None
        return data["contact"][:, joint - joints_], "N"
    if field == "force":
        return data["force"][:, joint], "N"
    if field == "motor":
        for row, own, turn in data["motors"]:
            if own == joint:
                value = data["held"][:, row] * data["signs"][joint]
                return (value / 1000, "N·m") if turn else (value, "N")
        return None
    for number, (own, turn) in enumerate(data["axis_joints"]):
        if own == joint:
            value = data["axes"][:, number] * data["signs"][joint]
            return (value * 180 / math.pi, "°") if turn else (value, "mm")
    return None


def power(data, joint):
    """Highest and mean power in watts, forwards or braking, of the motor at this joint."""
    for row, own, _turn in data["motors"]:
        if own == joint:
            value = data["held"][:, row] * data["goals"][row] / 1000
            most, mean = float(abs(value).max()), float(value.mean())
            return most, mean if abs(mean) > .005 * most else 0.
    return 0., 0.
