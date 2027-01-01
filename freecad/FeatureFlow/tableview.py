# SPDX-License-Identifier: LGPL-2.1-or-later
"""Indexing tables in the 3D view: what of them moves during a run, and numbers at their stops.
Nothing of it gets into the document."""
import math

import FreeCADGui as Gui

from . import cellparts, cellplan, celltable, robotcamera


def _node(bodies):
    """Shapes with their colors as one node."""
    from pivy import coin

    root, hints = coin.SoSeparator(), coin.SoShapeHints()
    hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
    hints.creaseAngle = .5
    root.addChild(hints)
    for shape, color in bodies:
        points, triangles = shape.tessellate(.2)
        one, paint = coin.SoSeparator(), coin.SoMaterial()
        paint.diffuseColor.setValue(*color)
        spots, faces = coin.SoCoordinate3(), coin.SoIndexedFaceSet()
        spots.point.setValues(0, len(points), [tuple(p) for p in points])
        corners = [k for t in triangles for k in (*t, -1)]
        faces.coordIndex.setValues(0, len(corners), corners)
        for node in (paint, spots, faces):
            one.addChild(node)
        root.addChild(one)
    return root


class Movers:
    """Tables that are hidden in the document while this shows them at work."""

    def __init__(self, objects):
        self._objects = {o.Name: o for o in objects}
        self._root = self._where = None
        self._moves = {}

    def _build(self, group):
        from pivy import coin

        self._root, self._where, self._moves = coin.SoSeparator(), group, {}
        self._root.ref()
        still = coin.SoPickStyle()
        still.style = coin.SoPickStyle.UNPICKABLE
        self._root.addChild(still)
        for name, obj in self._objects.items():
            self._moves[name] = []
            for node in self._nodes(obj):
                one, move = coin.SoSeparator(), coin.SoMatrixTransform()
                one.addChild(move)
                one.addChild(node)
                self._root.addChild(one)
                self._moves[name].append(move)
        group.addChild(self._root)

    @staticmethod
    def _nodes(obj):
        """What moves by itself, in the order of its poses."""
        s = cellparts.sizes(obj)
        stands, turns, nest = celltable.bodies(s)
        place = _node(nest)
        return [_node(stands), _node(turns)] + [place] * round(s["stops"])

    def show(self, doc, places):
        """places: {name: poses of its parts}"""
        from pivy import coin

        document = Gui.getDocument(doc.Name)
        view = document.ActiveView if document else None
        if not self._objects or not hasattr(view, "getSceneGraph"):
            return
        group = robotcamera.parts_of(view)
        if self._root is None or group != self._where:
            self.hide()
            self._build(group)
        for name, poses in places.items():
            for move, pose in zip(self._moves[name], poses):
                move.matrix.setValue(coin.SbMatrix(*(float(x) for x in pose.T.ravel())))

    def hide(self):
        root, self._root = self._root, None
        if root is not None:
            try:
                self._where.removeChild(root)
            except Exception:  # the view is closed
                pass
            root.unref()
        self._where, self._moves = None, {}


class Signs:
    """Numbers at the stops of the tables. Cameras do not see them."""

    def __init__(self):
        self._root = self._view = self._key = None

    def show(self, doc):
        from pivy import coin

        document = Gui.getDocument(doc.Name)
        view = document.ActiveView if document else None
        if not hasattr(view, "getSceneGraph"):
            return self.hide()
        tables = cellplan.standard(doc, "table")
        key = [(t.Name, getattr(t, cellparts.PART), str(t.getGlobalPlacement())) for t in tables]
        if view != self._view or key != self._key:
            self.hide()
            self._view, self._key = view, key
            self._root = coin.SoSeparator()
            self._root.ref()
            still, flat = coin.SoPickStyle(), coin.SoLightModel()
            still.style, flat.model = coin.SoPickStyle.UNPICKABLE, coin.SoLightModel.BASE_COLOR
            for node in (still, flat):
                self._root.addChild(node)
            for table in tables:
                self._numbers(table)
            view.getSceneGraph().addChild(self._root)
        return None

    def _numbers(self, table):
        from pivy import coin

        s, place = cellparts.sizes(table), table.getGlobalPlacement()
        for stop in range(1, round(s["stops"]) + 1):
            a = math.radians(celltable.stop_angle(s, stop))
            r = s["diameter"] / 2 + 22
            at = place.multVec(celltable.V(r * math.cos(a), r * math.sin(a), s["height"]))
            one, move, tone = coin.SoSeparator(), coin.SoTranslation(), coin.SoBaseColor()
            move.translation.setValue(*at)
            tone.rgb.setValue(.98, .78, .20)
            font, text = coin.SoFont(), coin.SoText2()
            font.name, font.size = "sans:bold", 20
            text.string, text.justification = str(stop), coin.SoText2.CENTER
            for node in (move, tone, font, text):
                one.addChild(node)
            self._root.addChild(one)

    def hide(self):
        root, self._root = self._root, None
        if root is not None:
            try:
                self._view.getSceneGraph().removeChild(root)
            except Exception:  # the view is closed
                pass
            root.unref()
        self._view = self._key = None
