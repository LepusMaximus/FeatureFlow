# SPDX-License-Identifier: LGPL-2.1-or-later
"""What a thorough strength study has beyond a fixed face and a force.

Supports and loads of every kind, how the parts of an assembly touch, and the mesh. All of
them are objects that FreeCAD's FEM workbench knows, where it has something like them; what
it does not know is kept in the property DATA, and to_fem() says so.
"""
import json
import math

import FreeCAD as App
import FreeCADGui as Gui

from . import simulation as sim
from .catalog import N, tr

V = App.Vector
DATA, SORT = "FeatureFlowData", "FeatureFlowSort"
GRAVITY = 9.80665
WAYS = {"x": (1, 0, 0), "-x": (-1, 0, 0), "y": (0, 1, 0), "-y": (0, -1, 0), "z": (0, 0, 1),
        "-z": (0, 0, -1)}
# Further numbers of a support or load: (key, label, unit, usual value, lowest value).
# A usual value of True or False is a switch, None a direction that is free.
FIELDS = {
    "round": (("radial", N("Outward"), "", True, 0), ("axial", N("Along"), "", False, 0),
              ("turn", N("Turning"), "", False, 0)),
    "elastic": (("along", N("Sideways"), "N/mm³", 50., 0),),
    "shift": (("x", "X", "mm", None, None), ("y", "Y", "mm", None, None),
              ("z", "Z", "mm", 0., None)),
    "remote": (("fx", "Fx", "N", 0., None), ("fy", "Fy", "N", 0., None),
               ("fz", "Fz", "N", -1000., None),
               ("px", "x", "mm", 0., None), ("py", "y", "mm", 0., None), ("pz", "z", "mm", 0., None),
               ("mx", "Mx", "N·m", 0., None), ("my", "My", "N·m", 0., None),
               ("mz", "Mz", "N·m", 0., None)),
    "weight": (("way", N("Direction"), "", "-z", None),),
    "radiation": (("ambient", N("Surroundings"), "°C", sim.ROOM, -273.1),),
}
WITHOUT_FACES = ("weight",)
WHOLE = ("weight", "spin", "source")  # act on all of the material, not on a face

# How two parts that touch behave.
KINDS = {"bonded": N("Firmly joined"), "slide": N("Slides, cannot lift off"),
         "friction": N("Friction, can lift off"), "smooth": N("No friction, can lift off"),
         "rough": N("Grips, can lift off"), "free": N("No connection")}
KIND_TIPS = {
    "bonded": N("Welded, glued or screwed: the parts are one piece there"),
    "slide": N("The faces slide on each other without friction but stay together. "
               "Calculated in one step"),
    "friction": N("The faces press, rub and open. For parts that only lie on each other"),
    "smooth": N("Like friction, for greased faces"),
    "rough": N("The faces do not slip as long as they are pressed together, but they can open"),
    "free": N("The parts do not feel each other"),
}
STEPWISE = ("friction", "smooth", "rough")  # the calculation has to search for the contact


# --- numbers of supports and loads ---------------------------------------------------------

def data(obj):
    """The further numbers of a support or load."""
    kind = sim.kind_of(obj)
    found = {key: usual for key, _l, _u, usual, _low in FIELDS.get(kind, ())}
    own = getattr(obj, DATA, "")
    if own:
        found.update(json.loads(own))
    elif kind == "shift":  # made with FreeCAD's own tool
        for axis in "xyz":
            found[axis] = None if getattr(obj, axis + "Free") else float(
                getattr(obj, axis + "Displacement").getValueAs("mm"))
    elif kind == "remote":
        for axis in "xyz":
            found["f" + axis] = float(getattr(obj, "Force" + axis.upper()).getValueAs("N"))
            found["m" + axis] = float(getattr(obj, "Moment" + axis.upper()).getValueAs("N*m"))
            found["p" + axis] = getattr(obj.ReferenceNode, axis)
    elif kind == "elastic":
        found["along"] = 0.
    return found


def set_data(target, obj, **values):
    def change():
        sim._add(obj, "String", DATA, json.dumps({**data(obj), **values}))
        mirror(target, obj)

    sim._undoable(target.Document, tr(sim.TABLE[sim.kind_of(obj)][0]), change)


def number(obj):
    """The main number of a kind that only this module knows."""
    kind = sim.kind_of(obj)
    own = getattr(obj, sim.POWER, None)
    if own is not None:
        return own
    if kind == "weight":
        return float(obj.GravityAcceleration.getValueAs("m/s^2"))
    if kind == "spin":
        return float(obj.RotationFrequency.getValueAs("1/s")) * 60
    if kind == "source":
        return float(obj.TotalPower.getValueAs("W"))
    if kind == "radiation":
        return obj.Emissivity
    return 0.


def put(target, obj, value):
    sim._add(obj, "Float", sim.POWER, float(value))
    mirror(target, obj)


def axis_of(target, names):
    """(point, direction) of the first round face, else of the middle of a flat one."""
    flat = None
    for name in names:
        face = sim.get_face(target, name)
        surface = face.Surface
        if hasattr(surface, "Axis") and surface.TypeId != "Part::GeomPlane":
            center = getattr(surface, "Center", None) or surface.Apex
            return V(center), V(surface.Axis)
        if flat is None and surface.TypeId == "Part::GeomPlane":
            flat = face.CenterOfMass, face.normalAt(*face.Surface.parameter(face.CenterOfMass))
    if flat is None:
        raise ValueError(tr("Click a round face: its axis is needed."))
    return V(flat[0]), V(flat[1])


def is_round(target, names):
    for name in names:
        surface = sim.get_face(target, name).Surface
        if not hasattr(surface, "Axis") or surface.TypeId == "Part::GeomPlane":
            return False
    return bool(names)


def sideways(target, names):
    """An axis of the part across a bore, downwards if possible."""
    _point, axis = axis_of(target, names)
    for name, flip in (("z", True), ("y", True), ("x", False)):
        if abs(axis.dot(V(*WAYS[name]))) < .5:
            return name, flip
    return "x", False


def mirror(target, obj):
    """What FreeCAD's own objects can say of it."""
    kind, more, main = sim.kind_of(obj), data(obj), number(obj)
    if kind == "shift":
        for axis in "xyz":
            setattr(obj, axis + "Free", more[axis] is None)
            setattr(obj, axis + "Displacement", f"{more[axis] or 0} mm")
    elif kind == "slide":  # right for a face at right angles to an axis
        way = sim._inward(target, sim.faces(obj)) or V()
        for axis in "xyz":
            setattr(obj, axis + "Free", abs(getattr(way, axis)) < .999)
    elif kind == "elastic":
        area = sum(sim.get_face(target, n).Area for n in sim.faces(obj))
        obj.NormalStiffness = f"{main * area} N/mm"
        obj.TangentialStiffness = f"{more['along'] * area} N/mm"
    elif kind == "remote":
        for axis in "xyz":
            setattr(obj, "Force" + axis.upper(), f"{more['f' + axis]} N")
            setattr(obj, "Moment" + axis.upper(), f"{more['m' + axis]} N*m")
        obj.ReferenceNode = V(more["px"], more["py"], more["pz"])
        for axis in "XYZ":
            setattr(obj, f"TranslationalMode{axis}", "Load" if more["f" + axis.lower()] else "Free")
            setattr(obj, f"RotationalMode{axis}", "Load" if more["m" + axis.lower()] else "Free")
    elif kind == "torque":
        try:
            point, axis = axis_of(target, sim.faces(obj))
        except Exception:  # a face is gone
            return
        moment = axis * (main * (-1 if getattr(obj, sim.FLIP, False) else 1))
        obj.ReferenceNode = point
        for name in "XYZ":
            value = getattr(moment, name.lower())
            setattr(obj, "Moment" + name, f"{value} N*m")
            setattr(obj, "RotationalMode" + name, "Load" if abs(value) > 1e-9 else "Free")
    elif kind == "bearing":
        obj.Force = f"{abs(main)} N"
    elif kind == "weight":
        obj.GravityAcceleration = f"{main} m/s^2"
        obj.GravityDirection = V(*WAYS[more["way"]])
    elif kind == "spin":
        obj.RotationFrequency = f"{main / 60} 1/s"
    elif kind == "source":
        obj.Mode = "Total Power"
        obj.TotalPower = f"{main} W"
    elif kind == "radiation":
        obj.Emissivity = main
        obj.AmbientTemp = f"{more['ambient'] + 273.15} K"


def make(target, kind, names, doc, objects_fem):
    """A new object for one of these kinds, without its faces and numbers."""
    name = {"slide": "Slide", "round": "Bearing", "elastic": "Elastic", "shift": "Movement",
            "torque": "Torque", "bearing": "BearingLoad", "remote": "RemoteForce",
            "weight": "Weight", "spin": "Rotation", "source": "HeatSource",
            "radiation": "Radiation"}[kind]
    maker = {"slide": "Displacement", "round": "Displacement", "shift": "Displacement",
             "elastic": "Spring", "torque": "RigidBody", "remote": "RigidBody", "bearing": "Force",
             "weight": "SelfWeight", "spin": "Centrif", "source": "BodyHeatSource",
             "radiation": "Heatflux"}[kind]
    if kind == "round" and not is_round(target, names):
        raise ValueError(tr("A bearing needs a round face, such as a bore or a shaft."))
    if kind == "bearing" and not is_round(target, names):
        raise ValueError(tr("A bearing load needs a round face, such as a bore."))
    if kind in ("torque", "spin"):
        axis_of(target, names)  # tells if there is none
    obj = getattr(objects_fem, "makeConstraint" + maker)(doc, name)
    sim._add(obj, "String", SORT, kind)
    if kind in FIELDS:
        start = data(obj)
        if kind == "remote":
            middle = sum((sim.get_face(target, n).CenterOfMass for n in names), V()) / len(names)
            start.update(zip(("px", "py", "pz"), (round(x, 3) for x in middle)))
        if kind == "shift":
            start.update(dict.fromkeys("xyz"))
            way = sim._inward(target, names) or V(0, 0, 1)
            start[max("xyz", key=lambda a: abs(getattr(way, a)))] = 0.
        sim._add(obj, "String", DATA, json.dumps(start))
    if kind in ("torque", "spin"):
        sim._add(obj, "Bool", sim.FLIP, False)
    if kind == "bearing":
        way, flip = sideways(target, names)
        sim._add(obj, "String", sim.AXIS, way)
        sim._add(obj, "Bool", sim.FLIP, flip)
    if kind == "radiation":
        obj.ConstraintType = "Radiation"
    return obj


def for_job(target, obj, kind, ids):
    """A support or load as the solver wants it: (list it belongs to, entry)."""
    names, more = sim.faces(obj), data(obj)
    entry = {"type": kind, "faces": ids(names)}
    if kind in ("slide",):
        return "supports", entry
    if kind == "round":
        point, axis = axis_of(target, names)
        return "supports", {**entry, **more, "point": list(point), "axis": list(axis)}
    if kind == "elastic":
        return "supports", {**entry, "normal": number(obj), "along": more["along"]}
    if kind == "shift":
        return "supports", {**entry, "move": [more[a] for a in "xyz"]}
    sign = -1 if getattr(obj, sim.FLIP, False) else 1
    if kind == "torque":
        _point, axis = axis_of(target, names)
        return "loads", {**entry, "type": "remote",
                         "moment": list(axis.normalize() * (number(obj) * 1000 * sign))}
    if kind == "remote":
        return "loads", {**entry, "vector": [more["f" + a] for a in "xyz"],
                         "point": [more["p" + a] for a in "xyz"],
                         "moment": [more["m" + a] * 1000 for a in "xyz"]}
    if kind == "bearing":
        return "loads", {**entry, "vector": list(sim.direction(target, obj) * number(obj))}
    if kind == "weight":
        way = WAYS[more["way"]] if DATA in obj.PropertiesList else tuple(obj.GravityDirection)
        return "loads", {"type": "gravity", "vector": [x * number(obj) * 1000 for x in way]}
    if kind == "spin":
        if names:
            point, axis = axis_of(target, names)
        else:  # made with FreeCAD's own tool, which takes a straight edge
            owner, subs = obj.RotationAxis[0]
            edge = owner.Shape.getElement(subs[0] if isinstance(subs, (tuple, list)) else subs)
            point, axis = edge.Vertexes[0].Point, edge.tangentAt(edge.FirstParameter)
        return "loads", {"type": "spin", "point": list(point), "axis": list(axis),
                         "omega": number(obj) * 2 * math.pi / 60}
    if kind == "radiation":
        return "radiation", {"faces": entry["faces"], "emissivity": number(obj),
                             "ambient": more["ambient"]}
    return "sources", {"value": number(obj), "names": names}


# --- how the parts touch ----------------------------------------------------------------------

def rule(target, pair):
    """How two components behave where they touch: kind, friction and overlap."""
    for text in sim.option(target, sim.RULES):
        one, two, kind, friction, overlap = text.split("|")
        if {one, two} == set(pair):
            return {"kind": kind, "friction": float(friction), "overlap": float(overlap)}
    rubs = sim.option(target, sim.CONTACT)
    if rubs and not {"|".join(pair), "|".join(pair[::-1])} & set(sim.option(target, sim.GLUED)):
        return {"kind": "friction", "friction": sim.option(target, sim.FRICTION), "overlap": 0.}
    return {"kind": "bonded", "friction": sim.option(target, sim.FRICTION), "overlap": 0.}


def set_rule(target, pair, **values):
    new = {**rule(target, pair), **values}
    text = "|".join([*pair, new["kind"], f"{new['friction']:g}", f"{new['overlap']:g}"])
    left = [t for t in sim.option(target, sim.RULES) if set(t.split("|")[:2]) != set(pair)]
    sim.set_option(target, sim.RULES, left + [text])


def set_all(target, kind):
    """The same kind for all places where parts touch."""
    def change():
        for name, value in ((sim.RULES, []), (sim.GLUED, []), (sim.CONTACT, kind == "friction")):
            sim._add(target, sim.OPTIONS[name][0], name, value)
        if kind not in ("bonded", "friction"):
            sim._add(target, "StringList", sim.RULES, [
                "|".join([*pair, kind, f"{sim.option(target, sim.FRICTION):g}", "0"])
                for pair, _gap in near(target)])

    sim._undoable(target.Document, tr("Contact"), change)


_gaps = {}


def near(target):
    """[((name, name), distance)] of the components that touch or nearly do."""
    width = sim.option(target, sim.GAP)
    found = [(pair, 0.) for pair in sim.touching(target)]
    if width <= 0:
        return found
    mark = sim._geometry_mark(target), width
    if _gaps.get("mark") != mark:
        items, more = sim.members(target), []
        for k, (one, shape) in enumerate(items):
            box = shape.BoundBox
            box.enlarge(width)
            for other, near_ in items[k + 1:]:
                pair = one.Name, other.Name
                if box.intersect(near_.BoundBox) and (pair, 0.) not in found:
                    distance = shape.distToShape(near_)[0]
                    if distance <= width:
                        more.append((pair, distance))
        _gaps.update(mark=mark, pairs=more)
    return found + _gaps["pairs"]


def stepwise(target):
    """Whether the contact has to be searched for step by step."""
    return sim.is_assembly(sim.part(target)) and any(
        rule(target, pair)["kind"] in STEPWISE for pair, _gap in near(target))


def touch_job(target, owner):
    """pairs and gaps for the solver. owner: number of the member for each solid."""
    names = [o.Name for o, _s in sim.members(target)]
    out = {"pairs": [], "gaps": []}
    for pair, distance in near(target):
        how = rule(target, pair)
        one, two = (names.index(n) for n in pair)
        solids = [(i, j) for i, a in enumerate(owner) for j, b in enumerate(owner)
                  if (a, b) == (one, two)]
        if distance > 0:
            out["gaps"] += [{"solids": s, "width": distance * 1.05 + 1e-4, "rule": how}
                            for s in solids]
        elif how["kind"] != "bonded":
            out["pairs"] += [[i, j, how] for i, j in solids]
    return out


# --- mesh ---------------------------------------------------------------------------------------

def finer(target):
    """[(faces, edge length)] where the mesh is finer."""
    found = []
    for text in sim.option(target, sim.FINER):
        names, size = text.split("|")
        found.append((names.split(","), float(size)))
    return found


def _write_finer(target, rows):
    sim.set_option(target, sim.FINER, [f"{','.join(n)}|{s:g}" for n, s in rows if n])


def add_finer(target, names, size=None):
    rows = [([n for n in old if n not in names], s) for old, s in finer(target)]
    _write_finer(target, rows + [(list(names), size or float(f"{edge(target) / 3:.2g}"))])


def change_finer(target, number_, size=None):
    """Another size, or none to take the place away."""
    rows = finer(target)
    if size is None:
        del rows[number_]
    else:
        rows[number_] = rows[number_][0], size
    _write_finer(target, rows)


def edge(target):
    """Edge length of the elements that the study would use now, for the largest part."""
    own = sim.option(target, sim.SIZE)
    if own > 0:
        return own
    factor = sim.FINENESS[getattr(target, sim.FINE)][0]
    return max(sim.element_size(s, factor) for _o, s in sim.members(target))


def mesh_job(target, ids):
    return {"round": int(sim.option(target, sim.ROUND)),
            "local": [{"faces": ids(names), "size": size} for names, size in finer(target)]}


def mesh_mark(target):
    """Whatever of the mesh has been set by hand."""
    out = []
    for name in (sim.SIZE, sim.ROUND, sim.FINER):
        value = sim.option(target, name)
        if value != sim.OPTIONS[name][1]:
            out.append([name, value])
    if sim.option(target, sim.REFINE) and sim.study_kind(target) == "static":
        out.append("refine")
    return out


QUALITY = ((.35, N("very good")), (.2, N("good")), (.05, N("usable")), (-9, N("poor")))


def judge_mesh(result):
    """(word, level from 0 to 3) for a mesh, from its worst element and how many are poor."""
    worst, poor = result["quality"][0], int(result["poor"])
    level = next(i for i, (least, _w) in enumerate(QUALITY) if worst >= least)
    if level == 2 and poor > .01 * int(result["cells"]):
        level = 3
    return tr(QUALITY[level][1]), level


def tell_mesh(result):
    word, _level = judge_mesh(result)
    worst, mean, aspect, angle, _bend = (float(x) for x in result["quality"])
    text = tr("{} elements, {} nodes. Quality: {}.").format(
        sim.text(int(result["cells"]), "").strip(), sim.text(int(result["nodes"]), "").strip(),
        word)
    detail = tr("Shape from {} to 1, on average {} (1 is perfect). Largest aspect ratio {}, "
                "smallest angle {}°. {} poor elements.").format(
        *(sim.text(round(x, 2), "").strip() for x in (worst, mean)),
        sim.text(round(aspect, 1), "").strip(), round(angle), int(result["poor"]))
    return text, detail


def tell_accuracy(result):
    """What the estimated error and the rounds of refinement say about the result."""
    if "share" not in result:
        return ""
    share = float(result["share"]) * 100
    text = tr("Estimated error of the calculation: {} %.").format(
        sim.text(round(share, 1), "").strip())
    rounds = result["history"]
    if len(rounds) > 1:
        text += " " + tr("Mesh refined, highest stress {} MPa.").format(
            " → ".join(sim.text(float(f"{r[2]:.3g}"), "").strip()
                                       for r in rounds))
        rise = rounds[1:, 2] / rounds[:-1, 2]
        if len(rounds) > 2 and (rise > 1.1).all():
            text += " " + tr("It keeps rising: a sharp inner corner or the edge of a support. Only "
                             "a rounding there gives a real value.")
    elif share > 10:
        text += " " + tr("Use a finer mesh, or let it refine itself.")
    return text


# --- FreeCAD's own FEM -----------------------------------------------------------------------------

ANALYSES = {"static": "static", "frequency": "frequency", "buckling": "buckling",
            "heat": "thermomech"}


def to_fem(target):
    """Gives the study a solver and a mesh of FreeCAD's own and opens the FEM workbench.

    Returns what the FEM workbench does not know or understands differently.
    """
    objects_fem, fem_gui = sim._fem()
    doc, kind = target.Document, sim.study_kind(target)
    if kind not in ANALYSES:
        raise ValueError(tr("FreeCAD's FEM has no study of this kind."))
    sim.settle(target)
    whole = sim.is_assembly(sim.part(target))

    def change():
        solver = next((o for o in target.Group if o.isDerivedFrom("Fem::FemSolverObjectPython")),
                      None)
        if solver is None:
            solver = objects_fem.makeSolverCalculiXCcxTools(doc)
            target.addObject(solver)
        solver.AnalysisType = ANALYSES[kind]
        solver.GeometricalNonlinearity = "nonlinear" if (
            kind == "static" and sim.option(target, sim.LARGE)) else "linear"
        if kind in ("frequency", "buckling"):
            setattr(solver, "EigenmodesCount" if kind == "frequency" else "BucklingFactors",
                    sim.MODES)
        mesh = next((o for o in target.Group if o.isDerivedFrom("Fem::FemMeshShapeBaseObject")),
                    None)
        if mesh is None:
            mesh = objects_fem.makeMeshGmsh(doc)
            target.addObject(mesh)
        body = sim._geometry(target) if whole else sim.part(target)
        mesh.Shape = body
        mesh.ElementOrder = "2nd"
        mesh.CharacteristicLengthMax = f"{edge(target)} mm"
        mesh.MeshSizeFromCurvature = int(sim.option(target, sim.ROUND))
        return mesh

    mesh = sim._undoable(doc, tr("Open in FEM"), change)
    from femmesh.gmshtools import GmshTools

    error = GmshTools(mesh).create_mesh()
    notes = [str(error)] if error else []
    unknown = [o.Label for o, k in sim.active(target)
               if k in ("round", "elastic", "bearing", "spin") or k == "slide" and sum(
                   getattr(o, a + "Free") for a in "xyz") == 3]
    if unknown:
        notes.append(tr("Not the same there, please set it again: {}.").format(", ".join(unknown)))
    if whole and any(rule(target, p)["kind"] != "bonded" for p, _g in near(target)):
        notes.append(tr("There all parts are firmly joined."))
    if whole and len({json.dumps(sim.material(target, o)) for o, _s in sim.members(target)}) > 1:
        notes.append(tr("Give the parts their materials again there."))
    Gui.activateWorkbench("FemWorkbench")
    fem_gui.setActiveAnalysis(target)
    return " ".join(notes)
