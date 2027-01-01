# SPDX-License-Identifier: LGPL-2.1-or-later
"""Print check: what a filament printer cannot make well, what to change, and doing it.

The geometry is judged in solver/printcheck.py. The way a part is printed and the spots that
are fine as they are belong to the part and are saved with it; nozzle, layer and material
are the user's and stay in the settings.
"""
import math
import os
import sys
import time

import FreeCAD as App
import FreeCADGui as Gui

from . import simulation
from .catalog import N, tr

sys.path.append(os.path.join(os.path.dirname(__file__), "solver"))
import printcheck  # noqa: E402

V = App.Vector
UP, FINE = "FeatureFlowPrintUp", "FeatureFlowPrintFine"
_GROUP = App.ParamGet("User parameter:BaseApp/Preferences/Mod/FeatureFlow")
NOZZLES = (.2, .25, .3, .4, .5, .6, .8, 1.)
# Usual values: name, steepest overhang (degrees from the vertical), longest bridge, gap that
# stays open and play of a shaft (mm, for a 0.4 mm nozzle).
MATERIALS = {
    "pla": ("PLA", 50, 15, .2, .3),
    "petg": ("PETG", 50, 12, .25, .35),
    "abs": ("ABS / ASA", 45, 8, .25, .35),
    "pa": (N("Nylon (PA)"), 45, 6, .25, .4),
    "tpu": ("TPU", 45, 4, .3, .5),
}
WAYS = {"+z": V(0, 0, 1), "-z": V(0, 0, -1), "+x": V(1, 0, 0), "-x": V(-1, 0, 0),
        "+y": V(0, 1, 0), "-y": V(0, -1, 0)}
KINDS = ("tips", "overhang", "bridge", "wall", "floor", "gap", "fit", "hole", "pin", "foot")
_WIDTHS = ("Radius", "Radius1", "Radius2", "Diameter")
_LENGTHS = ("Length", "Width", "Height", "Value", "LengthFwd", "Thickness")


# --- the printer -------------------------------------------------------------------------

def nozzle():
    return _GROUP.GetFloat("PrintNozzle", .4)


def layer():
    return _GROUP.GetFloat("PrintLayer", .2)


def material():
    key = _GROUP.GetString("PrintMaterial", "pla")
    return key if key in MATERIALS else "pla"


def set_printer(nozzle_=None, layer_=None, material_=None):
    if nozzle_ is not None:
        _GROUP.SetFloat("PrintNozzle", nozzle_)
    if layer_ is not None:
        _GROUP.SetFloat("PrintLayer", layer_)
    if material_ is not None:
        _GROUP.SetString("PrintMaterial", material_)


def limits():
    _name, angle, bridge, gap, play = MATERIALS[material()]
    wide = max(nozzle() / .4, .75)
    return printcheck.Limits(nozzle(), layer(), angle, bridge, gap * wide, play * wide)


# --- the part -----------------------------------------------------------------------------

class Piece:
    """A part to print, alone or as a component of an assembly."""

    def __init__(self, obj, assembly=None):
        self.obj, self.assembly = obj, assembly
        self.key = (obj.Document.Name, obj.Name)

    def alive(self):
        try:
            return self.key[0] in App.listDocuments() and self.obj.Document.getObject(
                self.key[1]) == self.obj
        except Exception:  # deleted
            return False

    def _source(self):
        """Its own shape, not to be changed, and where that is in the 3D view."""
        if self.assembly is None:
            return self.obj.Shape, self.obj.getGlobalPlacement()
        import Part

        shape = Part.getShape(self.assembly, self.obj.Name + ".", transform=False)
        return shape, self.assembly.getGlobalPlacement().multiply(shape.Placement)

    def placement(self):
        return self._source()[1]

    def shape(self):
        """Where it is in the 3D view."""
        shape, place = self._source()
        shape = shape.copy(False)
        shape.Placement = place
        return shape

    def up(self):
        """The direction in which the layers grow, as seen in the 3D view."""
        way = getattr(self.obj, UP, None)
        return self.placement().Rotation.multVec(V(way) if way else V(0, 0, 1))

    def lay(self, up):
        """Print it with this direction of the 3D view upwards."""
        own = self.placement().Rotation.inverted().multVec(V(*up))
        own.normalize()
        own = V(*(round(x, 9) + 0. for x in own))
        self._undoable(tr("Print Position"), lambda: simulation._add(
            self.obj, "Vector", UP, own))

    def _undoable(self, title, action):
        simulation._undoable(self.obj.Document, title, action)

    # Spots that are fine as they are.
    def _local(self, point):
        return self.placement().inverse().multVec(V(*map(float, point)))

    def accepted(self, found):
        if not getattr(self.obj, FINE, ()):
            return None
        at = self._local(found.center)
        for line in getattr(self.obj, FINE, ()):
            kind, x, y, z, value = line.split()
            if (kind == found.kind and (V(float(x), float(y), float(z)) - at).Length < 2
                    and abs(float(value) - found.value) <= .05 * abs(found.value) + .01):
                return line
        return None

    def accept(self, found, fine):
        lines, old = list(getattr(self.obj, FINE, ())), self.accepted(found)
        if fine and old is None:
            at = self._local(found.center)
            lines.append(f"{found.kind} {at.x:.3f} {at.y:.3f} {at.z:.3f} {found.value:.4f}")
        elif not fine and old is not None:
            lines.remove(old)
        self._undoable(tr("Print Check"), lambda: simulation._add(
            self.obj, "StringList", FINE, lines))

    def signature(self):
        # asked for all the time, so without a copy of each shape
        def facts_of(piece):
            shape, place = piece._source()
            return [simulation._shape_facts(shape), str(place)]

        facts = [facts_of(p) for p in pieces(self.obj.Document) if p.obj != self.obj]
        return simulation._hash([self.key, facts_of(self), [round(x, 6) for x in self.up()],
                                 facts, limits()])


def pieces(doc=None):
    """All parts of the document that can be seen."""
    doc = doc or App.ActiveDocument
    if doc is None:
        return []
    found, inside = [], set()
    for owner in doc.Objects:
        if simulation.is_assembly(owner) and owner.Visibility and not any(
                simulation.is_assembly(o) for o in owner.InList):
            for item, _shape in simulation._members(owner):
                found.append(Piece(item, owner))
                inside.add(item.Name)
            inside |= {o.Name for o in owner.OutListRecursive}
    for obj in doc.Objects:
        if (obj.Name not in inside and obj.ViewObject and obj.ViewObject.Visibility
                and simulation._solid(obj)
                and (obj.TypeId == "PartDesign::Body" or obj.isDerivedFrom("Part::Feature")
                     and not obj.isDerivedFrom("PartDesign::Feature"))):
            found.append(Piece(obj))
    return found


def picked(among):
    """(piece, number of its face or None) of what is selected in the model."""
    for item in Gui.Selection.getSelectionEx("", 0):
        for sub in item.SubElementNames or ("",):
            for piece in among:
                if piece.assembly is not None:
                    path = [item.Object.Name] + sub.split(".")
                    if piece.obj.Name not in path:
                        continue
                    name = simulation.locate(piece.assembly, item.Object, sub) or ""
                else:
                    owner, name = simulation.whole(item.Object, sub)
                    if owner != piece.obj:
                        continue
                name = name.split(".")[-1]
                return piece, int(name[4:]) - 1 if name.startswith("Face") else None
    return None, None


# --- judging ------------------------------------------------------------------------------

def mesh(shape):
    """The surface as triangles, each with the number of its face."""
    import MeshPart
    import numpy as np

    box = shape.BoundBox.DiagonalLength
    made = MeshPart.meshFromShape(
        Shape=shape.copy(True, False), LinearDeflection=min(max(box / 3000, .01), .1),
        AngularDeflection=.17, Segments=True)
    points, triangles = made.Topology
    points = np.array([tuple(p) for p in points], float).reshape(-1, 3)
    triangles = np.array(triangles, int).reshape(-1, 3)
    owner = np.zeros(len(triangles), int)
    for i in range(made.countSegments()):
        owner[list(made.getSegment(i))] = i
    return points[triangles], owner


def cylinders(shape):
    """Round holes and pins: dicts with axis, radius, extent along the axis and faces."""
    import numpy as np

    found = {}
    for i, face in enumerate(shape.Faces):
        surface = face.Surface
        if surface.TypeId != "Part::GeomCylinder":
            continue
        axis, radius = np.array(tuple(surface.Axis)), surface.Radius
        if axis[np.abs(axis).argmax()] < 0:
            axis = -axis
        foot = np.array(tuple(surface.Center))
        foot = foot - axis * (foot @ axis)
        points, triangles = face.tessellate(max(radius / 20, .005))
        points = np.array([tuple(p) for p in points])
        a, b, c = points[np.array(triangles)].transpose(1, 0, 2)
        outward = np.einsum("ij,ij->i", np.cross(b - a, c - a), (a + b + c) / 3 - foot).sum()
        along = points @ axis
        key = tuple(np.round([*axis, *foot, radius], 3) + 0.) + (bool(outward < 0),)
        entry = found.setdefault(key, {
            "axis": axis, "foot": foot, "radius": radius, "hole": bool(outward < 0),
            "low": np.inf, "high": -np.inf, "faces": [], "turn": 0.})
        entry["low"] = min(entry["low"], along.min())
        entry["high"] = max(entry["high"], along.max())
        entry["faces"].append(i)
        entry["turn"] += face.Area / (radius * max(np.ptp(along), 1e-9))
    return [e for e in found.values() if e["turn"] > 5.2]  # nearly all around


class Report:
    """What was found on one part, in the order in which it is best repaired."""

    def __init__(self, piece):
        started = time.monotonic()
        self.piece, self.limits, self.signature = piece, limits(), piece.signature()
        self.shape, up = piece.shape(), piece.up()
        self.model = printcheck.Model(*mesh(self.shape))
        self.up, self.turn = tuple(up), printcheck.frame(tuple(up))
        found, self.supports, self.bed = printcheck.check(self.model, self.up, self.limits)
        self.round = cylinders(self.shape)
        found = self._holes(found) + self._fits()
        for one in found:
            self._notes(one)
        self.findings = sorted(found, key=lambda f: (not f.bad, KINDS.index(f.kind), -f.area))
        self.seconds = time.monotonic() - started
        self.better = None  # a better way to lay it down, see suggest()

    def _triangles(self, faces):
        import numpy as np

        return np.flatnonzero(np.isin(self.model.owner, faces))

    def _holes(self, found):
        small = self.limits.round
        for one in self.round:
            width = 2 * one["radius"]
            if width >= small - 1e-6 or one["high"] - one["low"] < 2 * self.limits.layer or (
                    not one["hole"] and one["high"] - one["low"] < width):
                continue
            kind = "hole" if one["hole"] else "pin"
            found = [f for f in found if f.kind not in ("gap", "wall", "floor")
                     or not set(f.faces) <= set(one["faces"])]
            found.append(self.model.finding(kind, width < 2 * self.limits.nozzle, width, small,
                                            self._triangles(one["faces"])))
        return found

    def _fits(self):
        """Shafts in holes of the other parts of the document, and the other way round."""
        import numpy as np

        found, own = [], self.shape.BoundBox
        for other in pieces(self.piece.obj.Document):
            if other.obj == self.piece.obj:
                continue
            shape = other.shape()
            if not self.round or not own.intersect(shape.BoundBox):
                continue
            for theirs in cylinders(shape):
                for ours in self.round:
                    if ours["hole"] == theirs["hole"] or abs(
                            ours["axis"] @ theirs["axis"]) < .9999:
                        continue
                    shared = min(ours["high"], theirs["high"]) - max(ours["low"], theirs["low"])
                    hole, pin = (ours, theirs) if ours["hole"] else (theirs, ours)
                    play = 2 * (hole["radius"] - pin["radius"])
                    if (shared < .5 or np.linalg.norm(ours["foot"] - theirs["foot"]) > .1
                            or not -.6 < play < .97 * self.limits.play):
                        continue
                    found.append(self.model.finding(
                        "fit", play < .34 * self.limits.play, play, self.limits.play,
                        self._triangles(ours["faces"]), note=other.obj.Label))
                    found[-1].width = 2 * ours["radius"]
                    found[-1].aim = 2 * theirs["radius"] + self.limits.play * (
                        1 if ours["hole"] else -1)
        return found

    def _notes(self, found):
        """Two cases with an advice of their own."""
        if found.kind not in ("overhang", "bridge"):
            return
        shapes = [self.shape.Faces[i].Surface.TypeId for i in found.faces]
        if found.kind == "overhang" and not found.flat and found.low < 1.5 * self.limits.layer and (
                set(shapes) <= {"Part::GeomCylinder", "Part::GeomToroid", "Part::GeomSphere",
                                "Part::GeomBSplineSurface"}):
            found.note = "round"
        elif found.flat and len(found.faces) == 1 and shapes == ["Part::GeomPlane"]:
            face = self.shape.Faces[found.faces[0]]
            rings = [e.Curve for w in face.Wires for e in w.Edges
                     if e.Curve.TypeId == "Part::GeomCircle"]
            if len(rings) >= 2 and len(face.Wires) == 2 and all(
                    (r.Center - rings[0].Center).Length < 1e-4 for r in rings) and len(
                        rings) == len(face.Edges) and len(found.faces) == 1:
                # around a hole that goes on, in the ground of a wider one
                inner = [c for c in self.round if c["hole"] and abs(
                    c["radius"] - max(r.Radius for r in rings)) < 1e-4]
                found.note = "seat" if inner else ""

    def suggest(self):
        """Looks for a better way to lay the part down; takes about as long as the check."""
        import numpy as np

        model, flat = self.model, []
        for i, face in enumerate(self.shape.Faces):
            if face.Surface.TypeId == "Part::GeomPlane":
                ids = model.owner == i
                total = (model.normals[ids] * model.areas[ids][:, None]).sum(axis=0)
                flat.append((np.linalg.norm(total), i, total))
        flat = [total for size, _i, total in sorted(flat, reverse=True)[:14] if size > 1]
        self.better = printcheck.positions(model, self.limits, flat, self.up)
        return self.better

    def open(self):
        """What is still to be done."""
        return [f for f in self.findings if self.piece.accepted(f) is None]


# --- telling ------------------------------------------------------------------------------

def mm(number):
    return simulation.text(round(float(number), 2 if abs(number) < 1 else 1), "mm")


def title(found):
    kind, size = found.kind, found.value
    if kind in ("overhang", "bridge") and size > 10:
        size = round(size)  # it is measured on a grid
    size = mm(size)
    if found.note == "round":
        return tr("The bottom edge is rounded")
    if found.note == "seat":
        return tr("The recess around a hole faces down")
    if kind == "overhang":
        return (tr("Sticks out {} with nothing below").format(size) if found.flat
                else tr("Leans over too far, by about {}°").format(round(found.angle)))
    if kind == "bridge":
        return (tr("A bridge of {} is too long") if found.flat
                else tr("A round ceiling, {} wide")).format(size)
    if kind == "fit":
        if found.value < -1e-6:
            return tr("{} too tight for “{}”").format(mm(-found.value), found.note)
        return tr("Only {} of play to “{}”").format(size, found.note)
    if kind == "foot":
        return tr("Stands on only {}").format(simulation.text(round(found.area), "mm²"))
    return {"wall": tr("Wall only {} thick"), "floor": tr("Floor only {} thick"),
            "gap": tr("Gap of only {}"), "hole": tr("Hole only {} wide"),
            "pin": tr("Pin only {} thick"), "tips": tr("The part tips over")}[kind].format(size)


def advice(found, limits_):
    kind, good = found.kind, mm(found.limit)
    if found.note == "round":
        return tr("The first layers of a rounding hang in the air. A 45° chamfer prints cleanly.")
    if found.note == "seat":
        return tr("Close the hole with a skin of one layer ({}) and pierce it after printing, or "
                  "turn the part over.").format(mm(limits_.layer))
    if kind == "overhang":
        if found.flat:
            return tr("Put a 45° chamfer below it, or print it with supports.")
        return tr("Up to {}° from the vertical works with this material. Make it steeper, or "
                  "print it with supports.").format(round(limits_.angle))
    if kind == "bridge":
        if found.flat:
            return tr("Up to {} works with this material. Shorten it, put chamfers below its ends, "
                      "or print it with supports.").format(good)
        return tr("The top of a lying hole sags. Give it a pointed roof like a drop, or turn "
                  "the part.")
    return {
        "wall": tr("Make it {}, so that three lines fit side by side."),
        "floor": tr("Make it {}, that is five layers."),
        "gap": tr("The two sides fuse. Leave at least {}."),
        "hole": tr("Small holes come out too narrow or closed. Make it {}, or drill it afterwards."),
        "pin": tr("Thin pins break off easily. Make it {}, or put in a metal pin."),
        "fit": tr("Printed parts need about {} of play on the diameter to move."),
        "tips": tr("Its weight is not above the place it stands on. Lay it down differently."),
        "foot": tr("It can come loose while printing. Lay it down differently, or print it with "
                   "a brim."),
    }[kind].format(good)


# --- repairing ----------------------------------------------------------------------------

def _source(piece):
    """The object whose features make the shape."""
    return piece.obj.getLinkedObject(True) or piece.obj


def _down(size):
    """To a tenth of a millimeter."""
    return math.floor(size * 10 + 1e-6) / 10


def _bound(obj, name):
    """Whether a formula sets this value."""
    return any(path.strip(".") == name for path, _text in obj.ExpressionEngine)


def _numbers(piece, found):
    """[(object, property or constraint number, new value)] whose value is what is too small."""
    if found.kind in ("hole", "pin"):
        width, aim = found.value, found.limit
    elif found.kind == "fit":
        width, aim = found.width, found.aim
    else:
        width, aim = found.value, found.limit
    is_round = found.kind in ("hole", "pin", "fit")
    source = _source(piece)
    if source.TypeId == "PartDesign::Body":
        objects = [o for o in source.Group if not getattr(o, "Suppressed", False)]
    else:
        objects = [source] + source.OutListRecursive
    out = []

    def same(value, half):
        return abs(abs(value) - (width / 2 if half else width)) < 2e-3

    for obj in objects:
        if obj.isDerivedFrom("Sketcher::SketchObject"):
            for i, c in enumerate(obj.Constraints):
                if c.Type not in (("Radius", "Diameter") if is_round else (
                        "Distance", "DistanceX", "DistanceY")) or not c.Driving:
                    continue
                if _bound(obj, f"Constraints[{i}]") or (
                        c.Name and _bound(obj, f"Constraints.{c.Name}")):
                    continue
                if same(c.Value, c.Type == "Radius"):
                    new = aim / 2 if c.Type == "Radius" else aim
                    out.append((obj, i, math.copysign(new, c.Value)))
            continue
        for name in _WIDTHS if is_round else _LENGTHS:
            if name not in obj.PropertiesList or _bound(obj, name):
                continue
            try:
                value = float(getattr(obj, name))
            except (TypeError, ValueError):
                continue
            half = name.startswith("Radius")
            if same(value, half):
                out.append((obj, name, aim / 2 if half else aim))
    return out


def _put(obj, what, value):
    if isinstance(what, int):
        obj.setDatum(what, App.Units.Quantity(value, App.Units.Length))
    else:
        setattr(obj, what, value)


def _corners(report, found):
    """(edges below which a chamfer can hold the ceiling, height of the lowest wall there)."""
    shape, up = report.shape, V(*report.up)
    edges, room = [], math.inf
    for i in found.faces:
        face = shape.Faces[i]
        if face.Surface.TypeId != "Part::GeomPlane":
            continue
        for edge in face.Edges:
            middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
            along = edge.tangentAt((edge.FirstParameter + edge.LastParameter) / 2)
            inward = along.cross(up)
            if inward.Length < 1e-6:
                continue
            inward.normalize()
            step = min(.05, edge.Length / 20)
            if not face.isInside(middle + inward * step, 1e-4, True):
                inward = inward * -1
                if not face.isInside(middle + inward * step, 1e-4, True):
                    continue
            for wall in shape.ancestorsOfType(edge, type(face)):
                if wall.isSame(face):
                    continue
                # A wall that goes down from here has air on the side of the ceiling.
                out = _outward(report, wall, middle)
                height = up.dot(middle) - min(up.dot(v.Point) for v in wall.Vertexes)
                if out is not None and out.dot(inward) > .9 and height > .3:
                    number = next(k for k, e in enumerate(shape.Edges) if e.isSame(edge))
                    edges.append(number)
                    room = min(room, height)
    return sorted(set(edges)), room


def _outward(report, face, at):
    """The direction out of the material on a face near a point."""
    import numpy as np

    number = next(i for i, f in enumerate(report.shape.Faces) if f.isSame(face))
    ids = report._triangles([number])
    if not len(ids):
        return None
    near = ids[np.linalg.norm(report.model.centers[ids] - np.array(tuple(at)), axis=1).argmin()]
    return V(*map(float, report.model.normals[near]))


def _rounding(report):
    """The fillet that makes the round bottom, if it does nothing else; else None."""
    source = _source(report.piece)
    if source.TypeId != "PartDesign::Body":
        return None
    up = report.shape.Placement.Rotation.inverted().multVec(V(*report.up))
    for obj in reversed(source.Group):
        if obj.TypeId != "PartDesign::Fillet" or getattr(obj, "Suppressed", False):
            continue
        base, names = obj.Base
        try:
            edges = [base.Shape.getElement(n) for n in names]
        except Exception:
            continue
        heights = [up.dot(p) for e in edges if e.ShapeType == "Edge" for p in (
            e.valueAt(e.FirstParameter), e.valueAt((e.FirstParameter + e.LastParameter) / 2),
            e.valueAt(e.LastParameter))]
        lowest = min(up.dot(v.Point) for v in base.Shape.Vertexes)
        if heights and len(edges) == len(names) and max(heights) < lowest + 1e-4:
            return obj
    return None


def repair(report, found):
    """(text of the button, function that does it) or None if it takes a human."""
    piece, limits_ = report.piece, report.limits
    if found.kind in ("wall", "floor", "gap", "hole", "pin", "fit"):
        numbers = _numbers(piece, found)[:5]
        if not numbers:
            return None
        aim = found.aim if found.kind == "fit" else found.limit
        ways = [lambda n=n: _put(*n) for n in numbers]
        return tr("Change to {}").format(mm(aim)), lambda: _try(report, found, ways)
    if found.note == "round":
        fillet = _rounding(report)
        if fillet is None:
            return None
        return tr("Chamfer instead of rounding"), lambda: _try(
            report, found, [lambda: _bevel_instead(piece, fillet)])
    if not found.flat or found.note == "seat" or _source(piece).TypeId != "PartDesign::Body":
        return None
    edges, room = _corners(report, found)
    if found.kind == "overhang":
        size = found.value - .75 * limits_.lip
    else:
        size = (found.value - .9 * limits_.bridge) / 2
    size = math.ceil(size * 10 - 1e-6) / 10
    if not edges or size < .1 or size > room - .1:
        return None
    return tr("Chamfer of {} below it").format(mm(size)), lambda: _try(
        report, found, _bevels(report, edges, size))


def _place(edge):
    """What tells an edge from others: its middle and its length."""
    return edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2), edge.Length


def _named(shape, places):
    """The names of the edges at these places, or None if one of them is missing."""
    found = []
    for at, length in places:
        name = next((f"Edge{i}" for i, e in enumerate(shape.Edges, 1) if (
            abs(e.Length - length) < 1e-4 and (_place(e)[0] - at).Length < 1e-4)), None)
        if name is None:
            return None
        found.append(name)
    return found


def _bevels(report, edges, size):
    """Ways to make the chamfer: at the end, or right after the feature that made the edges,
    so that holes that were cut later go through it."""
    body = _source(report.piece)
    back = report.shape.Placement.inverse()
    places = [(back.multVec(at), length) for at, length in (
        _place(report.shape.Edges[i]) for i in edges)]
    out = []
    for obj in body.Group:
        if (obj.isDerivedFrom("PartDesign::Feature") and not getattr(obj, "Suppressed", False)
                and not obj.Shape.isNull()):
            names = _named(obj.Shape, places)
            if names:
                out.append(lambda o=obj, n=names: _bevel(body, o, n, size))
    return out[-1:] + out[:-1][:2]


def _bevel(body, after, names, size):
    """A chamfer behind a feature; what comes later goes on from there."""
    tip = body.Tip
    later = []  # fillets and chamfers that name edges of the feature
    for obj in body.Group:
        if "Base" in obj.PropertiesList and obj.isDerivedFrom("PartDesign::Feature"):
            base = obj.Base
            if isinstance(base, tuple) and base[0] == after and obj != after:
                later.append((obj, [_place(after.Shape.getElement(n)) for n in base[1]
                                    if n.startswith("Edge")], base[1]))
    body.Tip = after
    new = body.newObject("PartDesign::Chamfer", "Chamfer")
    new.Base = (after, names)
    new.Size = size
    new.recompute()
    for obj, places, old in later:
        now = _named(new.Shape, places)
        if now and len(now) == len(old):
            obj.Base = (new, now)
    body.Tip = new if tip == after else tip
    after.Visibility = new.Visibility = False
    body.Tip.Visibility = True


def _bevel_instead(piece, fillet):
    names, size = fillet.Base[1], float(fillet.Radius)
    fillet.Suppressed = True
    fillet.recompute()  # has the shape of its base now, so the edges keep their names
    _bevel(_source(piece), fillet, names, size)


def _try(report, found, ways):
    """Does the first of the ways that solves it. (new report or None, message)."""
    piece = report.piece
    doc = _source(piece).Document
    kind_before = sum(f.kind == found.kind for f in report.findings)
    bad_before = sum(f.bad for f in report.findings)
    volume = report.shape.Volume
    for way in ways:
        doc.openTransaction(tr("Print Check"))
        new = None
        try:
            way()
            doc.recompute()
            if piece.obj.Document != doc:
                piece.obj.Document.recompute()
            shape = piece.shape()
            healthy = (not shape.isNull() and shape.isValid() and len(shape.Solids) == len(
                report.shape.Solids) and .3 * volume < shape.Volume < 3 * volume
                and not any("Invalid" in o.State for o in getattr(
                    _source(piece), "Group", [_source(piece)])))
            if healthy:
                new = Report(piece)
                if (sum(f.kind == found.kind for f in new.findings) >= kind_before
                        or sum(f.bad for f in new.findings) > bad_before
                        or any(f.kind == "tips" for f in new.findings) and not any(
                            f.kind == "tips" for f in report.findings)):
                    new = None
        except Exception as err:  # the geometry does not allow it
            App.Console.PrintLog(f"FeatureFlow: {err}\n")
            new = None
        if new is not None:
            doc.commitTransaction()
            return new, ""
        doc.abortTransaction()
        doc.recompute()
    return None, tr("That did not work by itself here, and nothing was changed. Please change it "
                    "in the feature or sketch.")


# --- saving -------------------------------------------------------------------------------

def save(piece, path):
    """Writes the part as it lies on the printer: STL, 3MF or whatever the ending says."""
    import MeshPart

    shape, up = piece.shape(), piece.up()
    turn = App.Rotation(up, V(0, 0, 1))
    shape.Placement = App.Placement(V(), turn).multiply(shape.Placement)
    made = MeshPart.meshFromShape(Shape=shape.copy(True, False), LinearDeflection=.02,
                                  AngularDeflection=.17)
    box = made.BoundBox
    made.translate(-box.Center.x, -box.Center.y, -box.ZMin)
    made.write(path)
    return made
