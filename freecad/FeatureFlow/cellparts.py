# SPDX-License-Identifier: LGPL-2.1-or-later
"""Standard parts for robot cells: belts, indexing tables, light barriers, cameras, carriers, workpieces
and covers.

Each is one object that keeps its sizes, so that they can be changed later. Its origin is on
the floor below its middle; parts run along X. Workpieces and carriers begin at their lower side.
"""
import json

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtWidgets

from . import robot, simulation
from .catalog import N, tr

V = App.Vector
PART = "FeatureFlowStandard"
DARK, STEEL, FRAME = (.10, .11, .13), (.62, .65, .70), (.34, .37, .42)
TRAY, YELLOW, LIGHT = (.30, .42, .62), (.95, .72, .12), (.90, .91, .93)
# kind: (title, [(name, title, usual, lowest, highest)]), in mm; angles in degrees
KINDS = {
    "belt": (N("Conveyor Belt"), [
        ("length", N("Length"), 1000., 150., 20000.), ("width", N("Width"), 300., 30., 3000.),
        ("height", N("Height"), 60., 46., 3000.)]),
    "light": (N("Light Barrier"), [
        ("width", N("Width of the belt"), 300., 30., 3000.),
        ("height", N("Height of the belt"), 60., 20., 3000.)]),
    "camera": (N("Camera on a Stand"), [
        ("width", N("Width"), 600., 150., 5000.), ("height", N("Height of the lens"), 850., 100., 5000.),
        ("angle", N("Angle of view"), 29., 3., 120.)]),
    "carrier": (N("Carrier"), [
        ("length", N("Length"), 290., 20., 3000.), ("width", N("Width"), 170., 20., 3000.),
        ("height", N("Height"), 15., 2., 500.)]),
    "part": (N("Workpiece"), [
        ("length", N("Length"), 230., 10., 3000.), ("width", N("Width"), 110., 5., 3000.),
        ("height", N("Height"), 10., 1., 500.)]),
    "bush": (N("Turned Part"), [
        ("flange", N("Diameter of the flange"), 40., 4., 1000.),
        ("thick", N("Height of the flange"), 8., 1., 500.),
        ("hub", N("Diameter of the hub"), 24., 3., 1000.),
        ("height", N("Height"), 30., 2., 1000.),
        ("bore", N("Diameter of the bore"), 12., 0., 900.)]),
    "table": (N("Indexing Table"), [
        ("diameter", N("Diameter"), 600., 100., 5000.),
        ("stops", N("Number of stops"), 8., 2., 60.),
        ("feed", N("Feed for each step"), 45., -360., 360.),
        ("time", N("Time for each step"), .6, .1, 20.),
        ("height", N("Height of the plate"), 120., 50., 3000.),
        ("nest", N("Diameter of a place"), 50., 5., 1000.),
        ("seat", N("Height of the places"), 40., 5., 500.)]),
    "cover": (N("Cover over a Belt"), [
        ("length", N("Length"), 300., 30., 5000.), ("width", N("Width of the belt"), 300., 30., 3000.),
        ("height", N("Height"), 135., 30., 3000.)]),
}
UNITS = {"angle": ("°", 1), "stops": ("", 0), "feed": ("°", 2), "time": (" s", 2)}  # others are in mm
NUMBERED = {"belt", "light", "camera", "table"}  # several of them are told apart by a number


def usual(kind):
    return {key: value for key, _title, value, _low, _high in KINDS[kind][1]}


def box(x, y, z, a, b, c):
    """A box over the middle of its lower side."""
    import Part

    return Part.makeBox(a, b, c, V(x - a / 2, y - b / 2, z))


def plate(a, b, c, r):
    body = box(0, 0, 0, a, b, c)
    return body.makeFillet(r, [e for e in body.Edges if abs(e.tangentAt(e.FirstParameter).z) > .9])


def _belt(s):
    import Part

    r, half, width, top = 22., s["length"] / 2, s["width"], s["height"]
    body = box(0, 0, top - 2 * r, s["length"] - 2 * r, width, 2 * r)
    for x in (r - half, half - r):
        body = body.fuse(Part.makeCylinder(r, width, V(x, -width / 2, top - r), V(0, 1, 0)))
    out = [(body.removeSplitter(), DARK)]
    foot = max(half - 120, half / 2)
    for side in (-1, 1):  # below the belt, so that they hide nothing from a camera
        y = side * (width / 2 + 9)
        out.append((box(0, y, top - 34, s["length"] - 60, 16, 30), STEEL))
        out += [(box(x, y, 0, 40, 16, top - 34), FRAME) for x in (-foot, foot)]
    return out


def _light(s):
    out = []
    for side in (-1, 1):
        y = side * (s["width"] / 2 + 30)
        out += [(box(0, y, 0, 14, 10, s["height"] - 6), FRAME),
                (box(0, y, s["height"] - 6, 24, 16, 28), YELLOW)]
    return out


def _camera(s):
    import Part

    high, side = s["height"], s["width"] / 2
    return [(box(0, side, 0, 40, 40, high + 112), FRAME),
            (box(0, (side - 20) / 2, high + 72, 40, side - 20, 40), FRAME),
            (box(0, 0, high + 20, 64, 64, 52), DARK),
            (Part.makeCylinder(24, 20, V(0, 0, high + 3)), STEEL)]


def _carrier(s):
    size = s["length"], s["width"], s["height"]
    return [(plate(*size, min(12., .2 * min(size[:2]))), TRAY)]


def _part(s):
    size = s["length"], s["width"], s["height"]
    return [(plate(*size, min(.5, .05 * min(size[:2]))), LIGHT)]


def _bush(s):
    import Part

    high, thick = s["height"], min(s["thick"], s["height"])
    hub, flange = s["hub"], max(s["flange"], s["hub"])
    body = Part.makeCylinder(flange / 2, thick)
    if high > thick:
        body = body.fuse(Part.makeCylinder(hub / 2, high)) if hub < flange else (
            Part.makeCylinder(flange / 2, high))
    if 0 < s["bore"] < hub - 1:
        body = body.cut(Part.makeCylinder(s["bore"] / 2, high + 2, V(0, 0, -1)))
    return [(body.removeSplitter(), STEEL)]


def _table(s):
    from . import celltable

    return celltable.whole(s)


def _cover(s):
    out = [(box(0, 0, s["height"], s["length"], s["width"] + 60, 8), STEEL)]
    for side in (-1, 1):
        out.append((box(0, side * (s["width"] / 2 + 26), 0, s["length"], 8, s["height"]), STEEL))
    return out


_MAKE = {"belt": _belt, "light": _light, "camera": _camera, "carrier": _carrier, "cover": _cover,
         "part": _part, "bush": _bush, "table": _table}


def data(obj):
    """{kind, sizes} of a standard part, or None for anything else."""
    text = getattr(obj, PART, "")
    return json.loads(text) if text else None


def sizes(obj):
    """All sizes of a standard part, also those that it did not have when it was made."""
    info = data(obj)
    return dict(usual(info["kind"]), **info["sizes"])


def beam(obj):
    """How high above its foot the light of a light barrier is."""
    return sizes(obj)["height"] + 7


def _keep(obj, kind, sizes):
    if PART not in obj.PropertiesList:
        obj.addProperty("App::PropertyString", PART, "FeatureFlow")
        obj.setEditorMode(PART, 2)
    place = App.Placement(obj.Placement)
    robot._dress(obj, _MAKE[kind](sizes))
    obj.Placement = place
    setattr(obj, PART, json.dumps({"kind": kind, "sizes": sizes}, sort_keys=True))


def add(doc, kind, sizes=None, place=(0, 0, 0), label=None, turn=0.):
    obj = doc.addObject("Part::Feature", kind.capitalize())
    if label is None:
        label, taken = tr(KINDS[kind][0]), {o.Label for o in doc.Objects}
        if kind in NUMBERED:
            label = tr("Camera") if kind == "camera" else label
            label = next(f"{label} {n}" for n in range(1, 1000) if f"{label} {n}" not in taken)
    obj.Label = label
    _keep(obj, kind, dict(usual(kind), **(sizes or {})))
    obj.Placement = App.Placement(V(*place), App.Rotation(V(0, 0, 1), turn))
    # Without drawn edges: a real camera does not see such lines either.
    obj.ViewObject.DisplayMode = "Shaded"
    return obj


class Sizes(QtWidgets.QDialog):
    """Sizes of a standard part and where it stands."""

    def __init__(self, parent, kind, sizes, place=None):
        super().__init__(parent)
        title, rows = KINDS[kind]
        self.setWindowTitle(tr(title))
        form, self.fields, self.spots = QtWidgets.QFormLayout(self), {}, []
        for key, name, _value, low, high in rows:
            self.fields[key] = self._field(form, tr(name), sizes[key], low, high, *UNITS.get(
                key, (" mm", 1)))
        place = place or App.Placement()
        self.place, angle = place, place.Rotation.toEuler()[0]
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.HLine)
        form.addRow(line)
        for name, value in zip("XYZ", place.Base):
            self.spots.append(self._field(form, name, value, -1e5, 1e5))
        self.spots.append(self._field(form, tr("Turned by"), angle, -360, 360, "°"))
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    @staticmethod
    def _field(form, name, value, low, high, unit=" mm", digits=1):
        field = QtWidgets.QDoubleSpinBox()
        field.setDecimals(digits)
        field.setRange(low, high)
        field.setSuffix(unit)
        field.setValue(value)
        form.addRow(name, field)
        return field

    def sizes(self):
        return {key: field.value() for key, field in self.fields.items()}

    def placement(self):
        """Only what was changed, so that nothing is rounded."""
        out, euler = App.Placement(self.place), self.place.Rotation.toEuler()
        now = [f.value() for f in self.spots]
        out.Base = V(*(new if abs(new - old) > .06 else old
                       for new, old in zip(now, self.place.Base)))
        if abs(now[3] - euler[0]) > .06:
            out.Rotation = App.Rotation(now[3], *euler[1:])
        return out


def insert(kind):
    """Asks for the sizes and the place of a new part; both suit what is there already."""
    from . import cellplan, controller, tableplan

    if kind == "table":  # planned as a whole: also what happens at its stops
        return tableplan.open_()
    doc = App.ActiveDocument or App.newDocument()
    owner = next((o for o in [controller.instance().robots().owner()] if o in robot.robots()), None)
    picked = chosen()
    belt = picked if picked is not None and data(picked)["kind"] == "belt" else None
    sizes_, place = cellplan.fitting(owner, kind, doc, belt)
    dialog = Sizes(Gui.getMainWindow(), kind, sizes_, place)
    if not dialog.exec():
        return None

    def make():
        obj = add(doc, kind, dialog.sizes())
        obj.Placement = dialog.placement()
        return obj

    obj = simulation._undoable(doc, tr(KINDS[kind][0]), make)
    Gui.Selection.clearSelection()
    controller.instance().robots().refresh()
    return obj


def chosen():
    found = Gui.Selection.getSelection()
    return found[0] if len(found) == 1 and (data(found[0]) or {}).get("kind") in KINDS else None


def resize(obj):
    """New sizes. What is not asked for stays as it is."""
    from . import controller, tableplan

    kind = data(obj)["kind"]
    if kind == "table":
        return tableplan.open_(obj)
    dialog = Sizes(Gui.getMainWindow(), kind, sizes(obj), obj.Placement)
    if dialog.exec():
        def make():
            _keep(obj, kind, dict(sizes(obj), **dialog.sizes()))
            obj.Placement = dialog.placement()

        simulation._undoable(obj.Document, obj.Label, make)
        controller.instance().robots().refresh()
    return None
