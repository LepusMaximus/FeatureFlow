# SPDX-License-Identifier: LGPL-2.1-or-later
"""Workpieces and carriers of a running cell: copies in the 3D view, none in the document."""
import FreeCADGui as Gui

from . import robot, robotclash


def _group(view):
    """What the cameras see: the parts, without the marks in the view."""
    graph = view.getSceneGraph()
    return next((graph.getChild(i) for i in range(graph.getNumChildren())
                 if graph.getChild(i).getName().getString() == "ObjectGroup"), graph)


def _colors(obj, count):
    view = obj.ViewObject
    for target in (view, getattr(getattr(obj, "Tip", None), "ViewObject", None)):
        found = list(getattr(target, "DiffuseColor", None) or ())
        if len(found) == count:
            return [tuple(c)[:3] for c in found]
    one = tuple(getattr(view, "ShapeColor", (.8, .8, .8)))[:3]
    return [one] * count


def _node(obj):
    """The object's surface as a node, in the numbers of the bare shape."""
    from pivy import coin

    from . import cellplan

    bare, place = robotclash._bare(cellplan.world(obj))
    points, corners, tones = [], [], []
    for number, face in enumerate(bare.Faces):
        own, triangles = face.tessellate(.1)
        begin = len(points)
        points += [tuple(p) for p in own]
        for a, b, c in triangles:
            corners += [begin + a, begin + b, begin + c, -1]
            tones.append(number)
    root, hints = coin.SoSeparator(), coin.SoShapeHints()
    hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
    hints.creaseAngle = .5
    paint, binding = coin.SoMaterial(), coin.SoMaterialBinding()
    colors = _colors(obj, len(bare.Faces))
    paint.diffuseColor.setValues(0, len(colors), colors)
    binding.value = coin.SoMaterialBinding.PER_FACE_INDEXED
    spots, faces = coin.SoCoordinate3(), coin.SoIndexedFaceSet()
    spots.point.setValues(0, len(points), points)
    faces.coordIndex.setValues(0, len(corners), corners)
    faces.materialIndex.setValues(0, len(tones), tones)
    for node in (hints, paint, binding, spots, faces):
        root.addChild(node)
    return root, place


class Copies:
    def __init__(self, things):
        """things: {name: (object, 4 x 4 frame in the document that a pose is the new place of)}"""
        import numpy as np

        self._things, self._nodes, self._inv = things, {}, {
            key: np.linalg.inv(frame) for key, (_obj, frame) in things.items()}
        self._root = self._where = None
        self._moves = {}

    def show(self, doc, places):
        """places: {name: {number: pose}}"""
        from pivy import coin

        document = Gui.getDocument(doc.Name)
        view = document.ActiveView if document else None
        if not hasattr(view, "getSceneGraph"):
            return
        group = _group(view)
        if self._root is None or group != self._where:
            self.hide()
            self._root, self._where = coin.SoSeparator(), group
            self._root.ref()
            still = coin.SoPickStyle()
            still.style = coin.SoPickStyle.UNPICKABLE
            self._root.addChild(still)
            group.addChild(self._root)
        for key, (obj, _frame) in self._things.items():
            if key not in self._nodes:
                node, place = _node(obj)
                node.ref()
                self._nodes[key] = node, robot._matrix(place)
            node, place = self._nodes[key]
            wanted, moves = list(places[key].values()), self._moves.setdefault(key, [])
            while len(moves) < len(wanted):
                switch, move = coin.SoSwitch(), coin.SoMatrixTransform()
                one = coin.SoSeparator()
                one.addChild(move)
                one.addChild(node)
                switch.addChild(one)
                self._root.addChild(switch)
                moves.append((switch, move))
            for (switch, move), pose in zip(moves, wanted):
                # Coin's matrices are the other way round.
                full = pose @ self._inv[key] @ place
                move.matrix.setValue(coin.SbMatrix(*(float(x) for x in full.T.ravel())))
                switch.whichChild = 0
            for switch, _move in moves[len(wanted):]:
                switch.whichChild = -1

    def hide(self):
        root, self._root, self._moves = self._root, None, {}
        if root is not None:
            try:
                self._where.removeChild(root)
            except Exception:  # the view is closed
                pass
            root.unref()
        self._where = None
