# SPDX-License-Identifier: LGPL-2.1-or-later
"""The panel beside the 3D view that leads through a simulation, step by step."""
import os

import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import icons, simulation, simview
from .catalog import tr

Qt = QtCore.Qt
WIDTH = 310
GREEN, AMBER, RED = "#35ad6e", "#e09a1a", "#e0564a"
AXES = (("normal", "⟂"), ("x", "X"), ("y", "Y"), ("z", "Z"))


def _button(text, action, icon=None, tip="", primary=False):
    button = QtWidgets.QPushButton(text)
    button.setAutoDefault(False)
    button.setFocusPolicy(Qt.NoFocus)
    if icon is not None:
        button.setIcon(icon)
    button.setToolTip(tip)
    if primary:
        button.setStyleSheet(
            "QPushButton { background: #2f7fe0; color: white; border: none; border-radius: 6px;"
            " padding: 8px 12px; font-weight: bold; } QPushButton:hover { background: #4a93ea; }"
            " QPushButton:disabled { background: rgba(128, 138, 150, 90);"
            " color: rgba(255, 255, 255, 150); }")
    button.clicked.connect(lambda: action())
    return button


def _tool(text, action, tip="", checkable=False):
    button = QtWidgets.QToolButton()
    button.setText(text)
    button.setAutoRaise(True)
    button.setFocusPolicy(Qt.NoFocus)
    button.setToolTip(tip)
    button.setCheckable(checkable)
    button.clicked.connect(lambda: action())
    return button


def _quiet(text="", wrap=True):
    label = QtWidgets.QLabel(text)
    label.setWordWrap(wrap)
    label.setEnabled(False)  # the theme's muted color
    return label


class Card(QtWidgets.QFrame):
    """One step: a number that turns into a check mark, a title and its content."""

    def __init__(self, number, title):
        super().__init__()
        self.setObjectName("FeatureFlow_Card")
        self.setStyleSheet("#FeatureFlow_Card { background: rgba(128, 138, 150, 28);"
                           " border: none; border-radius: 8px; }")
        self.number = str(number)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(10, 7, 10, 8)
        column.setSpacing(4)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(8)
        self.badge = QtWidgets.QLabel()
        self.badge.setFixedSize(20, 20)
        self.badge.setAlignment(Qt.AlignCenter)
        head.addWidget(self.badge)
        label = QtWidgets.QLabel(title)
        font = label.font()
        font.setBold(True)
        label.setFont(font)
        head.addWidget(label)
        head.addStretch()
        self.head = head
        column.addLayout(head)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(3)
        column.addLayout(self.body)
        self.done = None
        self.set_done(False)

    def set_done(self, done):
        if done == self.done:
            return
        self.done = done
        color = GREEN if done else "rgba(128, 138, 150, 110)"
        self.badge.setText("✓" if done else self.number)
        self.badge.setStyleSheet(f"background: {color}; color: white; border-radius: 10px;"
                                 " font-weight: bold;")


class Tile(QtWidgets.QFrame):
    """A result: click it to see its colors on the part."""

    def __init__(self, title, action):
        super().__init__()
        self._action = action
        self.setObjectName("FeatureFlow_Tile")
        self.setCursor(Qt.PointingHandCursor)
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(8, 5, 8, 6)
        column.setSpacing(0)
        self.value = QtWidgets.QLabel("–")
        font = self.value.font()
        font.setPointSizeF(font.pointSizeF() * 1.35)
        font.setBold(True)
        self.value.setFont(font)
        column.addWidget(self.value)
        column.addWidget(_quiet(title, False))
        self.mark(False)

    def set(self, text, color=""):
        self.value.setText(text)
        self.value.setStyleSheet(f"color: {color};" if color else "")

    def mark(self, on):
        edge = "2px solid #2f7fe0" if on else "2px solid transparent"
        self.setStyleSheet("#FeatureFlow_Tile { background: rgba(128, 138, 150, 40);"
                           f" border: {edge}; border-radius: 8px; }}")

    def mousePressEvent(self, _event):
        self._action()


class OwnMaterial(QtWidgets.QDialog):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.setWindowTitle(tr("Own Material"))
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(data["name"])
        form.addRow(tr("Name"), self.name)
        self.boxes = []
        for title, key, unit, top, digits in (
                (tr("Young's modulus"), "young", " MPa", 2e6, 0),
                (tr("Poisson's ratio"), "poisson", "", .49, 3),
                (tr("Density"), "density", " kg/m³", 3e4, 0),
                (tr("Yield strength"), "strength", " MPa", 1e5, 1)):
            box = QtWidgets.QDoubleSpinBox()
            box.setDecimals(digits)
            box.setRange(0 if key == "poisson" else 1, top)
            box.setValue(data[key])
            box.setSuffix(unit)
            form.addRow(title, box)
            self.boxes.append(box)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self):
        return (self.name.text() or tr("Own Material"),) + tuple(b.value() for b in self.boxes)


class Panel(QtWidgets.QDockWidget):
    def __init__(self, window, controller):
        super().__init__(tr("Simulation"), window)
        self.setObjectName("FeatureFlow_Simulation")
        self.setFeatures(QtWidgets.QDockWidget.NoDockWidgetFeatures)
        self.setTitleBarWidget(QtWidgets.QWidget(self))
        self._controller = controller
        self.runner = simulation.Runner(self)
        self.view = simview.ResultView(window)
        self.runner.progress.connect(self._progress)
        self.runner.finished.connect(self._finished)
        self._target = self._state = None
        self._message = ""
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page = QtWidgets.QWidget()
        self._column = column = QtWidgets.QVBoxLayout(page)
        column.setContentsMargins(8, 6, 8, 6)
        column.setSpacing(6)
        scroll.setWidget(page)
        self.setWidget(scroll)
        self.setMinimumWidth(WIDTH)
        self._build(column)
        self._scroll = scroll
        page.installEventFilter(self)
        window.addDockWidget(Qt.RightDockWidgetArea, self)
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() in (QtCore.QEvent.LayoutRequest, QtCore.QEvent.Resize):
            # Wide enough for its texts in every language, so that nothing is cut off.
            bar = self._scroll.verticalScrollBar()
            width = self._scroll.widget().minimumSizeHint().width()
            width += bar.sizeHint().width() if bar.maximum() > 0 else 0
            self.setMinimumWidth(max(WIDTH, width))
        return super().eventFilter(watched, event)

    # --- layout -----------------------------------------------------------------------
    def _build(self, column):
        self.start_card = QtWidgets.QWidget()
        start = QtWidgets.QVBoxLayout(self.start_card)
        start.setContentsMargins(4, 10, 4, 4)
        self.start_text = QtWidgets.QLabel()
        self.start_text.setWordWrap(True)
        start.addWidget(self.start_text)
        self.start_button = _button(tr("New Study"), self.new_study, primary=True)
        start.addWidget(self.start_button)
        column.addWidget(self.start_card)

        self.steps = QtWidgets.QWidget()
        steps = QtWidgets.QVBoxLayout(self.steps)
        steps.setContentsMargins(0, 0, 0, 0)
        steps.setSpacing(6)
        column.addWidget(self.steps)
        column.addStretch()

        self.material_card = card = Card(1, tr("Material"))
        self.material_box = QtWidgets.QComboBox()
        for key, data in simulation.MATERIALS.items():
            self.material_box.addItem(tr(data[0]), key)
        self.material_box.addItem(tr("Own Material") + " …", "own")
        self.material_box.activated.connect(self._pick_material)
        card.body.addWidget(self.material_box)
        self.material_text = _quiet()
        card.body.addWidget(self.material_text)
        steps.addWidget(card)

        self.fixed_card = card = Card(2, tr("Where is it held?"))
        self.fix_button = self._adder(card, "fixed")
        self.fixed_rows = QtWidgets.QVBoxLayout()
        card.body.addLayout(self.fixed_rows)
        steps.addWidget(card)

        self.load_card = card = Card(3, tr("What acts on it?"))
        self.pressure_button = self._adder(card, "pressure")
        self.force_button = self._adder(card, "force")
        self.load_rows = QtWidgets.QVBoxLayout()
        card.body.addLayout(self.load_rows)
        steps.addWidget(card)

        self.run_card = card = Card(4, tr("Calculate"))
        self.fine_buttons = {}
        for key, text in (("fast", tr("Fast")), ("normal", tr("Normal")), ("fine", tr("Fine"))):
            button = _tool(text, lambda k=key: self._option(simulation.FINE, k), checkable=True)
            self.fine_buttons[key] = button
            card.head.addWidget(button)
        self.run_button = _button(tr("Calculate"), self.calculate, primary=True)
        card.body.addWidget(self.run_button)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.bar.setRange(0, 1000)
        self.bar_text = _quiet()
        self.stop_button = _tool("✕", self.runner.cancel, tr("Cancel"))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.bar)
        row.addWidget(self.stop_button)
        self.bar_row = QtWidgets.QWidget()
        inner = QtWidgets.QVBoxLayout(self.bar_row)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(1)
        inner.addLayout(row)
        inner.addWidget(self.bar_text)
        card.body.addWidget(self.bar_row)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        card.body.addWidget(self.note)
        steps.addWidget(card)

        self.result_card = card = Card(5, tr("Result"))
        self.kind_buttons = {}
        for kind, text in (("part", tr("Part")), ("shape", tr("Optimized"))):
            button = _tool(text, lambda k=kind: self.show_result(k), checkable=True)
            self.kind_buttons[kind] = button
            card.head.addWidget(button)
        tiles = QtWidgets.QHBoxLayout()
        tiles.setSpacing(6)
        self.tiles = {}
        for field, title in (("safety", tr("Safety")), ("stress", tr("Stress")),
                             ("move", tr("Deflection"))):
            self.tiles[field] = Tile(title, lambda f=field: self.show_field(f))
            tiles.addWidget(self.tiles[field])
        card.body.addLayout(tiles)
        self.verdict = QtWidgets.QLabel()
        self.verdict.setWordWrap(True)
        card.body.addWidget(self.verdict)
        row = QtWidgets.QHBoxLayout()
        self.eye = _tool(tr("Show"), self.toggle_result, checkable=True)
        row.addWidget(self.eye)
        self.play = _tool("▶", self._play, tr("Move the deformation"), checkable=True)
        row.addWidget(self.play)
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.setToolTip(tr("How strongly the deformation is exaggerated"))
        self.slider.valueChanged.connect(lambda v: self.view.deform(v / 100))
        row.addWidget(self.slider)
        card.body.addLayout(row)
        steps.addWidget(card)

        self.light_card = card = Card(6, tr("Save material"))
        self.keep_button = self._adder(card, "keep")
        self.keep_text = _quiet()
        card.body.addWidget(self.keep_text)
        row = QtWidgets.QHBoxLayout()
        self.share_text = QtWidgets.QLabel()
        self.share = QtWidgets.QSlider(Qt.Horizontal)
        self.share.setRange(10, 80)
        self.share.setFocusPolicy(Qt.NoFocus)
        self.share.valueChanged.connect(self._share_moved)
        self.share.sliderReleased.connect(self._share_set)
        row.addWidget(self.share_text)
        row.addWidget(self.share)
        card.body.addLayout(row)
        self.optimize_button = _button(tr("Optimize Shape"), self.optimize, primary=True)
        card.body.addWidget(self.optimize_button)
        self.saved = QtWidgets.QLabel()
        self.saved.setWordWrap(True)
        card.body.addWidget(self.saved)
        self.use_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.use_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(_button(tr("Use as Body"), self.make_solid,
                              tip=tr("A solid body for further features, assemblies and drawings")))
        row.addWidget(_button(tr("Save STL"), self.save_stl, tip=tr("For 3D printing")))
        card.body.addWidget(self.use_row)
        steps.addWidget(card)

    def _adder(self, card, kind):
        label, pixmap = simulation.TABLE[kind]
        button = _tool("+ " + tr(label), lambda: self.add(kind),
                       tr("For the selected faces, or for the faces you click next"))
        button.setIcon(icons.icon("FeatureFlow_Sim_" + kind, pixmap))
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        card.head.addWidget(button)
        return button

    # --- actions ----------------------------------------------------------------------
    def target(self):
        return simulation.study()

    def new_study(self):
        found = simulation.candidates()
        if self.target() is not None:
            return self._say(tr("This document already has a study."))
        if len(found) != 1:
            return self._say(tr("Click the part to calculate first."))
        simulation.create(found[0])
        Gui.Selection.clearSelection()
        self.refresh()

    def _say(self, text):
        Gui.getMainWindow().statusBar().showMessage(text, 8000)
        self._message = text
        self.refresh()

    def add(self, kind):
        """On the selected faces; without any, on the ones that are clicked next."""
        target = self.target()
        if target is None:
            return self.new_study()
        self.view.hide()
        names = simulation.selected(target)
        if not names:
            self._controller.relation_bar.ask()
            return self._say(tr("Click one or more faces of the part (hold Ctrl or Cmd)."))
        self._message = ""
        simulation.apply(target, kind, names)
        self._controller.relation_bar.dismiss()
        Gui.Selection.clearSelection()
        self.refresh()

    def _option(self, name, value):
        simulation.set_option(self.target(), name, value)
        self.refresh()

    def _pick_material(self, index):
        target, key = self.target(), self.material_box.itemData(index)
        if key == "own":
            dialog = OwnMaterial(Gui.getMainWindow(), simulation.material(target))
            if dialog.exec() == QtWidgets.QDialog.Accepted:
                simulation.set_material(target, "own", dialog.values())
        else:
            simulation.set_material(target, key)
        self._state = None
        self.refresh()

    def _share_moved(self, number):
        self.share_text.setText(tr("Keep {} %").format(number))
        if not self.share.isSliderDown() and self.target() is not None:
            self._share_set()

    def _share_set(self):
        if self._target is not None:
            simulation.set_option(self._target, simulation.SHARE, self.share.value() / 100)

    def calculate(self, optimize=False):
        target = self.target()
        if target is None or self.runner.running():
            return
        self.view.hide()
        self._message = self.runner.start(target, optimize)
        self.refresh()

    def optimize(self):
        self.calculate(True)

    def _progress(self, text, share):
        self.bar.setValue(int(share * 1000))
        self.bar_text.setText(f"{text} …")

    def _finished(self, message):
        self._message = message
        target = self.target()
        if target is not None and self.isVisible() and simulation.result(target) is not None and (
                not message or simulation.shape_mesh(target)) and not (
                message == tr("Cancelled.")):
            checked = self.runner._optimize and simulation.result(target, "shape") is not None
            self.show_result("shape" if checked else "part")
        self.refresh()

    # --- results ----------------------------------------------------------------------
    def show_result(self, kind="part"):
        target = self.target()
        if target is None or simulation.result(target, kind) is None:
            return
        Gui.Selection.clearSelection()
        self.view.show(target, kind)
        self.refresh()

    def toggle_result(self):
        if self.view.shown():
            self.view.hide()
            self.refresh()
        else:
            self.show_result(self.view.kind if simulation.result(
                self.target(), self.view.kind) else "part")

    def show_field(self, field):
        self.view.field = field
        if self.view.shown():
            self.view.recolor(field)
            self.refresh()
        else:
            self.toggle_result()

    def _play(self):
        if not self.view.shown():
            self.toggle_result()
        self.view.play(not self.view.playing())
        self.refresh()

    def make_solid(self):
        self.view.hide()
        obj = simulation.make_solid(self.target())
        simulation.part(self.target()).ViewObject.Visibility = False
        self._say(tr("“{}” is in the model tree.").format(obj.Label))

    def save_stl(self):
        target = self.target()
        start = os.path.join(os.path.dirname(target.Document.FileName) or os.path.expanduser("~"),
                             simulation.part(target).Label + ".stl")
        path, _kind = QtWidgets.QFileDialog.getSaveFileName(
            Gui.getMainWindow(), tr("Save STL"), start, "STL (*.stl)")
        if path:
            simulation.shape_mesh(target).Mesh.write(path)
            self._say(tr("Saved: {}").format(os.path.basename(path)))

    # --- keeping up with the document -------------------------------------------------
    def open(self):
        self.show()
        self.refresh()

    def close_panel(self):
        self.view.hide()
        self.hide()

    def shut_down(self):
        self.runner.shut_down()
        self.close_panel()

    def _snapshot(self, target):
        """What is shown now; the panel is only filled anew when this changes."""
        if target is None:
            return (None, [o.Label for o in simulation.candidates()], self._message)
        found = []
        for obj, kind in simulation.conditions(target):
            found.append((obj.Name, obj.Label, kind, tuple(simulation.faces(obj)),
                          simulation.value(obj) if kind != "fixed" else 0,
                          getattr(obj, simulation.AXIS, ""), getattr(obj, simulation.FLIP, False)))
        results = [(o.Name, o.Signature) for o in target.Group
                   if simulation.KIND in o.PropertiesList]
        return (target.Name, simulation.part(target).Label, found, simulation.material(target),
                tuple(simulation.kept_faces(target)), getattr(target, simulation.SHARE),
                getattr(target, simulation.FINE), results, simulation.signature(target),
                self.runner.running(), self.view.shown(), self.view.kind, self.view.field,
                self.view.playing(), self._message)

    def refresh(self):
        if not self.isVisible():
            return
        self.view.place()
        target = self.target()
        if target is not None and not simulation.part(target).Shape.Faces:
            target = None
        if target is not None:
            simulation.show_directions(target)
        state = self._snapshot(target)
        if state == self._state:
            return
        self._state, self._target = state, target
        self.start_card.setVisible(target is None)
        self.steps.setVisible(target is not None)
        if target is None:
            self._fill_start()
        else:
            self._fill(target)

    def _fill_start(self):
        found = simulation.candidates()
        if len(found) == 1:
            text = tr("How strong is “{}”, and where can material go?").format(found[0].Label)
        else:
            text = tr("Click the part to calculate first.")
        self.start_text.setText(text)
        self.start_button.setEnabled(len(found) == 1)

    @staticmethod
    def _clear(layout):
        while layout.count():
            item = layout.takeAt(0).widget()
            if item is not None:
                item.hide()
                item.deleteLater()

    def _fill(self, target):
        data = simulation.material(target)
        index = self.material_box.findData(data["key"]) if data else -1
        self.material_box.setCurrentIndex(index)
        if data and data["key"] == "own":
            self.material_box.setItemText(index, data["name"])
        if data:
            self.material_text.setText(tr("Yield strength {}, modulus {}").format(
                simulation.text(data["strength"], "MPa"),
                simulation.text(data["young"] / 1000, "GPa")))
        self.material_card.set_done(bool(data and data["strength"] > 0 and data["young"] > 0))
        self._clear(self.fixed_rows)
        self._clear(self.load_rows)
        fixed = simulation.conditions(target, "fixed")
        loads = [(o, k) for o, k in simulation.conditions(target) if k != "fixed"]
        for obj, _kind in fixed:
            self.fixed_rows.addWidget(self._row(target, obj, "fixed"))
        for obj, kind in loads:
            self.load_rows.addWidget(self._row(target, obj, kind))
        self.fixed_card.set_done(bool(fixed))
        self.load_card.set_done(bool(loads))
        for key, button in self.fine_buttons.items():
            button.setChecked(key == getattr(target, simulation.FINE))
        lacking = simulation.missing(target)
        busy = self.runner.running()
        for button in (self.run_button, self.optimize_button):
            button.setEnabled(not lacking and not busy)
        self.run_button.setVisible(not busy)
        self.bar_row.setVisible(busy)
        note = self._message or (lacking[0] if lacking else "")
        self.note.setText(note)
        self.note.setVisible(bool(note) and not busy)
        self._fill_results(target)
        kept = len(simulation.kept_faces(target))
        self.keep_text.setText(
            tr("Held and loaded faces stay, and {} more.").format(kept) if kept
            else tr("Held and loaded faces stay."))
        share = round(getattr(target, simulation.SHARE) * 100)
        self.share.blockSignals(True)
        self.share.setValue(share)
        self.share.blockSignals(False)
        self.share_text.setText(tr("Keep {} %").format(share))

    def _row(self, target, obj, kind):
        row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(2)
        number = len(simulation.faces(obj))
        text = tr("1 face") if number == 1 else tr("{} faces").format(number)
        name = QtWidgets.QToolButton()
        name.setAutoRaise(True)
        name.setFocusPolicy(Qt.NoFocus)
        name.setText(text)
        name.setToolTip(tr("Show the faces in the model"))
        name.clicked.connect(lambda: self._mark_faces(target, obj))
        if kind != "fixed":
            field = QtWidgets.QDoubleSpinBox()
            field.setDecimals(3 if kind == "pressure" else 1)
            field.setRange(-1e9, 1e9)
            field.setValue(simulation.value(obj))
            field.setSuffix(" N" if kind == "force" else " MPa")
            field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
            field.setKeyboardTracking(False)
            field.setMinimumWidth(84)
            field.editingFinished.connect(
                lambda: self._later(lambda: self._change(target, obj, field.value())))
            line.addWidget(field)
        line.addWidget(name)
        line.addStretch()
        if kind == "force":
            now = getattr(obj, simulation.AXIS, "normal") or "normal"
            for axis, sign in AXES:
                tip = tr("Straight onto the face; for holes downwards") if axis == "normal" else tr(
                    "Along {}").format(sign)
                button = _tool(sign, lambda a=axis: self._later(
                    lambda: simulation.set_direction(target, obj, axis=a)), tip, True)
                button.setChecked(axis == now)
                line.addWidget(button)
            line.addWidget(_tool("⇅", lambda: self._later(lambda: simulation.set_direction(
                target, obj, flip=not getattr(obj, simulation.FLIP))), tr("Reverse")))
        line.addWidget(_tool("✕", lambda: self._later(
            lambda: simulation.delete(target, obj)), tr("Delete")))
        return row

    def _later(self, action):
        # The row that was clicked is rebuilt; let its signal finish first.
        def run():
            action()
            self.refresh()

        QtCore.QTimer.singleShot(0, run)

    @staticmethod
    def _change(target, obj, number):
        if number and abs(number - simulation.value(obj)) > 1e-9:
            simulation.set_value(target, obj, number)

    def _mark_faces(self, target, obj):
        self.view.hide()
        Gui.Selection.clearSelection()
        owner = simulation.part(target)
        for name in simulation.faces(obj):
            Gui.Selection.addSelection(owner.Document.Name, owner.Name, name)

    def _fill_results(self, target):
        kinds = [k for k in ("part", "shape") if simulation.result(target, k) is not None]
        kind = self.view.kind if self.view.kind in kinds else "part"
        obj = simulation.result(target, kind)
        self.result_card.setVisible(obj is not None)
        self.light_card.setVisible(obj is not None or simulation.shape_mesh(target) is not None)
        if obj is None:
            self.run_card.set_done(False)
            return
        old = simulation.outdated(target, obj)
        self.run_card.set_done(not old)
        self.result_card.set_done(not old)
        for key, button in self.kind_buttons.items():
            button.setVisible(len(kinds) > 1)
            button.setChecked(key == kind)
        shown = self.view.shown()
        safety = simulation.safety(target, obj)
        color = RED if safety < 1 else AMBER if safety < 1.5 else GREEN
        self.tiles["safety"].set(
            "> 100" if safety > 100 else simulation.text(round(safety, 1), "").strip(), color)
        self.tiles["stress"].set(simulation.text(float(f"{obj.MaxStress:.3g}"), "MPa"))
        self.tiles["move"].set(simulation.text(float(f"{obj.MaxMove:.2g}"), "mm"))
        for field, tile in self.tiles.items():
            tile.mark(shown and field == self.view.field)
        if old:
            text = tr("Something has changed since. Calculate again.")
        elif safety < 1:
            text = tr("The part yields: the stress exceeds the yield strength.")
        elif safety < 1.5:
            text = tr("It holds, but with little reserve.")
        else:
            text = tr("It holds. The part could carry {} times this load before it yields.").format(
                simulation.text(round(safety, 1), "").strip())
        if obj.MaxAtSupport and not old:
            text += " " + tr("The highest stress is at the edge of a fixed face, where the "
                             "calculation tends to show too much.")
        self.verdict.setText(text)
        self.eye.setChecked(shown)
        self.play.setChecked(self.view.playing())
        self._fill_light(target)

    def _fill_light(self, target):
        mesh = simulation.shape_mesh(target)
        self.use_row.setVisible(mesh is not None)
        self.saved.setVisible(mesh is not None)
        self.light_card.set_done(mesh is not None and not simulation.outdated(target, mesh))
        if mesh is None:
            return
        before = simulation.mass(target, simulation.part(target).Shape.Volume)
        after = simulation.mass(target, mesh.Mesh.Volume)
        unit, times = ("g", 1000) if before < 1 else ("kg", 1)
        text = tr("{} instead of {}, so {} % lighter.").format(
            simulation.text(float(f"{after * times:.3g}"), unit),
            simulation.text(float(f"{before * times:.3g}"), unit),
            round(100 * (1 - after / before)) if before else 0)
        checked = simulation.result(target, "shape")
        if checked is not None:
            text += " " + tr("Safety factor {}, deflection {}.").format(
                simulation.text(round(simulation.safety(target, checked), 1), "").strip(),
                simulation.text(float(f"{checked.MaxMove:.2g}"), "mm"))
        self.saved.setText(text)
