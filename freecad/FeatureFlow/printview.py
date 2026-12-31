# SPDX-License-Identifier: LGPL-2.1-or-later
"""Shows the spots of a print check on the part, the bed below it, and flies to each spot.

Nothing of this is stored in the document: it is only added to the 3D view.
"""
import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import printing

Qt = QtCore.Qt
V = App.Vector
BAD, WARN, FINE = (.90, .20, .16), (.98, .62, .10), (.35, .68, .45)
BED = (.30, .55, .90)
FLIGHT = 14  # pictures of a flight


class Callout(QtWidgets.QWidget):
    """A small sign at the spot on show, with a line to it; lets clicks through."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FeatureFlow_PrintSign")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.text, self.color, self.spot = "", QtGui.QColor(), QtCore.QPointF()
        self.hide()

    def put(self, text, color, canvas, x, y):
        """x, y: the spot, from the upper left of the canvas."""
        self.text, self.color = text, QtGui.QColor.fromRgbF(*color)
        wide = self.fontMetrics().horizontalAdvance(text) + 26
        size = QtCore.QSize(wide + 44, 74)
        right = x + size.width() < canvas.width()
        above = y > size.height()
        left = x if right else x - size.width()
        top = y - size.height() if above else y
        at = canvas.mapTo(self.parentWidget(), QtCore.QPoint(int(left), int(top)))
        self.spot = QtCore.QPointF(6 if right else size.width() - 6,
                                   size.height() - 6 if above else 6)
        self._box = QtCore.QRectF(40 if right else 4, 4 if above else size.height() - 32, wide, 28)
        self.setGeometry(QtCore.QRect(at + QtCore.QPoint(-6 if right else 6, 6 if above else -6),
                                      size))
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        end = QtCore.QPointF(self._box.left() + 14 if self.spot.x() < self._box.left()
                             else self._box.right() - 14, self._box.center().y())
        painter.setPen(QtGui.QPen(QtGui.QColor(24, 29, 36), 3))
        painter.drawLine(self.spot, end)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QtGui.QColor(24, 29, 36, 235))
        painter.drawRoundedRect(self._box, 8, 8)
        painter.setBrush(self.color)
        painter.drawRoundedRect(QtCore.QRectF(self._box.left(), self._box.top(), 6, 28), 3, 3)
        painter.setPen(QtGui.QPen(QtGui.QColor(24, 29, 36), 1.5))
        painter.drawEllipse(self.spot, 4.5, 4.5)
        painter.setPen(QtGui.QColor(240, 243, 247))
        painter.drawText(self._box.adjusted(14, 0, -6, 0), Qt.AlignLeft | Qt.AlignVCenter,
                         self.text)


class PrintView(QtCore.QObject):
    def __init__(self, window):
        super().__init__(window)
        self.sign = Callout(window)
        self.report, self.current = None, None
        self._root = self._view = self._spots = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._follow)
        self._flight = QtCore.QTimer(self)
        self._flight.setInterval(18)
        self._flight.timeout.connect(self._fly)

    def shown(self):
        return self._root is not None

    # --- building ---------------------------------------------------------------------
    def show(self, report):
        """Colors the spots of a report; the part itself stays as it is."""
        self.hide()
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if not hasattr(view, "getSceneGraph"):
            return
        from pivy import coin

        self.report, self._view = report, view
        self._root = root = coin.SoSeparator()
        root.ref()
        root.setName("FeatureFlow_PrintCheck")
        style = coin.SoPickStyle()  # the part below can still be clicked
        style.style = coin.SoPickStyle.UNPICKABLE
        root.addChild(style)
        light = coin.SoLightModel()
        light.model = coin.SoLightModel.BASE_COLOR
        root.addChild(light)
        self._bed(root)
        self._spots = coin.SoSeparator()
        root.addChild(self._spots)
        self._paint()
        view.getSceneGraph().addChild(root)
        self._timer.start()

    @staticmethod
    def _add(parent, points, sizes, color, clear, lines=False):
        from pivy import coin

        group = coin.SoSeparator()
        tone = coin.SoMaterial()
        tone.diffuseColor.setValue(*color)
        tone.transparency.setValue(clear)
        group.addChild(tone)
        place = coin.SoCoordinate3()
        place.point.setValues(0, len(points), points)
        group.addChild(place)
        shape = coin.SoLineSet() if lines else coin.SoFaceSet()
        shape.numVertices.setValues(0, len(sizes), sizes)
        group.addChild(shape)
        parent.addChild(group)
        return group

    def _bed(self, root):
        """The plate of the printer, with lines each 10 mm (100 mm for large parts)."""
        import numpy as np
        from pivy import coin

        model, turn = self.report.model, self.report.turn
        flat = model.corners.reshape(-1, 3) @ turn.T
        low, high = flat.min(axis=0), flat.max(axis=0)
        step = 10. if (high - low).max() < 400 else 100.
        middle = (low + high)[:2] / 2
        half = math.ceil(((high - low)[:2].max() * .5 + .12 * model.size) / step) * step
        z = low[2] - 1e-3 * model.size

        def at(x, y):
            return tuple(float(n) for n in np.array([middle[0] + x, middle[1] + y, z]) @ turn)

        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE  # seen from below, too
        root.addChild(hints)
        self._add(root, [at(-half, -half), at(half, -half), at(half, half), at(-half, half)],
                  [4], BED, .86)
        marks, count = [], int(round(2 * half / step))
        for i in range(count + 1):
            x = i * step - half
            marks += [at(x, -half), at(x, half), at(-half, x), at(half, x)]
        self._add(root, marks, [2] * (len(marks) // 2), BED, .55, lines=True)

    def _paint(self):
        from pivy import coin

        self._spots.removeAllChildren()
        offset = coin.SoPolygonOffset()  # in front of the part's own faces
        offset.factor, offset.units = -2, -2
        self._spots.addChild(offset)
        model = self.report.model
        for found in self.report.findings:
            if found is self.current:
                continue
            if self.report.piece.accepted(found) is not None:
                continue
            color = BAD if found.bad else WARN
            if self.current is not None:  # the others step back
                color = tuple(.55 * c + .3 for c in color)
            self._triangles(self._spots, model.corners[found.triangles], color, 0)
        if self.current is not None:
            corners = model.corners[self.current.triangles]
            color = BAD if self.current.bad else WARN
            self._triangles(self._spots, corners, color, 0)
            above = coin.SoAnnotation()  # shines through when something is in front of it
            self._triangles(above, corners, color, .72)
            self._spots.addChild(above)

    def _triangles(self, parent, corners, color, clear):
        self._add(parent, corners.reshape(-1, 3).tolist(), [3] * len(corners), color, clear)

    # --- one spot ---------------------------------------------------------------------
    def select(self, found, fly=True):
        """Marks one spot and flies to it; None shows all of them."""
        if not self.shown():
            return
        self.current = found
        self._paint()
        if found is None:
            self.sign.hide()
        elif fly:
            self._start(found)

    def _start(self, found):
        """Chooses from where the spot is seen best, with the bed below."""
        import numpy as np

        model, turn = self.report.model, self.report.turn
        corners = model.corners[found.triangles].reshape(-1, 3)
        spot, normal = found.center, found.normal
        now = np.array(tuple(self._view.getViewDirection()))
        start, best = (spot + 2e-3 * model.size * normal), None
        for tilt in (-60, -30, 12, 35, 60):
            for way in range(12):
                a, b = math.radians(tilt), math.radians(30 * way + 15)
                eye = np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b),
                                math.sin(a)]) @ turn
                facing = float(eye @ normal)
                score = min(facing, .55) - .15 * float(eye @ now) - .2 * abs(abs(tilt) - 30) / 60
                if facing < .1 or model.hit(start.tolist(),
                                            (start + 2 * model.size * eye).tolist()):
                    score -= 3
                if best is None or score > best[0]:
                    best = score, eye
        eye = best[1]
        extent = float(np.linalg.norm(np.ptp(corners, axis=0)))
        size = min(max(2.2 * extent, .3 * model.size, 6), 1.3 * model.size)
        up = turn[2] - (turn[2] @ eye) * eye
        up /= np.linalg.norm(up)
        right = np.cross(up, eye)
        matrix = App.Matrix(right[0], up[0], eye[0], 0, right[1], up[1], eye[1], 0,
                            right[2], up[2], eye[2], 0, 0, 0, 0, 1)
        self._fly_to(spot, App.Placement(matrix).Rotation, size)

    def _fly_to(self, spot, rotation, size):
        from pivy import coin

        camera = self._view.getCameraNode()
        self._size = size
        flat = isinstance(camera, coin.SoOrthographicCamera)
        far = 3 * self.report.model.size
        if not flat:
            far = size / 2 / math.tan(camera.heightAngle.getValue() / 2)
        back = rotation.multVec(V(0, 0, 1))
        began = App.Rotation(*camera.orientation.getValue().getValue())
        place = V(*camera.position.getValue().getValue())
        sight = began.multVec(V(0, 0, -1))
        self._way = {
            "camera": camera, "from": place + sight * camera.focalDistance.getValue(),
            "to": V(*map(float, spot)), "turn": began, "end": rotation, "back": back,
            "far0": camera.focalDistance.getValue(), "far": far,
            "high0": camera.height.getValue() if flat else 0, "high": size, "flat": flat, "i": 0}
        self._flight.start()

    def _fly(self):
        """One picture of the flight."""
        way = self._way
        way["i"] += 1
        share = way["i"] / FLIGHT
        share = share * share * (3 - 2 * share)
        try:
            camera = way["camera"]
            turn = way["turn"].slerp(way["end"], share)
            far = way["far0"] * (way["far"] / max(way["far0"], 1e-6)) ** share
            target = way["from"] + (way["to"] - way["from"]) * share
            camera.orientation.setValue(*turn.Q)
            camera.position.setValue(*(target + turn.multVec(V(0, 0, 1)) * far))
            camera.focalDistance.setValue(far)
            if way["flat"]:
                camera.height.setValue(way["high0"] * (
                    way["high"] / max(way["high0"], 1e-6)) ** share)
        except Exception:  # the view was closed
            way["i"] = FLIGHT
        if way["i"] >= FLIGHT:
            self._flight.stop()

    def flying(self):
        return self._flight.isActive()

    def _follow(self):
        """Keeps the sign at its spot while the view turns."""
        if not self._alive():
            return self.hide()
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if self.current is None or view != self._view:
            return self.sign.hide()
        canvas = view.graphicsView()
        x, y = view.getPointOnViewport(V(*map(float, self.current.center)))
        width, height = view.getSize()
        scale = canvas.width() / max(width, 1)
        x, y = x * scale, (height - y) * scale
        if not (0 <= x <= canvas.width() and 0 <= y <= canvas.height()):
            return self.sign.hide()
        self.sign.put(printing.title(self.current), BAD if self.current.bad else WARN,
                      canvas, x, y)

    # --- end --------------------------------------------------------------------------
    def _alive(self):
        try:
            self._view.getSceneGraph()
            return self.report.piece.alive()
        except Exception:
            return False

    def hide(self):
        self._timer.stop()
        self._flight.stop()
        self.sign.hide()
        self.current = None
        if self._root is None:
            return
        root, self._root, self._spots = self._root, None, None
        try:
            self._view.getSceneGraph().removeChild(root)
        except Exception:  # the view is closed
            pass
        root.unref()
