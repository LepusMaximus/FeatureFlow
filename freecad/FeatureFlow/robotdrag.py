# SPDX-License-Identifier: LGPL-2.1-or-later
"""The robot's axes by mouse: take a link in the 3D view and turn or slide its axis.

Only the left button on the robot itself is taken; everything else goes on to FreeCAD. A bar
over the view names the axis and keeps the new position as a point of the program.
"""
import math

import FreeCAD as App
import FreeCADGui as Gui
import numpy as np
from PySide import QtCore, QtWidgets

from . import robot, settings, simulation
from .catalog import tr

Qt = QtCore.Qt
TONE, STOP = (.90, .18, .60), (.90, .25, .22)
NEAR = 9.  # pixels between the pointer and the ring
CLOSE = 24.  # pixels from the axis: nearer, the pointer would spin it
STILL = 3.  # pixels that a click may move
FLAT = .25  # the axis seen more from the side than this: no circle to follow


# --- where an axis is ---------------------------------------------------------------------------

class Axis:
    """One axis in the document as the robot stands now: a ring, or a line to slide along."""

    def __init__(self, owner, number):
        arm = robot.chain(owner)
        self.info = robot.data(owner)["axes"][number]
        self.turn = bool(arm.turn[number])
        self.value = robot.joints(owner)[number]
        move = robot._matrix(owner.getGlobalPlacement()) @ arm.links(
            robot.inner(owner, robot.joints(owner)))[number]
        point, way, tool = arm.point[number], arm.way[number], arm.tool[:3, 3]
        last = number == arm.count - 1
        # The ring lies towards the tool; where that is on the axis itself, it begins anywhere.
        out = None
        for goal in (tool, *arm.point[number + 1:]):
            side = goal - point - (goal - point) @ way * way
            if np.linalg.norm(side) > .02 * arm.reach:
                out = side / np.linalg.norm(side)
                break
        if out is None:
            out = np.cross(way, np.eye(3)[int(np.argmin(abs(way)))])
            out /= np.linalg.norm(out)
        self.size = arm.reach * (.24 - .1 * number / max(arm.count - 1, 1))
        if last or not self.turn:  # at the flange, outside of the arm
            flange = robot._matrix(robot._placement(robot.data(owner)["flange"]))[:3, 3]
            point = point + (flange - point) @ way * way
        self.way, self.out = move[:3, :3] @ way, move[:3, :3] @ out
        self.center = move[:3, :3] @ point + move[:3, 3]
        self.side = np.cross(self.way, self.out)

    def at(self, value):
        """The place on the ring or line for a value of the axis."""
        if self.turn:
            a = math.radians(value)
            return self.center + self.size * (math.cos(a) * self.out + math.sin(a) * self.side)
        return self.center + .5 * self.size * self.out + value * self.way

    def track(self):
        low, high = self.info["low"], self.info["high"]
        if self.turn:
            high = min(high, low + 360)
        count = max(2, int((high - low) / 5) + 1) if self.turn else 2
        return [self.at(x) for x in np.linspace(low, high, count)]

    def handle(self):
        """Lines of a double arrow at the value now."""
        if self.turn:
            reach = 20.
            bow = [self.at(self.value + x) for x in np.linspace(-reach, reach, 9)]
        else:
            reach = .45 * self.size
            bow = [self.at(self.value - reach), self.at(self.value + reach)]
        out, lines = (bow[len(bow) // 2] - self.center) if self.turn else self.out, [bow]
        out = out / np.linalg.norm(out)
        for end, before in ((bow[0], bow[1]), (bow[-1], bow[-2])):
            along = (before - end) / np.linalg.norm(before - end)
            lines.append([end + .12 * self.size * (along + .6 * out), end,
                          end + .12 * self.size * (along - .6 * out)])
        return lines

    def text(self, value):
        return f"{self.info['name']}  " + simulation.text(
            round(value, 1), "°" if self.turn else "mm")


# --- the ring in the view -----------------------------------------------------------------------

class Ring:
    """Not stored in the document, and never in the way of the pointer."""

    def __init__(self):
        self._root = self._view = self._drawn = None

    def show(self, view, axis, name, stopped):
        from pivy import coin

        drawn = (name, axis.value, tuple(axis.center), tuple(axis.way), axis.size, stopped)
        if self._root is not None and view == self._view and drawn == self._drawn:
            return
        if view != self._view:
            self.hide()
        if self._root is None:
            self._view, self._root = view, coin.SoAnnotation()
            self._root.ref()
            self._root.setName("FeatureFlow_RobotAxis")
            view.getSceneGraph().addChild(self._root)
        self._drawn, root = drawn, self._root
        root.removeAllChildren()
        pick, light, tone = coin.SoPickStyle(), coin.SoLightModel(), coin.SoBaseColor()
        pick.style, light.model = coin.SoPickStyle.UNPICKABLE, coin.SoLightModel.BASE_COLOR
        tone.rgb.setValue(*(STOP if stopped else TONE))
        for node in (pick, light, tone):
            root.addChild(node)
        for lines, width in (([axis.track()], 2), (axis.handle(), 5)):
            style, places, sets = coin.SoDrawStyle(), coin.SoCoordinate3(), coin.SoLineSet()
            style.lineWidth = width
            points = [tuple(map(float, p)) for line in lines for p in line]
            places.point.setValues(0, len(points), points)
            sets.numVertices.setValues(0, len(lines), [len(line) for line in lines])
            for node in (style, places, sets):
                root.addChild(node)
        place, font, text = coin.SoTranslation(), coin.SoFont(), coin.SoText2()
        place.translation.setValue(*map(float, axis.at(axis.value)))
        font.name, font.size = "sans:bold", 17
        text.string = "   " + axis.text(axis.value) + (
            "  " + tr("Limit") if stopped else "")
        for node in (place, font, text):
            root.addChild(node)

    def hide(self):
        root, self._root, self._drawn = self._root, None, None
        if root is not None:
            try:
                self._view.getSceneGraph().removeChild(root)
            except Exception:  # the view is closed
                pass
            root.unref()
        self._view = None


# --- the pull ------------------------------------------------------------------------------------

class Pull:
    """From the pointer to the value of the axis that was taken."""

    def __init__(self, axis, view, place, pointer):
        """place: where the link was taken, in the document; pointer: the same in the picture."""
        self.axis, self._view = axis, view
        self._start, self._last, self._sum = pointer, None, 0.
        arm = place - axis.center
        self._arm = arm - arm @ axis.way * axis.way
        self._level = axis.center + arm @ axis.way * axis.way
        _near, look = ray(view, pointer)
        self._look = look
        # Near the axis itself there is no circle to follow, and seen from the side no one either.
        self._round = abs(look @ axis.way) > FLAT and (
            np.linalg.norm(spot(view, self._level + self._arm) - spot(view, self._level))
            > CLOSE * view.graphicsView().devicePixelRatioF())
        if axis.turn and self._round:
            self._last = self._angle(pointer)
        if axis.turn:  # how the side that faces the eye moves in the picture
            radius = max(np.linalg.norm(self._arm), axis.size)
            facing = -look + look @ axis.way * axis.way
            if np.linalg.norm(facing) < 1e-3:  # looking along the axis, right at it
                facing = axis.out
            facing = facing / np.linalg.norm(facing)
            self._way = self._picture(np.cross(axis.way, facing)) * radius
        else:
            self._way = self._picture(axis.way)

    def _picture(self, way):
        """Pixels in the picture for one mm that way."""
        step = .1 * self.axis.size
        return (spot(self._view, self._level + step * way) - spot(self._view, self._level)) / step

    def _angle(self, pointer):
        """The angle of the pointer about the axis, or None if it looks past the circle."""
        near, look = ray(self._view, pointer)
        share = look @ self.axis.way
        if abs(share) < .05:
            return None
        hit = near + (self._level - near) @ self.axis.way / share * look - self._level
        return math.atan2(hit @ self.axis.side, hit @ self.axis.out)

    def value(self, pointer):
        """Where the axis should go, in degrees or mm; the limits do not count here."""
        axis = self.axis
        if axis.turn and self._round:
            now = self._angle(pointer)
            if now is not None:
                if self._last is not None:
                    self._sum += math.remainder(now - self._last, math.tau)
                self._last = now
            return axis.value + math.degrees(self._sum)
        by = np.subtract(pointer, self._start)
        size = self._way @ self._way
        if not axis.turn and abs(self._look @ axis.way) > .97 or size < 1e-9:
            # Looking along the slide: up and down in the picture has to do.
            scale = np.linalg.norm(self._picture(axis.out)) or 1.
            return axis.value + by[1] / scale
        by = by @ self._way / size
        return axis.value + (math.degrees(by) if axis.turn else by)


def ray(view, pointer):
    """(a place, the direction away from the eye) of what is under a pixel."""
    near, far = (np.array(tuple(p)) for p in view.projectPointToLine(
        (int(round(pointer[0])), int(round(pointer[1])))))
    return near, (far - near) / np.linalg.norm(far - near)


def spot(view, place):
    """The pixel of a place, counted from the lower left."""
    return np.array(view.getPointOnViewport(App.Vector(*map(float, place))), float)


# --- the mode --------------------------------------------------------------------------------------
def _still_open(view):
    """Whether a 3D view is not being closed: what belongs to a closed one may be gone already, and
    FreeCAD crashes when it is touched."""
    return view is not None and any(view == v for name in App.listDocuments() for v in (
        Gui.getDocument(name).mdiViewsOfType("Gui::View3DInventor")))


class Drag(QtCore.QObject):
    def __init__(self, panel, window):
        super().__init__(window)
        self._panel = panel
        self.ring, self.axis = Ring(), None  # number of the axis that the bar is about
        self._hover = self._pull = self._area = self._view = self._owner = None
        self._moved = self._stopped = False
        self._build(window)

    # --- on and off -----------------------------------------------------------------------
    @staticmethod
    def on():
        return settings.get("AxisDrag")

    def switch(self, on):
        settings.put("AxisDrag", on)
        self.axis = 0 if on else None
        self._panel.drag_button.setChecked(on)
        self.update(self._panel.owner())

    def stop(self):
        """Nothing stays behind in the view."""
        self._let_go()
        self.axis = self._hover = self._owner = None
        self.ring.hide()
        self.bar.hide()
        self._watch(None)

    def choose(self, number):
        self.axis, self._stopped = number, False
        self.update(self._owner)

    def update(self, owner):
        """Called whenever the robot has moved or something else may be in front."""
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if owner is None or not self.on() or not hasattr(view, "graphicsView") or (
                owner.Document != App.ActiveDocument):
            return self.stop()
        if owner != self._owner:
            self._let_go()
            self.axis, self._hover, self._owner = (0 if self.axis is not None else None), None, owner
        self._watch(view)
        count = len(robot.joints(owner))
        if self.axis is not None and self.axis >= count:
            self.axis = None
        shown = self.axis if self._pull or self._hover is None else self._hover
        if shown is None or shown >= count or self._panel.playing():
            self.ring.hide()
        else:
            self.ring.show(view, Axis(owner, shown), shown, self._stopped and shown == self.axis)
        self._fill(owner)

    def _watch(self, view):
        if view == self._view:
            return
        try:
            if self._area is not None and _still_open(self._view):
                for widget in (self._area, self._area.viewport()):
                    widget.removeEventFilter(self)
        except RuntimeError:  # the view is closed
            pass
        # Let go first: a new view may get the place of the closed one in memory, and Python would
        # take it for that one.
        self._area = widget = None
        # The viewport belongs to the area: kept by itself, Python loses it.
        self._view, self._area = view, view.graphicsView() if view is not None else None
        if view is not None:
            for widget in (self._area, self._area.viewport()):  # keys, and the mouse
                widget.installEventFilter(self)

    @property
    def _port(self):
        return self._area.viewport() if self._area is not None else None

    def _let_go(self):
        self._pull = None
        self._cursor(None)

    def _cursor(self, shape):
        if not _still_open(self._view):
            return
        try:
            if self._port is None:
                return
            if shape is None:
                self._port.unsetCursor()
            else:
                self._port.setCursor(shape)
        except RuntimeError:  # the view is closed
            pass

    # --- mouse and keys --------------------------------------------------------------------
    def eventFilter(self, watched, event):
        kind, kinds = event.type(), QtCore.QEvent
        if kind in (kinds.ShortcutOverride, kinds.KeyPress):
            return event.key() == Qt.Key_Escape and self._escape(event)
        # Nothing else may touch the view here: its last events come while it is being closed.
        if kind == kinds.Leave and self._pull is None and self._hover is not None:
            QtCore.QTimer.singleShot(0, self._left)
        if kind not in (kinds.MouseButtonPress, kinds.MouseButtonDblClick, kinds.MouseMove,
                        kinds.MouseButtonRelease):
            return False
        if self._owner is None or watched != self._port:
            return False
        if kind in (kinds.MouseButtonPress, kinds.MouseButtonDblClick):
            if self._pull is not None:
                return True  # another button meanwhile
            return event.button() == Qt.LeftButton and self._take(self._pixel(event))
        if kind == kinds.MouseMove:
            if self._pull is not None:
                if not event.buttons() & Qt.LeftButton:  # let go elsewhere
                    self._done()
                    return False
                self._drag(self._pixel(event), bool(event.modifiers() & Qt.ShiftModifier))
                return True
            return not event.buttons() and self._look(self._pixel(event))
        if kind == kinds.MouseButtonRelease and self._pull is not None:
            if event.button() == Qt.LeftButton:
                self._done()
            return True
        return False

    def _left(self):
        if not _still_open(self._view):  # closed since the pointer has left
            self._owner = self._hover = self._pull = self._view = self._area = None
        if self._owner is not None and self._pull is None:
            self._look(None)

    def _pixel(self, event):
        """As FreeCAD counts: real pixels from the lower left."""
        at, scale = event.position(), self._port.devicePixelRatioF()
        return at.x() * scale, self._port.height() * scale - 1 - at.y() * scale

    def _free(self):
        """Whether the pointer is not needed for something else, like a sketch."""
        return not (self._panel.playing() or Gui.Control.activeDialog()
                    or Gui.ActiveDocument is None or Gui.ActiveDocument.getInEdit())

    def _on_cube(self, pointer):
        """Whether FreeCAD's navigation cube is there, which may lie over the robot."""
        found = App.ParamGet("User parameter:BaseApp/Preferences/NaviCube")
        if not App.ParamGet("User parameter:BaseApp/Preferences/View").GetBool("ShowNaviCube", True):
            return False
        scale = self._port.devicePixelRatioF()
        size, corner = found.GetInt("CubeSize", 132) + 10, found.GetInt("CornerNaviCube", 1)
        x, y = pointer[0] / scale, self._port.height() - pointer[1] / scale
        if corner in (1, 3):  # top left, top right, bottom left, bottom right
            x = self._port.width() - x
        if corner in (2, 3):
            y = self._port.height() - y
        return x - found.GetInt("OffsetX", 0) < size and y - found.GetInt("OffsetY", 0) < size

    def _under(self, pointer):
        """(number of the axis, the place in the document) under the pointer, or None."""
        if not self._free() or self._on_cube(pointer) or not robot.in_place(self._owner):
            return None
        if self.axis is not None:  # its ring comes first
            axis = Axis(self._owner, self.axis)
            line = axis.track() + [p for bow in axis.handle() for p in bow]
            away = [np.linalg.norm(spot(self._view, p) - pointer) for p in line]
            closest = int(np.argmin(away))
            if away[closest] < NEAR * self._port.devicePixelRatioF():
                return self.axis, line[closest]
        found = self._view.getObjectInfo((int(pointer[0]), int(pointer[1])))
        number = link_of(self._owner, found) if found else 0
        if not number:  # the foot stays
            return None
        return number - 1, np.array([found["x"], found["y"], found["z"]], float)

    def _look(self, pointer):
        under = self._under(pointer) if pointer is not None else None
        before, self._hover = self._hover, under[0] if under else None
        if self._hover != before:
            self._cursor(Qt.OpenHandCursor if under else None)
            self.update(self._owner)
        return under is not None

    def _take(self, pointer):
        under = self._under(pointer)
        if under is None:
            return False
        number, place = under
        self._panel.hold()
        self.axis, self._moved, self._stopped = number, False, False
        self._pull = Pull(Axis(self._owner, number), self._view, place, pointer)
        self._from = pointer
        self._cursor(Qt.ClosedHandCursor)
        self._area.setFocus()
        self.update(self._owner)
        return True

    def _drag(self, pointer, fine):
        if not self._moved and math.dist(pointer, self._from) < STILL * (
                self._port.devicePixelRatioF()):
            return
        self._moved = True
        wanted, axis = self._pull.value(pointer), self._pull.axis.info
        value = round(wanted, 1) if fine else float(round(wanted))
        self._stopped = not axis["low"] <= wanted <= axis["high"]
        self._panel.turn_axis(self.axis, value)

    def _done(self):
        self._let_go()
        self._hover = None
        self._panel.refresh()
        self.update(self._owner)

    def _escape(self, event):
        """Puts the axis back, or closes the bar."""
        if self._pull is None and self.axis is None:
            return False
        event.accept()
        if event.type() == QtCore.QEvent.KeyPress:
            if self._pull is not None:
                self._stopped = False
                value, number = self._pull.axis.value, self.axis
                self._let_go()
                self._panel.turn_axis(number, value)
            else:
                self.close_bar()
        return True

    # --- the bar ----------------------------------------------------------------------------
    def _build(self, window):
        from .robotpanel import TIPS, _field, _on_entry
        from .simpanel import _tool

        self.bar = QtWidgets.QFrame(window)
        self.bar.setObjectName("FeatureFlow_RobotAxisBar")
        self.bar.setStyleSheet(
            "#FeatureFlow_RobotAxisBar { background: palette(window);"
            " border: 1px solid rgba(128, 138, 150, 120); border-radius: 6px; }")
        row = QtWidgets.QHBoxLayout(self.bar)
        row.setContentsMargins(6, 4, 4, 4)
        row.setSpacing(2)
        self._names, self.buttons = QtWidgets.QHBoxLayout(), []
        self._names.setSpacing(0)
        row.addLayout(self._names)
        self.field = _field("°", 1)
        self.field.setFixedWidth(84)
        _on_entry(self.field, lambda v: self._panel.turn_axis(self.axis, v))
        row.addWidget(self.field)
        row.addSpacing(8)
        self.teach_box = QtWidgets.QWidget()
        teach = QtWidgets.QHBoxLayout(self.teach_box)
        teach.setContentsMargins(0, 0, 0, 0)
        teach.setSpacing(2)
        self.teach_buttons = {}
        for kind in robot.MOVES:
            button = _tool("+ " + kind.upper(), lambda k=kind: self._panel.teach(k), tr(TIPS[kind]))
            self.teach_buttons[kind] = button
            teach.addWidget(button)
        self.over_button = _tool("", self._panel.teach_again, tr(
            "The point moves to where the robot is now"))
        teach.addWidget(self.over_button)
        row.addWidget(self.teach_box)
        row.addWidget(_tool("✕", self.close_bar, tr("Close")))
        self.bar.hide()

    def close_bar(self):
        self.choose(None)

    def _fill(self, owner):
        from .robotpanel import _fill

        if self.axis is None or self._panel.playing():
            return self.bar.hide()
        from .simpanel import _tool

        axes = robot.data(owner)["axes"]
        names = [a["name"] for a in axes]
        if [b.text() for b in self.buttons] != names:
            for button in self.buttons:
                self._names.removeWidget(button)
                button.hide()
                button.deleteLater()
            self.buttons = [_tool(name, lambda n=n: self.choose(n), tr(
                "Turn this axis with the ring in the view"), True) for n, name in enumerate(names)]
            for button in self.buttons:
                self._names.addWidget(button)
        for number, button in enumerate(self.buttons):
            button.setChecked(number == self.axis)
        self.field.setSuffix("°" if axes[self.axis]["turn"] else " mm")
        _fill(self.field, robot.joints(owner)[self.axis])
        # A robot whose program is made elsewhere has no card for it.
        self.teach_box.setVisible(not self._panel.program_card.isHidden())
        self.teach_buttons["circ"].setText(self._panel.teach_buttons["circ"].text())
        point = self._panel.chosen_point()
        self.over_button.setVisible(point is not None)
        if point is not None:
            self.over_button.setText(tr("Move {} Here").format(point))
        area, window = self._port, self.bar.parentWidget()
        size = self.bar.sizeHint()
        at = area.mapTo(window, QtCore.QPoint(0, 0))
        place = QtCore.QRect(at.x() + max(0, (area.width() - size.width()) // 2), at.y() + 8,
                             size.width(), size.height())
        if self.bar.geometry() != place:
            self.bar.setGeometry(place)
        if not self.bar.isVisible():
            self.bar.show()
            self.bar.raise_()


def link_of(owner, found):
    """The number of the link that a picked object belongs to, 0 for the foot, None for others."""
    doc = owner.Document
    if found.get("Document", doc.Name) != doc.Name:
        return None
    links = {name: i for i, names in enumerate(robot.data(owner)["links"]) for name in names}
    parent = found.get("ParentObject")
    names = [getattr(parent, "Name", parent), *str(found.get("SubName", "")).split("."),
             found.get("Object")]
    for name in names:
        if name in links:
            return links[name]
    picked = doc.getObject(found.get("Object") or "")
    for outer in picked.InListRecursive if picked is not None else ():
        if outer.Name in links:
            return links[outer.Name]
    return None
