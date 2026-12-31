# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tool on a drawing: choose an edge or a zero point, then click everything to measure.

It makes ordinate dimensions, or parallel ones that all start at the chosen edge. Each is
a dimension of its own afterwards.
"""
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import drawdims, drawing, drawlayout
from .catalog import N, tr

Qt = QtCore.Qt
_EPS = 2e-3
KINDS = {"ordinate": N("Ordinate Dimensions"), "baseline": N("Dimensions from an Edge")}


def _spot(sight, entity):
    """(axes it can be measured along, points to measure from), or None."""
    if entity.kind == "line":
        a, b = sight.ends(entity.name)
        if abs(a[0] - b[0]) < _EPS:
            return (0,), [a, b]
        if abs(a[1] - b[1]) < _EPS:
            return (1,), [a, b]
        return None
    if entity.kind == "curve":
        return None
    point = drawdims._spot(sight, entity)
    return ((0, 1), [point]) if point else None


def can_start(sight, entity):
    return _spot(sight, entity) is not None


class Tool(QtCore.QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.kind = None
        self.text = ""
        self._page = self._view = self._datum = None
        self._sides = {}
        self._widget = None
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self.take)
        self.hint = QtWidgets.QFrame(window)
        self.hint.setObjectName("FeatureFlow_ToolHint")
        self.hint.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.hint.setStyleSheet(  # themes make frames see-through
            "#FeatureFlow_ToolHint { background: palette(window); border: 1px solid palette(mid);"
            " border-radius: 6px; }")
        row = QtWidgets.QHBoxLayout(self.hint)
        row.setContentsMargins(10, 4, 4, 4)
        self.label = QtWidgets.QLabel()
        row.addWidget(self.label)
        self.done = QtWidgets.QToolButton()
        self.done.setText(tr("Done"))
        self.done.setFocusPolicy(Qt.NoFocus)
        self.done.clicked.connect(self.stop)
        row.addWidget(self.done)
        self.hint.hide()

    def running(self):
        return self.kind is not None

    # --- start and end ------------------------------------------------------------
    def start(self, kind, entities=None):
        self.stop()
        page = drawing.active_page()
        if page is None:
            drawing.message(tr("Open a drawing first."))
            return
        if entities is None:
            entities = drawdims.selected(page) or []
        self.kind, self._page = kind, page
        Gui.Selection.addObserver(self)
        self._widget = drawing.page_widget()
        if self._widget is not None:
            for widget in (self._widget, self._widget.viewport()):
                widget.installEventFilter(self)
            self._widget.setFocus()
        self.say(tr("Click the edge or the zero point to measure from."))
        if entities:
            self.add(entities)

    def stop(self):
        if not self.running():
            return
        self.kind = self._page = self._view = self._datum = None
        self._sides = {}
        self._timer.stop()
        Gui.Selection.removeObserver(self)
        try:
            for widget in (self._widget, self._widget.viewport()) if self._widget else ():
                widget.removeEventFilter(self)
        except RuntimeError:  # the sheet was closed
            pass
        self._widget = None
        self.hint.hide()

    def check(self):
        """Called regularly: end when another sheet or view is in front."""
        if self.running() and (not self._in_front() or Gui.Control.activeDialog()):
            self.stop()

    def _in_front(self):
        page = drawing.active_page()  # a new Python object each time, so compare the names
        try:
            return page is not None and (page.Document.Name, page.Name) == (
                self._page.Document.Name, self._page.Name)
        except ReferenceError:  # the sheet was deleted
            return False

    def say(self, text):
        self.text = text
        self.label.setText(f"<b>{tr(KINDS[self.kind])}</b>&nbsp; {text}")
        self.hint.adjustSize()
        if self._widget is not None:
            at = self._widget.mapTo(self.window, QtCore.QPoint(0, 0))
            self.hint.move(at.x() + max(0, (self._widget.width() - self.hint.width()) // 2),
                           at.y() + 8)
        self.hint.show()
        self.hint.raise_()

    def eventFilter(self, _widget, event):
        if event.type() in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress) and (
                event.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter)):
            event.accept()
            if event.type() == QtCore.QEvent.KeyPress:
                QtCore.QTimer.singleShot(0, self.stop)
            return True
        return False

    # Gui.Selection observer interface
    def addSelection(self, *_args):
        self._timer.start()

    def setSelection(self, *_args):
        self._timer.start()

    # --- work ------------------------------------------------------------------------
    def take(self):
        """Use what was clicked."""
        if not self.running() or not self._in_front():
            return
        if not Gui.Selection.getSelection():
            return
        entities = drawdims.selected(self._page)
        if entities:
            self.add(entities)
        else:
            self.say(tr("Click an edge, a corner or a hole of the same view."))
        if self.running():
            Gui.Selection.clearSelection()

    def add(self, entities):
        view = self._page.Document.getObject(entities[0].view)
        if self._view is not None and view != self._view:
            self.say(tr("Click an edge, a corner or a hole of the same view."))
            return
        sight = drawdims.Sight(view)
        entities = list(entities)
        if self._datum is None:
            spot = _spot(sight, entities[0])
            if spot is None:
                self.say(tr("This needs a level or upright edge, a corner or a hole."))
                return
            self._view, self._datum = view, spot
            entities = entities[1:]
            if not entities:
                self.say(tr("Now click the edges, corners and holes to measure. Esc ends."))
        if entities:
            self._add(sight, entities)

    def _add(self, sight, entities):
        doc = self._page.Document
        doc.openTransaction("Add dimensions")
        added, problem = 0, ""
        try:
            for entity in entities:
                spot = _spot(sight, entity)
                axes = [a for a in self._datum[0] if spot and a in spot[0]]
                if not axes:
                    problem = tr("This edge does not fit. Click its end points instead.")
                for axis in axes:
                    if abs(spot[1][0][axis] - self._datum[1][0][axis]) < _EPS:
                        problem = problem or tr("This is at the zero point itself.")
                    elif self._present(sight, axis, spot[1][0][axis]):
                        problem = tr("This dimension is already there.")
                    elif self._make(sight, axis, spot[1]):
                        added += 1
                    else:
                        problem = tr("FreeCAD offers no point to measure from here.")
            if added:
                drawlayout.arrange(sight, self._dims())
                doc.recompute()
                drawlayout.draw(self._page)
        except Exception:
            drawing.end_change(doc, undo=True)
            raise
        drawing.end_change(doc, undo=not added)
        self.say(tr("Now click the edges, corners and holes to measure. Esc ends.")
                 if added else problem)

    def _dims(self):
        return [d for d in drawdims.dimensions(self._page)
                if drawdims._references(d)[0] == self._view]

    def _zero(self, axis):
        return self._datum[1][0][axis]

    def _present(self, sight, axis, at):
        """Is there a dimension of this kind from the zero point to here?"""
        for dim in self._dims():
            data = drawlayout.look(dim)
            if (data.get("ordinate") == axis) != (self.kind == "ordinate"):
                continue
            if dim.Type != ("DistanceX", "DistanceY")[axis] or data.get("zero"):
                continue
            ends = [p[axis] for p in drawdims._points(sight, drawdims._references(dim)[1])]
            if len(ends) == 2 and {round(e, 2) for e in ends} == {
                    round(at, 2), round(self._zero(axis), 2)}:
                return True
        return False

    def _side(self, sight, axis, points):
        """Where the dimensions go: where the first clicked point is nearer to the outline."""
        if axis not in self._sides:
            for dim in self._dims():  # go on beside those already there
                data = drawlayout.look(dim)
                if data.get("zero") and data["ordinate"] == axis and self.kind == "ordinate":
                    start = drawdims._points(sight, drawdims._references(dim)[1][:1])
                    if start and abs(start[0][axis] - self._zero(axis)) < _EPS:
                        out = dim.Y.Value if axis == 0 else dim.X.Value
                        self._sides[axis] = 1 if out > 0 else -1
                        break
            else:
                across = sum(p[1 - axis] for p in points) / len(points)
                self._sides[axis] = 1 if across > _EPS else -1
        return self._sides[axis]

    def _make(self, sight, axis, points):
        side = self._side(sight, axis, points)

        def outer(some):
            """The end that gives the shorter line."""
            return max(some, key=lambda p: side * p[1 - axis])

        ends = [outer(self._datum[1]), outer(points)]
        names = [sight.vertex(p) for p in ends]
        if None in names or names[0] == names[1]:
            return False
        if self.kind == "ordinate" and not self._has_zero(sight, axis, side):
            self._one(sight, axis, side, [names[0]] * 2, [ends[0]] * 2, zero=True)
        self._one(sight, axis, side, names, ends)
        return True

    def _has_zero(self, sight, axis, side):
        for dim in self._dims():
            data = drawlayout.look(dim)
            if data.get("zero") and data["ordinate"] == axis:
                out = dim.Y.Value if axis == 0 else dim.X.Value
                start = drawdims._points(sight, drawdims._references(dim)[1][:1])
                if out * side > 0 and start and abs(start[0][axis] - self._zero(axis)) < _EPS:
                    return True
        return False

    def _one(self, sight, axis, side, names, ends, zero=False):
        dim = drawdims._add(sight, ("DistanceX", "DistanceY")[axis], names, ends, zero=zero)
        far = side * (sight.half[1 - axis] * sight.view.getScale() + drawlayout.NEAR)
        middle = sum(p[axis] for p in ends) / 2 * sight.view.getScale()
        dim.X, dim.Y = (middle, far) if axis == 0 else (far, middle)
        if self.kind == "ordinate":
            dim.ViewObject.RenderingExtent = "None"
            drawlayout.set_look(dim, ordinate=axis, zero=True if zero else None)
        drawlayout.keep_auto(dim)
