# SPDX-License-Identifier: LGPL-2.1-or-later
"""The panel for robots, like a teach pendant: move the arm, keep points, run the program."""
import os
import time

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import (cell, cellpanel, icons, robot, robotcamera, robotclash, robotdrag, robotshapes,
               robotview, settings, simulation)
from .catalog import N, tr
from .simpanel import AMBER, RED, WIDTH, Card, Timeline, _button, _quiet, _tool

Qt = QtCore.Qt
SPACE = ("X", "Y", "Z", "A", "B", "C")
STEPS = (.1, 1., 10., 50.)
TIPS = {
    "ptp": N("PTP: a point that all axes reach together, on the fastest way"),
    "lin": N("LIN: the tool moves on a straight line to where the robot is now"),
    "circ": N("CIRC: an arc. Click once at a place on the arc and again at its end"),
}


def _field(unit="", digits=1, low=-1e5, high=1e5):
    field = QtWidgets.QDoubleSpinBox()
    field.setDecimals(digits)
    field.setRange(low, high)
    field.setSuffix(unit)
    field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
    field.setKeyboardTracking(False)
    field.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return field


def _fill(field, value):
    """New value, unless it is being typed just now."""
    if not field.hasFocus() or field.property("sent"):
        field.setProperty("sent", False)
        field.blockSignals(True)
        field.setValue(value)
        field.blockSignals(False)


def _on_entry(field, action):
    def entered():
        if field.property("typed"):
            field.setProperty("typed", False)
            field.setProperty("sent", True)
            action(field.value())

    # The line itself forgets that it was changed when Qt adds the unit again.
    field.lineEdit().textEdited.connect(lambda _text: field.setProperty("typed", True))
    field.editingFinished.connect(entered)


class Setup(QtWidgets.QDialog):
    """Sizes, limits and speeds of the axes, and the tool."""

    def __init__(self, parent, owner):
        super().__init__(parent)
        self.owner, info = owner, robot.data(owner)
        self.setWindowTitle(tr("Set Up the Robot"))
        column = QtWidgets.QVBoxLayout(self)
        self.sizes = {}
        if info["sizes"]:
            box = QtWidgets.QGroupBox(tr("Sizes"))
            form = QtWidgets.QFormLayout(box)
            for key, title, _value, low, high in robotshapes.SIZES[info["kind"]]:
                self.sizes[key] = field = _field(" mm", 1, low, high)
                field.setValue(info["sizes"][key])
                form.addRow(tr(title), field)
            column.addWidget(box)
        box = QtWidgets.QGroupBox(tr("Axes"))
        grid = QtWidgets.QGridLayout(box)
        for at, title in enumerate((tr("From"), tr("To"), tr("Highest speed")), 1):
            grid.addWidget(_quiet(title, False), 0, at)
        self.axes = []
        for row, axis in enumerate(info["axes"], 1):
            unit = "°" if axis["turn"] else " mm"
            fields = [_field(unit), _field(unit), _field(unit + "/s", 1, .1)]
            grid.addWidget(QtWidgets.QLabel(axis["name"]), row, 0)
            for at, (field, key) in enumerate(zip(fields, ("low", "high", "speed")), 1):
                field.setValue(axis[key])
                grid.addWidget(field, row, at)
            self.axes.append(fields)
        column.addWidget(box)
        box = QtWidgets.QGroupBox(tr("Tool (TCP), seen from the flange"))
        grid = QtWidgets.QGridLayout(box)
        self.tool = []
        for at, (name, value) in enumerate(zip(SPACE, info["tool"])):
            field = _field(" mm" if at < 3 else "°", 2)
            field.setValue(value)
            grid.addWidget(QtWidgets.QLabel(name), at % 3, at // 3 * 2)
            grid.addWidget(field, at % 3, at // 3 * 2 + 1)
            self.tool.append(field)
        column.addWidget(box)
        if "grip" in self.sizes:  # the tool stays at the finger tips
            self._grip = self.sizes["grip"].value()
            self.sizes["grip"].valueChanged.connect(self._longer)
        if "stroke" in self.sizes:
            self.sizes["stroke"].valueChanged.connect(self.axes[2][1].setValue)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column.addWidget(buttons)

    def _longer(self, value):
        self.tool[2].setValue(self.tool[2].value() + value - self._grip)
        self._grip = value

    def accept(self):
        sizes = dict(robot.data(self.owner)["sizes"], **{
            k: f.value() for k, f in self.sizes.items()}) if self.sizes else None
        robot.change(self.owner, sizes, [[f.value() for f in row] for row in self.axes],
                     [f.value() for f in self.tool])
        super().accept()


class CameraSetup(QtWidgets.QDialog):
    """Where the camera is on the flange, and what it is like."""

    def __init__(self, parent, owner):
        super().__init__(parent)
        self.owner, found = owner, robotcamera.data(owner)
        self.setWindowTitle(tr("Set Up the Camera"))
        column = QtWidgets.QVBoxLayout(self)
        box = QtWidgets.QGroupBox(tr("Place, seen from the flange"))
        grid = QtWidgets.QGridLayout(box)
        self.place = []
        for at, (name, value) in enumerate(zip(SPACE, found["place"])):
            field = _field(" mm" if at < 3 else "°", 2)
            field.setValue(value)
            grid.addWidget(QtWidgets.QLabel(name), at % 3, at // 3 * 2)
            grid.addWidget(field, at % 3, at // 3 * 2 + 1)
            self.place.append(field)
        column.addWidget(box)
        box = QtWidgets.QGroupBox(tr("Picture"))
        form = QtWidgets.QFormLayout(box)
        self.angle = _field("°", 1, 1, 150)
        self.angle.setValue(found["angle"])
        self.angle.setToolTip(tr("The angle between the left and the right edge of the picture"))
        form.addRow(tr("Angle of view"), self.angle)
        self.size = QtWidgets.QComboBox()
        sizes = list(robotcamera.SIZES)
        if tuple(found["size"]) not in sizes:
            sizes.append(tuple(found["size"]))
        for size in sizes:
            self.size.addItem("{} × {}".format(*size), list(size))
        self.size.setCurrentIndex(sizes.index(tuple(found["size"])))
        form.addRow(tr("Pixels"), self.size)
        self.distance = _field(" mm", 1, 5, 10000)
        self.distance.setValue(found["distance"])
        form.addRow(tr("Working distance"), self.distance)
        column.addWidget(box)
        self.note = _quiet()
        column.addWidget(self.note)
        for signal in (self.angle.valueChanged, self.distance.valueChanged,
                       self.size.currentIndexChanged):
            signal.connect(lambda _=None: self._tell())
        self._tell()
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column.addWidget(buttons)

    def found(self):
        return {"place": [f.value() for f in self.place], "angle": self.angle.value(),
                "size": self.size.currentData(), "distance": self.distance.value()}

    def _tell(self):
        self.note.setText(_sees(self.found()))

    def accept(self):
        robotcamera.store(self.owner, self.found())
        super().accept()


def _sees(found):
    wide, high, per_pixel = robotcamera.field(found)
    return tr("Sees {} × {} at a distance of {}, {} per pixel.").format(
        round(wide), simulation.text(round(high), "mm"),
        simulation.text(found["distance"], "mm"), simulation.text(round(per_pixel, 3), "mm"))


class Picture(QtWidgets.QWidget):
    """What the camera sees, at the lower left over the 3D view."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FeatureFlow_RobotPicture")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.image, self._text, self._taking = None, "", False
        self.hide()

    def put(self, image, area, text, taking):
        """area: the widget of the 3D view; taking: whether a photo is taken just now."""
        self.image, self._text, self._taking = image, text, taking
        wide = self.wanted(area)
        high = round(wide * image.height() / image.width())
        window = self.parentWidget()
        origin = area.mapTo(window, QtCore.QPoint(0, 0))
        left = origin.x()
        for panel in window.findChildren(QtWidgets.QWidget, "OverlayLeft"):
            if panel.isVisible() and panel.width() > 20:
                left = max(left, panel.mapTo(window, QtCore.QPoint(0, 0)).x() + panel.width())
        self.setGeometry(left + 10, origin.y() + area.height() - high - 10, wide, high)
        self.show()
        self.raise_()
        self.update()

    @staticmethod
    def wanted(area):
        return int(min(max(area.width() * .32, 180), 400))

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        painter.drawImage(QtCore.QRectF(self.rect()), self.image)
        tone = QtGui.QColor("#2f7fe0") if self._taking else QtGui.QColor(60, 66, 74)
        middle = QtCore.QRectF(self.rect()).center()
        painter.setPen(QtGui.QPen(QtGui.QColor("#9b72f2"), 1))
        for x, y in ((9, 0), (0, 9)):
            painter.drawLine(middle - QtCore.QPointF(x, y), middle + QtCore.QPointF(x, y))
        width = 5 if self._taking else 1
        painter.setPen(QtGui.QPen(tone, width))
        painter.drawRect(QtCore.QRectF(self.rect()).adjusted(width / 2, width / 2, -width / 2,
                                                             -width / 2))
        space = painter.fontMetrics().horizontalAdvance(self._text) + 14
        label = QtCore.QRectF(0, 0, space, painter.fontMetrics().height() + 6)
        painter.fillRect(label, tone)
        painter.setPen(QtGui.QColor("white"))
        painter.drawText(label, Qt.AlignCenter, self._text)


class Panel(QtWidgets.QDockWidget):
    def __init__(self, window, controller):
        super().__init__(tr("Robot"), window)
        self.setObjectName("FeatureFlow_RobotPanel")
        self.setFeatures(QtWidgets.QDockWidget.NoDockWidgetFeatures)
        self.setTitleBarWidget(QtWidgets.QWidget(self))
        self._controller = controller
        self.view = robotview.RobotView()
        self.picture = Picture(window)
        self._drawn = 0.  # when the picture was drawn last
        self._cost = 0.
        self._owner = self._state = self._over = None
        self._message = ""
        self._mode, self._frame, self._step = "axes", "robot", 10.
        self._chosen = None  # number of the step chosen in the list
        self._moment, self._takes, self._started = None, None, 0.
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._beat)
        self._clash = robotclash.Watcher()
        self._touch, self._looked = "", None  # what the robot hits now, and where that was
        self._clash_timer = QtCore.QTimer(self)
        self._clash_timer.setInterval(5)
        self._clash_timer.timeout.connect(self._search_on)
        self._look_timer = QtCore.QTimer(self)
        self._look_timer.setSingleShot(True)
        self._look_timer.setInterval(20)
        self._look_timer.timeout.connect(self._look)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(page)
        column.setContentsMargins(8, 6, 8, 6)
        column.setSpacing(6)
        scroll.setWidget(page)
        self.setWidget(scroll)
        self._scroll = scroll
        self._build(column)
        page.installEventFilter(self)
        self.drag = robotdrag.Drag(self, window)
        self.setMinimumWidth(WIDTH)
        window.addDockWidget(Qt.RightDockWidgetArea, self)
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() in (QtCore.QEvent.LayoutRequest, QtCore.QEvent.Resize):
            bar = self._scroll.verticalScrollBar()
            width = self._scroll.widget().minimumSizeHint().width()
            width += bar.sizeHint().width() if bar.maximum() > 0 else 0
            self.setMinimumWidth(max(WIDTH, width))
        return super().eventFilter(watched, event)

    # --- layout -----------------------------------------------------------------------
    def _build(self, column):
        self.start_card = card = Card(1, tr("Choose a robot"))
        self.kind_buttons = {}
        row = QtWidgets.QHBoxLayout()
        for kind, title in robotshapes.NAMES.items():
            button = QtWidgets.QToolButton()
            button.setText(tr(title))
            button.setIcon(icons.icon("FeatureFlow_Robot_" + kind))
            button.setIconSize(QtCore.QSize(48, 48))
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setAutoRaise(True)
            button.setFocusPolicy(Qt.NoFocus)
            button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            button.clicked.connect(lambda _=False, k=kind: self.create(k))
            self.kind_buttons[kind] = button
            row.addWidget(button)
        card.body.addLayout(row)
        self.adopt_button = _button(tr("Use the assembly as a robot"), self.adopt, tip=tr(
            "Its mates become the axes, from the fixed part to the tool"))
        card.body.addWidget(self.adopt_button)
        self.cell_button = _button(tr("Stacking Cell"), self.create_cell, tip=tr(
            "A SCARA that takes parts from one belt and stacks them on carriers on another, guided "
            "by two fixed cameras"))
        card.body.addWidget(self.cell_button)
        self.own_button = _button(tr("Build a Cell"), self.build_cell, tip=tr(
            "A cell of your own, from standard parts and parts of your model, step by step"))
        card.body.addWidget(self.own_button)
        self.start_note = _quiet()
        card.body.addWidget(self.start_note)
        column.addWidget(card)

        self.steps_box = QtWidgets.QWidget()
        cards = QtWidgets.QVBoxLayout(self.steps_box)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(6)
        column.addWidget(self.steps_box)
        column.addStretch()
        self._build_jog(cards)
        self._build_program(cards)
        self._build_run(cards)
        self._build_camera(cards)
        self.cell = cellpanel.CellCard(self)
        cards.addWidget(self.cell.build.card)
        cards.addWidget(self.cell.card)

    def _build_jog(self, cards):
        self.jog_card = card = Card(1, tr("Move by hand"))
        self.setup_button = _tool(tr("Set Up…"), self.set_up, tr(
            "Sizes, limits and speeds of the axes, and the tool"))
        card.head.addWidget(self.setup_button)
        self.robot_box = QtWidgets.QComboBox()
        self.robot_box.activated.connect(self._pick_robot)
        card.body.addWidget(self.robot_box)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2)
        self.mode_buttons = {}
        for mode, text, tip in (("axes", tr("Axes"), tr("Turn one axis at a time")),
                                ("space", tr("Space"), tr("Move the tool straight, or turn it on "
                                                          "the spot"))):
            button = _tool(text, lambda m=mode: self.set_mode(m), tip, True)
            self.mode_buttons[mode] = button
            row.addWidget(button)
        self.frame_box = QtWidgets.QComboBox()
        self.frame_box.setToolTip(tr("Whose X, Y and Z the tool follows"))
        for frame, title in robot.FRAMES.items():
            self.frame_box.addItem(tr(title), frame)
        self.frame_box.activated.connect(lambda i: self.set_frame(self.frame_box.itemData(i)))
        row.addWidget(self.frame_box)
        row.addStretch(1)
        self.step_box = QtWidgets.QComboBox()
        self.step_box.setToolTip(tr("How far one click goes. Hold the button to keep moving"))
        for step in STEPS:
            self.step_box.addItem(simulation.text(step, "mm / °"), step)
        self.step_box.setCurrentIndex(STEPS.index(self._step))
        self.step_box.activated.connect(self._pick_step)
        row.addWidget(self.step_box)
        card.body.addLayout(row)
        self.jog_grid = QtWidgets.QGridLayout()
        self.jog_grid.setHorizontalSpacing(4)
        self.jog_grid.setVerticalSpacing(2)
        self.jog_grid.setColumnStretch(2, 1)
        card.body.addLayout(self.jog_grid)
        self.jog_rows = []
        for number in range(9):
            name, field = QtWidgets.QLabel(), _field("°", 2)
            less, more = (self._holder(t, number, s) for t, s in (("−", -1), ("+", 1)))
            slider = QtWidgets.QSlider(Qt.Horizontal)
            slider.setFocusPolicy(Qt.NoFocus)
            slider.sliderMoved.connect(lambda v, n=number: self._slid(n, v))
            field.setFixedWidth(84)
            _on_entry(field, lambda v, n=number: self._typed(n, v))
            self.jog_rows.append((name, less, slider, more, field))
            for at, widget in enumerate(self.jog_rows[-1]):
                self.jog_grid.addWidget(widget, number, at)
        row = QtWidgets.QHBoxLayout()
        self.home_button = _tool(tr("Home"), self.go_home, tr("Back to the home position"))
        row.addWidget(self.home_button)
        row.addWidget(_tool(tr("Set as Home"), self.set_home, tr(
            "The position now becomes the home position")))
        row.addStretch(1)
        self.drag_button = _tool(tr("By Mouse"), self.toggle_drag, tr(
            "Take a link of the robot in the 3D view and pull: its axis turns or slides. "
            "Shift goes in fine steps, Esc puts it back"), True)
        row.addWidget(self.drag_button)
        card.body.addLayout(row)
        self.jog_note = QtWidgets.QLabel()
        self.jog_note.setWordWrap(True)
        self.jog_note.setStyleSheet(f"color: {AMBER};")
        card.body.addWidget(self.jog_note)
        self.touch_note = QtWidgets.QLabel()
        self.touch_note.setWordWrap(True)
        self.touch_note.setStyleSheet(f"color: {RED};")
        card.body.addWidget(self.touch_note)
        cards.addWidget(card)

    def _holder(self, text, number, sign):
        button = _tool(text, lambda: self.jog(number, sign))
        button.setAutoRepeat(True)
        button.setAutoRepeatDelay(300)
        button.setAutoRepeatInterval(40)
        button.setFixedWidth(28)
        return button

    def _build_program(self, cards):
        self.program_card = card = Card(2, tr("Program"))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2)
        self.teach_buttons = {}
        for kind in robot.MOVES:
            button = _tool("+ " + kind.upper(), lambda k=kind: self.teach(k), tr(TIPS[kind]))
            self.teach_buttons[kind] = button
            row.addWidget(button)
        more = QtWidgets.QToolButton()
        more.setText("+ …")
        more.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0; }")
        more.setAutoRaise(True)
        more.setFocusPolicy(Qt.NoFocus)
        more.setToolTip(tr("Take a photo, wait, or open and close the gripper"))
        more.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(more)
        for kind in ("photo", "wait", "open", "close"):
            action = menu.addAction(icons.icon("FeatureFlow_Robot_" + kind), tr(robot.KINDS[kind]))
            action.triggered.connect(lambda _=False, k=kind: self.teach(k))
        more.setMenu(menu)
        row.addWidget(more)
        row.addStretch(1)
        card.body.addLayout(row)
        self.list = QtWidgets.QListWidget()
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._choose)
        self.list.itemDoubleClicked.connect(lambda _item: self.go_to())
        card.body.addWidget(self.list)
        self.program_note = _quiet()
        card.body.addWidget(self.program_note)
        self.edit_box = QtWidgets.QWidget()
        edit = QtWidgets.QVBoxLayout(self.edit_box)
        edit.setContentsMargins(0, 0, 0, 0)
        edit.setSpacing(3)
        row = QtWidgets.QHBoxLayout()
        self.kind_box = QtWidgets.QComboBox()
        for kind in ("ptp", "lin"):
            self.kind_box.addItem(kind.upper(), kind)
        self.kind_box.activated.connect(
            lambda i: self.change(kind=self.kind_box.itemData(i)))
        row.addWidget(self.kind_box)
        self.speed_field = _field(" %", 0, 1, 100)
        self.speed_field.setToolTip(tr("Speed"))
        _on_entry(self.speed_field, lambda v: self.change(speed=v))
        row.addWidget(self.speed_field, 1)
        self.blend_text = _quiet("⌒", False)
        self.blend_text.setToolTip(tr("Rounding"))
        row.addWidget(self.blend_text)
        self.blend_field = _field(" mm", 0, 0, 1000)
        self.blend_field.setToolTip(tr("Rounding: the robot passes the point at this distance "
                                       "without stopping. 0 stops exactly there"))
        _on_entry(self.blend_field, lambda v: self.change(blend=v))
        row.addWidget(self.blend_field, 1)
        self.time_field = _field(" s", 1, 0, 3600)
        _on_entry(self.time_field, lambda v: self.change(time=v))
        row.addWidget(self.time_field, 1)
        edit.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2)
        self.go_button = _tool(tr("Go There"), self.go_to, tr("The robot goes to this point"))
        self.over_button = _tool(tr("Teach Again"), self.teach_again, tr(
            "The point moves to where the robot is now"))
        row.addWidget(self.go_button)
        row.addWidget(self.over_button)
        row.addStretch(1)
        for text, action, tip in (("↑", lambda: self.shift(-1), tr("Earlier")),
                                  ("↓", lambda: self.shift(1), tr("Later")),
                                  ("✕", self.remove, tr("Delete"))):
            row.addWidget(_tool(text, action, tip))
        edit.addLayout(row)
        card.body.addWidget(self.edit_box)
        cards.addWidget(card)

    def _build_run(self, cards):
        self.run_card = card = Card(3, tr("Run"))
        self.clash_button = _tool(tr("Collisions"), self.toggle_clashes, tr(
            "Tell where the robot, or the part in its gripper, hits something"), True)
        self.clash_button.setChecked(settings.get("Clashes"))
        self.clash_button.setVisible(robotclash.available())
        card.head.addWidget(self.clash_button)
        self.loop_button = _tool("⟳", lambda: None, tr("Again and again"), True)
        card.head.addWidget(self.loop_button)
        row = QtWidgets.QHBoxLayout()
        self.play_button = _button(tr("Run Program"), self.play, primary=True)
        row.addWidget(self.play_button, 1)
        self.pace_box = QtWidgets.QComboBox()
        self.pace_box.setToolTip(tr("Pace of the playback"))
        for pace in (10, 25, 50, 100, 200):
            self.pace_box.addItem(f"{pace} %", pace / 100)
        self.pace_box.setCurrentIndex(3)
        self.pace_box.activated.connect(lambda _i: self._mark_start())
        row.addWidget(self.pace_box)
        card.body.addLayout(row)
        self.run_note = QtWidgets.QLabel()
        self.run_note.setWordWrap(True)
        card.body.addWidget(self.run_note)
        self.timeline = Timeline(self.show_moment)
        card.body.addWidget(self.timeline)
        cards.addWidget(card)

    def _build_camera(self, cards):
        self.camera_card = card = Card(4, tr("Camera"))
        self.camera_setup = _tool(tr("Set Up…"), self.set_up_camera, tr(
            "Place, angle of view and pixels of the camera"))
        self.camera_remove = _tool("✕", self.remove_camera, tr("Remove the camera"))
        card.head.addWidget(self.camera_setup)
        card.head.addWidget(self.camera_remove)
        self.camera_add = _button(tr("Put a Camera on the Robot"), self.add_camera, tip=tr(
            "Beside the gripper; its picture appears over the 3D view"))
        card.body.addWidget(self.camera_add)
        self.camera_note = _quiet()
        card.body.addWidget(self.camera_note)
        self.camera_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.camera_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.save_button = _tool(tr("Save Picture…"), self.save_picture, tr(
            "What the camera sees now, with all its pixels"))
        self.photos_button = _tool(tr("Save All Photos…"), self.save_photos, tr(
            "The photos that the program takes, and where the camera was for each of them"))
        row.addWidget(self.save_button)
        row.addWidget(self.photos_button)
        row.addStretch(1)
        card.body.addWidget(self.camera_row)
        cards.addWidget(card)

    # --- the camera ---------------------------------------------------------------------
    def add_camera(self):
        owner = self.owner()
        if owner is not None and robotcamera.data(owner) is None:
            robotcamera.add(owner)
            self.refresh()

    def set_up_camera(self):
        owner = self.owner()
        if owner is None:
            return
        self._leave_run()
        if robotcamera.data(owner) is None:
            return self.add_camera()
        CameraSetup(self.window(), owner).exec()
        self.refresh()

    def remove_camera(self):
        owner = self.owner()
        if owner is not None:
            robotcamera.store(owner, None)
            self.refresh()

    def _see(self, again=True):
        """Draws the camera's picture anew; without again only if the last one is old."""
        owner, now = self.owner(), time.monotonic()
        found = robotcamera.data(owner) if owner is not None and self.isVisible() else None
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if found is None or not hasattr(view, "graphicsView"):
            return self.picture.hide()
        # A slow picture does not hold up the robot.
        if now - self._drawn < (3 * self._cost if again else max(1., 20 * self._cost)) and (
                self.picture.isVisible()):
            return
        area = view.graphicsView()
        image = robotcamera.picture(owner, int(
            Picture.wanted(area) * area.devicePixelRatioF()))
        self._drawn = time.monotonic()
        self._cost = self._drawn - now
        if image is None:
            return self.picture.hide()
        text, taking = tr("Camera"), False
        plan = self._plan() if self._moment is not None else None
        if plan is not None:
            steps, at = robot.steps(owner), int(plan["step"][self._moment])
            if steps[at]["kind"] == "photo":
                taking = True
                text = tr("Photo {}").format(sum(s["kind"] == "photo" for s in steps[:at + 1]))
        self.picture.put(image, area, text, taking)

    def _failed(self):
        QtWidgets.QMessageBox.warning(self.window(), tr("Camera"),
                                      tr("The picture could not be saved."))

    def save_picture(self):
        owner = self.owner()
        path = QtWidgets.QFileDialog.getSaveFileName(
            self.window(), tr("Save Picture"), tr("Camera") + ".png", "PNG (*.png)")[0]
        if path and robotcamera.save(owner, path if path.lower().endswith(".png")
                                     else path + ".png") is None:
            self._failed()

    def save_photos(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self.window(), tr("Save All Photos"))
        if folder and not self.write_photos(folder):
            self._failed()

    def write_photos(self, folder):
        """Goes to each photo of the program and writes it. Returns how many there are now."""
        owner, plan = self.owner(), self._plan()
        self._hold_run()
        before, facts = robot.joints(owner), []
        for number, moment in enumerate(robotcamera.moments(owner, plan), 1):
            self._show(owner, plan, moment)
            found = robotcamera.save(owner, os.path.join(folder, f"photo-{number}.png"),
                                     plan["times"][moment])
            if found is None:
                facts = []
                break
            facts.append(found)
        self._leave_run()
        robot.put(owner, before)
        if facts:
            robotcamera.write_facts(folder, facts)
        self.refresh()
        return len(facts)

    def _fill_camera(self, owner, steps):
        found = robotcamera.data(owner)
        for widget in (self.camera_setup, self.camera_remove, self.camera_note, self.camera_row):
            widget.setVisible(found is not None)
        self.camera_add.setVisible(found is None)
        self.camera_card.set_done(found is not None)
        if found is not None:
            self.camera_note.setText(_sees(found))
            self.photos_button.setEnabled(any(s["kind"] == "photo" for s in steps))

    # --- choosing the robot -------------------------------------------------------------
    def owner(self):
        found = robot.robots()
        if self._owner in found:
            return self._owner
        return found[0] if found else None

    def _pick_robot(self, index):
        found = robot.robots()
        if index < len(found):
            self._leave_run()
            self._owner, self._chosen, self._over = found[index], None, None
            self.refresh()

    def new_robot(self):
        """From the command bar: a small menu with the kinds."""
        menu = QtWidgets.QMenu(self)
        for kind, title in robotshapes.NAMES.items():
            action = menu.addAction(icons.icon("FeatureFlow_Robot_" + kind), tr(title))
            action.triggered.connect(lambda _=False, k=kind: self.create(k))
        menu.addAction(icons.icon("FeatureFlow_Robot_cell"), tr("Stacking Cell")).triggered.connect(
            self.create_cell)
        menu.addAction(icons.icon("FeatureFlow_Robot_build"), tr("Build a Cell")).triggered.connect(
            self.build_cell)
        if robot.assemblies():
            menu.addSeparator()
            menu.addAction(tr("Use the assembly as a robot")).triggered.connect(self.adopt)
        menu.popup(QtGui.QCursor.pos())
        return menu

    def create(self, kind):
        self._leave_run()
        self._owner, self._chosen, self._over = robot.create(kind), None, None
        self._message = ""
        self.refresh()

    def create_cell(self):
        """Two belts, two cameras and a SCARA that stacks parts."""
        self._leave_run()
        self._owner, self._chosen, self._over = cell.create(), None, None
        QtCore.QTimer.singleShot(50, cell.view_all)
        self._message = ""
        self.refresh()

    def build_cell(self):
        """The robot gets a card that says what its cell still needs."""
        self._leave_run()
        owner = self.owner()
        if owner is None:
            owner = robot.create("scara", {"arm1": 350., "arm2": 300., "height": 330., "cups": 150.})
            QtCore.QTimer.singleShot(50, cell.view_all)
        if cell.data(owner) is None:
            cell.begin(owner)
        self._owner, self._chosen, self._over, self._message = owner, None, None, ""
        self.refresh()

    def open_vision(self):
        if cell.data(self.owner()) is not None:
            self.cell.open_vision()

    def adopt(self):
        found = robot.assemblies()
        chosen = [o for o in Gui.Selection.getSelection() if o in found]
        found = chosen or found
        if not found:
            return
        try:
            self._owner = robot.adopt(found[0])
            self._message = ""
        except robot.Unfit as error:
            self._message = str(error)
        self._chosen = None
        self.refresh()

    def set_up(self):
        owner = self.owner()
        if owner is not None:
            self._leave_run()
            Setup(self.window(), owner).exec()
            self.refresh()

    # --- by hand ------------------------------------------------------------------------
    def set_mode(self, mode):
        self._mode = mode
        self.refresh()

    def set_frame(self, frame):
        self._frame = frame
        self.refresh()

    def _pick_step(self, index):
        self._step = self.step_box.itemData(index)

    def _by_hand(self, action):
        """Moves the robot; what it says goes below the buttons."""
        owner = self.owner()
        if owner is None:
            return
        self._leave_run()
        self._message = action(owner) or ""
        self._fill_jog(owner)
        self.view.move()
        self.drag.update(owner)
        self._see()
        if not self._look_timer.isActive():
            self._look_timer.start()

    def jog(self, number, sign):
        by = sign * self._step
        if self._mode == "axes":
            self._by_hand(lambda o: robot.jog_axis(o, number, by))
        else:
            self._by_hand(lambda o: robot.jog_space(o, number, by, self._frame))

    def _slid(self, number, value):
        self._by_hand(lambda o: robot.set_axis(o, number, value / 10))

    def _typed(self, number, value):
        if self._mode == "axes":
            self._by_hand(lambda o: robot.set_axis(o, number, value))
        else:
            self._by_hand(lambda o: robot.type_pose(o, number, value, self._frame))

    def turn_axis(self, number, value):
        """One axis by mouse in the 3D view, whatever the buttons move."""
        self._by_hand(lambda o: robot.set_axis(o, number, value))

    def hold(self):
        """The robot is taken by hand, so the program does not go on."""
        self._hold_run()

    def toggle_drag(self):
        self.drag.switch(self.drag_button.isChecked())

    def drag_axes(self):
        """From the command bar: the bar for the axes appears, or the mode ends."""
        self.drag.switch(not self.drag.on() or self.drag.axis is None)
        self.refresh()

    def chosen_point(self):
        """The name of the chosen point of the program, or None."""
        owner = self.owner()
        found = robot.steps(owner) if owner is not None and self._chosen is not None else []
        step = found[self._chosen] if self._chosen is not None and self._chosen < len(found) else {}
        return step["name"] if step.get("kind") in robot.MOVES else None

    def go_home(self):
        self._by_hand(lambda o: robot.put(o, robot.data(o)["home"]))

    def set_home(self):
        owner = self.owner()
        if owner is not None:
            robot.set_home(owner)
            self.refresh()

    # --- program ------------------------------------------------------------------------
    def teach(self, kind):
        owner = self.owner()
        if owner is None:
            return
        self._hold_run()
        if kind == "photo" and robotcamera.data(owner) is None:
            robotcamera.add(owner)
        if kind == "circ" and self._over is None:
            self._over = robot.joints(owner)
            self._message = tr("Now move to the end of the arc and click CIRC again.")
            return self.refresh()
        self._chosen = robot.teach(owner, kind, self._chosen, self._over)
        self._over, self._message = None, ""
        self._leave_run()
        self.refresh()

    def _choose(self, row):
        if row >= 0 and row != self._chosen:
            self._chosen = row
            self.refresh()

    def change(self, **values):
        owner = self.owner()
        if owner is not None and self._chosen is not None:
            self._leave_run()
            robot.change_step(owner, self._chosen, **values)
            self.refresh()

    def go_to(self):
        owner = self.owner()
        found = robot.steps(owner) if owner else []
        if self._chosen is not None and self._chosen < len(found) and "joints" in found[
                self._chosen]:
            self._by_hand(lambda o: robot.put(o, found[self._chosen]["joints"]))

    def teach_again(self):
        self.change(joints=robot.joints(self.owner()))

    def shift(self, by):
        owner = self.owner()
        if owner is not None and self._chosen is not None:
            self._leave_run()
            self._chosen = robot.move_step(owner, self._chosen, by)
            self.refresh()

    def remove(self):
        owner = self.owner()
        if owner is not None and self._chosen is not None:
            self._leave_run()
            robot.remove_step(owner, self._chosen)
            left = len(robot.steps(owner))
            self._chosen = min(self._chosen, left - 1) if left else None
            self.refresh()

    # --- running ------------------------------------------------------------------------
    def playing(self):
        return self._timer.isActive() or self.cell.playing()

    def _plan(self):
        owner = self.owner()
        return robot.plan(owner) if owner is not None else None

    def start(self):
        """Runs or pauses the program, or the cell."""
        return self.cell.play() if cell.data(self.owner()) is not None else self.play()

    def play(self):
        if self.playing():
            self._hold_run()
            return self.refresh()
        found = self._plan()
        if found is None:
            return
        if self._moment is None or self._moment >= len(found["times"]) - 1:
            self._moment = 0
            self._takes = None
        self._mark_start()
        self._timer.start()
        self.refresh()

    def _mark_start(self):
        """Time goes on from the moment shown."""
        found = self._plan()
        self._started = time.monotonic(), (
            float(found["times"][self._moment]) if found and self._moment else 0.)

    def _beat(self):
        found, owner = self._plan(), self.owner()
        if found is None or not self.isVisible():
            self._timer.stop()
            return
        since, begun = self._started
        now = begun + (time.monotonic() - since) * self.pace_box.currentData()
        end = float(found["times"][-1])
        if now >= end and self.loop_button.isChecked():
            self._started, now = (time.monotonic(), 0.), 0.
        self._show(owner, found, robot.moment_of(found, min(now, end)))
        if now >= end:
            self._timer.stop()
            self.refresh()

    def show_moment(self, moment):
        found, owner = self._plan(), self.owner()
        if found is not None:
            self._show(owner, found, moment)
            self._mark_start()

    def _show(self, owner, found, moment):
        self._moment = moment = min(moment, len(found["times"]) - 1)
        if self._takes is None:
            self._takes = robot.carried(owner, found)
        robot.put(owner, robot.shown(owner, found["axes"][moment]))
        self.view.carry(robot.carried_at(owner, found, self._takes, moment))
        self.view.move()
        self.drag.update(owner)
        self._fill_jog(owner)
        self._fill_timeline(found)
        self._strike(moment)
        self._see()
        self._embolden(int(found["step"][moment]))

    def _embolden(self, row):
        """The step that runs is bold in the list."""
        for i in range(self.list.count()):
            font = self.list.item(i).font()
            if font.bold() != (i == row):
                font.setBold(i == row)
                self.list.item(i).setFont(font)
                if i == row:
                    self.list.scrollToItem(self.list.item(i))

    def _hold_run(self):
        self._timer.stop()
        self.cell.hold()

    def _leave_run(self):
        """Ends the playback: the robot stays, the parts are back in their places."""
        self._timer.stop()
        self.cell.leave()
        if self._moment is not None:
            self._moment = self._takes = None
            self.view.carry({})
            self.view.strike([])
            self._looked = None
            self._embolden(-1)

    # --- collisions -----------------------------------------------------------------------
    def watching(self):
        return settings.get("Clashes") and robotclash.available()

    def toggle_clashes(self):
        settings.put("Clashes", self.clash_button.isChecked())
        self._clash.forget()
        self._clash_timer.stop()
        self._touch, self._looked = "", None
        self.view.strike([])
        self.refresh()

    def _watch(self, owner, plan):
        """Starts to look for collisions if anything has changed since the last time."""
        if not self.watching():
            return
        if not self.playing():  # nothing else changes meanwhile
            self._clash.begin(owner, plan)
        if self._clash.busy() and not self._clash_timer.isActive():
            self._clash_timer.start()
        if self._moment is None and self._looked != (
                self._clash.scene, tuple(robot.joints(owner))):
            self._look()

    def _search_on(self):
        if not self.isVisible() or not self._clash.busy():
            self._clash_timer.stop()
        elif self._clash.scene.owner != self.owner():  # another document, or this one is closed
            self._clash_timer.stop()
            self._clash.forget()
        elif self._clash.work():
            self._clash_timer.stop()
            self._looked = None  # now it is known which parts the gripper takes
            if self._moment is not None:
                self._strike(self._moment)
            self.refresh()
        elif self._plan() is not None:
            self._fill_run_note(self.owner(), self._plan())

    def _look(self):
        """Whether the robot hits something where it stands now."""
        owner = self.owner()
        if owner is None or self._moment is not None or self.cell.active() or not self.watching() or (
                not self.isVisible() or not robot.in_place(owner)):
            return
        scene, now = self._clash.look(owner), robot.joints(owner)
        if not scene.built():
            return  # looks again as soon as the surfaces are there
        self._looked = scene, tuple(now)
        found = self._clash.found
        hits, poses = scene.here(now, found.taken if found and found.scene is scene else ())
        self._touch = robotclash.told(scene, hits)
        self.view.strike([(scene.bodies[k], poses[k]) for k in sorted({k for h in hits for k in h})])
        self._fill_touch()

    def _fill_touch(self):
        text = self._touch if self._moment is None else ""
        self.touch_note.setText(text)
        self.touch_note.setVisible(bool(text))

    def _hits(self, plan):
        """What the program hits, if that is known by now."""
        found = self._clash.found
        return found if found is not None and plan is not None and (
            len(found.any) == len(plan["times"])) else None

    def _strike(self, moment):
        found = self._hits(self._plan())
        self.view.strike(found.at(moment) if found is not None else [])

    # --- showing ------------------------------------------------------------------------
    def open(self):
        self.show()
        self.refresh()

    def close_panel(self):
        self._leave_run()
        self._clash_timer.stop()
        self._clash.forget()
        self._looked = None
        self.cell.close()
        self.view.hide()
        self.drag.stop()
        self.picture.hide()
        robotcamera.forget()
        self.hide()

    shut_down = close_panel

    def _snapshot(self, owner):
        if owner is None:
            return None, [o.Name for o in robot.assemblies()], self._message
        return (owner.Document.Name, owner.Name, [o.Label for o in robot.robots()],
                getattr(owner, robot.DATA), getattr(owner, robotcamera.CAMERA, ""),
                getattr(owner, cell.CELL, ""), self.cell.state(),
                tuple(robot.joints(owner)),
                tuple(getattr(owner, robot.PROGRAM)), str(owner.getGlobalPlacement()), self._mode,
                self._frame, self._chosen, self._moment, self._over is None, self.playing(),
                self._message, self._touch, id(self._clash.found), self._clash.busy())

    def refresh(self):
        if not self.isVisible():
            return
        owner = self.owner()
        if owner is not None and not robot.in_place(owner):
            owner, self._message = None, tr("A part of the robot is missing. Undo brings it back.")
        if owner != self._owner:
            self._leave_run()
            self._owner, self._chosen = owner, None
        if owner is not None:
            self._watch(owner, robot.plan(owner))
        state = self._snapshot(owner)
        if state == self._state and self.view.shown() == (owner is not None):
            self.drag.update(owner)
            return self._see(False)  # a part may have changed its place or color
        self._state = state
        self.start_card.setVisible(owner is None)
        self.steps_box.setVisible(owner is not None)
        if owner is None:
            self.picture.hide()
            self.cell.close()
            robotcamera.forget()
            self.adopt_button.setVisible(bool(robot.assemblies()))
            self.start_note.setText(self._message or tr(
                "Sizes, limits and the tool can be changed afterwards."))
            self.drag.stop()
            return self.view.hide()
        found = robot.steps(owner)
        if self._chosen is not None and self._chosen >= len(found):
            self._chosen = len(found) - 1 if found else None
        plan = robot.plan(owner)
        if self._moment is not None and (plan is None or self._moment >= len(plan["times"])):
            self._leave_run()
        self._fill_jog(owner)
        self._fill_program(owner, found, plan)
        self._fill_run(owner, plan)
        self._fill_camera(owner, found)
        alone = not self.cell.refresh(owner)  # a cell has its own program and cameras
        self.program_card.setVisible(alone)
        self.camera_card.setVisible(alone)
        hits = self._hits(plan)
        self.view.update(owner, plan, self._chosen, hits.any if hits else None)
        if self._moment is not None:
            self._strike(self._moment)
        elif self.watching() and self._touch:
            self._look()  # the view may be a new one
        self.drag.update(owner)
        self._drawn = 0.
        self._see()

    def _fill_jog(self, owner):
        info = robot.data(owner)
        many = robot.robots()
        self.robot_box.setVisible(len(many) > 1)
        if [self.robot_box.itemText(i) for i in range(self.robot_box.count())] != [
                o.Label for o in many]:
            self.robot_box.clear()
            self.robot_box.addItems([o.Label for o in many])
        self.robot_box.setCurrentIndex(many.index(owner))
        for mode, button in self.mode_buttons.items():
            button.setChecked(mode == self._mode)
        self.drag_button.setChecked(self.drag.on())
        by_axis = self._mode == "axes"
        self.frame_box.setVisible(not by_axis)
        if by_axis:
            now = robot.joints(owner)
            rows = [(a["name"], q, "°" if a["turn"] else " mm", a["low"], a["high"])
                    for a, q in zip(info["axes"], now)]
        else:
            rows = [(name, value, " mm" if i < 3 else "°", None, None) for i, (name, value) in
                    enumerate(zip(SPACE, robot.seen_from(owner, self._frame)))]
        for i, (name, less, slider, more, field) in enumerate(self.jog_rows):
            here = i < len(rows)
            for widget in (name, less, more, field):
                widget.setVisible(here)
            slider.setVisible(here and by_axis)
            if not here:
                continue
            title, value, unit, low, high = rows[i]
            name.setText(title)
            field.setSuffix(unit)
            _fill(field, value)
            if by_axis:
                if not slider.isSliderDown():
                    slider.setRange(round(low * 10), round(high * 10))
                    slider.setValue(round(value * 10))
                less.setEnabled(value > low + 1e-6)
                more.setEnabled(value < high - 1e-6)
            else:
                less.setEnabled(True)
                more.setEnabled(True)
        self.jog_note.setText(self._message)
        self.jog_note.setVisible(bool(self._message))
        self._fill_touch()

    def _fill_program(self, owner, found, plan):
        problems = {}
        for problem in plan["problems"] if plan else ():
            problems.setdefault(problem[0], problem)
        hits = self._hits(plan)
        hits = robotclash.problems(hits, plan) if hits else {}
        texts = [robot.describe(s) for s in found]
        self.list.blockSignals(True)
        if [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())] != texts:
            self.list.clear()
            for step, text in zip(found, texts):
                item = QtWidgets.QListWidgetItem(
                    icons.icon("FeatureFlow_Robot_" + step["kind"]), text)
                item.setData(Qt.UserRole, text)
                self.list.addItem(item)
        for i in range(self.list.count()):
            item, problem = self.list.item(i), problems.get(i)
            item.setToolTip("\n".join(([robot.explain(owner, problem)] if problem else [])
                                      + ([hits[i]] if i in hits else [])))
            color = self.list.palette().color(QtGui.QPalette.Text)
            if i in hits or problem and problem[1] != "slow":
                color = QtGui.QColor(RED)
            elif problem:
                color = QtGui.QColor(AMBER)
            item.setForeground(color)
        self.list.setCurrentRow(-1 if self._chosen is None else self._chosen)
        self.list.blockSignals(False)
        self.list.setVisible(bool(found))
        height = max(self.list.sizeHintForRow(0), 18) if found else 0
        self.list.setFixedHeight(min(max(len(found), 2), 7) * height + 8)
        self.program_note.setVisible(not found)
        self.program_note.setText(tr("Move the robot to a place and keep it with PTP. The next "
                                     "ones with PTP or LIN."))
        self.program_card.set_done(any(s["kind"] in robot.MOVES for s in found))
        self.teach_buttons["circ"].setText("+ CIRC" if self._over is None else "+ CIRC 2/2")
        step = found[self._chosen] if self._chosen is not None else None
        self.edit_box.setVisible(step is not None)
        if step is None:
            return
        moves = step["kind"] in robot.MOVES
        self.kind_box.setVisible(step["kind"] in ("ptp", "lin"))
        self.kind_box.setCurrentIndex(self.kind_box.findData(step["kind"]))
        for widget in (self.speed_field, self.blend_field, self.blend_text, self.go_button,
                       self.over_button):
            widget.setVisible(moves)
        self.time_field.setVisible(step["kind"] in ("wait", "photo"))
        if moves:
            point = step["kind"] == "ptp"
            self.speed_field.setRange(1, 100 if point else 10000)
            self.speed_field.setSuffix(" %" if point else " mm/s")
            _fill(self.speed_field, step["speed"])
            _fill(self.blend_field, step["blend"])
        elif "time" in step:
            _fill(self.time_field, step["time"])

    def _fill_run(self, owner, plan):
        self.run_card.setVisible(plan is not None)
        if plan is None:
            return
        self.play_button.setText(tr("Pause") if self.playing() else tr("Run Program"))
        self.play_button.setEnabled(len(plan["times"]) > 2)
        self._fill_timeline(plan)
        self._fill_run_note(owner, plan)

    def _fill_run_note(self, owner, plan):
        hits = self._hits(plan)
        lines = list(robotclash.problems(hits, plan).values()) if hits else []
        hard = [p for p in plan["problems"] if p[1] != "slow"]
        bad = bool(hard or lines)
        lines = [robot.explain(owner, p) for p in hard] + lines[:4]
        if not lines:
            lines = [robot.explain(owner, p) for p in plan["problems"][:3]]
        busy = self.watching() and self._clash.busy()
        if busy:
            lines.append(tr("Looking for collisions: {} %").format(
                int(100 * (self._clash.share or 0))))
        self.run_note.setText("\n".join(lines))
        self.run_note.setStyleSheet(
            f"color: {RED if bad else AMBER};" if bad or plan["problems"] else "")
        self.run_note.setVisible(bool(lines))
        self.run_card.set_done(not bad and not busy and not plan["problems"])

    def _fill_timeline(self, plan):
        import numpy as np

        times, tips = plan["times"], plan["tips"][:, :3, 3]
        speed = np.linalg.norm(np.gradient(tips, axis=0), axis=1) / max(times[1] - times[0], 1e-6)
        whole = simulation.text(round(float(times[-1]), 2), "s")
        if self._moment is None:
            text = tr("Cycle time about {}").format(whole)
        else:
            text = tr("{} of {}, tool at {}").format(
                simulation.text(round(float(times[self._moment]), 2), "s"), whole,
                simulation.text(float(speed[self._moment]), "mm/s"))
        hits = self._hits(plan)
        self.timeline.fill(times, speed, self._moment, text, hits.any if hits else None)
