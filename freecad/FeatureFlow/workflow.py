# SPDX-License-Identifier: LGPL-2.1-or-later
"""Sketch and feature order.

* Sketch on a plane or face starts a sketch; a second click leaves it.
* A sketch feature picked inside a sketch closes it and uses it.
* A sketch feature picked with no sketch starts one and continues afterwards.
"""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore

from . import settings
from .catalog import command, tr

PLANES = ("App::Plane", "PartDesign::Plane", "Part::DatumPlane")
_pending = None  # feature command to run when the sketch being drawn is left


def is_sketch(obj):
    return obj is not None and obj.isDerivedFrom("Sketcher::SketchObject")


def shape(obj):
    """The object's own shape, or None. Not everything called Shape is one: a mesh of the FEM
    workbench links to its part there."""
    found = getattr(obj, "Shape", None)
    return found if hasattr(found, "isNull") and not found.isNull() else None


def edited_sketch():
    gui_doc = Gui.ActiveDocument
    vobj = gui_doc.getInEdit() if gui_doc else None
    obj = getattr(vobj, "Object", None)
    return obj if is_sketch(obj) else None


def _selection():
    """First selected (object, subelement name), resolved through bodies."""
    selected = Gui.Selection.getSelectionEx("", 1)
    if not selected:
        return None, ""
    names = selected[0].SubElementNames
    return selected[0].Object, names[0] if names else ""


def _is_support(obj, sub):
    if obj is None:
        return False
    return obj.isDerivedFrom(PLANES[0]) or obj.TypeId in PLANES or sub.startswith("Face")


def _body_of(obj):
    for parent in obj.InList:
        if parent.isDerivedFrom("PartDesign::Body"):
            return parent
    return None


def ensure_body(support=None):
    """Active body, else the selection's or only body, else a new one."""
    doc = App.ActiveDocument or App.newDocument()
    view = Gui.ActiveDocument.ActiveView
    if not hasattr(view, "getActiveObject"):
        return None
    body = view.getActiveObject("pdbody")
    if body is not None and body.Document == doc:
        return body
    body = _body_of(support) if support is not None else None
    if body is None:
        bodies = [o for o in doc.Objects if o.isDerivedFrom("PartDesign::Body")]
        if len(bodies) == 1:
            body = bodies[0]
        elif bodies:
            App.Console.PrintWarning(
                tr("Several bodies exist. Double-click the one to work on.") + "\n"
            )
            return None
    if body is None:
        doc.openTransaction("Create body")
        body = doc.addObject("PartDesign::Body", "Body")
        doc.commitTransaction()
        doc.recompute()
    view.setActiveObject("pdbody", body)
    return body


def _unused_sketches():
    view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
    body = view.getActiveObject("pdbody") if hasattr(view, "getActiveObject") else None
    if body is None:
        return []
    return [
        o for o in body.Group
        if is_sketch(o) and o.GeometryCount
        and all(p.isDerivedFrom("App::GeoFeatureGroupExtension") or p == body
                or p.TypeId == "App::DocumentObjectGroup" for p in o.InList)
    ]


def leave_sketch():
    if command("Sketcher_LeaveSketch").isActive():
        Gui.runCommand("Sketcher_LeaveSketch")
    else:
        Gui.ActiveDocument.resetEdit()


def start_sketch():
    """Edit the selected sketch, or start one on the selected plane or face."""
    obj, sub = _selection()
    if is_sketch(obj):
        Gui.ActiveDocument.setEdit(obj)
        return
    if ensure_body(obj) is None:
        return
    # With no support selected this command asks for the plane itself.
    command("PartDesign_NewSketch")
    Gui.runCommand("PartDesign_NewSketch")


def toggle_sketch():
    global _pending
    if edited_sketch():
        leave_sketch()
    else:
        _pending = None
        start_sketch()


def _select_only(obj):
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(obj)


def _use(feature):
    """Goes on with the selected sketch: a command, or a function."""
    if callable(feature):
        feature()
    else:
        Gui.runCommand(feature)


def sketch_feature(feature):
    """Run a command or function that consumes a sketch."""
    global _pending
    if not callable(feature):
        command(feature)
    sketch = edited_sketch()
    if sketch:
        _pending = feature
        leave_sketch()  # sketch_left() continues
        return
    _pending = None
    obj, sub = _selection()
    if is_sketch(obj):
        _use(feature)
        return
    if not _is_support(obj, sub):
        unused = _unused_sketches()
        if unused:
            _select_only(unused[-1])
            _use(feature)
            return
    _pending = feature
    start_sketch()


def sketch_left(sketch):
    """Called by the controller once a sketch has been closed."""
    global _pending
    feature, _pending = _pending, None
    if feature is None:
        return
    name, doc_name = sketch.Name, sketch.Document.Name

    def proceed():
        doc = App.listDocuments().get(doc_name)
        obj = doc.getObject(name) if doc else None
        if obj is None or not obj.GeometryCount or edited_sketch():
            return
        _select_only(obj)
        _use(feature)

    # Let FreeCAD finish leaving edit mode first.
    QtCore.QTimer.singleShot(0, proceed)


class NewDocuments:
    """Lets new documents keep references to edges and faces when a dimension changes.

    FreeCAD 1.1 shortens the names of edges by default, and the short ones are not the same after
    a change: a fillet at a corner of a plate fails as soon as the plate gets another length.
    Files that are opened keep their own setting, see keep_references().
    """

    def slotCreatedDocument(self, doc):
        if settings.get("KeepNames") and hasattr(doc, "UseHasher"):
            doc.UseHasher = False


def can_keep_references():
    return bool(App.ActiveDocument and getattr(App.ActiveDocument, "UseHasher", False))


def keep_references():
    """The same for a file made before, or without FeatureFlow."""
    doc = App.ActiveDocument
    broken = [o.Label for o in doc.Objects if not o.isValid()]
    if Gui.Control.activeDialog() or Gui.ActiveDocument.getInEdit():
        text = tr("Close the open sketch or dialog first.")
    elif broken:
        text = tr("Repair these first: {}. Then choose this again.").format(", ".join(broken))
    else:
        doc.UseHasher = False
        for obj in doc.Objects:
            obj.touch()
        doc.recompute(None, True)
        text = tr("Fillets and other features now keep their edges when a dimension changes. "
                  "Save the file to keep it that way.")
    Gui.getMainWindow().statusBar().showMessage(text, 10000)


def cancel_pending():
    global _pending
    _pending = None


def normal_to():
    if edited_sketch():
        Gui.runCommand("Sketcher_ViewSketch")
    elif Gui.Selection.getSelectionEx():
        Gui.runCommand("Std_AlignToSelection")
