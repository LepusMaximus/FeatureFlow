# SPDX-License-Identifier: LGPL-2.1-or-later
"""Robots: an arm made here or an assembly whose mates follow one another, and its program.

Everything is kept in the document, at the robot itself: its axes, where it stands and the
steps of its program. In there, and in all numbers shown, angles are in degrees.
"""
import json
import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore

from . import mates, robotshapes, simulation, workflow
from .catalog import N, tr
from .solver import kinematics

V = App.Vector
DATA, JOINTS, PROGRAM = "FeatureFlowRobot", "FeatureFlowJoints", "FeatureFlowProgram"
KINDS = {"ptp": N("Point"), "lin": N("Line"), "circ": N("Arc"), "wait": N("Wait"),
         "photo": N("Photo"),
         "open": N("Open Gripper"), "close": N("Close Gripper")}
MOVES = ("ptp", "lin", "circ")
FRAMES = {"robot": N("Robot"), "world": N("World"), "tool": N("Tool")}
NEAR = 15.  # mm between the tool and a part that the gripper takes
_TURNS, _SLIDES = ("Revolute",), ("Slider",)


class Unfit(Exception):
    """An assembly that cannot be a robot; the text says why."""


# --- numbers --------------------------------------------------------------------------------

def _six(placement):
    """[x, y, z, A, B, C]: A turns about Z, then B about the new Y, then C about the new X."""
    return [*placement.Base, *placement.Rotation.toEuler()]


def _placement(six):
    return App.Placement(V(*six[:3]), App.Rotation(*six[3:]))


def _matrix(placement):
    import numpy as np

    return np.array(placement.toMatrix().A).reshape(4, 4)


def _from_matrix(found):
    return App.Placement(App.Matrix(*(float(x) for x in found.ravel())))


# --- the robot in the document ----------------------------------------------------------------

def robots(doc=None):
    doc = doc or App.ActiveDocument
    return [o for o in (doc.Objects if doc else ()) if DATA in o.PropertiesList]


def data(owner):
    return json.loads(getattr(owner, DATA))


def _store(owner, found):
    for kind, name in (("String", DATA), ("FloatList", JOINTS), ("StringList", PROGRAM)):
        if name not in owner.PropertiesList:
            owner.addProperty("App::Property" + kind, name, "FeatureFlow")
            owner.setEditorMode(name, 2)
    setattr(owner, DATA, json.dumps(found, sort_keys=True))


def undoable(owner, title, action):
    return simulation._undoable(owner.Document, title, action)


_chains = {}


def chain(owner):
    """The arm for the calculation; the tool is the tip of the gripper."""
    text = getattr(owner, DATA)
    if text not in _chains:
        found = json.loads(text)
        axes = [dict(a, **{k: math.radians(a[k]) for k in ("low", "high", "speed")})
                if a["turn"] else a for a in found["axes"]]
        tool = _placement(found["flange"]).multiply(_placement(found["tool"]))
        if len(_chains) > 20:
            _chains.clear()
        _chains[text] = kinematics.Chain(axes, _matrix(tool))
    return _chains[text]


def inner(owner, shown):
    """Shown numbers as the calculation takes them."""
    import numpy as np

    return np.where(chain(owner).turn, np.radians(shown), shown)


def shown(owner, q):
    import numpy as np

    return [float(x) for x in np.where(chain(owner).turn, np.degrees(q), q)]


def joints(owner):
    return [float(x) for x in getattr(owner, JOINTS)]


def tip(owner, found=None):
    """The tool, seen from the robot's foot."""
    return _from_matrix(chain(owner).tip(inner(owner, joints(owner) if found is None else found)))


def put(owner, found):
    """Moves the robot in the model. found: the axes in degrees and mm."""
    setattr(owner, JOINTS, [float(x) for x in found])
    info = data(owner)
    for link, names in zip(chain(owner).links(inner(owner, found)), info["links"]):
        move = _from_matrix(link)
        for name in names:
            obj = owner.Document.getObject(name)
            if obj is not None:
                obj.Placement = move.multiply(_placement(info["zero"][name]))
                obj.purgeTouched()
    owner.purgeTouched()


def in_place(owner):
    """Whether all parts of the robot are still there."""
    return all(owner.Document.getObject(n) for names in data(owner)["links"] for n in names)


# --- robots made here -------------------------------------------------------------------------

def _dress(obj, bodies):
    import Part

    obj.Shape = Part.Compound([shape for shape, _color in bodies])
    colors = [color for shape, color in bodies for _face in shape.Faces]
    obj.ViewObject.LineWidth = 1
    try:
        obj.ViewObject.DiffuseColor = colors
    except Exception:  # one color for all has to do
        obj.ViewObject.ShapeColor = bodies[0][1]


def create(kind, sizes=None, doc=None):
    """A robot of one of the kinds in robotshapes, at the origin."""
    doc = doc or App.ActiveDocument or App.newDocument()
    alone = not doc.Objects
    sizes = dict(robotshapes.usual(kind), **(sizes or {}))

    def make():
        owner = doc.addObject("App::Part", "Robot")
        owner.Label = tr("Robot") + " " + tr(robotshapes.NAMES[kind])
        axes, flange, length, home, bodies = robotshapes.make(kind, sizes)
        names = []
        for number, found in enumerate(bodies):
            link = doc.addObject("Part::Feature", "RobotLink")
            link.Label = tr("Axis {}").format(number) if number else tr("Foot")
            owner.addObject(link)
            _dress(link, found)
            names.append([link.Name])
        for number, axis in enumerate(axes, 1):
            axis["name"] = f"A{number}"
        _store(owner, {"kind": kind, "sizes": sizes, "axes": axes, "flange": _six(flange),
                       "tool": [0., 0., length, 0., 0., 0.], "home": home, "links": names,
                       "zero": {n[0]: [0.] * 6 for n in names}})
        put(owner, home)
        return owner

    owner = simulation._undoable(doc, tr("New Robot"), make)
    view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
    if hasattr(view, "setCameraOrientation"):
        if alone:
            view.setCameraOrientation(App.Rotation(.424708, .17592, .339851, .820473))
        QtCore.QTimer.singleShot(0, lambda: fit(doc.Name))
    return owner


def fit(name):
    """All of a document in its view, if it is still open. At once: while a view turns or zooms
    slowly, FreeCAD goes on with everything else, and crashes if the document is closed then."""
    document = Gui.getDocument(name) if name in App.listDocuments() else None
    view = document.ActiveView if document else None
    if hasattr(view, "fitAll"):
        slowly = view.isAnimationEnabled()
        view.setAnimationEnabled(False)
        view.fitAll()
        view.setAnimationEnabled(slowly)


def change(owner, sizes=None, axes=None, tool=None):
    """New sizes, limits or tool. axes: [(low, high, speed)] in degrees and mm."""
    def make():
        info = data(owner)
        if sizes is not None and sizes != info["sizes"]:
            made, flange, length, _home, bodies = robotshapes.make(info["kind"], sizes)
            for old, new in zip(info["axes"], made):
                old["point"] = new["point"]
                if not new["turn"]:  # the stroke
                    old["high"] = new["high"]
            info["sizes"], info["flange"], info["tool"][2] = sizes, _six(flange), length
            for names, found in zip(info["links"], bodies):
                _dress(owner.Document.getObject(names[0]), found)
        for old, (low, high, speed) in zip(info["axes"], axes or ()):
            old["low"], old["high"], old["speed"] = min(low, high), max(low, high), speed
        if tool is not None:
            info["tool"] = list(tool)
        _store(owner, info)
        put(owner, _inside(info, joints(owner)))

    undoable(owner, tr("Robot"), make)


def _inside(info, found):
    return [min(max(q, a["low"]), a["high"]) for q, a in zip(found, info["axes"])]


def set_home(owner):
    def make():
        info = data(owner)
        info["home"] = joints(owner)
        _store(owner, info)

    undoable(owner, tr("Home Position"), make)


# --- robots from an assembly --------------------------------------------------------------------

def assemblies(doc=None):
    doc = doc or App.ActiveDocument
    return [o for o in (doc.Objects if doc else ())
            if simulation.is_assembly(o) and DATA not in o.PropertiesList]


def _sorts(kinds):
    """What several joints between the same two parts leave free: turn, slide or nothing."""
    if "Fixed" in kinds:
        return None
    if any(k in _TURNS for k in kinds):
        return "turn"
    if any(k in _SLIDES for k in kinds):
        return "slide"
    if "Cylindrical" in kinds:
        rest = [k for k in kinds if k != "Cylindrical"]
        return "slide" if rest and all(
            k in ("Parallel", "Angle", "Perpendicular") for k in rest) else "turn"
    return None if len(kinds) > 1 else "loose"


def read(assembly):
    """The robot in an assembly: the longest row of turning and sliding mates from the fixed part."""
    utils = mates._modules()[1]
    parts = {o.Name: (o, s) for o, s in simulation._members(assembly)}
    held = [n for n in (getattr(getattr(j, "ObjectToGround", None), "Name", None)
                        for j in mates._joint_list(assembly)) if n in parts]
    if not held:
        raise Unfit(tr("Fix one part of the assembly: Assembly tab, Fix / Float."))
    pairs = {}
    for joint in mates._real_joints(assembly):
        if getattr(joint, "Suppressed", False):
            continue
        ends = joint.Reference1[0].Name, joint.Reference2[0].Name
        if ends[0] in parts and ends[1] in parts and ends[0] != ends[1]:
            pairs.setdefault(frozenset(ends), []).append(joint)
    # Parts that cannot move against each other are one link.
    group = {n: n for n in parts}

    def of(name):
        while group[name] != name:
            name = group[name]
        return name

    for name in held[1:]:
        group[of(name)] = of(held[0])
    free = []
    for ends, found in pairs.items():
        one, two = ends
        sort = _sorts([j.JointType for j in found])
        if sort == "loose":
            raise Unfit(tr("“{}” and “{}” need a mate that leaves one movement: Concentric with "
                           "Coincident, Hinge or Slider.").format(
                               parts[one][0].Label, parts[two][0].Label))
        if sort is None:
            group[of(one)] = of(two)
        else:
            free.append((one, two, sort, found))
    beside = {}
    for one, two, sort, found in free:
        if of(one) == of(two):
            raise Unfit(tr("The mates form a closed loop. A robot needs parts that follow one "
                           "another."))
        beside.setdefault(of(one), []).append((of(two), sort, found))
        beside.setdefault(of(two), []).append((of(one), sort, found))

    def longest(at, seen):
        best = []
        for other, sort, found in beside.get(at, ()):
            if other in seen:
                if found is not seen[at]:
                    raise Unfit(tr("The mates form a closed loop. A robot needs parts that follow "
                                   "one another."))
                continue
            way = [(at, other, sort, found)] + longest(other, dict(seen, **{other: found}))
            best = max(best, way, key=len)
        return best

    foot = of(held[0])
    row = longest(foot, {foot: None})
    if len(row) < 2:
        raise Unfit(tr("A robot needs at least two mates that turn or slide, one after the other, "
                       "beginning at the fixed part."))
    line = [foot] + [other for _at, other, _sort, _found in row]
    links = [[] for _x in line]
    for name in parts:  # what hangs on the row by itself goes along with its link
        at, tried = of(name), set()
        while at not in line:
            tried.add(at)
            more = [o for o, _s, _f in beside.get(at, ()) if o not in tried]
            if not more:
                at = None
                break
            at = next((o for o in more if o in line), more[0])
        if at is not None:
            links[line.index(at)].append(name)
    back, axes = assembly.getGlobalPlacement().inverse(), []
    for number, (_at, other, sort, found) in enumerate(row, 1):
        want = _TURNS + ("Cylindrical",) if sort == "turn" else _SLIDES + ("Cylindrical",)
        joint = next(j for j in found if j.JointType in want)
        one, two = (back * utils.getJcsGlobalPlc(p, r) for p, r in (
            (joint.Placement1, joint.Reference1), (joint.Placement2, joint.Reference2)))
        way = one.Rotation.multVec(V(0, 0, 1))
        if of(joint.Reference1[0].Name) == other:
            way = -way
        seen, turn = one.inverse() * two, sort == "turn"
        x = seen.Rotation.multVec(V(1, 0, 0))
        now = math.degrees(math.atan2(x.y, x.x)) if turn else seen.Base.z

        def stop(name, usual):
            name = ("Angle" if turn else "Length") + name
            if not getattr(joint, "Enable" + name, False):
                return usual
            value = getattr(joint, name)
            return float(getattr(value, "Value", value)) - now

        low, high = stop("Min", -180. if turn else -500.), stop("Max", 180. if turn else 500.)
        axes.append(dict(robotshapes._axis(turn, one.Base, way, min(low, 0.), max(high, 0.),
                                           180. if turn else 500.), name=f"A{number}"))
    # The tool: on the last axis, at the far end of the last link.
    last = [parts[n][1] for n in links[-1]]
    way, point = V(*axes[-1]["way"]), V(*axes[-1]["point"])
    corners = [v.Point for s in last for v in s.Vertexes] + [
        s.BoundBox.getPoint(i) for s in last for i in range(8)]
    out = [(c - point).dot(way) for c in corners] or [0.]
    if abs(min(out)) > abs(max(out)):
        way, out = -way, [-x for x in out]
    flange = App.Placement(point, App.Rotation(V(1, 0, 0), V(), way, "ZXY"))
    zero = {n: _six(parts[n][0].Placement) for names in links for n in names}
    return {"kind": "assembly", "sizes": {}, "axes": axes, "flange": _six(flange),
            "tool": [0., 0., max(out), 0., 0., 0.], "home": [0.] * len(axes), "links": links,
            "zero": zero}


def adopt(assembly):
    """Makes the assembly a robot. It stands at zero now."""
    found = read(assembly)

    def make():
        _store(assembly, found)
        setattr(assembly, JOINTS, found["home"])

    undoable(assembly, tr("New Robot"), make)
    return assembly


# --- by hand ------------------------------------------------------------------------------------

def jog_axis(owner, number, amount):
    found = joints(owner)
    found[number] += amount
    put(owner, _inside(data(owner), found))


def set_axis(owner, number, value):
    found = joints(owner)
    found[number] = value
    put(owner, _inside(data(owner), found))


def seen_from(owner, frame):
    """The tool in the numbers of a frame: [x, y, z, A, B, C]."""
    now = tip(owner)
    return _six(owner.getGlobalPlacement().multiply(now) if frame == "world" else now)


def jog_space(owner, way, amount, frame):
    """Moves the tool along (0 to 2) or about (3 to 5) an axis. Returns an error text or None."""
    now = tip(owner)
    axis = [V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)][way if way < 3 else 5 - way]  # A, B, C: Z, Y, X
    if frame == "tool":
        axis = now.Rotation.multVec(axis)
    elif frame == "world":
        axis = owner.getGlobalPlacement().Rotation.inverted().multVec(axis)
    goal = App.Placement(now)
    if way < 3:
        goal.Base = now.Base + axis * amount
    else:
        goal.Rotation = App.Rotation(axis, amount).multiply(now.Rotation)
    return go(owner, goal, math.radians(abs(amount)) if way > 2 else None)


def type_pose(owner, way, value, frame):
    """The tool goes where one of the six numbers says. Returns an error text or None."""
    six = seen_from(owner, frame)
    six[way] = value
    goal = _placement(six)
    if frame == "world":
        goal = owner.getGlobalPlacement().inverse().multiply(goal)
    return go(owner, goal, math.pi if way > 2 else None, True)


def go(owner, goal, turning=None, far=False):
    """turning: the angle that is asked for, so that an arm that cannot tilt says so."""
    arm, start = chain(owner), inner(owner, joints(owner))
    solve = arm.find if far else arm.solve
    q, angle = solve(_matrix(goal), start)
    if q is None:
        return tr("The robot cannot reach further there.")
    if turning is not None and angle > min(.1 * turning, .02):
        return tr("With its {} axes the robot cannot turn the tool this way.").format(arm.count)
    put(owner, shown(owner, q))
    return None


# --- the program ----------------------------------------------------------------------------------

def steps(owner):
    return [json.loads(text) for text in getattr(owner, PROGRAM)]


def set_steps(owner, found, title=None):
    undoable(owner, title or tr("Robot Program"), lambda: setattr(
        owner, PROGRAM, [json.dumps(s, sort_keys=True) for s in found]))


def teach(owner, kind, after=None, over=None):
    """Adds a step after the given one, else at the end; a move goes to where the robot is now.

    Returns the number of the new step.
    """
    found = steps(owner)
    at = len(found) if after is None else min(after + 1, len(found))
    step = {"kind": kind}
    if kind in MOVES:
        used = {s.get("name") for s in found}
        step["name"] = next(f"P{i}" for i in range(1, len(found) + 2) if f"P{i}" not in used)
        # The same speed and rounding as the last move of this kind.
        alike = [s for s in found[:at] if s["kind"] in MOVES and (s["kind"] == "ptp") == (
            kind == "ptp")]
        step["speed"] = alike[-1]["speed"] if alike else 50. if kind == "ptp" else 250.
        step["blend"] = alike[-1]["blend"] if alike else 0.
        step["joints"] = joints(owner)
        if kind == "circ":
            step["over"] = list(over)
    elif kind in ("wait", "photo"):
        step["time"] = 1. if kind == "wait" else .3
    found.insert(at, step)
    set_steps(owner, found)
    return at


def change_step(owner, number, **values):
    found = steps(owner)
    step = found[number]
    kind = values.get("kind")
    if kind and (kind == "ptp") != (step["kind"] == "ptp"):  # percent or mm/s
        step["speed"] = 50. if kind == "ptp" else 250.
    step.update(values)
    set_steps(owner, found)


def remove_step(owner, number):
    found = steps(owner)
    del found[number]
    set_steps(owner, found)


def move_step(owner, number, by):
    found = steps(owner)
    to = min(max(number + by, 0), len(found) - 1)
    found.insert(to, found.pop(number))
    if to != number:
        set_steps(owner, found)
    return to


def describe(step):
    kind = step["kind"]
    if kind in ("wait", "photo"):
        return tr(KINDS[kind]) + " " + simulation.text(step["time"], "s")
    if kind not in MOVES:
        return tr(KINDS[kind])
    speed = simulation.text(step["speed"], "%" if kind == "ptp" else "mm/s")
    blend = "  ⌒ " + simulation.text(step["blend"], "mm") if step["blend"] else ""
    return f"{kind.upper()}  {step['name']}   {speed}{blend}"


_plans = {}


def plan(owner):
    """What the program does over time, or None without moves. It begins at its first point."""
    found = steps(owner)
    first = next((s for s in found if s["kind"] in MOVES), None)
    if first is None:
        return None
    key = (owner.Document.Name, owner.Name)
    mark = (getattr(owner, DATA), tuple(getattr(owner, PROGRAM)))
    old = _plans.get(key)
    if old is None or old[0] != mark:
        ways = old[2] if old and old[0][0] == mark[0] and len(old[2]) < 2000 else {}
        arm = chain(owner)
        start = first["joints"] if first["kind"] != "circ" else data(owner)["home"]
        ready = [dict(s, **{k: inner(owner, s[k]).tolist() for k in ("joints", "over") if k in s})
                 for s in found]
        if len(start) != arm.count:
            return None
        old = _plans[key] = (mark, kinematics.plan(arm, ready, inner(owner, start), ways), ways)
    return old[1]


def explain(owner, problem):
    number, reason, axis = problem
    step = steps(owner)[number]
    name = step.get("name", "")
    axis = data(owner)["axes"][axis]["name"] if axis is not None else ""
    if reason == "limit":
        return tr("{}: {} is at its limit.").format(name, axis) if axis else tr(
            "{}: the point does not fit this robot.").format(name)
    if reason == "slow":
        return tr("{}: slower than wanted, because {} cannot turn faster.").format(name, axis)
    return {"reach": tr("{}: the way there leaves the reach of the robot. Use a point move (PTP) "
                        "or another way."),
            "singular": tr("{}: the arm would have to flip over on the way. Use a point move "
                           "(PTP) or bend the wrist a little."),
            "arc": tr("{}: the three places of the arc are in one line.")}[reason].format(name)


# --- parts in the gripper ---------------------------------------------------------------------------

def moment_of(found, time):
    """The number of the moment at a time of the plan."""
    times = found["times"]
    return min(int(times.searchsorted(time - 1e-9)), len(times) - 1)


def loose_parts(owner):
    """[(object, shape in the document)] of visible parts around the robot.

    Assemblies and groups count as one part, but not those that the robot itself is in.
    """
    import Part

    own = {owner.Name} | {n for names in data(owner)["links"] for n in names}
    own |= {o.Name for o in owner.OutListRecursive}
    around = {o.Name for o in owner.InListRecursive}
    out = []
    for obj in owner.Document.Objects:
        if obj.Name in own or obj.Name in around or not hasattr(obj, "Placement") or (
                not obj.Visibility):
            continue
        if any(p.Name not in around and (
                p.isDerivedFrom("PartDesign::Body") or p.isDerivedFrom("App::Part")
                or simulation.is_assembly(p)) for p in obj.InList):
            continue
        shape = workflow.shape(obj) if hasattr(obj, "Shape") else Part.getShape(obj)
        if shape is None or shape.isNull() or not shape.Solids:
            continue
        outer = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
        if not outer.isIdentity():
            shape = Part.Shape(shape)
            shape.Placement = outer.multiply(shape.Placement)
        out.append((obj, shape))
    return out


def in_reach(parts, place):
    """The key of the part that a gripper at the place takes, or None. parts: {key: shape}."""
    import Part

    near, tip_ = [], Part.Vertex(place)
    for key, shape in parts.items():
        box = App.BoundBox(shape.BoundBox)
        box.enlarge(NEAR)
        if not box.isInside(place):
            continue
        gap = 0. if any(s.isInside(place, 1e-3, True) for s in shape.Solids) else (
            shape.distToShape(tip_)[0])
        if gap <= NEAR:
            near.append((gap, key))
    return min(near)[1] if near else None


def carried(owner, found):
    """[(object, begin, end, tool pose at the begin, at the end)] of what the gripper takes.

    Each part starts where it stands in the model and stays where it was put down.
    """
    foot = owner.getGlobalPlacement()
    parts = {o.Name: (o, s.copy(), App.Placement()) for o, s in loose_parts(owner)}
    out, held = [], None
    for time, closes in found["grips"]:
        at = foot.multiply(_from_matrix(found["tips"][moment_of(found, time)]))
        if closes and held is None:
            name = in_reach({n: p[1] for n, p in parts.items()}, at.Base)
            if name is not None:
                held = (name, time + kinematics.GRIP, at)
        elif not closes and held is not None:
            name, begin, was = held
            obj, shape, moved = parts[name]
            move = at.multiply(was.inverse())
            out.append((obj, begin, time, was, moved))
            shape.Placement = move.multiply(shape.Placement)
            parts[name] = (obj, shape, move.multiply(moved))
            held = None
    if held is not None:
        out.append((parts[held[0]][0], held[1], math.inf, held[2], parts[held[0]][2]))
    return out


def carried_at(owner, found, takes, moment):
    """{object: how far it has moved from its place in the model} at a moment of the plan."""
    foot, time, out = owner.getGlobalPlacement(), found["times"][moment], {}
    for obj, begin, end, was, before in takes:
        if time < begin:
            out.setdefault(obj, before)
            continue
        until = moment if time < end else moment_of(found, end)
        now = foot.multiply(_from_matrix(found["tips"][until]))
        out[obj] = now.multiply(was.inverse()).multiply(before)
    return out
