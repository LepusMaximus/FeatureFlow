# SPDX-License-Identifier: LGPL-2.1-or-later
"""The card to build a cell: what plays which part, what is missing and what does not fit."""
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import cell, cellparts, cellplan, robot
from .catalog import tr
from .simpanel import RED, Card, _button, _tool

Qt = QtCore.Qt


class BuildCard(QtCore.QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.wrong, self.able = panel, {}, None
        self._mark = self._error = None
        self._open = None  # as the user wants it; else open as long as something is missing
        self._later = QtCore.QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(350)
        self._later.timeout.connect(self._reach)
        self.card = card = Card(2, tr("Build"))
        self.fold = _tool("", self._toggle)
        card.head.addWidget(self.fold)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        card.body.addWidget(self.note)
        self.box = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(self.box)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setVerticalSpacing(2)
        grid.setHorizontalSpacing(4)
        grid.setColumnStretch(2, 1)
        self.rows = {}
        for n, (key, _kind, _belt, title) in enumerate(cellplan.ROLES):
            sign, name, pick, hint = QtWidgets.QLabel(), QtWidgets.QLabel(tr(title)), (
                QtWidgets.QComboBox()), QtWidgets.QLabel()
            pick.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            pick.setMinimumContentsLength(8)
            pick.activated.connect(lambda i, k=key: self._choose(k, i))
            button = _tool("+", lambda k=key: self._act(k))
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color: {RED};")
            for column, widget in enumerate((sign, name, pick, button)):
                grid.addWidget(widget, 2 * n, column)
            grid.addWidget(hint, 2 * n + 1, 1, 1, 3)
            self.rows[key] = sign, pick, button, hint
        card.body.addWidget(self.box)
        self.all_button = _button(tr("Add What Is Missing"), self.supply, primary=True, tip=tr(
            "Standard parts in matching sizes, where the robot reaches them"))
        card.body.addWidget(self.all_button)
        self.reach = QtWidgets.QLabel()
        self.reach.setWordWrap(True)
        card.body.addWidget(self.reach)
        card.hide()

    # --- state ----------------------------------------------------------------------------
    def complete(self):
        return not self.wrong and self.able is True

    def state(self, owner):
        return None if cellplan.data(owner) is None or not robot.in_place(owner) else (
            cellplan.mark(owner), self.able, self._error, self._open)

    def _toggle(self):
        self._open = not self.box.isVisible()
        self.panel.refresh()

    def _reach(self):
        """Takes a moment, so only when nothing has moved for a while."""
        owner = self.panel.owner()
        if owner is None or cellplan.data(owner) is None or self.wrong:
            return
        try:
            s, wrong, _found = cellplan.measure(owner, cell.numbers(owner))
            if not wrong:
                cellplan.ready(owner, s)
                self.able, self._error = True, None
        except robot.Unfit as error:
            self.able, self._error = False, str(error)
        self.panel.refresh()

    # --- doing ----------------------------------------------------------------------------
    def _choose(self, key, index):
        pick = self.rows[key][1]
        owner = self.panel.owner()
        self.panel._leave_run()
        cellplan.choose(owner, key, owner.Document.getObject(pick.itemData(index) or ""))
        self.panel.refresh()

    def _settle(self, keys):
        owner = self.panel.owner()
        self.panel._leave_run()
        try:
            cellplan.put_in_place(owner, keys, cell.numbers(owner))
        except robot.Unfit as error:
            self._error = str(error)
        self.panel.refresh()

    def supply(self):
        self._settle(cellplan.missing(self.panel.owner()))
        cell.view_all()

    def _act(self, key):
        owner = self.panel.owner()
        obj = cellplan.roles(owner)[key]
        if obj is None:
            return self._settle([key])
        menu = QtWidgets.QMenu(self.card)
        menu.addAction(tr("Set in Place")).triggered.connect(lambda: self._settle([key]))
        if cellparts.data(obj):
            menu.addAction(tr("Sizes and Place…")).triggered.connect(lambda: self._resize(obj))
        if key in cellplan.BELTS:
            menu.addAction(tr("Let It Run the Other Way")).triggered.connect(
                lambda: self._turn(cellplan.ON[key]))
        menu.addAction(tr("Show in the Model")).triggered.connect(lambda: self._point(obj))
        menu.popup(QtGui.QCursor.pos())
        return menu

    def _resize(self, obj):
        self.panel._leave_run()
        cellparts.resize(obj)
        self.panel.refresh()

    def _turn(self, number):
        self.panel._leave_run()
        cellplan.turn_belt(self.panel.owner(), number)
        self.panel.refresh()

    @staticmethod
    def _point(obj):
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(obj)

    # --- showing ----------------------------------------------------------------------------
    def refresh(self, owner):
        """Returns the layout as far as it can be measured."""
        self.card.show()
        now = cellplan.mark(owner)
        s, self.wrong, found = cellplan.measure(owner, cell.numbers(owner))
        if now != self._mark:
            self._mark, self.able, self._error = now, None, None
            if not self.wrong:
                self._later.start()
        for key, (sign, pick, button, hint) in self.rows.items():
            text = self.wrong.get(key, "")
            fine = not text
            sign.setText("✓" if fine else "✗" if found[key] is not None else "○")
            sign.setStyleSheet(f"color: {'#2fa866' if fine else RED};")
            items = [("–", "")] + [(o.Label, o.Name) for o in cellplan.choices(owner, key)]
            if [(pick.itemText(i), pick.itemData(i)) for i in range(pick.count())] != items:
                pick.clear()
                for label, name in items:
                    pick.addItem(label, name)
            pick.setCurrentIndex(max(pick.findData(found[key].Name), 0) if found[key] else 0)
            button.setText("+" if found[key] is None else "⋯")
            button.setToolTip(tr("Add one that fits") if found[key] is None else tr(
                "Set in place, sizes, direction"))
            button.setEnabled(found[key] is not None or key in cellplan.BELTS
                              or found[cellplan.BELTS[cellplan.ON[key]]] is not None)
            hint.setText(text if found[key] is not None else "")
            hint.setVisible(bool(hint.text()))
            hint.setMinimumHeight(hint.heightForWidth(max(self.card.width() - 50, 150))
                                  if hint.text() else 0)
        lacks = cellplan.missing(owner)
        whole = self.complete()
        show = self._open if self._open is not None else bool(self.wrong) or self.able is False
        self.box.setVisible(show)
        self.fold.setText(tr("Hide") if show else tr("Show"))
        self.fold.setMinimumWidth(self.fold.sizeHint().width())
        self.all_button.setVisible(bool(lacks))
        self.note.setText(
            tr("This is what the cell needs. Choose parts of your model or add standard parts.")
            if lacks else tr("Something does not fit yet.") if self.wrong else
            tr("All is there and in its place."))
        self.note.setEnabled(bool(lacks or self.wrong))
        self.reach.setText(self._error or "")
        self.reach.setStyleSheet(f"color: {RED};")
        self.reach.setVisible(bool(self._error))
        self.card.set_done(whole)
        return s

    def hide(self):
        self._later.stop()
        self.card.hide()
        self._mark = None
