# SPDX-License-Identifier: LGPL-2.1-or-later
"""The list of the steps of a sequence: add, move and set them up without writing a program."""
from PySide import QtCore, QtGui, QtWidgets

from . import cell, cellhand, cellplan, celltable, robot, robotcamera
from .catalog import N, tr
from .simpanel import RED, _quiet, _tool
from .solver.line import HAND, stop_of

Qt = QtCore.Qt
# What can be set for each kind: name, title, unit, lowest, highest, digits
FIELDS = {
    "belt": [("way", N("Way"), "mm", 1., 20000., 1)],
    "pick": [], "photo": [], "move": [], "end": [],
    "place": [("x", N("Beside it, X"), "mm", -3000., 3000., 1),
              ("y", N("Beside it, Y"), "mm", -3000., 3000., 1),
              ("turn", N("Turned by"), "°", -360., 360., 1),
              ("nx", N("Pattern: places along X"), "", 1, 100, 0),
              ("ny", N("Pattern: places along Y"), "", 1, 100, 0),
              ("dx", N("Distance along X"), "mm", 1., 3000., 1),
              ("dy", N("Distance along Y"), "mm", 1., 3000., 1)],
    "wait": [("time", N("Time"), "s", .1, 3600., 1)],
    "repeat": [("times", N("Times"), "", 1, 1000, 0)],
}
ORDER = ("belt", "photo", "pick", "place", None, "move", "wait", "repeat")


class StepList(QtCore.QObject):
    def __init__(self, panel, body, leave):
        super().__init__(panel)
        self.panel, self._leave, self.row = panel, leave, None
        self.steps, self.bad, self._form, self.fields = [], {}, None, {}
        self.list = QtWidgets.QListWidget()
        self.list.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.currentRowChanged.connect(self._pick)
        self.list.model().rowsMoved.connect(lambda *_a: QtCore.QTimer.singleShot(0, self._moved))
        body.addWidget(self.list)
        row = QtWidgets.QHBoxLayout()
        self.add_button = _tool("+ " + tr("Add Step"), self.menu)
        row.addWidget(self.add_button)
        row.addStretch()
        self.up = _tool("↑", lambda: self.shift(-1), tr("Up"))
        self.down = _tool("↓", lambda: self.shift(1), tr("Down"))
        self.gone = _tool("✕", self.remove, tr("Remove this step"))
        for button in (self.up, self.down, self.gone):
            row.addWidget(button)
        body.addLayout(row)
        self.trouble = QtWidgets.QLabel()
        self.trouble.setWordWrap(True)
        self.trouble.setStyleSheet(f"color: {RED};")
        body.addWidget(self.trouble)
        self.about = _quiet()
        body.addWidget(self.about)
        self.box = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.box)
        self.form.setContentsMargins(0, 2, 0, 4)
        self.form.setVerticalSpacing(3)
        body.addWidget(self.box)

    # --- doing ----------------------------------------------------------------------------
    def _store(self):
        self._leave()
        cell.set_steps(self.panel.owner(), self.steps)
        self.panel.refresh()

    def menu(self):
        menu = QtWidgets.QMenu(self.list)
        menu.setToolTipsVisible(True)
        for kind in ORDER:
            if kind is None:
                menu.addSeparator()
                continue
            title, about, _usual = cell.STEPS[kind]
            action = menu.addAction(tr(title))
            action.setToolTip(tr(about))
            action.triggered.connect(lambda _=False, k=kind: self.add(k))
        menu.popup(QtGui.QCursor.pos())
        return menu

    def add(self, kind, **values):
        """After the chosen step, with settings that suit those before."""
        owner = self.panel.owner()
        self.steps = cell.steps(owner)
        at = len(self.steps) if self.row is None else min(self.row + 1, len(self.steps))
        step = dict(cell.suggest(owner, kind, self.steps[:at]), **values)
        self.steps[at:at] = [step, {"kind": "end"}] if kind == "repeat" else [step]
        self.row = at
        self._store()

    def remove(self):
        if self.row is None:
            return
        step = self.steps[self.row]
        if step["kind"] == "repeat":  # with its end; the steps between them stay
            deep = cell.levels(self.steps)
            end = next((n for n in range(self.row + 1, len(self.steps)) if (
                self.steps[n]["kind"] == "end" and deep[n] == deep[self.row])), None)
            if end is not None:
                del self.steps[end]
        del self.steps[self.row]
        self.row = min(self.row, len(self.steps) - 1) if self.steps else None
        self._store()

    def shift(self, by):
        if self.row is not None and 0 <= self.row + by < len(self.steps):
            self.steps.insert(self.row + by, self.steps.pop(self.row))
            self.row += by
            self._store()

    def _moved(self):
        order = [self.list.item(n).data(Qt.UserRole) for n in range(self.list.count())]
        if sorted(order) == list(range(len(self.steps))):
            self.steps, self.row = [self.steps[n] for n in order], self.list.currentRow()
            self._store()

    def set(self, key, value):
        step = self.steps[self.row]
        if step.get(key) != value:
            step[key] = value
            if key == "belt":  # its own light barrier
                lights = cellplan.lights_of(self.panel.owner().Document.getObject(value))
                step["until"] = lights[0].Name if lights else ""
            self._store()

    def _pick(self, row):
        if row >= 0 and row != self.row:
            self.row = row
            self._leave()
            self.panel.refresh()

    def show_step(self, row):
        """The step at work is bold."""
        for n in range(self.list.count()):
            font = self.list.item(n).font()
            if font.bold() != (n == row):
                font.setBold(n == row)
                self.list.item(n).setFont(font)
                if n == row:
                    self.list.scrollToItem(self.list.item(n))

    def _take_over(self):
        owner = self.panel.owner()
        step = self.steps[self.row]
        if step["kind"] in ("move", "photo"):
            step["joints"] = robot.joints(owner)
        else:
            step["point"] = cell.here_now(owner)
        self._store()

    def _go_there(self):
        step, owner = self.steps[self.row], self.panel.owner()
        joints = step["joints"] if step["kind"] == "move" else cellhand.joints(
            owner, cellplan.measure(owner)[0], self.steps, self.row)
        if joints is None:
            self.trouble.setText(tr(cell.FAULTS["hand"]))
            self.trouble.show()
        else:
            self.panel._by_hand(lambda o: robot.put(o, joints))

    # --- showing ----------------------------------------------------------------------------
    def fold(self):
        """Only the list, while a run is shown."""
        for widget in (self.about, self.box, self.trouble):
            widget.hide()

    def refresh(self, owner, s, wrong, bad=None):
        """bad: number of the step at which a run stopped."""
        self.steps = cell.steps(owner)
        self.bad = cell.faults(owner, self.steps, wrong, s)
        if self.row is not None and self.row >= len(self.steps):
            self.row = len(self.steps) - 1 if self.steps else None
        deep = cell.levels(self.steps)
        self.list.blockSignals(True)
        for n, step in enumerate(self.steps):
            item = self.list.item(n)
            if item is None:
                item = QtWidgets.QListWidgetItem()
                self.list.addItem(item)
            text = "      " * deep[n] + f"{n + 1}.  " + cell.describe(owner, step)
            item.setText(text)
            item.setToolTip(self.bad.get(n) or text.strip())
            item.setData(Qt.UserRole, n)
            item.setForeground(QtGui.QColor(RED) if n in self.bad or n == bad else QtGui.QBrush())
        while self.list.count() > len(self.steps):
            self.list.takeItem(self.list.count() - 1)
        self.list.setCurrentRow(-1 if self.row is None else self.row)
        self.list.blockSignals(False)
        line = max(self.list.sizeHintForRow(0), 17)
        self.list.setFixedHeight(min(max(len(self.steps), 2), 12) * line + 8)
        self.list.setVisible(bool(self.steps))
        many, row = len(self.steps), self.row
        self.up.setEnabled(row is not None and row > 0)
        self.down.setEnabled(row is not None and row < many - 1)
        self.gone.setEnabled(row is not None)
        self._fill_form(owner)
        text = self.bad.get(row, "")
        if not text and self.bad:
            first = min(self.bad)
            text = tr("Step {}: {}").format(first + 1, self.bad[first])
        self.trouble.setText(text)
        self.trouble.setVisible(bool(text))

    def _fill_form(self, owner):
        step = self.steps[self.row] if self.row is not None else None
        self.about.setVisible(step is not None or not self.steps)
        self.box.setVisible(step is not None and step["kind"] != "end")
        if step is None:
            self.about.setText(tr(
                "Put the sequence together from steps: “+ Add Step”. They run from top to bottom. "
                "To stack parts, for example: run a belt, photo, pick, photo, place."))
            self._form = None
            return
        self.about.setText(tr(cell.STEPS[step["kind"]][1]))
        rows = self._rows(owner, step)
        shape = self.row, step["kind"], [r[:2] + (str(r[3]) if r[0] == "pick" else "",) for r in rows]
        if shape != self._form:
            self._form = shape
            self._build(rows)
        for kind, key, _title, _more, value in rows:
            field = self.fields.get(key)
            if field is None or field.hasFocus() or value is None:
                continue
            field.blockSignals(True)
            if kind == "pick":
                field.setCurrentIndex(max(field.findData(value), 0))
            elif kind == "check":
                field.setChecked(value)
            else:
                field.setValue(value)
            field.blockSignals(False)

    def _rows(self, owner, step):
        """[(pick, number, check or button, setting, title, what it can be, value)]"""
        doc, kind, out = owner.Document, step["kind"], []
        hand = [(tr("Camera on the robot"), HAND)] if robotcamera.data(owner) else []

        def of(what):
            return [(o.Label, o.Name) for o in what]

        def choice(key, title, items):
            if step[key] not in [name for _label, name in items]:
                items = [("–", step[key]), *items]
            out.append(("pick", key, tr(title), items, step[key]))

        if kind == "belt":
            choice("belt", N("Belt"), of(cellplan.standard(doc, "belt")))
            belt = doc.getObject(step["belt"] or "")
            choice("until", N("Until"), of(cellplan.lights_of(belt) if belt else ()) + [
                (tr("it has gone a way"), "")])
            if step["until"]:
                return out
        elif kind == "photo":
            choice("camera", N("Camera"), of(cellplan.standard(doc, "camera")) + hand)
            choice("thing", N("Looks for"), [(tr("what lies on top"), "")] + of(cellplan.things(owner)))
            if step["camera"] == HAND:
                out.append(("button", "take", tr("Take the Photo From Here"), self._take_over, None))
                out.append(("button", "go", tr("Go There"), self._go_there, None))
                if step["joints"]:
                    out.append(("button", "auto", tr("Find the Place Automatically"),
                                lambda: self.set("joints", []), None))
        elif kind in ("pick", "place"):
            stops = [(cell.label(owner, f"{t.Name}#{k}"), f"{t.Name}#{k}")
                     for t in cellplan.standard(doc, "table")
                     for k in range(1, celltable.data(t)["many"] + 1)]
            choice("at", N("Where") if stops else N("Seen by"), of(cellplan.standard(
                doc, "camera")) + hand + [(tr("At a fixed place"), "")] + stops)
            if not step["at"]:
                for n, title in enumerate((N("X"), N("Y"), N("Floor, Z"), N("Angle"))):
                    if n != 2 or kind == "place":
                        out.append(("number", ("point", n), tr(title), (
                            "°" if n == 3 else "mm", -1e5, 1e5, 1), step["point"][n]))
                out.append(("button", "take", tr("Take It Over From the Robot"), self._take_over, None))
        elif kind == "move":
            out.append(("check", "line", tr("On a straight line"), None, step["line"]))
            out.append(("button", "take", tr("Take It Over From the Robot"), self._take_over, None))
            out.append(("button", "go", tr("Go There"), self._go_there, None))
        for key, title, *more in FIELDS[kind]:
            if key in ("dx", "dy") and step["n" + key[1]] < 2:
                continue
            if kind == "place" and stop_of(step["at"]) and key in ("nx", "ny", "dx", "dy"):
                continue  # a place at a stop has no pattern
            out.append(("number", key, tr(title), more, step[key]))
        return out

    def _build(self, rows):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}
        for kind, key, title, more, _value in rows:
            if kind == "button":
                self.form.addRow(_tool(title, more))
                continue
            if kind == "pick":
                field = QtWidgets.QComboBox()
                field.setSizeAdjustPolicy(
                    QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
                field.setMinimumContentsLength(10)
                for text, name in more:
                    field.addItem(text, name)
                field.activated.connect(lambda _i, k=key, f=field: self.set(k, f.currentData()))
            elif kind == "check":
                field = QtWidgets.QCheckBox(title)
                field.toggled.connect(lambda on, k=key: self.set(k, on))
            else:
                unit, low, high, digits = more
                field = QtWidgets.QDoubleSpinBox() if digits else QtWidgets.QSpinBox()
                if digits:
                    field.setDecimals(digits)
                field.setRange(low, high)
                field.setSuffix(unit if unit == "°" else " " + unit if unit else "")
                field.setKeyboardTracking(False)
                field.valueChanged.connect(lambda v, k=key: self._typed(k, v))
            self.fields[key] = field
            if kind == "check":
                self.form.addRow(field)
            else:
                self.form.addRow(title, field)

    def _typed(self, key, value):
        if isinstance(key, tuple):
            point = list(self.steps[self.row]["point"])
            point[key[1]] = value
            key, value = key[0], point
        QtCore.QTimer.singleShot(0, lambda row=self.row: self.row == row and self.set(key, value))
