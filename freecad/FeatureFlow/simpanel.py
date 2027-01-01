# SPDX-License-Identifier: LGPL-2.1-or-later
"""The panel beside the 3D view that leads through a simulation, step by step."""
import os

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import femreport, femsetup, flow, icons, motion, simulation, simview
from .catalog import N, tr

Qt = QtCore.Qt
WIDTH = 310
STUDY_TIPS = {
    "static": N("A load that stays: stress, deflection and safety"),
    "frequency": N("How the part vibrates by itself, and at which frequencies"),
    "buckling": N("At how many times the load thin parts give way to the side"),
    "dynamic": N("Loads that change with time: shocks, vibration, sudden loads"),
    "heat": N("Temperatures, and the stresses that come from them"),
    "motion": N("How an assembly moves with motors, springs, forces and weight"),
    "flow": N("How air or a liquid flows around the part, or through it"),
}
CLICK = N("Click one or more faces of the part (hold Ctrl or Cmd).")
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
        self.done = None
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
        self.set_done(False)

    def set_done(self, done, number=None):
        if done == self.done and number in (None, self.number):
            return
        self.done, self.number = done, number or self.number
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


class Timeline(QtWidgets.QWidget):
    """A value over time; a click or drag chooses the moment shown on the part."""

    def __init__(self, choose):
        super().__init__()
        self._choose = choose
        self._data = self._bad = None
        self.setFixedHeight(76)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tr("Click or drag to see a moment"))

    def fill(self, times, values, moment, unit, bad=None):
        """unit is the text of the value now; times are in s, or shares of the load.

        bad: for each time whether it is marked red.
        """
        self._data = (times, values, moment, unit)
        self._bad = bad
        self.update()

    def _frame(self):
        return QtCore.QRectF(6, 6, self.width() - 12, self.height() - 26)

    def paintEvent(self, _event):
        if self._data is None:
            return
        times, values, moment, text = self._data
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        frame = self._frame()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QtGui.QColor(128, 138, 150, 40))
        painter.drawRoundedRect(frame.adjusted(-6, -6, 6, 4), 6, 6)
        low, high = min(0., float(values.min())), float(values.max())
        if low == 0 and float(values.min()) > .5 * high:  # temperatures around room heat
            low = float(values.min())
        end, size = float(times[-1]) or 1, (high - low) or 1

        def at(i):
            return QtCore.QPointF(
                frame.left() + float(times[i]) / end * frame.width(),
                frame.bottom() - (float(values[i]) - low) / size * frame.height())

        if self._bad is not None:
            painter.setBrush(QtGui.QColor(RED))
            edges = [i for i in range(len(times) + 1) if (i < len(times) and self._bad[i]) != (
                i > 0 and self._bad[i - 1])]
            for begin, stop in zip(edges[::2], edges[1::2]):
                left, right = at(begin).x(), at(stop - 1).x()
                band = QtCore.QRectF(left - 1, frame.top() - 4, max(right - left, 1) + 2,
                                     frame.height() + 6)
                painter.setOpacity(.35)
                painter.drawRect(band)
                painter.setOpacity(1)
        # The highest and lowest value of each pixel, so that no peak is lost.
        step = max(1, len(times) // max(int(frame.width()), 1))
        line = QtGui.QPolygonF()
        for start in range(0, len(times), step):
            part = values[start:start + step]
            for i in sorted({start + int(part.argmin()), start + int(part.argmax())}):
                line.append(at(i))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QtGui.QPen(QtGui.QColor("#2f7fe0"), 1.6))
        painter.drawPolyline(line)
        if moment is not None:
            here = at(moment)
            painter.setPen(QtGui.QPen(self.palette().color(QtGui.QPalette.WindowText), 1))
            painter.drawLine(QtCore.QPointF(here.x(), frame.top() - 4),
                             QtCore.QPointF(here.x(), frame.bottom() + 2))
            painter.setBrush(QtGui.QColor("#2f7fe0"))
            painter.drawEllipse(here, 3.5, 3.5)
        painter.setPen(self.palette().color(QtGui.QPalette.WindowText))
        painter.drawText(QtCore.QRectF(4, self.height() - 17, self.width() - 8, 16),
                         Qt.AlignLeft | Qt.AlignVCenter, text)

    def _pick(self, event):
        if self._data is None:
            return
        frame, times = self._frame(), self._data[0]
        share = min(max((event.position().x() - frame.left()) / frame.width(), 0), 1)
        self._choose(int(round(share * (len(times) - 1))))

    mousePressEvent = mouseMoveEvent = _pick


class Bars(QtWidgets.QWidget):
    """How many elements of a mesh have which quality, from poor at the left to perfect."""

    def __init__(self):
        super().__init__()
        self._counts = None
        self.setFixedHeight(46)
        self.setToolTip(tr("Number of elements by quality: poor at the left, perfect at the right"))

    def fill(self, counts):
        self._counts = counts
        self.update()

    def paintEvent(self, _event):
        if self._counts is None:
            return
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        scale = simview.colors("rank", len(self._counts))
        most, wide = max(int(self._counts.max()), 1), self.width() / len(self._counts)
        for i, count in enumerate(self._counts.tolist()):
            # Even a single poor element has to be seen.
            tall = max(3., (self.height() - 4) * count / most) if count else 1.
            painter.setBrush(QtGui.QColor(*scale[i]))
            painter.drawRoundedRect(QtCore.QRectF(
                i * wide + 1.5, self.height() - tall, wide - 3, tall), 2, 2)


class ShortNumber(QtWidgets.QDoubleSpinBox):
    """A field without zeros at the end: 10,000 m/s could be read as ten thousand."""

    def textFromValue(self, number):
        text = f"{number:.{self.decimals()}f}".rstrip("0").rstrip(".")
        return text.replace(".", self.locale().decimalPoint())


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
                (tr("Yield strength"), "strength", " MPa", 1e5, 1),
                (tr("Heat conductivity"), "conductivity", " W/(m·K)", 1e4, 2),
                (tr("Thermal expansion"), "expansion", " µm/(m·K)", 1e3, 1),
                (tr("Specific heat"), "capacity", " J/(kg·K)", 1e5, 0)):
            box = QtWidgets.QDoubleSpinBox()
            box.setDecimals(digits)
            box.setRange(0 if key == "poisson" else 10 ** -digits, top)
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
        self.view.changed = self._moved
        self.runner.progress.connect(self._progress)
        self.runner.finished.connect(self._finished)
        self._target = self._state = None
        self._message = ""
        self._mesh_open = self._touch_open = False
        self._net, self._net_data, self.pair_rows = None, {}, []
        self._parts = False  # whether an assembly is calculated
        self._curve, self._joint = "force", None  # what is drawn over time in a motion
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
            QtCore.QTimer.singleShot(0, self._show_numbers)
            QtCore.QTimer.singleShot(60, self._show_numbers)  # rows inside rows come later
        return super().eventFilter(watched, event)

    def _show_numbers(self):
        """Newer versions of Qt leave a field without arrows no room for its number."""
        for field in self._scroll.findChildren(QtWidgets.QAbstractSpinBox):
            if field.width() > 40 and field.lineEdit().width() < 10:
                field.lineEdit().setGeometry(field.rect().adjusted(5, 1, -5, -1))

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

        grid = QtWidgets.QGridLayout()
        grid.setSpacing(2)
        self.study_grid = grid
        self.study_buttons = {}
        for key, text in simulation.STUDIES.items():
            button = _tool(tr(text), lambda k=key: self.choose_study(k), tr(STUDY_TIPS[key]), True)
            button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            self.study_buttons[key] = button
        steps.addLayout(grid)

        self.material_card = card = Card(1, tr("Material"))
        self.member_box = QtWidgets.QComboBox()
        self.member_box.activated.connect(lambda _i: self._again())
        card.body.addWidget(self.member_box)
        self.material_box = QtWidgets.QComboBox()
        for key, data in simulation.MATERIALS.items():
            self.material_box.addItem(tr(data[0]), key)
        self.material_box.addItem(tr("Own Material") + " …", "own")
        self.material_box.activated.connect(self._pick_material)
        card.body.addWidget(self.material_box)
        self.material_text = _quiet()
        card.body.addWidget(self.material_text)
        steps.addWidget(card)

        self._build_flow(steps)

        self.fixed_card = card = Card(2, tr("Where is it held?"))
        self.fix_button = self._adder(card, "fixed")
        self._with_more(self.fix_button, simulation.SUPPORTS)
        self.fixed_rows = QtWidgets.QVBoxLayout()
        card.body.addLayout(self.fixed_rows)
        steps.addWidget(card)

        self._build_touch(steps)

        self.load_card = card = Card(3, tr("What acts on it?"))
        self.pressure_button = self._adder(card, "pressure")
        self.force_button = self._adder(card, "force")
        self.more_loads = self._with_more(self.force_button, (
            "force", "pressure", "torque", "bearing", "remote", "weight", "spin"))
        self.heat_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.heat_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.heat_buttons = [self._adder(card, k, row) for k in simulation.THERMAL[:3]]
        self._with_more(self.heat_buttons[-1], simulation.THERMAL + simulation.MECHANICAL)
        row.addStretch()
        card.body.addWidget(self.heat_row)
        self.motion_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.motion_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        for kind, tip in (("speed", tr("Turns or pushes a mate, with a speed or a force")),
                          ("spring", tr("Pulls a mate back to where it stands now")),
                          ("damper", tr("Slows a mate down, like friction"))):
            button = _tool("+ " + tr(motion.KINDS[kind][0]), lambda k=kind: self.add_drive(k), tip)
            row.addWidget(button)
        row.addStretch()
        self.way_box = QtWidgets.QComboBox()
        for way, text in motion.WAYS.items():
            self.way_box.addItem(tr("Gravity {}").format(text) if way else tr(text), way)
        self.way_box.activated.connect(
            lambda i: self._option(simulation.GRAVITY, self.way_box.itemData(i)))
        row.addWidget(self.way_box)
        card.body.addWidget(self.motion_row)
        self.load_rows = QtWidgets.QVBoxLayout()
        card.body.addLayout(self.load_rows)
        steps.addWidget(card)

        self.time_card = card = Card(4, tr("How does the load change?"))
        self.curve_box = QtWidgets.QComboBox()
        for key, text in simulation.CURVES.items():
            self.curve_box.addItem(tr(text), key)
        self.curve_box.activated.connect(
            lambda i: self._option(simulation.CURVE, self.curve_box.itemData(i)))
        beside = QtWidgets.QHBoxLayout()
        beside.addWidget(self.curve_box, 1)
        card.body.addLayout(beside)
        form = QtWidgets.QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(3)
        self.time_fields, self.time_labels = {}, {}
        for i, (name, title, unit, low, top, digits, factor) in enumerate((
                (simulation.LENGTH, tr("Length"), " ms", .001, 1e6, 3, 1),
                (simulation.HERTZ, tr("Frequency"), " Hz", .01, 1e6, 2, 1),
                (simulation.DAMPING, tr("Damping"), " %", 0, 50, 1, 100),
                (simulation.DURATION, tr("Look at"), " ms", 0, 1e7, 3, 1))):
            label = _quiet(title, False)
            field = self._number(name, unit, low, top, digits, factor)
            if i < 2:  # what belongs to the curve stands next to it
                field.setToolTip(title)
                beside.addWidget(field, 1)
            else:
                form.addWidget(label, 0, 2 * (i - 2))
                form.addWidget(field, 0, 2 * (i - 2) + 1)
            self.time_fields[name], self.time_labels[name] = field, label
        self.time_fields[simulation.DURATION].setSpecialValueText(tr("Automatic"))
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        card.body.addLayout(form)
        steps.addWidget(card)

        self._build_mesh(steps)

        self.run_card = card = Card(5, tr("Calculate"))
        self.fine_buttons = {}
        for key, text in (("fast", tr("Fast")), ("normal", tr("Normal")), ("fine", tr("Fine"))):
            button = _tool(text, lambda k=key: self._option(simulation.FINE, k), checkable=True)
            self.fine_buttons[key] = button
            card.head.addWidget(button)
        self.large_box = QtWidgets.QCheckBox(tr("Large deformations"))
        self.large_box.setToolTip(tr(
            "For thin and soft parts that bend a lot: the load is followed step by step. "
            "Takes much longer"))
        self.large_box.clicked.connect(lambda on: self._option(simulation.LARGE, bool(on)))
        self.bent_box = QtWidgets.QCheckBox(tr("Permanent bending"))
        self.bent_box.setToolTip(tr(
            "Beyond the yield strength the material stays bent. The load is put on and taken "
            "away again, to see what remains"))
        self.bent_box.clicked.connect(lambda on: self._option(simulation.BENT, bool(on)))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.large_box)
        row.addWidget(self.bent_box)
        row.addStretch(1)
        card.body.addLayout(row)
        self.warm_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.warm_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.warm_box = QtWidgets.QCheckBox(tr("Over time"))
        self.warm_box.setToolTip(tr("How the part warms up from 20 °C, instead of the final state"))
        self.warm_box.clicked.connect(lambda on: self._option(simulation.WARMING, bool(on)))
        row.addWidget(self.warm_box)
        self.warm_field = self._number(simulation.WARM_TIME, " s", .001, 1e8, 1, 1)
        row.addWidget(self.warm_field)
        card.body.addWidget(self.warm_row)
        self.span_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.span_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(_quiet(tr("Duration"), False))
        self.span_field = self._number(simulation.SPAN, " s", .01, 600, 2, 1)
        row.addWidget(self.span_field, 1)
        card.body.addWidget(self.span_row)
        self.collide_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.collide_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.collide_box = QtWidgets.QCheckBox(tr("Collisions"))
        self.collide_box.setToolTip(tr("Parts push each other away instead of passing through. "
                                       "Parts with a mate between them do not collide"))
        self.collide_box.clicked.connect(
            lambda on: self._option(simulation.COLLIDE, bool(on)))
        row.addWidget(self.collide_box, 1)
        self.touch_fields = []
        for name, title, tip in (
                (simulation.FRICTION, tr("Friction"),
                 tr("Coefficient of friction: about 0.15 for steel on steel")),
                (simulation.BOUNCE, tr("Bounce"),
                 tr("How much of its speed a part keeps when it bounces: 0 to 1"))):
            label, field = _quiet(title, False), self._number(name, "", 0, (
                1 if name == simulation.BOUNCE else 5), 2, 1)
            label.setToolTip(tip)
            field.setToolTip(tip)
            row.addWidget(label)
            row.addWidget(field, 1)
            self.touch_fields += [(name, label, field)]
        card.body.addWidget(self.collide_row)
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

        self.result_card = card = Card(6, tr("Result"))
        self.kind_buttons = {}
        for kind, text in (("part", tr("Part")), ("shape", tr("Optimized"))):
            button = _tool(text, lambda k=kind: self.show_result(k), checkable=True)
            self.kind_buttons[kind] = button
            card.head.addWidget(button)
        tiles = QtWidgets.QHBoxLayout()
        tiles.setSpacing(6)
        self.tiles = {}
        for field, title in (("temperature", tr("Temperature")), ("safety", tr("Safety")),
                             ("stress", tr("Stress")),
                             ("move", tr("Deflection")), ("plastic", tr("Stays stretched")),
                             ("flow", tr("Top speed")), ("slice", tr("Eddies")),
                             ("pressure", tr("Pressure"))):
            self.tiles[field] = Tile(title, lambda f=field: self.show_field(f))
            tiles.addWidget(self.tiles[field])
        card.body.addLayout(tiles)
        self._build_looks(card)
        self.mode_grid = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(self.mode_grid)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.mode_tiles = []
        for i in range(simulation.MODES):
            tile = Tile(tr("Shape {}").format(i + 1), lambda k=i: self.show_mode(k))
            self.mode_tiles.append(tile)
            grid.addWidget(tile, i // 3, i % 3)
        card.body.addWidget(self.mode_grid)
        self.curve_tiles = {}
        self.curves = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.curves)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for field, title in (("motor", tr("Motor")), ("force", tr("Mate Force")),
                             ("travel", tr("Position")), ("speed", tr("Speed"))):
            self.curve_tiles[field] = Tile(title, lambda f=field: self.show_curve(f))
            row.addWidget(self.curve_tiles[field])
        card.body.addWidget(self.curves)
        self.joint_box = QtWidgets.QComboBox()
        self.joint_box.setToolTip(tr("The mate whose values are shown"))
        self.joint_box.activated.connect(lambda i: self._pick_joint(self.joint_box.itemData(i)))
        card.body.addWidget(self.joint_box)
        self.timeline = Timeline(self.show_moment)
        card.body.addWidget(self.timeline)
        self.verdict = QtWidgets.QLabel()
        self.verdict.setWordWrap(True)
        card.body.addWidget(self.verdict)
        row = QtWidgets.QHBoxLayout()
        self.eye = _tool(tr("Show"), self.toggle_result, checkable=True)
        row.addWidget(self.eye)
        self.highest = _tool(tr("Highest"), lambda: self.show_moment(None),
                             tr("The highest value of each place over the whole time"), True)
        row.addWidget(self.highest)
        self.play = _tool("▶", self._play, tr("Move the deformation"), checkable=True)
        row.addWidget(self.play)
        self.slider = QtWidgets.QSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(50)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.setToolTip(tr("How strongly the deformation is exaggerated"))
        self.slider.valueChanged.connect(lambda v: self.view.deform(v / 100))
        row.addWidget(self.slider, 1000)
        row.addStretch(1)
        card.body.addLayout(row)
        steps.addWidget(card)

        self.detail_text = _quiet()
        self.detail_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card.body.addWidget(self.detail_text)

        self.light_card = card = Card(7, tr("Save material"))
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

    def _with_more(self, button, kinds):
        """A menu with the further kinds of support or load beside a button."""
        menu = QtWidgets.QMenu(button)
        for kind in kinds:
            label, pixmap = simulation.TABLE[kind]
            action = menu.addAction(icons.icon("FeatureFlow_Sim_" + kind, pixmap), tr(label))
            action.triggered.connect(lambda _=False, k=kind: self.add(k))
        button.setMenu(menu)
        button.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        return menu

    def _build_touch(self, steps):
        """How the parts of an assembly hold together."""
        self.touch_card = card = Card(3, tr("How do the parts touch?"))
        self.touch_all = QtWidgets.QComboBox()
        for kind, text in femsetup.KINDS.items():
            self.touch_all.addItem(tr(text), kind)
            self.touch_all.setItemData(self.touch_all.count() - 1, tr(femsetup.KIND_TIPS[kind]),
                                       Qt.ToolTipRole)
        self.touch_all.addItem(tr("Different for each pair"), "")
        self.touch_all.activated.connect(self._touch_all)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.touch_all, 1)
        self.touch_open = _tool("", self._toggle_touch, tr("Set each pair of parts"), True)
        row.addWidget(self.touch_open)
        card.body.addLayout(row)
        self.touch_box = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(self.touch_box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        self.touch_rows = QtWidgets.QVBoxLayout()
        column.addLayout(self.touch_rows)
        row = QtWidgets.QHBoxLayout()
        label = _quiet(tr("Bridge gaps up to"), False)
        label.setToolTip(tr("Parts that are this close count as touching, although there is a "
                            "little air between them"))
        row.addWidget(label)
        self.gap_field = self._number(simulation.GAP, " mm", 0, 1000, 3, 1, ShortNumber)
        row.addWidget(self.gap_field, 1)
        column.addLayout(row)
        card.body.addWidget(self.touch_box)
        steps.addWidget(card)

    def _build_mesh(self, steps):
        self.mesh_card = card = Card(4, tr("Mesh"))
        self.mesh_button = _tool(tr("Check mesh"), self.show_mesh, tr(
            "Makes the mesh only and shows how good its elements are"))
        card.head.addWidget(self.mesh_button)
        self.mesh_open = _tool("⚙", self._toggle_mesh, tr("Size of the elements"), True)
        card.head.addWidget(self.mesh_open)
        self.mesh_text = _quiet()
        card.body.addWidget(self.mesh_text)
        self.mesh_bars = Bars()
        card.body.addWidget(self.mesh_bars)
        self.mesh_box = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(self.mesh_box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        form = QtWidgets.QGridLayout()
        self.size_field = self._number(simulation.SIZE, " mm", 0, 1e5, 3, 1, ShortNumber)
        self.size_field.setSpecialValueText(tr("Automatic"))
        self.round_field = self._number(simulation.ROUND, "", 4, 100, 0, 1)
        for i, (text, field) in enumerate(((tr("Edge length"), self.size_field),
                                           (tr("Elements per circle"), self.round_field))):
            form.addWidget(_quiet(text, False), 0, 2 * i)
            form.addWidget(field, 0, 2 * i + 1)
        column.addLayout(form)
        row = QtWidgets.QHBoxLayout()
        self.finer_button = self._adder(card, "finer", row)
        row.addStretch(1)
        column.addLayout(row)
        self.finer_rows = QtWidgets.QVBoxLayout()
        column.addLayout(self.finer_rows)
        card.body.addWidget(self.mesh_box)
        self.refine_box = QtWidgets.QCheckBox(tr("Refine the mesh until the result is steady"))
        self.refine_box.setToolTip(tr(
            "Calculates several times. The mesh gets finer where the error is large, until stress "
            "and deflection hardly change"))
        self.refine_box.clicked.connect(lambda on: self._option(simulation.REFINE, bool(on)))
        card.body.addWidget(self.refine_box)
        steps.addWidget(card)

    def _build_looks(self, card):
        """Further fields, the edges of the elements, a section and values at a place."""
        self.looks = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(self.looks)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2)
        self.more_box = QtWidgets.QComboBox()
        self.more_box.setToolTip(tr("Further results"))
        self.more_box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.more_box.setMinimumContentsLength(9)
        self.more_box.activated.connect(self._pick_more)
        row.addWidget(self.more_box, 1)
        self.lines_button = _tool(tr("Mesh"), self._toggle_lines, tr("Edges of the elements"), True)
        self.cut_button = _tool(tr("Section"), self._toggle_cut, tr("Look inside the part"), True)
        self.probe_button = _tool(tr("Value"), self._toggle_probe,
                                  tr("Click a place on the part to read its value"), True)
        self.report_button = _tool(tr("Report"), self.report, tr(
            "All inputs and results with a picture, as a page to print or pass on"))
        for button in (self.lines_button, self.cut_button, self.probe_button, self.report_button):
            row.addWidget(button)
        column.addLayout(row)
        self.cut_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.cut_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.cut_axes = []
        for i, axis in enumerate("XYZ"):
            button = _tool(axis, lambda k=i: self._cut(axis=k), tr("Along {}").format(axis), True)
            self.cut_axes.append(button)
            row.addWidget(button)
        self.cut_slider = QtWidgets.QSlider(Qt.Horizontal)
        self.cut_slider.setRange(0, 200)
        self.cut_slider.setFocusPolicy(Qt.NoFocus)
        self.cut_slider.valueChanged.connect(lambda v: self._cut(share=v / 200))
        row.addWidget(self.cut_slider, 1)
        column.addWidget(self.cut_row)
        self.probe_text = QtWidgets.QLabel()
        column.addWidget(self.probe_text)
        card.body.addWidget(self.looks)
        self.view.probed = self._probed

    # --- looking closer ---------------------------------------------------------------
    def _pick_more(self, index):
        field = self.more_box.itemData(index)
        if field:
            self.show_field(field)

    def _toggle_lines(self):
        self.view.show_lines(not self.view.lines)
        self.refresh()

    def _toggle_cut(self):
        self.view.show_section(None if self.view.section else (0, .5))
        self.refresh()

    def _cut(self, axis=None, share=None):
        if self.view.section is None:
            return
        now = self.view.section
        self.view.show_section((now[0] if axis is None else axis,
                                now[1] if share is None else share))
        self.refresh()

    def _toggle_probe(self):
        self.probe_text.setText(tr("Click a place on the part.") if not self.view.probing else "")
        self.view.probe(not self.view.probing)
        self.refresh()

    def _probed(self, text):
        self.probe_text.setText(text)

    def report(self):
        target = self.target()
        if not self.view.shown():
            self.show_result()
        start = os.path.join(os.path.dirname(target.Document.FileName) or os.path.expanduser("~"),
                             simulation.part(target).Label + ".html")
        path, _kind = QtWidgets.QFileDialog.getSaveFileName(
            Gui.getMainWindow(), tr("Report"), start, "HTML (*.html)")
        if path:
            femreport.write(path, target, simulation.result(target, self._kind()), self.view)
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))
            self._say(tr("Saved: {}").format(os.path.basename(path)))

    def open_fem(self):
        """The same study in FreeCAD's own FEM workbench."""
        target = self.target()
        if target is None or self.runner.running():
            return
        self.view.hide()
        try:
            notes = femsetup.to_fem(target)
        except Exception as error:
            return self._say(str(error))
        self._message = notes
        if notes:
            QtWidgets.QMessageBox.information(Gui.getMainWindow(), "FEM", notes)

    # --- mesh and contact -------------------------------------------------------------
    def show_mesh(self):
        target = self.target()
        if target is None or self.runner.running():
            return
        found = simulation.result(target, "net")
        if found is not None and not simulation.outdated(target, found):
            if self.view.shown() and self.view.kind == "net":
                self.view.hide()
                return self.refresh()
            self.view.show(target, "net")
            return self.refresh()
        self.view.hide()
        self._message = self.runner.start(target, net=True)
        self.refresh()

    def _toggle_mesh(self):
        self._mesh_open = not self._mesh_open
        self._again()

    def _toggle_touch(self):
        self._touch_open = not self._touch_open
        self._again()

    def _touch_all(self, index):
        kind = self.touch_all.itemData(index)
        if kind:
            femsetup.set_all(self.target(), kind)
        else:
            self._touch_open = True
        self._again()

    def _fill_touch(self, target):
        pairs = femsetup.near(target)
        rules = [femsetup.rule(target, pair) for pair, _gap in pairs]
        kinds = {r["kind"] for r in rules}
        self.touch_all.setCurrentIndex(self.touch_all.findData(
            kinds.pop() if len(kinds) == 1 else "" if kinds else "bonded"))
        self.touch_all.setToolTip(tr(femsetup.KIND_TIPS.get(
            self.touch_all.currentData(), N("Set each pair of parts"))))
        self.touch_card.set_done(bool(pairs))
        self.touch_open.setText((tr("1 pair") if len(pairs) == 1 else tr("{} pairs").format(
            len(pairs))) + (" ▴" if self._touch_open else " ▾"))
        self.touch_open.setChecked(self._touch_open)
        self.touch_box.setVisible(self._touch_open)
        self.gap_field.setValue(simulation.option(target, simulation.GAP))
        self._clear(self.touch_rows)
        self.pair_rows = []
        for (pair, gap), how in zip(pairs, rules) if self._touch_open else ():
            self.touch_rows.addWidget(self._pair_row(target, pair, gap, how))

    def _pair_row(self, target, pair, gap, how):
        """Two parts, how they touch, and the numbers that belong to it."""
        row = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(row)
        column.setContentsMargins(0, 2, 0, 2)
        column.setSpacing(1)
        labels = " – ".join(target.Document.getObject(n).Label for n in pair)
        name = _tool(labels + (f"  ({simulation.text(round(gap, 3), 'mm')})" if gap else ""),
                     lambda: self._show_pair(target, pair), tr("Show the parts in the model"))
        column.addWidget(name)
        line = QtWidgets.QHBoxLayout()
        kinds = QtWidgets.QComboBox()
        for kind, text in femsetup.KINDS.items():
            kinds.addItem(tr(text), kind)
            kinds.setItemData(kinds.count() - 1, tr(femsetup.KIND_TIPS[kind]), Qt.ToolTipRole)
        kinds.setCurrentIndex(kinds.findData(how["kind"]))
        kinds.setToolTip(tr(femsetup.KIND_TIPS[how["kind"]]))
        kinds.activated.connect(lambda i: self._later(
            lambda: femsetup.set_rule(target, pair, kind=kinds.itemData(i))))
        line.addWidget(kinds, 1)
        fields = {}
        for key, sign, unit, tip, there in (
                ("friction", "µ ", "", tr("Coefficient of friction: about 0.15 for steel on steel"),
                 how["kind"] == "friction"),
                ("overlap", "δ ", " mm", tr("Press fit: how much thicker the first part is at this "
                                            "face than it is drawn. Below 0 it leaves a gap"),
                 how["kind"] in femsetup.STEPWISE and not gap)):
            if not there:
                continue
            field = ShortNumber()
            field.setDecimals(3)
            field.setRange(0 if key == "friction" else -100, 100)
            field.setPrefix(sign)
            field.setSuffix(unit)
            field.setValue(how[key])
            field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
            field.setKeyboardTracking(False)
            field.setToolTip(tip)
            field.editingFinished.connect(lambda k=key, f=field: abs(f.value() - how[k]) > 1e-9
                                          and self._later(lambda: femsetup.set_rule(
                                              target, pair, **{k: f.value()})))
            line.addWidget(field)
            fields[key] = field
        column.addLayout(line)
        self.pair_rows.append((pair, kinds, fields))
        return row

    def _show_pair(self, target, pair):
        self.view.hide()
        Gui.Selection.clearSelection()
        owner = simulation.part(target)
        for name in pair:
            Gui.Selection.addSelection(owner.Document.Name, owner.Name, name + ".")
        self._controller.relation_bar.dismiss()

    def _fill_mesh(self, target):
        found = simulation.result(target, "net")
        fresh = found is not None and not simulation.outdated(target, found)
        self.mesh_card.set_done(fresh)
        self.mesh_open.setChecked(self._mesh_open)
        self.mesh_box.setVisible(self._mesh_open)
        on = self.view.shown() and self.view.kind == "net"
        self.mesh_button.setText(tr("Hide mesh") if on else tr("Show mesh") if fresh else
                                 tr("Check mesh"))
        self.mesh_button.setEnabled(not self.runner.running())
        text, detail = "", ""
        if fresh:
            if self._net != found.Signature:
                self._net, self._net_data = found.Signature, {
                    k: v for k, v in simulation.load(found).items()
                    if k in ("quality", "quality_counts", "poor", "cells", "nodes")}
            text, detail = femsetup.tell_mesh(self._net_data)
            self.mesh_bars.fill(self._net_data["quality_counts"])
        elif self._mesh_open:
            text = tr("Elements with edges of about {}.").format(simulation.text(
                float(f"{femsetup.edge(target):.2g}"), "mm"))
        self.mesh_text.setText(text + (" " + detail if self._mesh_open and detail else ""))
        self.mesh_text.setToolTip(detail)
        self.mesh_text.setVisible(bool(text))
        self.mesh_bars.setVisible(fresh and (on or self._mesh_open))
        if not self._mesh_open:
            return
        self.size_field.setValue(simulation.option(target, simulation.SIZE))
        self.round_field.setValue(simulation.option(target, simulation.ROUND))
        self._clear(self.finer_rows)
        for number, (names, size) in enumerate(femsetup.finer(target)):
            self.finer_rows.addWidget(self._finer_row(target, number, names, size))

    def _finer_row(self, target, number, names, size):
        row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        field = ShortNumber()
        field.setDecimals(3)
        field.setRange(.001, 1e5)
        field.setValue(size)
        field.setSuffix(" mm")
        field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
        field.setKeyboardTracking(False)
        field.setToolTip(tr("Edge length"))
        field.editingFinished.connect(lambda: abs(field.value() - size) > 1e-9 and self._later(
            lambda: femsetup.change_finer(target, number, field.value())))
        line.addWidget(field)
        text = tr("1 face") if len(names) == 1 else tr("{} faces").format(len(names))
        line.addWidget(_tool(text, lambda: self._mark_names(names),
                             tr("Show the faces in the model")))
        line.addStretch(1)
        line.addWidget(_tool("✕", lambda: self._later(
            lambda: femsetup.change_finer(target, number)), tr("Delete")))
        return row

    def _build_flow(self, steps):
        """What flows, and where: only for the wind tunnel."""
        self.fluid_card = card = Card(1, tr("What flows?"))
        row = QtWidgets.QHBoxLayout()
        self.fluid_box = QtWidgets.QComboBox()
        for key, data in flow.FLUIDS.items():
            self.fluid_box.addItem(tr(data[0]), key)
        self.fluid_box.activated.connect(self._pick_fluid)
        row.addWidget(self.fluid_box, 1)
        self.wind_field = self._number(simulation.WIND, " m/s", .001, 1000, 3, 1, ShortNumber)
        self.rate_field = self._number(simulation.RATE, " l/min", .001, 1e7, 3, 1, ShortNumber)
        for field in (self.wind_field, self.rate_field):
            row.addWidget(field)
        self.rate_button = _tool("⇄", lambda: self._option(simulation.BY_RATE, not (
            simulation.option(self._target, simulation.BY_RATE))),
            tr("Switch between the speed and the amount per minute"))
        row.addWidget(self.rate_button)
        card.body.addLayout(row)
        self.wind_text = _quiet()
        card.body.addWidget(self.wind_text)
        steps.addWidget(card)

        self.where_card = card = Card(2, tr("Where does it flow?"))
        row = QtWidgets.QHBoxLayout()
        self.inside_buttons = {}
        for inside, text in ((False, tr("Around the part")), (True, tr("Through the part"))):
            button = _tool(text, lambda i=inside: self._choose_inside(i), checkable=True)
            self.inside_buttons[inside] = button
            row.addWidget(button)
        row.addStretch(1)
        self.towards_box = QtWidgets.QComboBox()
        for way, (text, _axis) in flow.WAYS.items():
            self.towards_box.addItem(tr("Towards {}").format(text), way)
        self.towards_box.activated.connect(
            lambda i: self._option(simulation.TOWARDS, self.towards_box.itemData(i)))
        row.addWidget(self.towards_box)
        card.body.addLayout(row)
        self.port_rows = QtWidgets.QWidget()
        rows = QtWidgets.QVBoxLayout(self.port_rows)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(3)
        row = QtWidgets.QHBoxLayout()
        self.port_buttons = [self._adder(card, kind, row) for kind in ("inlet", "outlet")]
        row.addStretch(1)
        rows.addLayout(row)
        self.port_list = QtWidgets.QVBoxLayout()
        rows.addLayout(self.port_list)
        card.body.addWidget(self.port_rows)
        steps.addWidget(card)

    def _pick_fluid(self, index):
        target, key = self.target(), self.fluid_box.itemData(index)
        old = flow.FLUIDS[simulation.option(target, simulation.FLUID)]
        if simulation.option(target, simulation.WIND) == old[3]:  # not chosen by the user
            simulation.set_option(target, simulation.WIND, flow.FLUIDS[key][3])
        self._option(simulation.FLUID, key)

    def _choose_inside(self, inside):
        self._message = ""
        self.view.hide()
        self._controller.relation_bar.dismiss()
        self._option(simulation.INSIDE, inside)
        self._again()

    def _fill_flow(self, target):
        inside = simulation.option(target, simulation.INSIDE)
        rate = inside and simulation.option(target, simulation.BY_RATE)
        self.fluid_card.set_done(True)
        self.fluid_box.setCurrentIndex(self.fluid_box.findData(
            simulation.option(target, simulation.FLUID)))
        self.wind_field.setValue(simulation.option(target, simulation.WIND))
        self.rate_field.setValue(simulation.option(target, simulation.RATE))
        self.wind_field.setVisible(not rate)
        self.rate_field.setVisible(rate)
        self.rate_button.setVisible(inside)
        for key, button in self.inside_buttons.items():
            button.setChecked(key == inside)
        self.towards_box.setVisible(not inside)
        self.towards_box.setCurrentIndex(self.towards_box.findData(
            simulation.option(target, simulation.TOWARDS)))
        self.port_rows.setVisible(inside)
        self._clear(self.port_list)
        ports = [(kind, which, name) for kind, which in (
            ("inlet", simulation.INLET), ("outlet", simulation.OUTLET))
            for name in simulation.option(target, which)] if inside else []
        for kind, which, name in ports:
            self.port_list.addWidget(self._port_row(target, kind, which, name))
        lacking = flow.missing(target)
        if not lacking and self._message == tr(CLICK):  # done, by way of the bar
            self._message = ""
        self.where_card.set_done(not lacking)
        text = tr("{} km/h").format(simulation.text(round(
            simulation.option(target, simulation.WIND) * 3.6, 1), "").strip())
        if inside:
            try:
                text = tr("{} in the inlet").format(simulation.text(
                    float(f"{flow.speed(target):.3g}"), "m/s")) if rate else ""
            except flow.Unusable:
                text = ""
        self.wind_text.setText(text)
        self.wind_text.setVisible(bool(text) and not (rate and lacking))

    def _port_row(self, target, kind, which, name):
        row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        button = _tool(tr(simulation.TABLE[kind][0]) + f": {flow.size_text(target, name)}",
                       lambda: self._mark_names([name]), tr("Show the faces in the model"))
        line.addWidget(button)
        line.addStretch()
        line.addWidget(_tool("✕", lambda: self._later(
            lambda: flow.close_faces(target, which, [name])), tr("Delete")))
        return row

    def _number(self, name, unit, low, top, digits, factor, kind=QtWidgets.QDoubleSpinBox):
        """A field for a setting of the study; factor turns it into what is shown."""
        field = kind()
        field.setDecimals(digits)
        field.setRange(low, top)
        field.setSuffix(unit)
        field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
        field.setKeyboardTracking(False)
        field.factor = factor
        field.editingFinished.connect(lambda: self._typed(name, field))
        return field

    def _typed(self, name, field):
        if self._target is None:
            return
        now = simulation.option(self._target, name)
        if abs(field.value() - now * field.factor) > 10 ** -field.decimals() / 2:
            self._option(name, field.value() / field.factor)

    def _adder(self, card, kind, row=None):
        label, pixmap = simulation.TABLE[kind]
        button = _tool("+ " + tr(label), lambda: self.add(kind),
                       tr("For the selected faces, or for the faces you click next"))
        button.setIcon(icons.icon("FeatureFlow_Sim_" + kind, pixmap))
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        (card.head if row is None else row).addWidget(button)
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
        if kind == "fixed" and simulation.study_kind(target) == "motion":
            return self._say(tr("Fix one part of the assembly: Assembly tab, Fix / Float."))
        if kind in ("inlet", "outlet"):
            if simulation.study_kind(target) != "flow":
                self.choose_study("flow")
            simulation.set_option(target, simulation.INSIDE, True)
        elif (simulation.study_kind(target) in ("flow", "motion") and kind != "force"
              or kind not in (*simulation.SUPPORTS, "keep", "finer")
              and kind not in simulation.LOADS[simulation.study_kind(target)]):
            self.choose_study("heat" if kind in simulation.THERMAL else "static")
            self.view.hide()
        names = simulation.selected(target)
        if kind in femsetup.WITHOUT_FACES:
            names = []
        elif not names:
            self._waiting = kind if kind not in ("fixed", "force", "pressure") else None
            self._controller.relation_bar.ask()
            return self._say(tr(CLICK))
        if kind == "finer":
            femsetup.add_finer(target, names)
            self._message, self._mesh_open = "", True
        else:
            self._message = simulation.apply(
                target, kind, names, simulation.START.get(kind) if kind not in (
                    "force", "pressure", "temperature", "heat", "convection") else None)
        self._controller.relation_bar.dismiss()
        Gui.Selection.clearSelection()
        self.refresh()

    def wind_tunnel(self):
        """From the command bar: a study, if there is none yet, and its page for flows."""
        if self.target() is None:
            self.new_study()
        if self.target() is not None:
            self.choose_study("flow")

    def add_drive(self, kind):
        """On the mate selected in the model tree, else on the next free one."""
        target = self.target()
        can = {j.Name: j for j in motion.drivable(simulation.part(target))}
        chosen = next((can[o.Name] for o in Gui.Selection.getSelection() if o.Name in can), None)
        if not motion.add_drive(target, kind, chosen):
            return self._say(tr("No mate can turn or slide. A concentric mate can, for example."))
        self._message = ""
        self.refresh()

    def show_curve(self, field):
        self._curve = field
        self._again()

    def _pick_joint(self, number):
        self._joint = number
        self._again()

    def choose_study(self, kind):
        target = self.target()
        if target is None or self.runner.running():
            self._state = None
            return self.refresh()
        self._message = ""
        self.view.hide()
        self._controller.relation_bar.dismiss()
        simulation.set_option(target, simulation.STUDY, kind)
        self.view.field = {"heat": "temperature", "motion": "speed", "flow": "flow"}.get(kind, "stress")
        if simulation.result(target, simulation.result_kind(target)) is not None:
            self.show_result(simulation.result_kind(target))
        self._again()

    def _again(self):
        self._state = None
        self.refresh()

    def _member(self):
        """The component whose material is shown; None for all."""
        target, name = self.target(), self.member_box.currentData()
        return target.Document.getObject(name) if name and self._parts else None

    def _option(self, name, value):
        simulation.set_option(self.target(), name, value)
        self.refresh()

    def _pick_material(self, index):
        target, key = self.target(), self.material_box.itemData(index)
        item = self._member()
        if key == "own":
            dialog = OwnMaterial(Gui.getMainWindow(), simulation.material(target, item))
            if dialog.exec() == QtWidgets.QDialog.Accepted:
                simulation.set_material(target, "own", dialog.values(), item)
        else:
            simulation.set_material(target, key, item=item)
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
        if self.view.kind == "net":
            self.view.kind = "part"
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
        kind = self.runner._kind
        if (target is not None and self.isVisible() and message != tr("Cancelled.")
                and simulation.result(target, kind) is not None
                and (not message or self.runner._optimize and simulation.shape_mesh(target))):
            if kind == "net":
                self.view.field = "rank"
            checked = self.runner._optimize and simulation.result(target, "shape") is not None
            self.show_result("shape" if checked else kind)
            seen = self.mesh_card if kind == "net" else self.result_card
            QtCore.QTimer.singleShot(50, lambda: self._scroll.ensureWidgetVisible(seen, 0, 6))
        self.refresh()

    # --- results ----------------------------------------------------------------------
    def _kind(self):
        """The kind of result on show: that of the study, or the optimized shape."""
        if self.view.shown() and self.view.kind == "net":
            return "net"
        kind = simulation.result_kind(self._target or self.target())
        if kind == "part" and self.view.kind == "shape" and simulation.result(
                self.target(), "shape") is not None:
            return "shape"
        return kind

    def show_result(self, kind=None):
        target = self.target()
        kind = kind or self._kind()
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
            self.show_result()

    def show_field(self, field):
        if self.view.shown():
            self.view.recolor(field)
            self.refresh()
        else:
            self.view.field = field
            self.toggle_result()

    def show_mode(self, mode):
        self.view.mode = mode
        if not self.view.shown():
            self.show_result()
        self.view.show_mode(mode)
        self._again()

    def show_moment(self, moment):
        self.view.play(False)
        if not self.view.shown():
            self.show_result()
        self.view.show_moment(moment)
        self.refresh()

    def _moved(self):
        """The playing result has come to another moment."""
        if self._target is not None:
            self._fill_timeline(self._target)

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
        for obj, kind in simulation.active(target):
            found.append((obj.Name, obj.Label, kind, tuple(simulation.faces(obj)),
                          simulation.value(obj) if kind != "fixed" else 0,
                          simulation.ambient(obj) if kind == "convection" else 0,
                          str(femsetup.data(obj)) if kind in femsetup.FIELDS else "",
                          getattr(obj, simulation.AXIS, ""), getattr(obj, simulation.FLIP, False)))
        results = [(o.Name, o.Signature) for o in target.Group
                   if simulation.KIND in o.PropertiesList]
        return (target.Name, simulation.part(target).Label, found,
                [(o.Label, simulation.material(target, o)) for o, _s in simulation.members(target)],
                [simulation.option(target, name) for name in simulation.OPTIONS],
                None if self.view.playing() else self.view.moment, self.view.mode,
                tuple(simulation.kept_faces(target)), getattr(target, simulation.SHARE),
                getattr(target, simulation.FINE), results, simulation.signature(target),
                self.runner.running(), self.view.shown(), self.view.kind, self.view.field,
                self.view.playing(), self._message, self.view.lines, self.view.section,
                self.view.probing, self._mesh_open, self._touch_open)

    def refresh(self):
        if not self.isVisible():
            return
        self.view.place()
        target = self.target()
        if target is not None and not any(s.Faces for _o, s in simulation.members(target)):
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
        kind = simulation.study_kind(target)
        members = simulation.members(target)
        self._parts = simulation.is_assembly(simulation.part(target))
        for key, button in self.study_buttons.items():
            button.setChecked(key == kind)
            button.setVisible(key != "motion" or self._parts)
        there = [b for k, b in self.study_buttons.items() if k != "motion" or self._parts]
        if self.study_grid.count() != len(there):
            while self.study_grid.count():
                self.study_grid.takeAt(0)
            for i, button in enumerate(there):
                self.study_grid.addWidget(button, i // 4, i % 4)
        self._fill_members(members)
        data = simulation.material(target, self._member())
        index = self.material_box.findData(data["key"]) if data else -1
        self.material_box.setCurrentIndex(index)
        if data and data["key"] == "own":
            self.material_box.setItemText(index, data["name"])
        if data:
            text = tr("Yield strength {}, modulus {}").format(
                simulation.text(data["strength"], "MPa"),
                simulation.text(data["young"] / 1000, "GPa"))
            if kind == "motion":
                text = tr("Density {}").format(simulation.text(data["density"], "kg/m³"))
            if kind == "heat":
                text = tr("Conductivity {}, expansion {}").format(
                    simulation.text(data["conductivity"], "W/(m·K)"),
                    simulation.text(data["expansion"], "µm/(m·K)"))
            others = [o.Label for o, _s in members if self._parts and self._member() is None
                      and simulation.material(target, o) != data]
            if others:
                text = tr("Other material: {}").format(", ".join(others))
            self.material_text.setText(text)
        self.material_card.set_done(bool(data and data["strength"] > 0 and data["young"] > 0))
        self._clear(self.fixed_rows)
        self._clear(self.load_rows)
        fixed = [(o, k) for o, k in simulation.active(target) if k in simulation.SUPPORTS]
        loads = [(o, k) for o, k in simulation.active(target) if k not in simulation.SUPPORTS]
        for obj, support in fixed:
            self.fixed_rows.addWidget(self._row(target, obj, support))
        for obj, load in loads:
            self.load_rows.addWidget(self._row(target, obj, load))
        drives = motion.drives(target) if kind == "motion" else []
        for number, drive in enumerate(drives):
            self.load_rows.addWidget(self._drive_row(target, number, drive))
        self._fill_kind(target, kind)
        self.fixed_card.set_done(bool(fixed))
        self.load_card.set_done(bool(loads or drives or (
            kind == "motion" and simulation.option(target, simulation.GRAVITY))))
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
        self._count_cards()
        kept = len(simulation.kept_faces(target))
        text = (tr("Held and loaded faces stay, and {} more.").format(kept) if kept
                else tr("Held and loaded faces stay."))
        self.keep_text.setText(text)
        self.keep_text.setVisible(bool(kept))
        self.optimize_button.setToolTip(text)
        share = round(getattr(target, simulation.SHARE) * 100)
        self.share.blockSignals(True)
        self.share.setValue(share)
        self.share.blockSignals(False)
        self.share_text.setText(tr("Keep {} %").format(share))

    def _fill_members(self, members):
        """The choice between all parts and one of them, for the material."""
        self.member_box.setVisible(self._parts)
        wanted = [(tr("All parts"), None)] + [(o.Label, o.Name) for o, _s in members]
        box = self.member_box
        if not self._parts or [(box.itemText(i), box.itemData(i))
                               for i in range(box.count())] == wanted:
            return
        now = box.currentData()
        box.clear()
        for label, name in wanted:
            box.addItem(label, name)
        box.setCurrentIndex(max(box.findData(now), 0))

    def _fill_kind(self, target, kind):
        """Shows what belongs to this kind of study."""
        heat, moving, runs = kind == "heat", kind == "dynamic", kind == "motion"
        wind = kind == "flow"
        self.material_card.setVisible(not wind)
        self.fluid_card.setVisible(wind)
        self.where_card.setVisible(wind)
        if wind:
            self._fill_flow(target)
        self.fixed_card.setVisible(not runs and not wind)
        self.motion_row.setVisible(runs)
        self.way_box.setCurrentIndex(self.way_box.findData(
            simulation.option(target, simulation.GRAVITY)))
        self.span_row.setVisible(runs)
        self.span_field.setValue(simulation.option(target, simulation.SPAN))
        self.collide_row.setVisible(runs)
        collide = simulation.option(target, simulation.COLLIDE)
        self.collide_box.setChecked(collide)
        for name, label, field in self.touch_fields:
            field.setValue(simulation.option(target, name))
            label.setVisible(collide)
            field.setVisible(collide)
        for button in self.fine_buttons.values():
            button.setVisible(not runs)
        self.load_card.setVisible(kind != "frequency" and not wind)
        self.pressure_button.setVisible(not heat and not runs)
        self.force_button.setVisible(not heat)
        self.heat_row.setVisible(heat)
        self.time_card.setVisible(moving)
        self.time_card.set_done(moving)
        self.large_box.setVisible(kind in ("static", "dynamic"))
        self.large_box.setChecked(simulation.option(target, simulation.LARGE))
        self.bent_box.setVisible(kind == "static")
        self.bent_box.setChecked(simulation.option(target, simulation.BENT))
        touching = self._parts and kind in ("static", "frequency", "buckling", "dynamic")
        self.touch_card.setVisible(touching)
        if touching:
            self._fill_touch(target)
        self.mesh_card.setVisible(not runs and not wind)
        if not runs and not wind:
            self._fill_mesh(target)
        refines = simulation.option(target, simulation.REFINE)
        self.refine_box.setVisible(
            kind == "static" and (refines or self._mesh_open)
            and not simulation.option(target, simulation.LARGE)
            and not simulation.option(target, simulation.BENT)
            and not (touching and femsetup.stepwise(target)))
        self.refine_box.setChecked(refines)
        self.warm_row.setVisible(heat)
        warm = simulation.option(target, simulation.WARMING)
        self.warm_box.setChecked(warm)
        self.warm_field.setVisible(warm)
        self.warm_field.setValue(simulation.option(target, simulation.WARM_TIME))
        curve = simulation.option(target, simulation.CURVE)
        self.curve_box.setCurrentIndex(self.curve_box.findData(curve))
        shown = {simulation.LENGTH: curve in ("ramp", "pulse"), simulation.HERTZ: curve == "sine",
                 simulation.DAMPING: not simulation.option(target, simulation.LARGE),
                 simulation.DURATION: True}
        for name, field in self.time_fields.items():
            field.setVisible(shown[name])
            if name in (simulation.DAMPING, simulation.DURATION):
                self.time_labels[name].setVisible(shown[name])
            field.setValue(simulation.option(target, name) * field.factor)

    def _count_cards(self):
        number = 0
        for card in (self.material_card, self.fluid_card, self.where_card,
                     self.fixed_card, self.touch_card, self.load_card, self.time_card,
                     self.mesh_card, self.run_card, self.result_card, self.light_card):
            if not card.isHidden():
                number += 1
                card.set_done(card.done, str(number))

    def _row(self, target, obj, kind):
        row = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(row)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(1)
        line = QtWidgets.QHBoxLayout()
        line.setSpacing(2)
        column.addLayout(line)
        number = len(simulation.faces(obj))
        text = tr("1 face") if number == 1 else tr("{} faces").format(number)
        name = QtWidgets.QToolButton()
        name.setAutoRaise(True)
        name.setFocusPolicy(Qt.NoFocus)
        name.setText(text)
        name.setToolTip(tr("Show the faces in the model"))
        name.clicked.connect(lambda: self._mark_faces(target, obj))
        if kind not in ("fixed", "force", "pressure", "temperature", "heat", "convection"):
            name.setText(tr(simulation.TABLE[kind][0]))  # these need their name to be told apart
            name.setToolTip(f"{text}: {name.toolTip()}")
        if kind in simulation.UNITS:
            new = kind in ("torque", "weight", "spin", "elastic", "radiation", "source")
            field = (ShortNumber if new else QtWidgets.QDoubleSpinBox)()
            field.setDecimals(3 if new or kind == "pressure" else 1)
            field.setRange({"temperature": -273.1, "convection": .1, "elastic": 0, "weight": 0,
                            "radiation": 0}.get(kind, -1e9), 1 if kind == "radiation" else 1e9)
            field.setValue(simulation.value(obj))
            field.setSuffix(" " + simulation.UNITS[kind])
            field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
            field.setKeyboardTracking(False)
            field.setMinimumWidth(84)
            field.editingFinished.connect(
                lambda: self._later(lambda: self._change(target, obj, field.value())))
            line.addWidget(field)
        if kind == "convection":
            around = QtWidgets.QDoubleSpinBox()
            around.setDecimals(1)
            around.setRange(-273.1, 1e5)
            around.setValue(simulation.ambient(obj))
            around.setSuffix(" °C")
            around.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
            around.setKeyboardTracking(False)
            around.setToolTip(tr("Temperature of the air or liquid"))
            around.editingFinished.connect(lambda: self._later(
                lambda: self._change_ambient(target, obj, around.value())))
            field.setToolTip(tr("Heat transfer: still air about 10, fan 50, flowing water 1000"))
            line.addWidget(around)
        line.addWidget(name)
        line.addStretch()
        if kind in femsetup.FIELDS:
            self._more_fields(target, obj, kind, column, line)
        if kind == "torque":
            line.addWidget(_tool("⇅", lambda: self._later(lambda: simulation.set_direction(
                target, obj, flip=not getattr(obj, simulation.FLIP, False))), tr("Reverse")))
        if kind in ("force", "bearing"):
            now = getattr(obj, simulation.AXIS, "normal") or "normal"
            for axis, sign in AXES if kind == "force" else AXES[1:]:
                tip = tr("Straight onto the face; for holes downwards") if axis == "normal" else tr(
                    "Along {}").format(sign)
                button = _tool(sign, lambda a=axis: self._later(
                    lambda: simulation.set_direction(target, obj, axis=a)), tip, True)
                button.setChecked(axis == now)
                line.addWidget(button)
            line.addWidget(_tool("⇅", lambda: self._later(lambda: simulation.set_direction(
                target, obj, flip=not getattr(obj, simulation.FLIP, False))), tr("Reverse")))
        line.addWidget(_tool("✕", lambda: self._later(
            lambda: simulation.delete(target, obj)), tr("Delete")))
        return row

    def _more_fields(self, target, obj, kind, column, line):
        """The further numbers of a support or load, below its name."""
        now = femsetup.data(obj)
        fields = femsetup.FIELDS[kind]

        def change(**values):
            self._later(lambda: femsetup.set_data(target, obj, **values))

        grid = QtWidgets.QGridLayout()
        grid.setContentsMargins(6, 0, 0, 2)
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(1)
        for i, (key, label, unit, usual, low) in enumerate(fields):
            title = tr(label)
            if key == "way":
                box = QtWidgets.QComboBox()
                for way in femsetup.WAYS:
                    box.addItem(("+" if len(way) == 1 else "−") + way[-1].upper(), way)
                box.setCurrentIndex(box.findData(now[key]))
                box.setToolTip(title)
                box.activated.connect(lambda n, b=box: change(way=b.itemData(n)))
                line.addWidget(box)
                continue
            if usual is True or usual is False:
                box = QtWidgets.QCheckBox(title)
                box.setChecked(bool(now[key]))
                box.setToolTip(tr("Held in this direction"))
                box.clicked.connect(lambda on, k=key: change(**{k: bool(on)}))
                grid.addWidget(box, 0, i)
                continue
            field = ShortNumber()
            field.setDecimals(4)
            field.setRange(-1e9 if low is None else low, 1e9)
            field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
            field.setKeyboardTracking(False)
            field.setSuffix(f" {unit}")
            field.setMinimumWidth(56)
            if kind == "shift":
                held = QtWidgets.QCheckBox(title)
                held.setToolTip(tr("Held in this direction, at this distance from where it is"))
                held.setChecked(now[key] is not None)
                held.clicked.connect(lambda on, k=key: change(**{k: 0. if on else None}))
                grid.addWidget(held, 0, 2 * i)
                field.setEnabled(now[key] is not None)
                grid.addWidget(field, 0, 2 * i + 1)
            elif kind == "remote":
                grid.addWidget(_quiet(title, False), i // 3, 2 * (i % 3))
                grid.addWidget(field, i // 3, 2 * (i % 3) + 1)
                field.setToolTip((tr("Force"), tr("Where the force acts"), tr("Moment"))[i // 3])
            else:
                field.setToolTip(title)
                line.insertWidget(1, field)
            field.setValue(now[key] or 0.)
            field.editingFinished.connect(
                lambda k=key, f=field: abs(f.value() - (now[k] or 0.)) > 1e-9 and change(
                    **{k: f.value()}))
        if grid.count():
            column.addLayout(grid)

    def _drive_row(self, target, number, drive):
        """A motor, spring or damper: its value, unit and mate."""
        row = QtWidgets.QWidget()
        line = QtWidgets.QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(2)
        kind = drive["kind"]
        joint = target.Document.getObject(drive["joint"])
        field = QtWidgets.QDoubleSpinBox()
        field.setDecimals(3)
        field.setRange(-1e9 if kind in ("speed", "force") else 0, 1e9)
        field.setValue(drive["value"])
        field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
        field.setKeyboardTracking(False)
        field.setMinimumWidth(70)
        field.setToolTip(tr(motion.KINDS[kind][0]))

        def change(**values):
            self._later(lambda: motion.change_drive(target, number, **values))

        field.editingFinished.connect(
            lambda: abs(field.value() - drive["value"]) > 1e-9 and change(value=field.value()))
        line.addWidget(field)
        if kind in ("speed", "force"):
            units = QtWidgets.QComboBox()
            for key in ("speed", "force"):
                units.addItem(motion.unit(key, joint), key)
            units.setCurrentIndex(units.findData(kind))
            units.setToolTip(tr("A given speed, or a given torque or force"))
            units.activated.connect(lambda i: change(kind=units.itemData(i)))
            line.addWidget(units)
        else:
            field.setSuffix(" " + motion.unit(kind, joint))
        where = QtWidgets.QComboBox()
        for one in motion.drivable(simulation.part(target)):
            ends = " – ".join(r[0].Label for r in (one.Reference1, one.Reference2))
            where.addItem(f"{one.Label} ({ends})", one.Name)
        where.setCurrentIndex(where.findData(drive["joint"]))
        where.setToolTip(where.currentText())
        where.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        where.setMinimumContentsLength(8)
        where.activated.connect(lambda i: change(joint=where.itemData(i)))
        line.addWidget(where, 1)
        line.addWidget(_tool("✕", lambda: self._later(
            lambda: motion.remove_drive(target, number)), tr("Delete")))
        return row

    def _later(self, action):
        # The row that was clicked is rebuilt; let its signal finish first.
        def run():
            action()
            self.refresh()

        QtCore.QTimer.singleShot(0, run)

    @staticmethod
    def _change(target, obj, number):
        if (number or simulation.kind_of(obj) in ("temperature", "elastic", "radiation")) and abs(
                number - simulation.value(obj)) > 1e-9:
            simulation.set_value(target, obj, number)

    @staticmethod
    def _change_ambient(target, obj, number):
        if abs(number - simulation.ambient(obj)) > 1e-9:
            simulation.set_ambient(target, obj, number)

    def _mark_faces(self, _target, obj):
        self._mark_names(simulation.faces(obj))

    def _mark_names(self, names):
        self.view.hide()
        Gui.Selection.clearSelection()
        owner = simulation.part(self._target)
        for name in names:  # with the component in front in an assembly
            Gui.Selection.addSelection(owner.Document.Name, owner.Name, name)

    def _fill_results(self, target):
        main = simulation.result_kind(target)
        kinds = [k for k in ((main, "shape") if main == "part" else (main,))
                 if simulation.result(target, k) is not None]
        kind = self._kind() if self._kind() in kinds else main
        net = self.view.shown() and self.view.kind == "net"
        obj = simulation.result(target, kind) if not net else None
        self.result_card.setVisible(obj is not None)
        # A part that stays bent needs more material first, not less.
        self.light_card.setVisible(main == "part" and not self._parts and (
            simulation.shape_mesh(target) is not None
            or obj is not None and not getattr(obj, "MaxPlastic", 0)) and all(
                k == "fixed" or k not in simulation.SUPPORTS
                for _o, k in simulation.active(target)) and any(
                k not in femsetup.WHOLE + simulation.SUPPORTS
                for _o, k in simulation.active(target)))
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
        factors = list(getattr(obj, "Factors", ()))
        modes = list(getattr(obj, "Frequencies", ())) or factors
        self.mode_grid.setVisible(bool(modes))
        for i, tile in enumerate(self.mode_tiles):
            tile.setVisible(i < len(modes))
            if i < len(modes):
                tile.set(simulation.text(float(f"{modes[i]:.4g}"), "" if factors else "Hz")
                         + ("×" if factors else ""), (RED if abs(modes[i]) < 1 else AMBER if abs(
                             modes[i]) < 3 else "") if factors else "")
                tile.mark(shown and i == self.view.mode)
        hot, strained = kind == "heat", bool(obj.MaxStress)
        bent = getattr(obj, "MaxPlastic", 0) > 0
        if bent:
            self.tiles["plastic"].set(simulation.text(
                float(f"{obj.MaxPlastic * 100:.2g}"), "%"), RED if obj.MaxPlastic > .01 else AMBER)
        wind = kind == "flow"
        if wind:
            data = self.view.data() if shown else simulation.load(obj)
            self.tiles["flow"].set(simulation.text(float(f"{obj.MaxSpeed:.3g}"), "m/s"))
            self.tiles["slice"].set("≋")
            self.tiles["pressure"].set(flow.pressure_text(float(data["pressure"].max())))
        for field, tile in self.tiles.items():
            if field in ("flow", "slice", "pressure"):
                tile.setVisible(wind)
                tile.mark(shown and wind and field == self.view.field)
                continue
            there = strained and not modes and (field not in ("safety", "plastic")
                                                or (field == "plastic") == bent)
            tile.setVisible(hot if field == "temperature" else there)
            tile.mark(shown and field == self.view.field)
        safety = simulation.safety(target, obj)
        color = RED if safety < 1 else AMBER if safety < 1.5 else GREEN
        self.tiles["safety"].set(
            "> 100" if safety > 100 else simulation.text(round(safety, 1), "").strip(), color)
        self.tiles["stress"].set(simulation.text(float(f"{obj.MaxStress:.3g}"), "MPa"))
        self.tiles["move"].set(simulation.text(float(f"{obj.MaxMove:.2g}"), "mm"))
        if hot:
            self.tiles["temperature"].set(
                simulation.text(float(f"{obj.MaxTemperature:.3g}"), "°C"))
        self.curves.setVisible(kind == "motion")
        self.joint_box.setVisible(False)
        if old:
            text = tr("Something has changed since. Calculate again.")
        elif kind == "motion":
            text = ""
        elif wind:
            text = flow.judge(target, obj, float(data["across"]))
        elif factors:
            text = self._judge_buckling(factors[0])
        elif modes:
            text = tr("Nothing should shake it near these frequencies. The lowest one is {} "
                      "turns per minute.").format(simulation.text(round(modes[0] * 60), "").strip())
        else:
            text = self._judge(target, obj, kind, safety) if strained else tr(
                "Fix a face to see the stresses as well.")
        if hot and not old:
            text = tr("From {} to {}.").format(
                simulation.text(round(obj.MinTemperature, 1), "°C"),
                simulation.text(round(obj.MaxTemperature, 1), "°C")) + " " + text
        if kind == "motion":
            text = " ".join(t for t in (self._fill_motion(target, obj), text) if t)
        self.verdict.setText(text)
        self.verdict.setVisible(bool(text))
        self.eye.setChecked(shown)
        self.play.setChecked(self.view.playing())
        self.play.setVisible(
            strained or bool(modes) or self.view.times() is not None or wind and shown)
        self.play.setToolTip(tr("Play the movement") if kind in ("motion", "flow")
                             else tr("Move the deformation"))
        self.slider.setVisible(strained or bool(modes))
        self._fill_timeline(target)
        self._fill_looks(target, obj, old)
        if not self.light_card.isHidden():
            self._fill_light(target)

    @staticmethod
    def _judge_buckling(factor):
        shown = simulation.text(round(abs(factor), 2), "").strip()
        if factor < 0:
            return tr("It only buckles when the load acts the other way round, at {} times the "
                      "load.").format(shown)
        text = tr("It buckles at {} times the load.").format(shown)
        if factor < 1:
            return text + " " + tr("So it does not carry this load.")
        if factor < 3:
            return text + " " + tr("That is too little reserve: real parts are never quite "
                                   "straight, so 3 or more is usual.")
        return text + " " + tr("That is enough reserve against buckling. The stress has to be "
                               "checked separately.")

    def _fill_looks(self, target, obj, old):
        """The tools for looking closer, and the numbers for those who check them."""
        shown = self.view.shown()
        data = self.view.data() if shown else {}
        more = simview.more_fields(data)
        self.looks.setVisible(bool(more))
        self.detail_text.setVisible(bool(more) and not old)
        if not more:
            return
        if [self.more_box.itemData(i) for i in range(1, self.more_box.count())] != more:
            self.more_box.clear()
            self.more_box.addItem(tr("More …"), "")
            for field in more:
                self.more_box.addItem(tr(simview.FIELDS[field]), field)
        self.more_box.setCurrentIndex(max(self.more_box.findData(self.view.field), 0))
        self.lines_button.setChecked(self.view.lines)
        self.cut_button.setVisible(self.view.can_cut())
        section = self.view.section
        self.cut_button.setChecked(section is not None)
        self.cut_row.setVisible(section is not None and self.view.can_cut())
        if section is not None:
            for i, button in enumerate(self.cut_axes):
                button.setChecked(i == section[0])
            self.cut_slider.blockSignals(True)
            self.cut_slider.setValue(round(section[1] * 200))
            self.cut_slider.blockSignals(False)
        self.probe_button.setChecked(self.view.probing)
        self.probe_text.setVisible(self.view.probing)
        self.detail_text.setText(" ".join(t for t in (
            femsetup.tell_accuracy(data), femreport.tell_reactions(target, data)) if t))

    def _fill_motion(self, target, obj):
        """The highest values of a movement. Returns what is worth saying about it."""
        shown = self.view.shown()
        data = self.view.data() if shown else simulation.load(obj)
        names = [target.Document.getObject(str(n)) for n in data["names"]]
        labels = [o.Label if o else "?" for o in names]
        motors = [int(m[1]) for m in data["motors"]]
        touches = motion.touches(data)
        known = [*range(len(names)), *(number for number, _pair in touches)]
        if self._joint not in known:
            self._joint = motors[0] if motors else max(known, key=lambda k: motion.curve(
                data, "force", k)[0].max(), default=0)
        if motion.curve(data, self._curve, self._joint) is None:
            if self._curve == "motor" and motors:
                self._joint = motors[0]
            else:
                self._curve = "force" if known else "speed"
        for field, tile in self.curve_tiles.items():
            found = motion.curve(data, field, self._joint)
            if field == "motor" and found is None and motors:
                found = motion.curve(data, field, motors[0])
            tile.setVisible(found is not None)
            tile.mark(shown and field == self._curve)
            if found is not None:
                values, unit = found
                most = float(values[abs(values).argmax()])
                if field == "travel":
                    most = float(values.max() - values.min())
                tile.set(simulation.text(float(f"{most:.3g}"), unit))
        self.joint_box.setVisible(shown and self._curve != "speed")
        self.joint_box.clear()
        for number, label in enumerate(labels):
            found = motion.curve(data, self._curve, number)
            if found is not None:
                ends = names[number] and " – ".join(
                    r[0].Label for r in (names[number].Reference1, names[number].Reference2))
                self.joint_box.addItem(f"{label} ({ends})", number)
        def label_of(name):
            obj = target.Document.getObject(str(name))
            return obj.Label if obj else "?"

        for number, pair in touches if self._curve == "force" else ():
            self.joint_box.addItem(tr("Contact") + " ({})".format(
                " – ".join(label_of(n) for n in pair)), number)
        self.joint_box.setCurrentIndex(self.joint_box.findData(self._joint))
        out = []
        if motors:
            number = self._joint if self._joint in motors else motors[0]
            out.append(tr("The motor needs up to {}, on average {}.").format(*(
                simulation.text(float(f"{p:.3g}"), "W") for p in motion.power(data, number))))
        for pair in data["inside"][:2] if "inside" in data else ():
            out.append(tr("“{}” and “{}” overlap from the start, so they do not collide.").format(
                *(label_of(data["members"][k]) for k in pair)))
        alone = motion.loners(target)
        if alone and not simulation.option(target, simulation.COLLIDE):
            out.append(tr("Without mates: {}.").format(", ".join(alone[:3])))
        return " ".join(out)

    def _judge(self, target, obj, kind, safety):
        if getattr(obj, "MaxPlastic", 0) > 0:
            text = tr("The material yields at the highest place and stretches by {}. When the load "
                      "is gone, {} of the deflection stay.").format(
                simulation.text(float(f"{obj.MaxPlastic * 100:.2g}"), "%"),
                simulation.text(float(f"{obj.MaxStays:.2g}"), "mm"))
            limits = [simulation.TOUGH.get((simulation.material(target, o) or {}).get("key"),
                                           (0, .02))[1] for o, _s in simulation.members(target)]
            if obj.MaxPlastic > min(limits):
                text += " " + tr("So much stretch can tear it.")
            return text
        if safety < 1:
            text = tr("The part yields: the stress exceeds the yield strength.")
        elif safety < 1.5:
            text = tr("It holds, but with little reserve.")
        elif kind in ("part", "shape") and not simulation.option(target, simulation.LARGE):
            text = tr("It holds. The part could carry {} times this load before it yields.").format(
                simulation.text(round(safety, 1), "").strip())
        else:
            text = tr("It holds.")
        if obj.MaxAtSupport:
            text += " " + tr("The highest stress is at the edge of a fixed face, where the "
                             "calculation tends to show too much.")
        return text

    def _fill_timeline(self, _target):
        times = self.view.times()
        self.timeline.setVisible(times is not None)
        self.highest.setVisible(times is not None)
        if times is None:
            return
        data, moment = self.view.data(), self.view.moment
        self.highest.setChecked(moment is None)
        field = self.view.field
        if "paths" in data:
            self.highest.setVisible(False)
            history = data["history_force"]
            self.timeline.fill(times, history, moment, "{}: {}".format(
                tr("Force of the flow"), flow.force_text(float(history[moment]))))
            return
        if "turns" in data:
            self.highest.setVisible(False)
            values, unit = motion.curve(data, self._curve, self._joint or 0)
            self.timeline.fill(times, values, moment, "{}: {}".format(
                simulation.text(float(f"{times[moment]:.3g}"), "s"),
                simulation.text(float(f"{values[moment]:.3g}"), unit)))
            return
        name, unit = {"temperature": ("history_hot", "°C"), "move": ("history_move", "mm")}.get(
            field, ("history_stress", "MPa"))
        history = data[name]
        at = int(history.argmax()) if moment is None else moment
        if "load" in data:
            share = float(times[at])  # beyond 1 the load goes away again
            when = tr("{} % of the load").format(round(100 * min(share, 2 - share)))
        elif times[-1] < 1:
            when = simulation.text(float(f"{times[at] * 1000:.3g}"), "ms")
        else:
            when = simulation.text(float(f"{times[at]:.3g}"), "s")
        self.timeline.fill(times, history, at, f"{when}: " + simulation.text(
            float(f"{history[at]:.3g}"), unit))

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
