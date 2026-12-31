# SPDX-License-Identifier: LGPL-2.1-or-later
"""Shows a result in color on the deformed part, with a legend in the 3D view.

Nothing of this is stored in the document: the colored part is only added to the view.
"""
import math

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import flowview, simulation
from .catalog import N, tr

Qt = QtCore.Qt
FIELDS = {"stress": N("Stress"), "move": N("Deflection"), "safety": N("Safety Factor"),
          "temperature": N("Temperature"), "shape": N("Movement"),
          "speed": N("Speed"), "plastic": N("Permanent Stretch"),
          "flow": N("Speed"), "slice": N("Speed"), "pressure": N("Pressure")}
# Colors from low to high; safety runs from red over yellow to green.
_LOAD = ((.19, .21, .60), (.17, .48, .87), (.10, .74, .80), (.35, .85, .44), (.86, .86, .18),
         (.98, .60, .13), (.84, .16, .13))
_SAFE = ((.78, .10, .10), (.93, .36, .14), (.98, .78, .20), (.52, .80, .30), (.20, .65, .36),
         (.13, .55, .42))
SAFETY_TOP = 5.0


def colors(field, count=256):
    """The color scale as rows of red, green, blue from 0 to 255."""
    stops = _SAFE if field == "safety" else _LOAD
    out = []
    for i in range(count):
        at = i / (count - 1) * (len(stops) - 1)
        k = min(int(at), len(stops) - 2)
        out.append(tuple(round(255 * (a + (b - a) * (at - k)))
                         for a, b in zip(stops[k], stops[k + 1])))
    return out


def fields(data):
    """The fields that a result has, the most important one first."""
    if "paths" in data:
        return ["flow", "slice", "pressure"]
    if "shapes" in data:
        return ["shape"]
    if "turns" in data:
        return ["speed"]
    found = ["stress", "move", "plastic" if "plastic" in data else "safety"] if (
        "mises" in data) else []
    return (["temperature"] if "temperature" in data else []) + found


def at_moment(data, name, moment):
    """A stored field at one of the times: the sum of its shapes and their amounts."""
    import numpy as np

    return np.tensordot(data["amount"][moment].astype(np.float32), data[name], 1)


def moved(data, moment):
    """The points of parts that move as a whole, and the speed of each."""
    import numpy as np

    solid = data["solid"]
    at = data["points"] - data["center"][solid]
    at = np.einsum("nij,nj->ni", data["turns"][moment][solid], at)
    speed = data["speeds"][moment][solid] + np.cross(data["spins"][moment][solid], at)
    return at + data["places"][moment][solid], np.linalg.norm(speed, axis=1)


def _mises(stress):
    import numpy as np

    x, y, z, xy, yz, zx = stress.T
    return np.sqrt(.5 * ((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2)
                   + 3 * (xy ** 2 + yz ** 2 + zx ** 2))


def values(data, field, strength, moment=None, mode=0):
    """(value per point, lowest, highest, unit) of a field.

    strength holds one value for each solid. Without a moment, the highest stress of the
    whole time at each place. The scale is the same for all moments.
    """
    import numpy as np

    if field == "speed":
        return (moved(data, moment or 0)[1] / 1000, 0.,
                float(data["history_speed"].max()) / 1000, "m/s")
    if field == "shape":
        return np.linalg.norm(data["shapes"][mode], axis=1), 0., 1., ""
    if field == "temperature":
        now = data["temperature"] if moment is None else at_moment(data, "temperatures", moment)
        low, high = data.get("history_cold", now).min(), data.get("history_hot", now).max()
        return now, float(low), float(high), "°C"
    if field == "plastic":  # what is left at the end
        return data["plastic"] * 100, 0., max(float(data["plastic"].max()) * 100, 1e-3), "%"
    if field == "move":
        move = data["move"] if moment is None else at_moment(data, "moves", moment)
        found = np.linalg.norm(move, axis=1)
        return found, 0., float(data.get("history_move", found).max()), "mm"
    stress = data["mises"] if moment is None else _mises(at_moment(data, "stresses", moment))
    if field == "safety":
        limit = np.asarray(strength, float)
        limit = limit[np.minimum(data.get("solid", np.zeros(len(stress), int)), len(limit) - 1)]
        return np.minimum(limit / np.maximum(stress, limit * 1e-6), SAFETY_TOP), 0., SAFETY_TOP, ""
    return stress, 0., float(data["mises"].max()), "MPa"


class Legend(QtWidgets.QWidget):
    """Color scale at the lower left of the 3D view; lets clicks through."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FeatureFlow_Legend")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.resize(200, 270)
        self.content = None
        self.hide()

    def show_scale(self, field, low, high, unit, note):
        self.content = (field, low, high, unit, note)
        self.update()

    def place(self, canvas):
        at = canvas.mapTo(self.parentWidget(), QtCore.QPoint(0, 0))
        self.move(at.x() + 14, at.y() + 14)
        self.show()
        self.raise_()

    def paintEvent(self, _event):
        if self.content is None:
            return
        field, low, high, unit, note = self.content
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QtGui.QColor(24, 29, 36, 215))
        painter.drawRoundedRect(self.rect(), 10, 10)
        painter.setPen(QtGui.QColor(240, 243, 247))
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        title = tr(FIELDS[field]) + (f" ({unit})" if unit else "")
        painter.drawText(QtCore.QRect(14, 10, 176, 20), Qt.AlignLeft | Qt.AlignVCenter, title)
        font.setBold(False)
        painter.setFont(font)
        bar = QtCore.QRectF(14, 40, 18, 180)
        ramp = QtGui.QLinearGradient(bar.bottomLeft(), bar.topLeft())
        scale = colors(field, 21)
        for i, color in enumerate(scale):
            ramp.setColorAt(i / 20, QtGui.QColor(*color))
        painter.setPen(Qt.NoPen)
        painter.setBrush(ramp)
        painter.drawRoundedRect(bar, 4, 4)
        painter.setPen(QtGui.QColor(240, 243, 247))
        for i in range(6):
            y = bar.bottom() - i / 5 * bar.height()
            shown = simulation.text(low + (high - low) * i / 5, "").strip()
            if field == "safety" and i == 5:
                shown = "≥ " + shown
            painter.drawText(QtCore.QRectF(42, y - 10, 150, 20),
                             Qt.AlignLeft | Qt.AlignVCenter, shown)
        painter.setPen(QtGui.QColor(170, 179, 190))
        painter.drawText(QtCore.QRect(14, 236, 176, 20), Qt.AlignLeft | Qt.AlignVCenter, note)


class ResultView(QtCore.QObject):
    def __init__(self, window):
        super().__init__(window)
        self.legend = Legend(window)
        self.field, self.kind = "stress", "part"
        self.exaggerate = .5  # of the largest deformation shown, 0 to 1
        self.moment = None  # number of the time shown, or None for the highest values
        self.mode = 0  # number of the natural vibration shown
        self.changed = lambda: None  # called when the moment moves on by itself
        self._root = self._view = self._hidden = self._flow = None
        self._obj = self._target = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._beat)
        self._phase = 0.

    def shown(self):
        return self._root is not None

    def showing(self, obj):
        return self.shown() and self._obj == obj

    # --- building ---------------------------------------------------------------------
    def show(self, target, kind="part"):
        """Puts a result in the place of the part."""
        obj = simulation.result(target, kind)
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if obj is None or not hasattr(view, "getSceneGraph"):
            return False
        self.hide()
        self.kind, self.moment = kind, None
        self._target, self._obj, self._view = target, obj, view
        self._data = simulation.load(obj)
        self.mode = min(self.mode, max(len(obj.Frequencies) - 1, 0)) if hasattr(
            obj, "Frequencies") else 0
        if self.field not in fields(self._data):
            self.field = fields(self._data)[0]
        if "turns" in self._data or "paths" in self._data:
            self.moment = 0
        reach = obj.MaxMove or 1
        size = simulation.part(target).Shape.BoundBox.DiagonalLength
        self._largest = .12 * size / reach
        self._build()
        view.getSceneGraph().addChild(self._root)
        covered = [simulation.part(target), simulation.shape_mesh(target)]
        if "turns" in self._data:  # the arrows would stay behind the moving parts
            covered += [o for o, _kind in simulation.conditions(target)]
        self._hidden = {o: o.ViewObject.SwitchNode.whichChild.getValue()
                        for o in covered if o is not None}
        self._cover()
        self.recolor(self.field)
        self.deform(self.exaggerate)
        self.place()
        if self._flow:  # a flow that stands still says little
            self.play(True)
        return True

    def _cover(self):
        """Hides the part in the view only; the document does not change."""
        for obj in self._hidden:
            switch = obj.ViewObject.SwitchNode.whichChild
            if switch.getValue() != -1:
                self._hidden[obj] = switch.getValue()
                switch.setValue(-1)

    def _build(self):
        from pivy import coin
        import numpy as np

        self._root = root = coin.SoSeparator()
        root.ref()
        root.setName("FeatureFlow_Result")
        style = coin.SoPickStyle()  # the part's faces are behind it, so do not catch clicks
        style.style = coin.SoPickStyle.UNPICKABLE
        root.addChild(style)
        place = simulation.part(self._target).getGlobalPlacement().multiply(
            simulation.part(self._target).Placement.inverse())
        move = coin.SoTransform()
        move.translation.setValue(*place.Base)
        move.rotation.setValue(*place.Rotation.Q)
        root.addChild(move)
        if "paths" in self._data:
            self._flow = flowview.Scene(root, self._target, self._data, colors("flow"))
            return
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
        hints.creaseAngle = .6
        root.addChild(hints)
        look = coin.SoMaterial()
        look.diffuseColor.setValue(1, 1, 1)
        look.ambientColor.setValue(.5, .5, .5)
        look.specularColor.setValue(.12, .12, .12)
        root.addChild(look)
        self._texture = coin.SoTexture2()
        self._texture.model = coin.SoTexture2.MODULATE
        self._texture.wrapS = self._texture.wrapT = coin.SoTexture2.CLAMP
        root.addChild(self._texture)
        self._where = coin.SoTextureCoordinate2()
        root.addChild(self._where)
        self._points = coin.SoCoordinate3()
        root.addChild(self._points)
        mesh = coin.SoIndexedFaceSet()
        corners = self._data["triangles"]
        index = np.column_stack([corners, np.full(len(corners), -1)]).astype(np.int32).ravel()
        mesh.coordIndex.setValues(0, len(index), index.tolist())
        root.addChild(mesh)
        # The highest place, marked above everything else.
        mark = coin.SoAnnotation()
        self._mark_at = coin.SoTranslation()
        mark.addChild(self._mark_at)
        plain = coin.SoTexture2()
        mark.addChild(plain)
        light = coin.SoLightModel()
        light.model = coin.SoLightModel.BASE_COLOR
        mark.addChild(light)
        tone = coin.SoBaseColor()
        tone.rgb.setValue(0, 0, 0)
        origin = coin.SoCoordinate3()
        origin.point.setValue(0, 0, 0)
        dot = coin.SoMarkerSet()
        dot.markerIndex = coin.SoMarkerSet.CIRCLE_LINE_9_9
        for node in (tone, origin, dot):
            mark.addChild(node)
        root.addChild(mark)

    def times(self):
        """The moments of a result over time, else None."""
        if self._flow and "history_force" not in self._data:
            return None  # what flows through a part hardly changes
        return self._data.get("times") if self.shown() else None

    def data(self):
        return self._data if self.shown() else {}

    def show_moment(self, moment):
        if self.shown() and self.times() is not None:
            self.moment = moment
            if self._flow:
                return self._flow.go_to(moment or 0)
            self.recolor(self.field)
            self._set_points(self.scale())

    def show_mode(self, mode):
        self.mode = mode
        if self.shown():
            self.recolor(self.field)
            self._set_points(self.scale())

    def _move(self):
        """The movement of each point that is shown now."""
        import numpy as np

        if "shapes" in self._data:
            return self._data["shapes"][self.mode]
        if "turns" in self._data:
            return moved(self._data, self.moment)[0] - self._data["points"]
        if self.moment is not None and "moves" in self._data:
            return at_moment(self._data, "moves", self.moment)
        return self._data.get("move", np.zeros_like(self._data["points"]))

    def recolor(self, field):
        if self.shown() and field not in fields(self._data):
            return
        self.field = field
        if not self.shown():
            return
        if self._flow:
            self._flow.show(field)
            low, high, unit = self._flow.range(field)
            self._text = ""
            return self.legend.show_scale(field, low, high, unit, "")
        import numpy as np
        from pivy import coin

        found, low, high, unit = values(
            self._data, field, simulation.strengths(self._target, self._obj), self.moment, self.mode)
        at = np.clip((found - low) / ((high - low) or 1), 0, 1)
        # Texture pixels have their centers half a pixel inside.
        across = (at * 255 + .5) / 256
        both = np.column_stack([across, np.full(len(across), .5)])
        self._where.point.setValues(0, len(both), both.tolist())
        pixels = b"".join(bytes(c) for c in colors(field))
        self._texture.image.setValue(coin.SbVec2s(256, 1), 3, pixels)
        self._peak = int(found.argmin() if field == "safety" else found.argmax())
        self._move_mark()
        self._note()
        self.legend.show_scale(field, low, high, unit, self._text)

    def _note(self):
        times = self.scale()
        if "shapes" in self._data or "move" not in self._data:
            self._text = ""
            return
        self._text = (tr("Shape not deformed") if times == 0
                      else tr("Deformation × {}").format(simulation.text(times, "").strip()))

    def scale(self):
        """How many times larger than real the deformation is shown."""
        if self.shown() and "turns" in self._data:
            return 1
        times = self.exaggerate * self._largest if self.shown() else 0
        if self.shown() and "shapes" in self._data:
            return times
        if times <= 0:
            return 0
        digits = 10 ** math.floor(math.log10(times))
        return max(1, round(times / digits) * digits) if times >= 1 else 1

    def deform(self, exaggerate):
        self.exaggerate = exaggerate
        if self.shown() and not self._flow:
            self._set_points(self.scale())
            self._note()
            if self.legend.content:
                self.legend.show_scale(*self.legend.content[:4], self._text)

    def _set_points(self, times):
        self._now = self._data["points"] + self._move() * times
        self._points.point.setValues(0, len(self._now), self._now.tolist())
        self._move_mark()

    def _move_mark(self):
        if hasattr(self, "_now") and len(self._now) > getattr(self, "_peak", 0):
            self._mark_at.translation.setValue(*map(float, self._now[self._peak]))

    # --- movement ---------------------------------------------------------------------
    def playing(self):
        return self._timer.isActive()

    def play(self, on):
        if on and self.shown():
            if not self.exaggerate:
                self.exaggerate = .5
            self._phase = 0.
            times = self.times()
            if times is not None and self.moment is not None and self.moment < len(times) - 1:
                self._phase = self.moment / (len(times) - 1)
            self._timer.start()
        else:
            self._timer.stop()
            self.deform(self.exaggerate)

    def _beat(self):
        if not self._alive():
            return self.hide()
        if self._flow:
            self.moment = self._flow.move(.04 / 8)
            return self.changed()
        times = self.times()
        if times is not None:
            # A movement runs in real time if that can be watched well.
            length = min(max(float(times[-1]), 1.5), 20) if "turns" in self._data else 6
            self._phase = (self._phase + .04 / length) % 1.05  # rests a little at the end
            self.show_moment(int(min(self._phase, 1) * (len(times) - 1)))
            return self.changed()
        self._phase = (self._phase + .04 / 2.4) % 1
        if "shapes" in self._data:
            return self._set_points(self.scale() * math.sin(2 * math.pi * self._phase))
        self._set_points(self.scale() * (1 - math.cos(2 * math.pi * self._phase)) / 2)

    # --- end --------------------------------------------------------------------------
    def _alive(self):
        """Whether the view and the objects still exist."""
        try:
            self._view.getSceneGraph()
            return self._obj.Name and self._target.Name and self._obj in self._target.Group
        except Exception:
            return False

    def place(self):
        """Keeps the legend in its corner; removes everything when the view is gone."""
        if not self.shown():
            return self.legend.hide()
        if not self._alive():
            return self.hide()
        self._cover()
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if view != self._view or not hasattr(view, "graphicsView"):
            return self.legend.hide()
        self.legend.place(view.graphicsView())

    def hide(self):
        self._timer.stop()
        self.legend.hide()
        if self._root is None:
            return
        root, self._root, self._flow = self._root, None, None
        try:
            self._view.getSceneGraph().removeChild(root)
        except Exception:  # the view is closed
            pass
        root.unref()
        for obj, child in (self._hidden or {}).items():
            try:
                obj.ViewObject.SwitchNode.whichChild.setValue(child if obj.Visibility else -1)
            except Exception:  # deleted meanwhile
                pass
        self._hidden = None
        self.__dict__.pop("_now", None)
