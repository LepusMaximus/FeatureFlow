# SPDX-License-Identifier: LGPL-2.1-or-later
"""A wind tunnel: how air or a liquid flows around a part, or through it.

Prepares the shapes for solver/airflow.py. For a flow through a part, the room inside is
found from the openings: the user clicks the flat faces around them.
"""
import json
import os

import FreeCAD as App

from . import simulation
from .catalog import N, tr
from .simulation import BY_RATE, FINE, FLUID, INLET, INSIDE, OUTLET, RATE, TOWARDS, WIND

V = App.Vector
# key: (name, density kg/m3, viscosity Pa s, usual speed m/s)
FLUIDS = {
    "air": (N("Air, 20 °C"), 1.204, 1.825e-5, 10.),
    "water": (N("Water, 20 °C"), 998.2, 1.002e-3, 1.),
    "oil": (N("Hydraulic oil HLP 46, 40 °C"), 865., .0398, 1.),
}
WAYS = {"x": ("+X", V(1, 0, 0)), "-x": ("−X", V(-1, 0, 0)), "y": ("+Y", V(0, 1, 0)),
        "-y": ("−Y", V(0, -1, 0)), "z": ("+Z", V(0, 0, 1)), "-z": ("−Z", V(0, 0, -1))}
SOUND = 100.  # m/s; above, air is compressed noticeably


class Unusable(Exception):
    """An opening that cannot be calculated, with a text for the user."""


# --- openings -----------------------------------------------------------------------------

def open_faces(target, kind, names):
    """Marks the openings in these faces. Returns what is wrong, or an empty text."""
    good = [n for n in names if _rim(target, n) is not None]
    if not good:
        return tr("Click the flat face around the opening, for example the ring at the end of "
                  "a pipe.")
    here, there = (INLET, OUTLET) if kind == "inlet" else (OUTLET, INLET)
    other = [n for n in simulation.option(target, there) if n not in good]
    now = simulation.option(target, here)
    now += [n for n in good if n not in now]

    def change():
        for name, value in ((there, other), (here, now)):
            simulation._add(target, "StringList", name, value)

    simulation._undoable(target.Document, tr(simulation.TABLE[kind][0]), change)
    return ""


def close_faces(target, which, names):
    now = simulation.option(target, which)
    simulation.set_option(target, which, [n for n in now if n not in names])
    return ""


def applicable(target, names):
    if not simulation.option(target, INSIDE):
        return []
    return [kind for kind, which in (("inlet", INLET), ("outlet", OUTLET))
            if not set(names) <= set(simulation.option(target, which))]


def existing(target, names):
    return [(which, kind) for kind, which in (("inlet", INLET), ("outlet", OUTLET))
            if set(names) & set(simulation.option(target, which))]


def _rim(target, name):
    """The edge of the largest opening in a flat face, or None."""
    import Part

    try:
        face = simulation.get_face(target, name)
    except Exception:
        return None
    if not isinstance(face.Surface, Part.Plane):
        return None
    outer = face.OuterWire
    found = [w for w in face.Wires if not w.isSame(outer)]
    return max(found, key=lambda w: Part.Face(w).Area, default=None)


def size_text(target, name):
    """The size of an opening, to tell it from others."""
    import Part

    rim = _rim(target, name)
    if rim is None:
        return "?"
    curve = rim.Edges[0].Curve
    if len(rim.Edges) == 1 and isinstance(curve, Part.Circle):
        return "Ø " + simulation.text(round(2 * curve.Radius, 2), "mm")
    return simulation.text(float(f"{Part.Face(rim).Area:.3g}"), "mm²")


def _cap(target, name):
    """(the face that closes an opening, direction outwards)."""
    import Part

    rim = _rim(target, name)
    if rim is None:
        raise Unusable(tr("An inlet or outlet has lost its opening. Set it again."))
    face = simulation.get_face(target, name)
    return Part.Face(rim), face.normalAt(*face.Surface.parameter(simulation._inside(face)))


def room(target, caps):
    """The room inside of the part that the openings lead to, as a solid."""
    import Part

    solids = [s for _o, shape in simulation.members(target) for s in shape.Solids]
    box = Part.makeCompound(solids).BoundBox
    box.enlarge(.1 * box.DiagonalLength)
    block = Part.makeBox(box.XLength, box.YLength, box.ZLength, V(box.XMin, box.YMin, box.ZMin))
    pieces = block.generalFuse(solids + [c for c, _n in caps], 1e-4)[0].Solids
    size = max(c.BoundBox.DiagonalLength for c, _n in caps)
    found = []
    for cap, normal in caps:
        for deep in (1e-3, 1e-2):  # a little behind the opening
            at = simulation._inside(cap) - normal * deep * size
            hit = next((k for k, p in enumerate(pieces) if p.isInside(at, 1e-6, False)), None)
            if hit is not None and not any(s.isInside(at, 1e-6, False) for s in solids):
                break
        else:
            raise Unusable(tr("An inlet or outlet does not lead into the part."))
        found.append(hit)
    if len(set(found)) > 1:
        raise Unusable(tr("The inlet and the outlet are not connected inside of the part."))
    inside = pieces[found[0]]
    if inside.BoundBox.XLength > box.XLength - 1e-6:
        raise Unusable(tr("The part has another opening. Mark every opening as an inlet or an "
                          "outlet."))
    return inside


# --- before the calculation ------------------------------------------------------------------

def missing(target):
    if not any(s.Solids for _o, s in simulation.members(target)):
        return [tr("The part has no solid body.")]
    if not simulation.option(target, INSIDE):
        return []
    out = []
    if not simulation.option(target, INLET):
        out.append(tr("Add an inlet: click the flat face around the opening."))
    if not simulation.option(target, OUTLET):
        out.append(tr("Add an outlet: click the flat face around the opening."))
    if not out and any(_rim(target, n) is None for w in (INLET, OUTLET)
                       for n in simulation.option(target, w)):
        out.append(tr("An inlet or outlet has lost its opening. Set it again."))
    return out


def signature(target):
    parts = [simulation.option(target, FLUID), simulation.option(target, INSIDE)]
    if parts[1]:
        by_rate = simulation.option(target, BY_RATE)
        return parts + [by_rate, simulation.option(target, RATE if by_rate else WIND),
                        sorted(simulation.option(target, INLET)),
                        sorted(simulation.option(target, OUTLET))]
    return parts + [simulation.option(target, WIND), simulation.option(target, TOWARDS)]


def speed(target):
    """Mean speed at the inlets, in m/s."""
    if not (simulation.option(target, INSIDE) and simulation.option(target, BY_RATE)):
        return simulation.option(target, WIND)
    area = sum(_cap(target, n)[0].Area for n in simulation.option(target, INLET))
    return simulation.option(target, RATE) / 60000 / (area * 1e-6) if area else 0.


def _mesh(shape, exact):
    import numpy as np

    points, triangles = shape.tessellate(exact)
    return (np.array([tuple(p) for p in points], float).reshape(-1, 3),
            np.array(triangles, int).reshape(-1, 3))


def job(target, folder):
    """Writes the files for the calculation. Returns the member's name for each solid."""
    import numpy as np

    _name, density, viscosity, _usual = FLUIDS[simulation.option(target, FLUID)]
    inside = simulation.option(target, INSIDE)
    out = {"study": "flow", "mode": "through" if inside else "around", "density": density,
           "viscosity": viscosity, "fine": getattr(target, FINE),
           "way": simulation.option(target, TOWARDS), "speed": simulation.option(target, WIND)}
    data, names, shapes = {}, [], []
    if inside:
        caps = [(*_cap(target, n), which) for which in (INLET, OUTLET)
                for n in simulation.option(target, which)]
        shape = room(target, [c[:2] for c in caps])
        exact = max(min(shape.BoundBox.DiagonalLength / 3000, .1), 1e-3)
        shapes, names = [shape], [simulation.members(target)[0][0].Name]
        fast, out["ports"] = speed(target), []
        for i, (cap, normal, which) in enumerate(caps):
            size = 4 * cap.Area / cap.Length
            stub = cap.copy()
            stub.translate(normal * -.02 * size)
            points, triangles = _mesh(stub.extrude(normal * size), exact)
            data[f"stub{i}"] = points[triangles]
            out["ports"].append({
                "middle": tuple(cap.CenterOfMass), "normal": tuple(normal), "area": cap.Area,
                "rim": cap.Length,
                "amount": fast * cap.Area * 1e-6 if which == INLET else None})
    else:
        for item, shape in simulation.members(target):
            for solid in shape.Solids:
                shapes.append(solid)
                names.append(item.Name)
        size = max(s.BoundBox.DiagonalLength for s in shapes)
        exact = max(min(size / 3000, .1), 1e-3)
    points, triangles, solid = [], [], []
    count = 0
    for i, shape in enumerate(shapes):
        own, corners = _mesh(shape, exact)
        points.append(own)
        triangles.append(corners + count)
        solid.append(np.full(len(own), i))
        count += len(own)
    points, triangles = np.concatenate(points), np.concatenate(triangles)
    if inside:
        data["room"] = points[triangles]
    np.savez(os.path.join(folder, "body.npz"), points=points, triangles=triangles,
             solid=np.concatenate(solid), **data)
    with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as file:
        json.dump(out, file)
    return names


# --- what the result means ----------------------------------------------------------------------

def force_text(number):
    small = abs(number) < 1
    return simulation.text(float(f"{number * (1000 if small else 1):.2g}"), "mN" if small else "N")


def pressure_scale(most):
    """(factor from Pa, unit) that keep the numbers short."""
    return (1, "Pa") if most < 1000 else (.01, "mbar") if most < 1e5 else (1e-5, "bar")


def pressure_text(number):
    factor, unit = pressure_scale(abs(number))
    return simulation.text(float(f"{number * factor:.2g}"), unit)


def judge(target, obj, across):
    """What is worth saying about a result. across: boxes over the part or the opening."""
    out = []
    fluid = simulation.option(target, FLUID)
    if simulation.option(target, INSIDE):
        now = speed(target)
        area = sum(_cap(target, n)[0].Area for n in simulation.option(target, INLET))
        flow = now * area * 1e-6
        out.append(tr("On the way through, {} of pressure are lost, at {} per minute. That takes "
                      "{}.").format(pressure_text(obj.PressureLoss),
                                    simulation.text(float(f"{flow * 60000:.3g}"), "l"),
                                    _power(obj.PressureLoss * flow)))
        out.append(tr("The flow is smooth (laminar).") if obj.Reynolds < 2300 else
                   tr("The flow is turbulent."))
        if across < 8:
            out.append(tr("The narrowest opening is only {} boxes wide, so this is a rough "
                          "estimate. Try “Fine”.").format(round(across)))
    else:
        way = WAYS[simulation.option(target, TOWARDS)][1]
        now = simulation.option(target, WIND)
        side = obj.FlowForce - way * obj.Drag
        out.append(tr("The flow pushes with {}. Drag coefficient {} for the {} that face it.")
                   .format(force_text(obj.Drag),
                           simulation.text(round(obj.DragCoefficient, 2), "").strip(),
                           simulation.text(float(f"{obj.FrontArea / 100:.3g}"), "cm²")))
        if side.Length > .1 * abs(obj.Drag):
            out.append(tr("Across the flow it pushes with {}.").format(force_text(side.Length)))
    if fluid == "air" and max(now, obj.MaxSpeed) > SOUND:
        out.append(tr("Above about {} air is compressed, which is not taken into account.").format(
            simulation.text(SOUND, "m/s")))
    return " ".join(out)


def _power(watts):
    if watts < 1:
        return simulation.text(float(f"{watts * 1000:.2g}"), "mW")
    return simulation.text(float(f"{watts:.2g}"), "W")
