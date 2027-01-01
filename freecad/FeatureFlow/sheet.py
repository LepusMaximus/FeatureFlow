# SPDX-License-Identifier: LGPL-2.1-or-later
"""Sheet metal: the tools of the SheetMetal addon in the order of clicks used here.

The addon by Shai Seger and others (LGPL-2.1-or-later) makes the features and the flat
pattern; it is installed separately. Here a tool can be chosen first and asks for what it
needs. The flat pattern is a switch: it follows the part, and is saved as DXF with a layer
each for outline, cutouts and bend lines.
"""
import importlib.util
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import workflow
from .catalog import N, tr

Qt = QtCore.Qt
MODULES = ("SheetMetalBaseCmd", "SheetMetalBaseShapeCmd", "SheetMetalFromSolid", "SheetMetalCmd",
           "SheetMetalHem", "SheetMetalExtendCmd", "SheetMetalFoldCmd", "SheetMetalUnfoldCmd",
           "SheetMetalCornerReliefCmd", "SheetMetalRelief", "SheetMetalJunction",
           "SheetMetalBend", "SketchOnSheetMetalCmd", "ExtrudedCutout", "SheetMetalFormingCmd")
FACE = N("Click a flat face of the sheet to sketch on.")
# key: (label, tip, the addon's command, what it uses, what to ask for)
TOOLS = {
    "base": (N("Base Flange"),
             N("A sheet from a sketch: a closed outline becomes a flat sheet, an open line a bent "
               "profile. Starts a sketch if there is none"),
             "SheetMetal_AddBase", "sketch", ""),
    "profile": (N("Standard Profile"), N("Flat sheet, angle, channel, box and more by dimensions"),
                "SheetMetal_BaseShape", "", ""),
    "convert": (N("Convert to Sheet Metal"),
                N("Make a sheet metal part from a solid body: pick the edges to bend and to open"),
                "SheetMetal_FromSolid", "pick", N("Click a face of the body to convert.")),
    "flange": (N("Edge Flange"), N("Bend up a wall at one or more edges"),
               "SheetMetal_AddWall", "pick", N("Click an edge of the sheet. For several, select "
                                                "them with Ctrl or Cmd before the tool.")),
    "hem": (N("Hem"), N("Fold the edge over: flat, open or rolled"),
            "SheetMetal_AddHem", "pick", N("Click the edge to fold over.")),
    "extend": (N("Extend Sheet"), N("Make the sheet longer at an edge face"),
               "SheetMetal_Extrude", "pick", N("Click the narrow face at the edge of the sheet.")),
    "tab": (N("Tab"), N("Add material in the plane of the sheet from a sketch"),
            "SheetMetal_ExtendBySketch", "drawn", FACE),
    "fold": (N("Sketched Bend"), N("Bend the sheet along a line that you draw on it"),
             "SheetMetal_AddFoldWall", "drawn", FACE),
    "cut": (N("Cutout"), N("Cut a sketch through the sheet, at right angles to it"),
            "SheetMetal_AddCutout", "drawn", FACE),
    "wrap": (N("Cutout over Bends"), N("Cut a sketch that runs around the bends of the sheet"),
             "SheetMetal_SketchOnSheet", "drawn", FACE),
    "form": (N("Forming Tool"), N("Stamp the shape of another body into the sheet"),
             "SheetMetal_Forming", "pick",
             N("Click a face of the sheet, then hold Ctrl or Cmd and click a face of the tool body.")),
    "corner": (N("Corner Relief"), N("Cut free the corner where two bends meet"),
               "SheetMetal_AddCornerRelief", "pick",
               N("Click an edge of one bend, then hold Ctrl or Cmd and click one of the other.")),
    "relief": (N("Relief at a Corner"), N("Cut free a corner of a solid before it is bent"),
               "SheetMetal_AddRelief", "pick", N("Click the corner point.")),
    "rip": (N("Rip"), N("Open an edge where two walls meet"),
            "SheetMetal_AddJunction", "pick", N("Click the edge to open.")),
    "round": (N("Bend an Edge"), N("Turn a sharp edge into a bend with a radius"),
              "SheetMetal_AddBend", "pick", N("Click the sharp edge.")),
}
_loaded = False


# --- the addon ----------------------------------------------------------------------------

def available():
    return importlib.util.find_spec("SheetMetalCmd") is not None


def load():
    """Registers the commands of the addon. False if it is missing or broken."""
    global _loaded
    if _loaded or not available():
        return _loaded
    for name in MODULES:
        try:
            __import__(name)
        except Exception as err:  # one broken tool must not take the others along
            App.Console.PrintWarning(f"FeatureFlow: {name}: {err}\n")
    import SheetMetalTools

    Gui.addIconPath(SheetMetalTools.icons_path)
    _loaded = True
    return True


def install():
    """The Addon Manager installs the addon together with what it needs."""
    window = Gui.getMainWindow()
    box = QtWidgets.QMessageBox(
        QtWidgets.QMessageBox.Information, tr("Sheet Metal"),
        tr("The sheet metal tools come from the free addon SheetMetal. In the Addon Manager, "
           "search for SheetMetal, install it and restart FreeCAD."),
        QtWidgets.QMessageBox.Cancel, window)
    go = box.addButton(tr("Open Addon Manager"), QtWidgets.QMessageBox.AcceptRole)
    box.exec()
    if box.clickedButton() is go:
        Gui.runCommand("Std_AddonMgr")


def ready():
    return load() and App.ActiveDocument is not None


def _fits(name):
    """Whether the selection is what the command works on; some of them raise without one."""
    command = Gui.Command.get(name)
    try:
        return bool(command and Gui.Selection.getSelectionEx() and command.isActive())
    except Exception:
        return False


NEEDS = {"convert": "flat", "extend": "flat", "corner": "Edge", "rip": "Edge", "round": "Edge",
         "relief": "Vertex"}


def _ready(key):
    """_fits, and the right sort of element; the addon fails on others that it lets through."""
    wanted = NEEDS.get(key)
    if wanted:
        picked = [(s.Object, n) for s in Gui.Selection.getSelectionEx("", 1)
                  for n in s.SubElementNames]
        if not picked or not all(_flat_face(o, n) if wanted == "flat" else n.startswith(wanted)
                                 for o, n in picked):
            return False
    return _fits(TOOLS[key][2])


# --- asking for a selection ---------------------------------------------------------------

class Hint(QtWidgets.QLabel):
    """A line of text at the top of the 3D view."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FeatureFlow_Hint")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet("QLabel { background: rgba(24, 29, 36, 225); color: #f0f3f7;"
                           " border-radius: 8px; padding: 8px 14px; }")
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def tell(self, text, seconds=0):
        self.setText(text)
        self.adjustSize()
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if hasattr(view, "graphicsView"):
            canvas = view.graphicsView()
            at = canvas.mapTo(self.parentWidget(), QtCore.QPoint(canvas.width() // 2, 14))
            self.move(max(at.x() - self.width() // 2, 0), at.y())
        self.show()
        self.raise_()
        self._timer.stop()
        if seconds:
            self._timer.start(seconds * 1000)


class Asker(QtCore.QObject):
    """Waits until the selection fits, then goes on. Esc or another tool ends it."""

    def __init__(self, window):
        super().__init__(window)
        self.hint = Hint(window)
        self._fits = self._then = None

    def waiting(self):
        return self._then is not None

    def ask(self, text, fits, then):
        self.stop()
        self._fits, self._then = fits, then
        self._document = App.ActiveDocument
        self.hint.tell(text)
        Gui.Selection.addObserver(self)
        QtWidgets.QApplication.instance().installEventFilter(self)

    def check(self):
        """The question is over when its document is closed or left."""
        if self._then is not None and App.ActiveDocument != self._document:
            self.stop()

    def stop(self):
        if self._then is not None:
            self._fits = self._then = None
            Gui.Selection.removeObserver(self)
            QtWidgets.QApplication.instance().removeEventFilter(self)
            self.hint.hide()

    def addSelection(self, *_args):
        # Not inside of FreeCAD's own work on the click.
        QtCore.QTimer.singleShot(0, self._check)

    def _check(self):
        if self._then is None or Gui.Control.activeDialog() or not self._fits():
            return
        then = self._then
        self.stop()
        then()

    def eventFilter(self, _obj, event):
        if event.type() == QtCore.QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.stop()
            return True
        return False


_asker = None


def asker():
    global _asker
    if _asker is None:
        _asker = Asker(Gui.getMainWindow())
    return _asker


def check():
    if _asker is not None:
        _asker.check()


def stop():
    if _asker is not None:
        _asker.stop()
        _asker.hint.hide()


# --- tools --------------------------------------------------------------------------------

def run(key):
    """Starts a tool; what is missing is asked for."""
    _label, _tip, command, uses, question = TOOLS[key]
    stop()
    if not load():
        return install()
    if App.ActiveDocument is None:
        App.newDocument()
    if uses == "sketch":
        return workflow.sketch_feature(command)
    if uses == "drawn":
        return _draw(key)
    if not uses or _ready(key):
        return Gui.runCommand(command)
    asker().ask(tr(question), lambda: _ready(key), lambda: Gui.runCommand(command))


def _draw(key):
    """A tool that needs a sketch on the sheet: the open, the selected or a new one."""
    def use():
        _use_sketch(key)

    obj, sub = workflow._selection()
    if workflow.edited_sketch() or workflow.is_sketch(obj) or _flat_face(obj, sub):
        return workflow.sketch_feature(use)
    if workflow._unused_sketches():
        return workflow.sketch_feature(use)
    asker().ask(tr(FACE), lambda: _flat_face(*workflow._selection()),
                lambda: workflow.sketch_feature(use))


def _flat_face(obj, sub):
    import Part

    if obj is None or not sub.startswith("Face"):
        return False
    try:
        return isinstance(obj.Shape.getElement(sub).Surface, Part.Plane)
    except Exception:
        return False


def tip(obj):
    """The feature that stands for the sheet as it is now."""
    body = obj if obj.isDerivedFrom("PartDesign::Body") else workflow._body_of(obj)
    if body is not None:
        return body.Tip
    while True:  # without a body each feature takes the one before
        later = [o for o in obj.InList if type(getattr(o, "Proxy", None)).__name__ != "SMUnfold"
                 and _base(o) is obj]
        if not later:
            return obj
        obj = later[-1]


def _base(obj):
    link = getattr(obj, "baseObject", None)
    return link[0] if isinstance(link, tuple) else None


def _face_of(sketch):
    """(object, face name) of the sheet's face that a sketch lies on."""
    import Part

    support = [o for o, _names in sketch.AttachmentSupport] if hasattr(
        sketch, "AttachmentSupport") else []
    body = workflow._body_of(sketch)
    if body is not None:
        target = body.Tip
    else:
        target = tip(support[0]) if support else None
    if target is None or not target.isDerivedFrom("Part::Feature"):
        return None
    normal = sketch.Placement.Rotation.multVec(App.Vector(0, 0, 1))
    middle = sketch.Shape.BoundBox.Center
    found = []
    for i, face in enumerate(target.Shape.Faces, 1):
        if not isinstance(face.Surface, Part.Plane):
            continue
        axis = face.normalAt(0, 0)
        if (axis.cross(normal).Length < 1e-6
                and abs((face.CenterOfMass - middle).dot(normal)) < 1e-4):
            away = face.distToShape(sketch.Shape)[0]
            found.append((round(away, 6), -face.Area, f"Face{i}"))
    return (target, min(found)[2]) if found else None


def _use_sketch(key):
    """Selects sheet face and sketch in the way that the addon's command wants."""
    command = TOOLS[key][2]
    sketch = workflow._selection()[0]
    place = _face_of(sketch) if workflow.is_sketch(sketch) else None
    if place is None:
        return asker().hint.tell(tr("The sketch has to lie on a flat face of the sheet."), 8)
    Gui.Selection.clearSelection()
    if key == "tab":  # it finds the face by itself, by what the sketch is attached to
        if sketch.AttachmentSupport[:1] != [(place[0], (place[1],))]:
            sketch.AttachmentSupport = [(place[0], (place[1],))]
            App.ActiveDocument.recompute()
        Gui.Selection.addSelection(sketch)
    else:
        Gui.Selection.addSelection(place[0], place[1])
        Gui.Selection.addSelection(sketch)
    if not _fits(command):
        return asker().hint.tell(tr("This sketch does not fit the tool."), 8)
    Gui.runCommand(command)


# --- flat pattern -------------------------------------------------------------------------

def _is_flat(obj):
    return type(getattr(obj, "Proxy", None)).__name__ == "SMUnfold"


def _owner(obj):
    """The body, or without one the last feature: what is shown and hidden."""
    if _is_flat(obj):
        obj = obj.baseObject[0]
    return obj if obj.isDerivedFrom("PartDesign::Body") else workflow._body_of(obj) or tip(obj)


def _is_sheet(obj):
    """Whether a feature of the addon made it, or one before it."""
    seen = set()
    while obj is not None and obj not in seen:
        seen.add(obj)
        module = type(getattr(obj, "Proxy", None)).__module__
        if module in MODULES or module.startswith("SheetMetal"):
            return True
        obj = getattr(obj, "BaseFeature", None) or _base(obj)
    return False


def sheet():
    """The sheet metal part to unfold: selected, active, shown, or the only one."""
    doc = App.ActiveDocument
    if doc is None:
        return None
    obj = workflow._selection()[0]
    if obj is not None and not workflow.is_sketch(obj) and workflow.shape(obj) is not None:
        return _owner(obj)
    view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
    body = view.getActiveObject("pdbody") if hasattr(view, "getActiveObject") else None
    if body is not None and body.Document == doc and _is_sheet(body.Tip):
        return body
    found = []
    for obj in doc.Objects:
        if not _is_flat(obj) and _is_sheet(obj) and _owner(obj) not in found:
            found.append(_owner(obj))
    shown = [o for o in found if o.Visibility or flat_showing(o)]
    return (shown or found or [None])[0]


def flat_of(owner):
    """The flat pattern that belongs to a part."""
    return next((o for o in owner.Document.Objects if _is_flat(o) and _owner(o) == owner), None)


def flat_showing(owner):
    flat = flat_of(owner)
    return flat is not None and flat.Visibility


def _largest(shape):
    """The face to unfold from: the largest one, on the side seen in the isometric view."""
    import Part

    faces = [(f, f"Face{i}") for i, f in enumerate(shape.Faces, 1)
             if isinstance(f.Surface, Part.Plane)]
    if not faces:
        return None
    most, seen = max(f.Area for f, _n in faces), App.Vector(1, -1, 1.5)
    return max((round(f.normalAt(0, 0).dot(seen), 6), f.Area, name)
               for f, name in faces if f.Area > .75 * most)[2]


def _fresh(flat, owner):
    """Lets the flat pattern start at the part as it is now."""
    last = tip(owner)
    name = _largest(last.Shape)
    if name is None:
        raise ValueError(tr("The part has no flat face."))
    base = (owner, [f"{last.Name}.{name}"]) if owner != last else (last, [name])
    if flat.baseObject[0] != base[0] or list(flat.baseObject[1]) != base[1]:
        flat.baseObject = base
    flat.touch()
    owner.Document.recompute()
    if not flat.isValid() or flat.Shape.isNull() or not flat.Shape.Solids:
        raise ValueError(flat.getStatusString())
    # The unfolder also returns something for parts that are no sheets; bending keeps the volume.
    if abs(flat.Shape.Volume / last.Shape.Volume - 1) > .25:
        raise ValueError("no sheet of even thickness")
    _lay_sketches(flat, last.Shape.getElement(name))


def _lay_sketches(flat, root):
    """Puts outline and bend lines onto the flat part; the addon leaves them at the origin."""
    try:
        from SheetMetalNewUnfolder import SketchExtraction

        outline = SketchExtraction.extract_manually(flat.Shape, root.normalAt(0, 0))[0]
        place = App.Placement(SketchExtraction.move_to_origin(outline, root).inverse())
    except Exception:  # they are right all the same, only elsewhere
        return
    for _layer, sketch in _sketches(flat):
        sketch.Placement = place
        sketch.recompute()
    flat.purgeTouched()


def unfold(owner):
    """The up-to-date flat pattern of a part; made if there is none."""
    import SheetMetalTools
    import SheetMetalUnfoldCmd as unfolding

    doc, flat = owner.Document, flat_of(owner)
    doc.openTransaction(tr("Flat Pattern"))
    try:
        if flat is None:
            last = tip(owner)
            face = _largest(last.Shape)
            if face is None:
                raise ValueError(tr("The part has no flat face."))
            flat = doc.addObject("Part::FeaturePython", owner.Name + "_Unfold")
            # The addon finds its sketches again only by a label that is a valid name.
            flat.Label = owner.Name + "_Flat"
            unfolding.SMUnfold(flat, last, [face])
            unfolding.SMUnfoldViewProvider(flat.ViewObject)
            flat.GenerateSketch = flat.SeparateSketchLayers = True
            SheetMetalTools.SetViewConfig(flat, SheetMetalTools.GetViewConfig(last))
            flat.Visibility = False
        _fresh(flat, owner)
    except Exception:
        doc.abortTransaction()
        doc.recompute()
        raise
    doc.commitTransaction()
    return flat


def _sketches(flat):
    """(layer, sketch) of outline, cutouts, bend lines and bend angles."""
    found = [flat.Document.getObject(n) for n in flat.UnfoldSketches]
    out = []
    for sketch in found:
        if sketch is not None:
            name = sketch.Label
            out.append(("BEND_TEXT" if "Label" in name else "BEND" if "Bend" in name
                        else "CUTOUT" if "Intern" in name or "Hole" in name else "OUTLINE", sketch))
    return out


def size(flat):
    """(length, width, thickness) of the blank."""
    box = App.BoundBox()
    for layer, sketch in _sketches(flat):
        if layer == "OUTLINE":
            shape = sketch.Shape.copy()
            shape.transformShape(sketch.Placement.inverse().toMatrix())
            box.add(shape.BoundBox)
    top = max((f.Area for f in flat.Shape.Faces), default=0)
    sides = sorted((box.XLength, box.YLength), reverse=True)
    return sides[0], sides[1], flat.Shape.Volume / top if top else 0


def _number(value):
    shown = QtCore.QLocale().toString(float(value), "f", 2)
    point = QtCore.QLocale().decimalPoint()
    return shown.rstrip("0").rstrip(point) if point in shown else shown


def _failed(err):
    asker().hint.tell(tr("The part cannot be unfolded. It needs the same thickness everywhere and "
                         "an open seam where walls meet."), 12)
    App.Console.PrintWarning(f"FeatureFlow: {err}\n")


def toggle_flat():
    """Shows the flat pattern in the place of the part, and back again."""
    stop()
    owner = sheet()
    if owner is None:
        return asker().hint.tell(tr("There is no sheet metal part yet."), 8)
    flat = flat_of(owner)
    if flat is not None and flat.Visibility:
        flat.Visibility = False
        owner.Visibility = True
        if owner.isDerivedFrom("PartDesign::Body") and owner.Tip:
            owner.Tip.Visibility = True
        return
    try:
        flat = unfold(owner)
    except Exception as err:
        return _failed(err)
    owner.Visibility = False
    flat.Visibility = True
    Gui.Selection.clearSelection()
    Gui.SendMsgToActiveView("ViewFit")
    length, width, thick = size(flat)
    asker().hint.tell(tr("Blank {} × {} mm, {} mm thick, K-factor {}").format(
        _number(length), _number(width), _number(thick), _number(flat.KFactor)), 15)


def edit_flat():
    """The addon's panel with K-factor, material table and bend lines."""
    stop()
    owner = sheet()
    if owner is None:
        return asker().hint.tell(tr("There is no sheet metal part yet."), 8)
    if not flat_showing(owner):
        toggle_flat()
    flat = flat_of(owner)
    if flat is not None:
        Gui.ActiveDocument.setEdit(flat)


def save_dxf():
    stop()
    owner = sheet()
    if owner is None:
        return asker().hint.tell(tr("There is no sheet metal part yet."), 8)
    try:
        flat = unfold(owner)
    except Exception as err:
        return _failed(err)
    folder = os.path.dirname(owner.Document.FileName) or os.path.expanduser("~")
    path, _kind = QtWidgets.QFileDialog.getSaveFileName(
        Gui.getMainWindow(), tr("Save DXF"), os.path.join(folder, owner.Label + ".dxf"),
        "DXF (*.dxf)")
    if path:
        write_dxf(flat, path if path.lower().endswith(".dxf") else path + ".dxf")
        asker().hint.tell(tr("Saved: {}").format(os.path.basename(path)), 8)


LAYERS = {"OUTLINE": (7, "CONTINUOUS"), "CUTOUT": (1, "CONTINUOUS"), "BEND": (5, "DASHED"),
          "BEND_TEXT": (3, "CONTINUOUS")}


def write_dxf(flat, path):
    """Plain DXF of release 12 in mm, which every laser and punching machine reads."""
    import Part

    out = [(0, "SECTION"), (2, "HEADER"), (9, "$ACADVER"), (1, "AC1009"), (9, "$INSUNITS"),
           (70, 4), (0, "ENDSEC"), (0, "SECTION"), (2, "TABLES"),
           (0, "TABLE"), (2, "LTYPE"), (70, 2),
           (0, "LTYPE"), (2, "CONTINUOUS"), (70, 0), (3, "Solid"), (72, 65), (73, 0), (40, 0.),
           (0, "LTYPE"), (2, "DASHED"), (70, 0), (3, "Dashed"), (72, 65), (73, 2), (40, 5.),
           (49, 3.), (49, -2.), (0, "ENDTAB"), (0, "TABLE"), (2, "LAYER"), (70, len(LAYERS))]
    for name, (color, line) in LAYERS.items():
        out += [(0, "LAYER"), (2, name), (70, 0), (62, color), (6, line)]
    out += [(0, "ENDTAB"), (0, "ENDSEC"), (0, "SECTION"), (2, "ENTITIES")]

    def point(at, first=10):
        return [(first, at.x), (first + 10, at.y), (first + 20, 0.)]

    for layer, sketch in _sketches(flat):
        turn = sketch.Placement.inverse()
        for edge in sketch.Shape.Edges:
            edge = edge.copy()
            edge.transformShape(turn.toMatrix())
            curve, head = edge.Curve, [(8, layer)]
            ends = [v.Point for v in edge.Vertexes]
            if isinstance(curve, Part.Line):
                out += [(0, "LINE"), *head, *point(ends[0]), *point(ends[-1], 11)]
            elif isinstance(curve, Part.Circle) and len(ends) < 2:
                out += [(0, "CIRCLE"), *head, *point(curve.Center), (40, curve.Radius)]
            elif isinstance(curve, Part.Circle):
                from math import atan2, degrees

                middle = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
                angles = [degrees(atan2(p.y - curve.Center.y, p.x - curve.Center.x)) % 360
                          for p in (edge.valueAt(edge.FirstParameter), middle,
                                    edge.valueAt(edge.LastParameter))]
                start, half, end = angles
                if (half - start) % 360 > (end - start) % 360:  # DXF arcs run left around
                    start, end = end, start
                out += [(0, "ARC"), *head, *point(curve.Center), (40, curve.Radius),
                        (50, start), (51, end)]
            else:
                out += [(0, "POLYLINE"), *head, (66, 1), *point(App.Vector()), (70, 0)]
                for at in edge.discretize(Deflection=.01):
                    out += [(0, "VERTEX"), *head, *point(at)]
                out += [(0, "SEQEND"), *head]
    out += [(0, "ENDSEC"), (0, "EOF")]
    with open(path, "w", encoding="ascii", newline="\r\n") as file:
        for code, value in out:
            file.write(f"{code}\n{value:.6f}\n" if isinstance(value, float) else f"{code}\n{value}\n")
