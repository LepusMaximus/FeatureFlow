# SPDX-License-Identifier: LGPL-2.1-or-later
"""A camera on the robot's flange: what it sees, the pictures of a program, and its settings.

The camera is kept at the robot. As seen by the camera, X points to the right of the picture,
Y down and Z away from it, as usual in image processing.
"""
import json
import math
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import robot
from .catalog import tr

CAMERA = "FeatureFlowCamera"
SIZES = ((640, 480), (1280, 960), (1920, 1080), (2448, 2048))
GROUND = (.80, .82, .84)
_SIDES = ((1, .6, .4), (-1, -.6, .4))  # weaker light on what stands upright


# --- the camera in the document ---------------------------------------------------------------

def data(owner):
    """{place: six numbers from the flange, angle, size, distance} or None without a camera."""
    text = getattr(owner, CAMERA, "")
    return json.loads(text) if text else None


def store(owner, found, title=None):
    def make():
        if CAMERA not in owner.PropertiesList:
            owner.addProperty("App::PropertyString", CAMERA, "FeatureFlow")
            owner.setEditorMode(CAMERA, 2)
        setattr(owner, CAMERA, json.dumps(found, sort_keys=True) if found else "")

    robot.undoable(owner, title or tr("Camera"), make)


def add(owner):
    """A camera beside the gripper that looks where the gripper points."""
    size = max(30., robot.chain(owner).reach * .07)
    grip = robot.data(owner)["tool"][2]
    store(owner, {"place": [round(size), 0., 0., 90., 0., 0.], "angle": 50., "size": [1280, 960],
                  "distance": float(round(grip + 100, -1))})


def pose(owner, shown=None):
    """Where the camera is in the document, with the axes in degrees and mm."""
    arm = robot.chain(owner)
    q = robot.inner(owner, robot.joints(owner) if shown is None else shown)
    flange = robot._from_matrix(arm.links(q)[-1]).multiply(
        robot._placement(robot.data(owner)["flange"]))
    return owner.getGlobalPlacement().multiply(flange).multiply(
        robot._placement(data(owner)["place"]))


def focal(found, width=None):
    """The focal length in pixels."""
    return (width or found["size"][0]) / 2 / math.tan(math.radians(found["angle"]) / 2)


def field(found):
    """(width, height, mm per pixel) of what is in the picture at the working distance."""
    per_pixel = found["distance"] / focal(found)
    return found["size"][0] * per_pixel, found["size"][1] * per_pixel, per_pixel


# --- pictures -------------------------------------------------------------------------------------

def parts_of(view):
    """The node with the parts alone, without the marks in the view. Newer versions of FreeCAD have
    it one level further down."""
    graph = view.getSceneGraph()
    first = [graph.getChild(i) for i in range(graph.getNumChildren())]
    second = (node.getChild(i) for node in first if hasattr(node, "getNumChildren")
              for i in range(node.getNumChildren()))
    return next((node for nodes in (first, second) for node in nodes
                 if node.getName().getString() == "ObjectGroup"), graph)


class _Drawer:
    """Draws the parts of a 3D view once more, as the camera sees them, outside the screen."""

    def __init__(self):
        from PySide6 import QtOpenGL
        from pivy import coin

        self._gl, self._coin, self._buffer = QtOpenGL, coin, None
        kind = QtGui.QSurfaceFormat()
        kind.setRenderableType(QtGui.QSurfaceFormat.OpenGL)
        kind.setVersion(2, 1)
        kind.setDepthBufferSize(24)
        self._context = QtGui.QOpenGLContext(QtCore.QCoreApplication.instance())
        self._context.setFormat(kind)
        if not self._context.create():
            raise RuntimeError("no OpenGL")
        self._surface = QtGui.QOffscreenSurface()
        self._surface.setFormat(self._context.format())
        self._surface.create()
        self._action = coin.SoGLRenderAction(coin.SbViewportRegion(100, 100))
        self._action.setCacheContext(coin.SoGLCacheContextElement.getUniqueCacheContext())
        self._action.setTransparencyType(coin.SoGLRenderAction.SORTED_OBJECT_BLEND)
        self._root = coin.SoSeparator()
        self._root.ref()
        self._camera, self._lamp = coin.SoPerspectiveCamera(), coin.SoDirectionalLight()
        self._camera.viewportMapping = coin.SoCamera.LEAVE_ALONE
        self._camera.nearDistance, self._camera.farDistance = 2., 20000.
        self._parts = coin.SoSeparator()
        self._lamp.intensity = .7
        self._sides = [coin.SoDirectionalLight() for _way in _SIDES]
        for lamp in self._sides:
            lamp.intensity = .35
        for node in (self._camera, self._lamp, *self._sides, self._parts):
            self._root.addChild(node)

    def draw(self, view, place, found, width, height):
        coin = self._coin
        group = parts_of(view)
        if self._parts.getNumChildren() != 1 or self._parts.getChild(0) != group:
            self._parts.removeAllChildren()
            self._parts.addChild(group)
        turn = place.Rotation.multiply(App.Rotation(App.Vector(1, 0, 0), 180))
        self._camera.position.setValue(*place.Base)
        self._camera.orientation.setValue(*turn.Q)
        self._camera.aspectRatio = width / height
        self._camera.heightAngle = 2 * math.atan(height / 2 / focal(found, width))
        self._lamp.direction.setValue(*place.Rotation.multVec(App.Vector(.25, .35, 1)))
        for lamp, way in zip(self._sides, _SIDES):
            lamp.direction.setValue(*place.Rotation.multVec(App.Vector(*way)))
        if not self._context.makeCurrent(self._surface):
            return None
        try:
            if self._buffer is None or self._buffer.size() != QtCore.QSize(width, height):
                kind = self._gl.QOpenGLFramebufferObjectFormat()
                kind.setAttachment(self._gl.QOpenGLFramebufferObject.Depth)
                kind.setSamples(4)
                self._buffer = self._gl.QOpenGLFramebufferObject(QtCore.QSize(width, height), kind)
            if not self._buffer.isValid() or not self._buffer.bind():
                return None
            run = self._context.functions()
            run.glViewport(0, 0, width, height)
            run.glClearColor(*GROUND, 1.)
            run.glClear(0x4100)  # color and depth
            run.glEnable(0x0B71)  # look at the depth
            self._action.setViewportRegion(coin.SbViewportRegion(width, height))
            self._action.apply(self._root)
            run.glFinish()
            image = self._buffer.toImage().convertToFormat(QtGui.QImage.Format_RGB32)
            self._buffer.release()
            return image
        finally:
            self._context.doneCurrent()

    def forget(self):
        """Lets go of a document's parts."""
        self._parts.removeAllChildren()


_drawer = None


def picture(owner, width=None, shown=None):
    """What the camera sees as QImage, or None where nothing can be drawn."""
    found = data(owner)
    return look(owner.Document, pose(owner, shown), found, width) if found else None


def look(doc, place, found, width=None):
    """What a camera at a place in the document sees. found: its size and angle."""
    global _drawer
    document = Gui.getDocument(doc.Name)
    view = document.ActiveView if document else None
    if not hasattr(view, "getSceneGraph"):
        return None
    if _drawer is None:
        try:
            _drawer = _Drawer()
        except Exception as error:
            App.Console.PrintWarning(f"FeatureFlow: no camera pictures ({error})\n")
            _drawer = False
    if not _drawer:
        return None
    full, high = found["size"]
    width = min(width or full, full)
    return _drawer.draw(view, place, found, width, max(1, round(high * width / full)))


def forget():
    if _drawer:
        _drawer.forget()


def facts(owner, name, time=None):
    """What image processing needs to know about a picture."""
    found = data(owner)
    wide, high = found["size"]
    f = focal(found)
    out = {"file": name, "size": [wide, high],
           "matrix": [[f, 0., wide / 2], [0., f, high / 2], [0., 0., 1.]],
           "camera": robot._matrix(pose(owner)).round(6).tolist(),
           "robot": robot._matrix(owner.getGlobalPlacement()).round(6).tolist(),
           "axes": [round(q, 6) for q in robot.joints(owner)]}
    if time is not None:
        out["time"] = round(float(time), 3)
    return out


def moments(owner, plan):
    """The moments of the plan at which it takes a photo."""
    import numpy as np

    out = []
    for number, step in enumerate(robot.steps(owner)):
        if step["kind"] == "photo" and number < plan["done"]:
            out.append(int(np.searchsorted(plan["times"], plan["spans"][number][0] - 1e-9)))
    return out


def save(owner, path, time=None):
    """Writes one picture in full size. Returns its facts, or None if that did not work."""
    image = picture(owner)
    if image is None or not image.save(path):
        return None
    return facts(owner, os.path.basename(path), time)


def write_facts(folder, found):
    with open(os.path.join(folder, "photos.json"), "w", encoding="utf-8") as file:
        json.dump({"unit": "mm", "photos": found}, file, indent=1)
