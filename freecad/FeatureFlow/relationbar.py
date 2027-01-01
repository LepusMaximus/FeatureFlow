# SPDX-License-Identifier: LGPL-2.1-or-later
"""The small bar beside the pointer: sketch relations, mates, or drawing dimensions."""
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import (drawdims, drawing, drawlayout, icons, mates, relations, settings, simulation,
               workflow)
from .catalog import tr

Qt = QtCore.Qt


def _drawing(rules, key):
    prefix = {relations: "FeatureFlow_Rel_", mates: "FeatureFlow_Mate_",
              simulation: "FeatureFlow_Sim_"}.get(rules)
    return prefix + key if prefix else rules.TABLE[key][1]


def _simulating():
    from . import controller

    return controller.instance().simulating()


class RelationBar(QtWidgets.QFrame):
    """Child of the main window, so it never takes the focus from the sketch."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FeatureFlow_RelationBar")
        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.setAutoFillBackground(True)
        self.setFocusPolicy(Qt.NoFocus)
        self._layout = QtWidgets.QVBoxLayout(self)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.setSpacing(3)
        self._content = None
        self._entities = None
        self._armed = False
        self.add_buttons = {}
        self.delete_buttons = []
        self.flip_buttons = []
        self.dimension_button = None
        self.message = ""
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.update_now)
        self.hide()

    # Gui.Selection observer interface
    def addSelection(self, *_args):
        self._timer.start()

    def removeSelection(self, *_args):
        self._timer.start()

    def setSelection(self, *_args):
        self._timer.start()

    def clearSelection(self, *_args):
        self._timer.start()

    @staticmethod
    def tool_running():
        """A sketch tool shows its own pointer; a joint has its dialog open."""
        if workflow.edited_sketch() is None:
            page = drawing.page_widget()
            return bool(Gui.Control.activeDialog()) or (
                page is not None and page.viewport().cursor().shape() == Qt.BitmapCursor)
        view = Gui.ActiveDocument.ActiveView
        if not hasattr(view, "graphicsView"):
            return False
        area = view.graphicsView()  # kept: without it Python gives up its viewport, too
        return area.viewport().cursor().shape() == Qt.BitmapCursor

    @staticmethod
    def _source():
        """The module with the rules and the object they work on."""
        sketch = workflow.edited_sketch()
        if sketch is not None:
            return relations, sketch
        page = drawing.active_page()
        if page is not None:
            return drawdims, page
        if _simulating():
            return simulation, simulation.study()
        return mates, mates.active_assembly()

    @staticmethod
    def _skip():
        """The dimension tool takes the clicks; a click on a drawn line means its dimension."""
        from . import controller

        if controller.instance().tool.running():
            return True
        for obj in Gui.Selection.getSelection():
            dim = drawlayout.owner(obj)
            if dim is not None:
                Gui.Selection.removeSelection(obj)
                Gui.Selection.addSelection(dim)
        return False

    def ask(self):
        """Show the bar now, or else at the next fitting selection."""
        self._armed = True
        self.update_now(True)
        return self.isVisible()

    def dismiss(self):
        self._entities = None
        self.hide()

    def update_now(self, forced=False):
        rules, target = self._source()
        if rules is drawdims and self._skip():
            return self.dismiss()
        if (target is None or self.tool_running()
                or not (forced or self._armed or settings.get("Relations"))):
            return self.dismiss()
        entities = rules.selected(target)
        # A single part is clicked all the time to drag it; do not get in the way.
        if not entities or (rules is mates and len(entities) < 2 and not forced):
            return self.dismiss()
        fresh = not self.isVisible()
        if entities != self._entities:
            self.message = ""
        self._entities = entities
        keys = rules.applicable(target, entities)
        present = rules.existing(target, entities)
        if not keys and not present:
            return self.dismiss()
        self._armed = False
        self._fill(rules, target, keys, present)
        self.adjustSize()
        if fresh:
            self._place()
        self._keep_inside()
        self.show()
        self.raise_()

    def _fill(self, rules, target, keys, present):
        if self._content is not None:
            self._layout.removeWidget(self._content)
            self._content.hide()
            self._content.deleteLater()
        self._content = QtWidgets.QWidget(self)
        column = QtWidgets.QVBoxLayout(self._content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        self.add_buttons, self.delete_buttons = {}, []
        self.flip_buttons, self.edit_buttons = [], []
        if keys:
            grid = QtWidgets.QGridLayout()
            grid.setSpacing(2)
            for i, key in enumerate(keys):
                label, icon = rules.TABLE[key]
                button = QtWidgets.QToolButton()
                button.setAutoRaise(True)
                button.setFocusPolicy(Qt.NoFocus)
                button.setIcon(icons.icon(_drawing(rules, key), icon))
                button.setIconSize(QtCore.QSize(20, 20))
                button.setText(tr(label))
                button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                button.setSizePolicy(
                    QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
                button.clicked.connect(lambda _=False, k=key: self._apply(k))
                grid.addWidget(button, i // 3, i % 3)
                self.add_buttons[key] = button
            column.addLayout(grid)
        if rules is relations and any(e.geo >= 0 for e in self._entities):
            self.dimension_button = button = QtWidgets.QToolButton()
            button.setAutoRaise(True)
            button.setFocusPolicy(Qt.NoFocus)
            button.setIcon(icons.icon("Constraint_Dimension"))
            button.setIconSize(QtCore.QSize(20, 20))
            button.setText(tr("Smart Dimension"))
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            button.clicked.connect(self._dimension)
            column.addWidget(button)
        if present:
            title = QtWidgets.QLabel(tr(rules.TITLE))
            column.addWidget(title)
            for index, key in present[:8]:
                label, icon = rules.TABLE[key]
                button = QtWidgets.QToolButton()
                button.setAutoRaise(True)
                button.setFocusPolicy(Qt.NoFocus)
                button.setIcon(icons.icon(_drawing(rules, key), icon))
                shown = rules.describe(target, index) if rules is simulation else ""
                button.setText(f"{tr(label)} {shown}".rstrip() + "   ✕")
                button.setToolTip(tr("Delete"))
                button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                button.clicked.connect(lambda _=False, i=index: self._remove(i))
                line = QtWidgets.QHBoxLayout()
                line.addWidget(button)
                line.addStretch()
                if rules is mates and key in (
                        "coincident", "concentric", "distance", "width"):
                    turn = QtWidgets.QToolButton()
                    turn.setAutoRaise(True)
                    turn.setFocusPolicy(Qt.NoFocus)
                    turn.setText("⇅")
                    turn.setToolTip(tr("Flip alignment"))
                    turn.clicked.connect(lambda _=False, i=index: self._flip(i))
                    line.addWidget(turn)
                    self.flip_buttons.append(turn)
                if rules in (mates, simulation) and key in rules.EDITABLE:
                    pen = QtWidgets.QToolButton()
                    pen.setAutoRaise(True)
                    pen.setFocusPolicy(Qt.NoFocus)
                    pen.setText("✎")
                    pen.setToolTip(tr("Change value"))
                    pen.clicked.connect(lambda _=False, i=index: self._edit(i))
                    line.addWidget(pen)
                    self.edit_buttons.append(pen)
                column.addLayout(line)
                self.delete_buttons.append(button)
            if len(present) > 8:
                column.addWidget(QtWidgets.QLabel(f"+ {len(present) - 8}"))
        if self.message:
            note = QtWidgets.QLabel(self.message)
            note.setWordWrap(True)
            column.addWidget(note)
        self._layout.addWidget(self._content)
        self._content.show()  # not automatic for a child added later
        self._layout.activate()

    def _place(self):
        at = self.parentWidget().mapFromGlobal(QtGui.QCursor.pos())
        self.move(at.x() + 28, at.y() - self.height() - 20)

    def _keep_inside(self):
        area = self.parentWidget().rect()
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        left = 0  # not over the panels when something is picked in a list there
        canvas = (view.graphicsView() if hasattr(view, "graphicsView")
                  else drawing.page_widget())
        if canvas is not None:
            left = canvas.mapTo(self.parentWidget(), QtCore.QPoint(8, 0)).x()
        x = max(left, min(self.x(), area.width() - self.width()))
        y = max(0, min(self.y(), area.height() - self.height()))
        self.move(x, y)

    def _later(self, action):
        # The clicked button is rebuilt by the update; let its signal finish first.
        def run():
            rules, target = self._source()
            if target is not None:
                message = action(rules, target)
                self.update_now(True)
                if message:
                    self.message = message
                    self.update_now(True)

        QtCore.QTimer.singleShot(0, run)

    def _apply(self, key):
        entities = list(self._entities)
        self._later(lambda rules, target: rules.apply(target, key, entities))

    def _dimension(self):
        self.dismiss()
        # The tool takes over the present selection.
        QtCore.QTimer.singleShot(0, lambda: Gui.runCommand("Sketcher_Dimension"))

    def _remove(self, index):
        self._later(lambda rules, target: rules.remove(target, index))

    def _edit(self, index):
        self._later(lambda rules, target: rules.edit(target, index))

    def _flip(self, index):
        self._later(lambda rules, target: rules.flip(target, index))
