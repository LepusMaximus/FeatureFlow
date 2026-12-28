# SPDX-License-Identifier: LGPL-2.1-or-later
"""Smart Dimension as in SolidWorks, on top of FreeCAD's own dimension tool.

FreeCAD's tool already picks the kind of dimension from the selection and the pointer.
Three things differ and are adjusted here: circles and arcs are measured from their
centers (hold Shift for the edges), the value is entered beside the pointer, and a
dimension that would over-define the sketch becomes a driven one.
"""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import relations, settings, workflow
from .catalog import tr
from .relationbar import RelationBar

Qt = QtCore.Qt
CENTER = 3
VALUE_DIALOG = "SketcherGui__InsertDatum"


def _pointer():
    return QtGui.QCursor.pos()


def _vertex(sketch, geo, pos):
    """Selection name of a point, e.g. the center of a circle."""
    if geo == -1:
        return "RootPoint"
    index = 0
    while True:
        found = sketch.getGeoVertexIndex(index)
        if found == (geo, pos):
            return f"Vertex{index + 1}"
        if found[0] == -2000:  # past the last vertex
            return None
        index += 1


def _name(sketch, entity):
    if entity.kind == "point":
        return _vertex(sketch, entity.geo, entity.pos)
    if entity.geo >= 0:
        return f"Edge{entity.geo + 1}"
    return {-1: "H_Axis", -2: "V_Axis"}.get(entity.geo, f"ExternalEdge{-entity.geo - 2}")


def _to_centers(sketch, entities):
    """The same entities with circles and arcs replaced by their centers, or None."""
    if len(entities) != 2 or not any(e.kind in relations.ROUND for e in entities):
        return None
    centers = [relations.Entity(e.geo, CENTER, "point") if e.kind in relations.ROUND else e
               for e in entities]
    if all(e.kind == "point" for e in centers):
        a, b = (sketch.getPoint(e.geo, e.pos) for e in centers)
        if (a - b).Length < 1e-6:
            return None  # concentric: the gap is what can be measured
    return centers


class DimensionHelper(QtCore.QObject):
    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._on = False
        self._dialog = None

    def start(self):
        if not self._on:
            self._on = True
            Gui.Selection.addObserver(self)
            self._window.installEventFilter(self)

    def stop(self):
        if self._on:
            self._on = False
            Gui.Selection.removeObserver(self)
            self._window.removeEventFilter(self)

    # Gui.Selection observer interface. The tool selects what was picked.
    def addSelection(self, *_args):
        sketch = workflow.edited_sketch()
        if (sketch is None or not RelationBar.tool_running()
                or QtWidgets.QApplication.keyboardModifiers() & Qt.ShiftModifier):
            return
        QtCore.QTimer.singleShot(0, self._use_centers)

    def _use_centers(self):
        sketch = workflow.edited_sketch()
        if sketch is None or not RelationBar.tool_running() or not sketch.ConstraintCount:
            return
        last = sketch.Constraints[-1]  # the unfinished dimension of the running tool
        if last.Type != "Distance" or App.getActiveTransaction() is None or last.Second == -2000:
            return
        centers = _to_centers(sketch, [
            relations.entity(sketch, last.First, last.FirstPos),
            relations.entity(sketch, last.Second, last.SecondPos)])
        names = [_name(sketch, e) for e in centers] if centers else []
        if not names or None in names:
            return
        Gui.Selection.clearSelection()
        for name in names:
            Gui.Selection.addSelection(sketch, name)
        Gui.runCommand("Sketcher_Dimension")  # starts over with this selection

    # --- value dialog ---------------------------------------------------------
    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QtCore.QEvent.ChildPolished:
            # PySide does not give the child of this event.
            dialog = self._window.findChild(
                QtWidgets.QDialog, VALUE_DIALOG, Qt.FindDirectChildrenOnly)
            if dialog is not None and dialog is not self._dialog and not dialog.isVisible():
                self._dialog = dialog
                dialog.installEventFilter(self)
        elif kind == QtCore.QEvent.Show and obj is self._dialog:
            self._dialog = None
            obj.removeEventFilter(self)
            self._prepare(obj)
        return False

    def _prepare(self, dialog):
        sketch = workflow.edited_sketch()
        driven = dialog.findChild(QtWidgets.QCheckBox, "cbDriving")
        # FreeCAD has solved already: a value here means one relation too many.
        if (sketch is not None and driven is not None and not driven.isChecked()
                and sketch.solve() == -2):
            driven.setChecked(True)
            note = QtWidgets.QLabel(
                tr("The sketch is already defined here, so this is a driven dimension."))
            note.setWordWrap(True)
            dialog.layout().addWidget(note)
        dialog.adjustSize()
        # macOS centers a modal window right after showing it, so move it once that is
        # done, and keep it from flashing up at the wrong place until then.
        at = _pointer() + QtCore.QPoint(16, 16)
        dialog.setWindowOpacity(0)
        QtCore.QTimer.singleShot(0, dialog, lambda: self._move(dialog, at))

    def _move(self, dialog, at):
        dialog.setWindowOpacity(1)
        screen = QtGui.QGuiApplication.screenAt(at) or self._window.screen()
        area = screen.availableGeometry()
        dialog.move(max(area.left(), min(at.x(), area.right() - dialog.width())),
                    at.y() if at.y() + dialog.height() + 30 < area.bottom()
                    else max(area.top(), at.y() - dialog.height() - 60))
