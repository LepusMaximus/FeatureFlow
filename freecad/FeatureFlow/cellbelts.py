# SPDX-License-Identifier: LGPL-2.1-or-later
"""The card for the belts: what comes on which, how it lies, and what does not fit."""
import html

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import cellparts, cellplan
from .catalog import tr
from .simpanel import RED, Card, _tool

Qt = QtCore.Qt


class Setup(QtWidgets.QDialog):
    """How a belt runs and how things lie on it."""

    def __init__(self, parent, belt, own):
        super().__init__(parent)
        self.setWindowTitle(belt.Label)
        form, self.fields = QtWidgets.QFormLayout(self), {}
        for key, title, unit, _usual, _heavy, low, high in cellplan.BELT:
            field = QtWidgets.QDoubleSpinBox()
            field.setDecimals(1)
            field.setRange(low, high)
            field.setSuffix(unit if unit == "°" else " " + unit)
            field.setValue(own[key])
            self.fields[key] = field
            form.addRow(tr(title), field)
        self.pin = QtWidgets.QCheckBox(tr("A pin pulls each thing into its place"))
        self.pin.setToolTip(tr("As soon as the belt stands. How far things lie off then is the play "
                               "that is left."))
        self.pin.setChecked(own["pin"])
        self.pin.toggled.connect(self._pinned)
        self.back = QtWidgets.QCheckBox(tr("The belt runs the other way"))
        self.back.setChecked(own["back"])
        form.addRow(self.pin)
        form.addRow(self.back)
        self._back = own["back"]
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _pinned(self, on):
        """With a pin, little play is left; without one, things lie as they like."""
        for key, _title, _unit, usual, heavy, _low, _high in cellplan.BELT:
            if key in ("scatter", "turn"):
                self.fields[key].setValue(heavy if on else usual)

    def values(self):
        out = {key: field.value() for key, field in self.fields.items()}
        if self.back.isChecked() != self._back:
            out["back"] = self.back.isChecked()
        return dict(out, pin=self.pin.isChecked())


class BeltCard(QtCore.QObject):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.wrong = panel, {}
        self.rows, self._names = {}, None
        self.card = card = Card(2, tr("On the Belts"))
        card.head.addWidget(_tool("+ " + tr("Add"), self._menu, tr(
            "Belts, light barriers, cameras and things, each where it suits the rest")))
        self.box = QtWidgets.QWidget()
        self.grid = QtWidgets.QGridLayout(self.box)
        self.grid.setContentsMargins(0, 2, 0, 2)
        self.grid.setSpacing(4)
        self.grid.setColumnStretch(1, 1)
        card.body.addWidget(self.box)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        self.note.linkActivated.connect(self._point)
        card.body.addWidget(self.note)
        card.hide()

    def _menu(self):
        menu = QtWidgets.QMenu(self.card)
        for kind in ("belt", "part", "carrier", "light", "camera", "cover"):
            menu.addAction(tr(cellparts.KINDS[kind][0])).triggered.connect(
                lambda _=False, k=kind: cellparts.insert(k))
        menu.popup(QtGui.QCursor.pos())
        return menu

    def _choose(self, name, index):
        owner = self.panel.owner()
        doc = owner.Document
        self.panel._leave_run()
        cellplan.set_belt(owner, doc.getObject(name), thing=doc.getObject(
            self.rows[name][1].itemData(index) or ""))
        self.panel.refresh()

    def set_up(self, name):
        owner = self.panel.owner()
        belt = owner.Document.getObject(name)
        dialog = Setup(self.panel.window(), belt, cellplan.belt_data(owner, belt))
        if dialog.exec():
            self.panel._leave_run()
            cellplan.set_belt(owner, belt, **dialog.values())
            self.panel.refresh()

    def _point(self, name):
        obj = self.panel.owner().Document.getObject(name)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(obj)

    # --- showing ----------------------------------------------------------------------------
    def _rebuild(self, belts):
        names = [b.Name for b in belts]
        if names == self._names:
            return
        self._names, self.rows = names, {}
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for n, name in enumerate(names):
            label, pick = QtWidgets.QLabel(), QtWidgets.QComboBox()
            pick.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
            pick.setMinimumContentsLength(8)
            pick.setToolTip(tr("What comes on this belt, one after the other"))
            pick.activated.connect(lambda i, k=name: self._choose(k, i))
            button = _tool("…", lambda k=name: self.set_up(k), tr(
                "Speed, direction and how far things lie off"))
            for column, widget in enumerate((label, pick, button)):
                self.grid.addWidget(widget, n, column)
            self.rows[name] = label, pick, button

    def refresh(self, owner):
        """Returns what there is, measured."""
        doc = owner.Document
        belts = cellplan.standard(doc, "belt")
        self.card.show()
        self._rebuild(belts)
        s, self.wrong = cellplan.measure(owner)
        found = cellplan.things(owner)
        for belt in belts:
            label, pick, _button = self.rows[belt.Name]
            label.setText(belt.Label)
            items = [(tr("Nothing"), "")] + [(o.Label, o.Name) for o in found]
            if [(pick.itemText(i), pick.itemData(i)) for i in range(pick.count())] != items:
                pick.clear()
                for text, name in items:
                    pick.addItem(text, name)
            thing = s["belts"][belt.Name]["thing"]
            pick.setCurrentIndex(max(pick.findData(thing), 0) if thing else 0)
        self.box.setVisible(bool(belts))
        lines = [f'<a href="{name}" style="color: {RED};">{html.escape(doc.getObject(name).Label)}</a>'
                 f'<span style="color: {RED};">: {html.escape(text)}</span>'
                 for name, text in self.wrong.items()]
        self.note.setText("<br>".join(lines) or ("" if belts else tr(
            "There is no belt yet. “+ Add” puts one before the robot.")))
        self.note.setVisible(bool(self.note.text()))
        self.card.set_done(bool(belts) and not self.wrong)
        return s

    def hide(self):
        self.card.hide()
