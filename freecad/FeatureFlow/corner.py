# SPDX-License-Identifier: LGPL-2.1-or-later
"""Confirmation corner: accept or cancel at the top right of the 3D view."""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import icons, settings, workflow
from .catalog import tr

Qt = QtCore.Qt
_Box = QtWidgets.QDialogButtonBox


def task_buttons():
    """(accept, cancel) buttons of FreeCAD's open task dialog; each may be None."""
    if not Gui.Control.activeDialog():
        return None, None
    for box in Gui.getMainWindow().findChildren(_Box):
        parent, in_tasks = box.parentWidget(), False
        while parent is not None and not in_tasks:
            in_tasks = parent.metaObject().className().startswith("Gui::TaskView")
            parent = parent.parentWidget()
        if in_tasks and not box.isHidden():
            accept = box.button(_Box.Ok) or box.button(_Box.Close)
            cancel = box.button(_Box.Cancel) or box.button(_Box.Abort)
            if accept or cancel:
                return accept, cancel
    return None, None


class SketchBackup:
    """State of a sketch when editing began, for leaving without saving."""

    def __init__(self, sketch):
        self.sketch = sketch
        self.is_new = not sketch.GeometryCount and not any(
            p.TypeId.startswith("PartDesign::") and p.TypeId != "PartDesign::Body"
            for p in sketch.InList)
        self.content = sketch.dumpContent()
        self.state = self._state()

    def _state(self):
        s = self.sketch
        return ([g.Content for g in s.Geometry], [c.Content for c in s.Constraints],
                [(o.Name, tuple(n)) for o, n in s.ExternalGeometry])

    def changed(self):
        return self._state() != self.state

    def restore(self):
        """Undoable. Called after the sketch has been left."""
        doc = self.sketch.Document
        doc.openTransaction(tr("Discard sketch changes"))
        if self.is_new:
            doc.removeObject(self.sketch.Name)
        else:
            self.sketch.restoreContent(self.content)
            self.sketch.touch()
        doc.commitTransaction()
        doc.recompute()


def confirm_discard():
    answer = QtWidgets.QMessageBox.question(
        Gui.getMainWindow(), tr("Discard sketch changes"),
        tr("Leave the sketch and discard all changes made since it was opened?"),
        QtWidgets.QMessageBox.Discard | QtWidgets.QMessageBox.Cancel,
        QtWidgets.QMessageBox.Cancel)
    return answer == QtWidgets.QMessageBox.Discard


class ConfirmationCorner(QtWidgets.QFrame):
    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FeatureFlow_ConfirmationCorner")
        self.setFocusPolicy(Qt.NoFocus)
        self._backup = None
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(4)
        self.accept_button = self._button(self._accept)
        self.cancel_button = self._button(self._cancel)
        row.addWidget(self.accept_button)
        row.addWidget(self.cancel_button)
        self.hide()

    def _button(self, action):
        button = QtWidgets.QToolButton(self)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.NoFocus)
        button.setIconSize(QtCore.QSize(36, 36))
        # Deferred: the action may close the dialog this click depends on.
        button.clicked.connect(lambda: QtCore.QTimer.singleShot(0, action))
        return button

    def sketch_opened(self, sketch):
        self._backup = SketchBackup(sketch)

    def sketch_closed(self):
        self._backup = None

    def refresh(self):
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if not settings.get("Corner") or not hasattr(view, "graphicsView"):
            return self.hide()
        in_sketch = workflow.edited_sketch() is not None
        accept, cancel = (True, True) if in_sketch else task_buttons()
        if not accept and not cancel:
            return self.hide()
        self.accept_button.setIcon(
            icons.icon("Sketcher_LeaveSketch" if in_sketch else "edit_OK"))
        self.cancel_button.setIcon(icons.icon("edit_Cancel"))
        self.accept_button.setToolTip(tr("Exit Sketch") if in_sketch else tr("Accept"))
        self.cancel_button.setToolTip(
            tr("Discard sketch changes") if in_sketch else tr("Cancel"))
        self.accept_button.setVisible(bool(accept))
        self.cancel_button.setVisible(bool(cancel))
        self.layout().activate()
        self.adjustSize()
        self._place(view.graphicsView())
        self.show()
        self.raise_()

    def _place(self, area):
        window = self.parentWidget()
        origin = area.mapTo(window, QtCore.QPoint(0, 0))
        right, top = origin.x() + area.width(), origin.y()
        # Panels in overlay mode float above the view.
        for panel in window.findChildren(QtWidgets.QWidget, "OverlayRight"):
            if panel.isVisible() and panel.width() > 20:
                right = min(right, panel.mapTo(window, QtCore.QPoint(0, 0)).x())
        prefs = App.ParamGet("User parameter:BaseApp/Preferences")
        cube = prefs.GetGroup("NaviCube")
        if (prefs.GetGroup("View").GetBool("ShowNaviCube", True)
                and cube.GetInt("CornerNaviCube", 1) == 1):
            right = min(right, origin.x() + area.width() - cube.GetInt("CubeSize", 132) - 30)
        self.move(max(origin.x(), right - self.width() - 8), top + 8)

    def _accept(self):
        if workflow.edited_sketch() is not None:
            workflow.leave_sketch()
        else:
            button = task_buttons()[0]
            if button is not None:
                button.click()
        self.refresh()

    def _cancel(self):
        if workflow.edited_sketch() is None:
            button = task_buttons()[1]
            if button is not None:
                button.click()
            return self.refresh()
        backup = self._backup
        if backup is not None and backup.changed() and not confirm_discard():
            return
        workflow.cancel_pending()
        workflow.leave_sketch()
        if backup is not None and (backup.is_new or backup.changed()):
            # Let FreeCAD finish leaving edit mode first.
            QtCore.QTimer.singleShot(0, backup.restore)
        self.refresh()
