# SPDX-License-Identifier: LGPL-2.1-or-later
"""Standard parts for robot cells: belts, light barriers, cameras, carriers and covers.

Each is one object that keeps its sizes, so that they can be changed later. Its origin is on
the floor below its middle; parts run along X.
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
TRAY, YELLOW = (.30, .42, .62), (.95, .72, .12)
# kind: (title, [(name, title, usual, lowest, highest)]), all in mm
KINDS = {
    "belt": (N("Conveyor Belt"), [
        ("length", N("Length"), 1000., 150., 20000.), ("width", N("Width"), 300., 30., 3000.),
        ("height", N("Height"), 60., 46., 3000.)]),
    "light": (N("Light Barrier"), [
        ("width", N("Width of the belt"), 300., 30., 3000.),
        ("height", N("Height of the belt"), 60., 20., 3000.)]),
    "camera": (N("Camera on a Stand"), [
        ("width", N("Width"), 600., 150., 5000.), ("height", N("Height of the lens"), 850., 100., 5000.)]),
    "carrier": (N("Carrier"), [
        ("length", N("Length"), 290., 20., 3000.), ("width", N("Width"), 170., 20., 3000.),
        ("height", N("Height"), 15., 2., 500.)]),
    "cover": (N("Cover over a Belt"), [
        ("length", N("Length"), 300., 30., 5000.), ("width", N("Width of the belt"), 300., 30., 3000.),
        ("height", N("Height"), 135., 30., 3000.)]),
}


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


def _cover(s):
    out = [(box(0, 0, s["height"], s["length"], s["width"] + 60, 8), STEEL)]
    for side in (-1, 1):
        out.append((box(0, side * (s["width"] / 2 + 26), 0, s["length"], 8, s["height"]), STEEL))
    return out


_MAKE = {"belt": _belt, "light": _light, "camera": _camera, "carrier": _carrier, "cover": _cover}


def data(obj):
    """{kind, sizes} of a standard part, or None for anything else."""
    text = getattr(obj, PART, "")
    return json.loads(text) if text else None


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
    obj.Label = label or tr(KINDS[kind][0])
    _keep(obj, kind, dict(usual(kind), **(sizes or {})))
    obj.Placement = App.Placement(V(*place), App.Rotation(V(0, 0, 1), turn))
    # Without drawn edges: a real camera does not see such lines either.
    obj.ViewObject.DisplayMode = "Shaded"
    return obj


class Sizes(QtWidgets.QDialog):
    def __init__(self, parent, kind, sizes):
        super().__init__(parent)
        title, rows = KINDS[kind]
        self.setWindowTitle(tr(title))
        form, self.fields = QtWidgets.QFormLayout(self), {}
        for key, name, _value, low, high in rows:
            self.fields[key] = field = QtWidgets.QDoubleSpinBox()
            field.setDecimals(1)
            field.setRange(low, high)
            field.setSuffix(" mm")
            field.setValue(sizes[key])
            form.addRow(tr(name), field)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def sizes(self):
        return {key: field.value() for key, field in self.fields.items()}


def insert(kind):
    """Asks for the sizes and puts a new part at the origin."""
    dialog = Sizes(Gui.getMainWindow(), kind, usual(kind))
    if not dialog.exec():
        return None
    doc = App.ActiveDocument or App.newDocument()
    obj = simulation._undoable(doc, tr(KINDS[kind][0]), lambda: add(doc, kind, dialog.sizes()))
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(obj)
    return obj


def chosen():
    found = Gui.Selection.getSelection()
    return found[0] if len(found) == 1 and data(found[0]) else None


def resize(obj):
    info = data(obj)
    dialog = Sizes(Gui.getMainWindow(), info["kind"], info["sizes"])
    if dialog.exec():
        simulation._undoable(obj.Document, obj.Label, lambda: _keep(
            obj, info["kind"], dialog.sizes()))
