# SPDX-License-Identifier: LGPL-2.1-or-later
"""The image processing of a cell as building blocks: what there is, and the window to put them
together, to set them up, and to see in the picture what each of them does."""
import copy
import math

from PySide import QtCore, QtGui, QtWidgets

from . import cellhand, cellplan, robot, robotcamera
from .catalog import N, tr
from .simpanel import RED, _button, _quiet, _tool
from .simulation import fixed
from .solver import sequence, vision
from .solver.line import HAND

Qt = QtCore.Qt
GREEN = "#35d07f"
TONES = ("#2f7fe0", "#f2b81f", "#9e73f2", "#35d07f", "#f0605a", "#35c4d0", "#e07f2f", "#d05ab4")
# kind: (title, what it does, settings). A setting: (name, title, unit, usual, lowest, highest),
# with a yes or no instead of a number, or a list of (value, title) instead of the limits.
BLOCKS = {
    "crop": (N("Part of the Picture"), N(
        "Only this part of the picture counts from here on. Good when something else is at the "
        "edge."), [
            ("left", N("Cut off on the left"), "%", 5., 0., 90.),
            ("right", N("Cut off on the right"), "%", 5., 0., 90.),
            ("top", N("Cut off at the top"), "%", 5., 0., 90.),
            ("bottom", N("Cut off at the bottom"), "%", 5., 0., 90.)]),
    "smooth": (N("Smooth"), N(
        "Each pixel becomes the mean of its neighbors. That removes noise and small scratches, but "
        "makes edges softer."), [("radius", N("Radius"), "px", 2, 1, 30)]),
    "stretch": (N("More Contrast"), N(
        "The darkest becomes black and the brightest white. Helps when the part and the belt look "
        "almost the same."), [
            ("dark", N("Becomes black"), "%", 1., 0., 45.),
            ("bright", N("Becomes white"), "%", 1., 0., 45.)]),
    "even": (N("Find Even Surfaces"), N(
        "Neighboring places that are about equally bright become one surface. It begins in the "
        "middle of the picture, then always goes on with the brightest that is left."), [
            ("like", N("Brightness may differ by"), "", 14., 2., 80.)]),
    "part": (N("Separate Bright and Dark"), N(
        "Everything brighter, or darker, than a limit becomes a surface. Simple and good when the "
        "part stands out clearly from the belt."), [
            ("auto", N("Find the limit automatically"), "", True),
            ("level", N("Limit, 0 is black and 255 white"), "", 128., 0., 255.),
            ("bright", N("The bright side is the part"), "", True)]),
    "holes": (N("Fill Holes"), N(
        "Holes in a surface count as part of it. Without this, bores pull its middle aside."), []),
    "clean": (N("Remove Small Spots"), N(
        "Surfaces that are too small are dropped, and if you like those that touch the edge of the "
        "picture."), [
            ("least", N("Smallest surface"), "px²", 20000, 100, 3000000),
            ("edge", N("Also what touches the edge"), "", True)]),
    "choose": (N("Choose the Surface"), N(
        "Of all surfaces, one is the part. The safest way is by its size, which is known from the "
        "model."), [
            ("rule", N("Take the one"), "", "size", [
                ("size", N("that is as large as the part")), ("large", N("that is the largest")),
                ("middle", N("nearest to the middle"))]),
            ("tolerance", N("Size may differ by"), "%", 12., 1., 50.)]),
    "edges": (N("Feel the Edges"), N(
        "Short lines run across each of the four sides. On each of them, the edge is where the "
        "brightness is halfway between inside and outside. That is finer than one pixel."), [
            ("count", N("Lines on each side"), "", 90, 10, 400),
            ("reach", N("Look this far to both sides"), "px", 7., 3., 40.),
            ("contrast", N("An edge needs a difference of"), "", 12., 2., 120.)]),
    "lines": (N("Straight Lines and Corners"), N(
        "A straight line goes through the points of each side. Points that are off, such as at a "
        "notch or some dirt, are left out. The four corners are where the lines cross."), [
            ("strict", N("Leave out beyond"), N("× usual"), 2.5, 1., 10.)]),
    "middle": (N("Quick Position"), N(
        "Takes middle and direction straight from the surface, without feeling the edges. Fast, "
        "but only to about one pixel. It replaces the two steps for edges and lines."), []),
    "measure": (N("Pixels to Millimeters"), N(
        "From the place of the camera and the height of the part, each pixel gets its place in the "
        "model. The result is X, Y and the angle for the robot. If the size does not fit, it is "
        "not the part."), [("tolerance", N("Size may differ by"), "mm", 2., .1, 50.)]),
    "on": (N("Find What Lies on It"), N(
        "The belt, or what the part lies on, is evenly bright. Whatever interrupts it becomes a "
        "surface, also something round that is bright in the middle and dark at the edge."), [
            ("like", N("Brightness may differ by"), "", 10., 2., 80.)]),
    "match": (N("Lay the Form over It"), N(
        "The outline of the part is known from the model, as the camera sees it. It is laid over "
        "each surface and turned all the way round. Where it fits best, the part is."), [
            ("tolerance", N("Size may differ by"), "%", 15., 1., 60.)]),
    "fit": (N("Fit the Outline"), N(
        "Short lines run across the outline and find the edge in the picture, finer than one pixel. "
        "The outline is moved and turned until it lies on them. Openings count, too, and tell "
        "which way the part points. The result is X, Y and the angle for the robot."), [
            ("count", N("Lines along the outline"), "", 500, 60, 2000),
            ("reach", N("Look this far to both sides"), "px", 6., 3., 40.),
            ("contrast", N("An edge needs a difference of"), "", 12., 2., 120.),
            ("least", N("So much of the outline must fit"), "%", 60., 20., 100.)]),
}
GROUPS = [(N("Improve the picture"), ("crop", "smooth", "stretch")),
          (N("Find the part"), ("even", "on", "part", "holes", "clean", "choose",
                               "match")),
          (N("Measure"), ("fit", "edges", "lines", "middle", "measure"))]
NEEDS = {"bodies": "even", "body": "choose", "points": "edges", "corners": "lines",
         "poses": "match"}


def block(kind):
    return dict({key: value for key, _t, _u, value, *_rest in BLOCKS[kind][2]}, kind=kind)


def usual(any_form=False):
    """The steps that a new camera has: for rectangles by their four sides, else by the outline."""
    return [block(k) for k in (("on", "match", "fit") if any_form else (
        "even", "holes", "choose", "edges", "lines", "measure"))]


def gray(image, noise=0., random=None):
    """The brightness of each pixel, from 0 to 255."""
    import numpy as np

    image = image.convertToFormat(QtGui.QImage.Format_Grayscale8)
    out = np.frombuffer(image.constBits(), np.uint8).reshape(
        image.height(), image.bytesPerLine())[:, :image.width()].astype(np.float32)
    if noise and random is not None:
        out = np.clip(np.round(out + random.normal(0, noise, out.shape)), 0, 255)
    return out


def known(picture, camera, height, size, form=None):
    """What the steps begin with. Only the picture, where the camera is, how high the surface lies
    and the form of the part are known."""
    import numpy as np

    # pixels per mm at the surface: it comes nearer to the camera as a stack grows
    scale = robotcamera.focal(camera) / max(camera["eye"].Base.z - height, 1.)
    return {"gray": picture, "scale": scale, "size": [scale * x for x in size[:2]],
            "part": size, "place": lambda pixels: cellplan.on_plane(camera, pixels, height),
            "form": _from_near(form, camera["eye"].Base.z - height), "base": height - size[2], "eye": np.array(tuple(camera["eye"].Base)),
            "project": lambda places: cellplan.in_picture(camera, places[:, :2], places[:, 2])}


def _from_near(form, far):
    """From near, the outline of a part is clearly smaller than its upper side: a flange below a hub
    is further away. Its size in the picture is that of its rim. far: from the lens to the top."""
    import numpy as np

    if form is None:
        return None
    cover = form.cover
    inner = cover.copy()
    for axis in (0, 1):
        for way in (1, -1):
            inner &= np.roll(cover, way, axis)
    inner[[0, -1]] = inner[:, [0, -1]] = False
    rim = form.top[cover & ~inner]
    share = math.sqrt(float(np.mean((far / (far + form.high[2] - rim)) ** 2)))
    if share < .97:
        form = copy.copy(form)
        form.area *= share ** 2
    return form


def work(start, steps):
    """Like vision.work, and there must be a result at the end."""
    out = vision.work(start, steps)
    if not out:
        return [(start, {}, vision.Lost("empty", ()))]
    now, new, lost = out[-1]
    if lost is None and "found" not in now:
        out[-1] = now, new, vision.Lost("unfinished", ())
    return out


def why(lost):
    """In plain words why a step finds nothing, and what can help."""
    reason, numbers = lost.args
    if reason.startswith("needs_"):
        need = BLOCKS[NEEDS[reason[6:]]][0]
        return tr("Before this step, another one is missing, such as “{}”.").format(tr(need))
    text = {
        "area": tr("Too little is left of the picture."),
        "gray": tr("The whole picture is equally bright."),
        "nothing": tr("No surface is left. Change the limits of this step or of the ones before."),
        "whole": tr("No surface lies completely in the picture. Is the part as bright as what it "
                    "lies on? Then another color, or the step “More Contrast”, helps."),
        "size": tr("No surface is as large as the part. The nearest is {} × {} mm."),
        "edge": tr("At one side, the edge is too weak: the brightness differs by only {}. Lower the "
                   "difference it needs, or give the part another color."),
        "measure": tr("{} × {} mm were measured, but the part has {} × {} mm."),
        "lies": tr("Nothing lies on an even surface. Is the part as bright as what it lies on? Then "
                   "another color, or the step “More Contrast”, helps."),
        "form": tr("No surface is as large as the part. The nearest has {} % of its area."),
        "weak": tr("Too few edges were found along the outline. Lower the difference an edge needs, or "
                   "give the part another color."),
        "fit": tr("Only {} % of the outline fits what is in the picture."),
        "same": tr("From above, the part looks the same after a turn. The camera cannot tell which way "
                   "it points."),
        "odd": tr("With these points, no place can be found."),
        "empty": tr("There are no steps yet. Add some with “+”."),
        "unfinished": tr("The steps do not lead to a place yet. “Pixels to Millimeters” must be the "
                         "last one.")}[reason]
    return text.format(*(fixed(x, 1) for x in numbers))


def told(kind, now, new):
    """In plain words what a step has found."""
    import numpy as np

    if kind == "crop":
        a, b, c, d = new["area"]
        return tr("{} × {} pixels are left.").format(round(c - a), round(d - b))
    if kind == "smooth":
        return tr("The picture is smoother now.")
    if kind == "stretch":
        return tr("The brightness went from {} to {}, now from 0 to 255.").format(
            *(round(float(x)) for x in new["levels"]))
    if kind == "even":
        return tr("{} surfaces found, each in its own color.").format(new["count"])
    if kind == "part":
        return tr("Limit at {}: {} surfaces.").format(round(float(new["level"])), new["count"])
    if kind == "holes":
        return tr("{} pixels filled.").format(new["more"]) if new["more"] else tr(
            "There were no holes.")
    if kind == "clean":
        return tr("{} surfaces dropped, {} left.").format(new["gone"], new["count"])
    if kind == "choose":
        _middle, _a, _b, long, wide = vision.extent(new["body"])
        return tr("This is the part: about {} × {} mm.").format(
            round(long / now["scale"]), round(wide / now["scale"]))
    if kind == "edges":
        return tr("{} points on the edges. The brightness changes there by {}.").format(
            sum(map(len, new["points"])), round(float(np.min(new["contrast"]))))
    if kind == "lines":
        out = sum(int((~k).sum()) for k in new["kept"])
        return tr("Four lines and four corners. {} points were off and left out.").format(out)
    if kind == "on":
        return tr("{} surfaces found, each in its own color.").format(new["count"])
    if kind == "match":
        return tr("The form covers {} % of the surface. {} ways to lie are left to look at.").format(
            round(100 * new["fits"]), len(new["poses"]))
    if kind == "fit":
        x, y, angle = new["found"]
        return tr("X {} mm, Y {} mm, turned by {}°. {} % of the outline fits.").format(
            fixed(x, 2), fixed(y, 2), fixed(math.degrees(angle), 2), round(100 * new["fits"]))
    if kind == "middle":
        return tr("Middle and direction from the surface.")
    x, y, angle = new["found"]
    return tr("X {} mm, Y {} mm, turned by {}°. Measured size: {} × {} mm.").format(
        fixed(x, 2), fixed(y, 2), fixed(math.degrees(angle), 2), *(fixed(v, 2) for v in new["sizes"]))


# --- the picture with what was found --------------------------------------------------------------------

def _cross(now, found):
    """Four corners around a place in the picture, for the cross that shows it."""
    import numpy as np

    c, s = math.cos(found[2]), math.sin(found[2])
    a, b = now["part"][0] / 2, now["part"][1] / 2
    return now["project"](np.array([
        [found[0] + c * u - s * v, found[1] + s * u + c * v, now["base"] + now["part"][2]]
        for u, v in ((-a, b), (a, b), (a, -b), (-a, -b))]))


class Picture(QtWidgets.QGraphicsView):
    """Wheel: closer. Pull: move. Double-click: all of it."""

    def __init__(self):
        super().__init__()
        self.setScene(QtWidgets.QGraphicsScene(self))
        self.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.SmoothPixmapTransform)
        self.setDragMode(QtWidgets.QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QtGui.QColor(40, 44, 52))
        self.setMinimumSize(520, 420)
        self._all = True

    def wheelEvent(self, event):
        factor = 1.0015 ** event.angleDelta().y()
        if .05 < self.transform().m11() * factor < 60:
            self._all = False
            self.scale(factor, factor)

    def mouseDoubleClickEvent(self, _event):
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._all:
            self.fit()

    def fit(self):
        self._all = True
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def put(self, now, kind, new):
        """Draws the picture as the step sees it, and over it what the step found."""
        import numpy as np

        scene = self.scene()
        scene.clear()
        seen = np.ascontiguousarray(np.clip(now["gray"], 0, 255).astype(np.uint8))
        high, wide = seen.shape
        image = QtGui.QImage(seen.data, wide, high, wide, QtGui.QImage.Format_Grayscale8).copy()
        scene.addPixmap(QtGui.QPixmap.fromImage(image))
        scene.setSceneRect(0, 0, wide, high)
        if now.get("area") is not None:
            a, b, c, d = now["area"]
            shade = QtGui.QPainterPath()
            shade.addRect(0, 0, wide, high)
            shade.addRect(a, b, c - a, d - b)
            scene.addPath(shade, QtGui.QPen(Qt.NoPen), QtGui.QColor(20, 24, 30, 170))
        if kind in ("even", "on", "part", "clean", "holes") and "surfaces" in new:
            self._tint(new["surfaces"], TONES)
        elif kind in ("choose", "middle") and now.get("body") is not None:
            self._tint(now["body"].astype(int), (GREEN,))
        if kind == "edges" and new:
            looked = QtGui.QPainterPath()
            for side in new["looked"]:
                for one, two in side[::max(1, len(side) // 30)]:
                    looked.moveTo(*one)
                    looked.lineTo(*two)
            self._path(looked, "#f2b81f", 1)
            self._dots(np.concatenate(new["points"]), GREEN, 4)
        if kind == "lines" and new:
            for points, kept in zip(now["points"], new["kept"]):
                self._dots(points[kept], "#2f7fe0", 3)
                self._dots(points[~kept], "#f0605a", 7)
        if kind == "match" and new:
            self._tint(new["body"].astype(int), (GREEN,))
            self._dots(new["drawn"], "#f2b81f", 3)
        if kind == "fit" and new:
            self._dots(new["drawn"], GREEN, 3)
            self._dots(new["edge"][new["kept"]], "#2f7fe0", 3)
            self._dots(new["edge"][~new["kept"]], "#f0605a", 6)
            self._result(_cross(now, new["found"]), new["found"])
        if kind in ("lines", "middle", "measure") and now.get("corners") is not None:
            self._outline(now["corners"])
        if kind == "measure" and new:
            self._result(now["corners"], new["found"])
        if self._all:
            self.fit()

    def _tint(self, surfaces, tones):
        import numpy as np

        table = np.zeros((surfaces.max() + 1, 4), np.uint8)
        for n in range(1, len(table)):
            tone = QtGui.QColor(tones[(n - 1) % len(tones)])
            table[n] = tone.blue(), tone.green(), tone.red(), 120
        table[:, :3] = table[:, :3].astype(int) * table[:, 3:] // 255  # premultiplied
        found = np.ascontiguousarray(table[surfaces])
        h, w = surfaces.shape
        image = QtGui.QImage(found.data, w, h, 4 * w,
                             QtGui.QImage.Format_ARGB32_Premultiplied).copy()
        item = self.scene().addPixmap(QtGui.QPixmap.fromImage(image))
        item.setScale(vision.FIELD)

    def _path(self, path, tone, width, fill=None):
        pen = QtGui.QPen(QtGui.QColor(tone), width)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.RoundCap)
        self.scene().addPath(path, pen, QtGui.QBrush(Qt.NoBrush if fill is None else fill))

    def _dots(self, points, tone, width):
        path = QtGui.QPainterPath()
        for x, y in points:
            path.moveTo(x, y)
            path.lineTo(x + .01, y)
        self._path(path, tone, width)

    def _outline(self, corners):
        path = QtGui.QPainterPath()
        path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*p) for p in corners]))
        path.closeSubpath()
        self._path(path, GREEN, 2)
        self._dots(corners, "#ffffff", 9)

    def _result(self, corners, found):
        ends, middle = (corners[[0, 1]] + corners[[3, 2]]) / 2, corners.mean(0)
        path = QtGui.QPainterPath()
        path.moveTo(*(middle + .6 * (ends[0] - middle)))
        path.lineTo(*(middle + .6 * (ends[1] - middle)))
        across = (corners[0] - corners[3]) * .35
        path.moveTo(*(middle - across))
        path.lineTo(*(middle + across))
        self._path(path, "#2f7fe0", 2)
        text = self.scene().addText("")
        text.setHtml('<div style="background: #28303a; color: white;">&nbsp;'
                     f"X {fixed(found[0], 2)} &nbsp; Y {fixed(found[1], 2)} &nbsp; "
                     f"{fixed(math.degrees(found[2]), 2)}°&nbsp;</div>")
        font = text.font()
        font.setBold(True)
        text.setFont(font)
        text.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
        text.setPos(*middle)


# --- the window ----------------------------------------------------------------------------------------

class Window(QtWidgets.QDialog):
    def __init__(self, panel):
        super().__init__(panel.window())
        from . import cell

        self.cell, self.panel, self.owner = cell, panel, panel.owner()
        self.setObjectName("FeatureFlow_Vision")
        self.setWindowTitle(tr("Image Processing"))
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.camera, self.row, self.steps, self.states = None, 0, [], []
        self._start = self._truth = self._moment = None
        self._told = ""
        self._save = QtCore.QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(250)
        self._save.timeout.connect(self._keep)
        self._build()
        self.resize(1120, 720)

    def _build(self):
        line = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        row = QtWidgets.QHBoxLayout()
        self.cameras = QtWidgets.QComboBox()
        for obj in cellplan.standard(self.owner.Document, "camera"):
            self.cameras.addItem(obj.Label, obj.Name)
        if robotcamera.data(self.owner) is not None:
            self.cameras.addItem(tr("Camera on the robot"), HAND)
        self.cameras.activated.connect(lambda _i: self.look(self.cameras.currentData()))
        row.addWidget(self.cameras, 1)
        left.addLayout(row)
        left.addWidget(_quiet(tr("The steps run from top to bottom. Click on one to see in the picture "
                                 "what it does. Pull it to move it.")))
        self.list = QtWidgets.QListWidget()
        self.list.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
        self.list.currentRowChanged.connect(self._pick)
        self.list.model().rowsMoved.connect(lambda *_a: QtCore.QTimer.singleShot(0, self._moved))
        self.list.setMinimumHeight(200)
        left.addWidget(self.list, 1)
        row = QtWidgets.QHBoxLayout()
        self.add_button = _tool("+ " + tr("Add Step"), self._menu)
        self.up, self.down = _tool("↑", lambda: self.shift(-1), tr("Up")), _tool(
            "↓", lambda: self.shift(1), tr("Down"))
        self.gone = _tool("✕", self.remove, tr("Remove this step"))
        row.addWidget(self.add_button)
        row.addStretch()
        for button in (self.up, self.down, self.gone):
            row.addWidget(button)
        left.addLayout(row)
        self.about = _quiet()
        left.addWidget(self.about)
        self.form_box = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.form_box)
        self.form.setContentsMargins(0, 4, 0, 4)
        self.form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapLongRows)
        left.addWidget(self.form_box)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(_tool(tr("Usual Steps"), self.reset, tr(
            "Back to the steps that a new camera has")))
        row.addWidget(_tool(tr("Use for All Cameras"), self.copy))
        row.addStretch()
        left.addLayout(row)
        box = QtWidgets.QWidget()
        box.setLayout(left)
        box.setFixedWidth(350)
        line.addWidget(box)
        right = QtWidgets.QVBoxLayout()
        row = QtWidgets.QHBoxLayout()
        row.addWidget(_button(tr("Photo of the Model"), lambda: self.shoot(False), tip=tr(
            "The parts lie as they do in the document")))
        self.anyhow = _button(tr("Lay It Down Differently"), lambda: self.shoot(True), tip=tr(
            "A photo with another place and angle, as far as things may lie off on this belt"))
        row.addWidget(self.anyhow)
        self.loaded = QtWidgets.QCheckBox(tr("A workpiece is on it"))
        self.loaded.clicked.connect(lambda _on: self.shoot(False))
        row.addWidget(self.loaded)
        row.addStretch()
        right.addLayout(row)
        self.picture = Picture()
        right.addWidget(self.picture, 1)
        self.result = QtWidgets.QLabel()
        self.result.setWordWrap(True)
        self.result.setMinimumHeight(36)
        right.addWidget(self.result)
        self.check = _quiet()
        right.addWidget(self.check)
        line.addLayout(right, 1)

    # --- photos ---------------------------------------------------------------------------------
    def look(self, camera, moment=None):
        """Shows a camera; moment: that of a photo of the run."""
        self._keep()
        self.camera, self.steps = camera, [dict(s) for s in self.cell.vision(self.owner, camera)]
        self.row = len(self.steps) - 1
        self.cameras.setCurrentIndex(self.cameras.findData(camera))
        self.loaded.setChecked(False)
        self.shoot(False, moment)

    def shoot(self, anyhow, moment=None):
        import numpy as np

        owner, numbers = self.owner, self.cell.numbers(self.owner)
        self._start, self._told, view = None, "", self.panel.view
        run = self.panel.cell.run
        try:
            if moment is not None and run is not None:
                _name, time, item, height = moment
                camera, size = run.eye(self.camera, time), run.cell.items[item].size
                form = run.cell.items[item].form
                before, real = robot.joints(owner), None
                run.show(view, time)
                robot.put(owner, robot.shown(owner, run.cell.arm.at(time)[0]))
                try:
                    image = robotcamera.look(owner.Document, camera["eye"], camera)
                finally:
                    robot.put(owner, before)
                    run.rest(view)
            else:
                self.panel._leave_run()
                s, _wrong = cellplan.measure(owner)
                if self.camera == HAND:
                    s["cameras"][HAND] = self._eye_on_robot(s)
                camera = s["cameras"][self.camera]
                places, height, size, real, form = self._scene(s, anyhow, np.random.default_rng())
                copies = self.cell.copies(owner, s)
                arm = [owner.Document.getObject(n) for l in robot.data(owner)["links"] for n in l]
                try:
                    view.stage({}, [*self.cell.hidden(owner, s), *arm])
                    copies.show(owner.Document, places)
                    image = robotcamera.look(owner.Document, camera["eye"], camera)
                finally:
                    copies.hide()
                    view.stage({}, [])
            if image is None:
                raise robot.Unfit(tr("There are no camera pictures on this computer."))
            self._truth = None if real is None else sequence.spot(real)
            self._start = known(gray(image, numbers["noise"], np.random.default_rng(
                numbers["seed"])), camera, height, size, form)
            self._turns = form.turns
        except robot.Unfit as error:
            self._told = str(error)
        self.update_all()

    def _eye_on_robot(self, s):
        """The camera on the robot where it takes its first photo."""
        steps = self.cell.steps(self.owner)
        number = next((n for n, step in enumerate(steps) if step["kind"] == "photo" and (
            step["camera"] == HAND)), None)
        shown = robot.joints(self.owner) if number is None else cellhand.joints(
            self.owner, s, steps, number)
        if shown is None:
            raise robot.Unfit(tr(self.cell.FAULTS["hand"]))
        return cellhand.at(self.owner, shown, s)

    def _scene(self, s, anyhow, random):
        """(places, height of the surface, its size, where it really is) of what lies there."""
        camera, places = s["cameras"][self.camera], {name: {} for name in s["things"]}
        belt = next((s["belts"][n] for n in camera["belts"] if s["belts"][n]["thing"]), None)
        if belt is not None:
            name, angle = belt["thing"], belt["angle"]
            place = s["frames"][name]
            if anyhow or not camera["sees"](place[:3, 3]):
                back = cellplan.on_belt(belt["frame"], camera["eye"].Base)
                off = random.uniform(-1, 1, 3) * [belt["scatter"], belt["scatter"], belt["turn"]] * (
                    1 if anyhow else 0)
                place = belt["frame"] @ sequence.flat(
                    back[0] + (off[0] if belt["pin"] else 0), off[1], 0, angle + off[2])
        else:
            name, place = next(((n, p) for n, p in reversed(s["still"])
                                if camera["sees"](p[:3, 3])), (None, None))
        self.anyhow.setEnabled(belt is not None)
        if name is None:
            raise robot.Unfit(tr("Nothing comes into the picture of this camera. Put a thing on the "
                                 "belt below it."))
        places[name][0] = place
        height, size = float(place[2, 3] + s["things"][name][2]), s["things"][name]
        small = next((n for n, own in s["things"].items() if n != name and own[0] < size[0]
                      and own[1] < size[1]), None)
        self.loaded.setVisible(small is not None)
        if small is not None and self.loaded.isChecked():
            place = place @ sequence.flat(0, 0, size[2], 0)
            places[small][1], size, name = place, s["things"][small], small
            height += size[2]
        return places, height, size, place, s["forms"][name]

    # --- steps ------------------------------------------------------------------------------------
    def update_all(self, keep=True):
        """Runs all steps and shows the chosen one."""
        self.states = work(self._start, self.steps) if self._start is not None else []
        self.row = max(0, min(self.row, len(self.steps) - 1))
        self.list.blockSignals(True)
        self.list.clear()
        for n, step in enumerate(self.steps):
            state = self.states[n] if n < len(self.states) else None
            sign = "·" if state is None else "✗" if state[2] is not None else "✓"
            item = QtWidgets.QListWidgetItem(f"{sign}  {n + 1}.  {tr(BLOCKS[step['kind']][0])}")
            item.setData(Qt.UserRole, n)
            if sign == "✗":
                item.setForeground(QtGui.QColor(RED))
            elif sign == "·":
                item.setForeground(QtGui.QColor(128, 138, 150))
            self.list.addItem(item)
        self.list.setCurrentRow(self.row)
        self.list.blockSignals(False)
        self._fill_form()
        self._show()

    def _pick(self, row):
        if row >= 0 and row != self.row:
            self.row = row
            self._fill_form()
            self._show()

    def _show(self):
        many = len(self.steps)
        self.up.setEnabled(0 < self.row < many)
        self.down.setEnabled(self.row < many - 1)
        self.gone.setEnabled(many > 0)
        self.check.setText("")
        good = False
        if self._start is None:
            self.picture.scene().clear()
            text = self._told
        elif self.row < len(self.states):
            now, new, lost = self.states[self.row]
            kind = self.steps[self.row]["kind"] if many else ""
            self.picture.put(now, kind, new)
            good = lost is None
            text = told(kind, now, new) if good else why(lost)
            if good and "found" in new and self._truth is not None:
                off = sequence.beside(new["found"], self._truth, self._turns)
                self.check.setText(tr("In the model it really lies at X {}, Y {}, {}°. That is {} mm "
                                      "and {}° off.").format(
                    fixed(self._truth[0], 2), fixed(self._truth[1], 2),
                    fixed(math.degrees(new["found"][2] - off[2]), 2),
                    fixed(math.hypot(*off[:2]), 3), fixed(abs(math.degrees(off[2])), 3)))
        else:
            now, _new, _lost = self.states[-1]
            self.picture.put(now, "", {})
            text = tr("It does not get this far: step {} finds nothing.").format(len(self.states))
        self.result.setText(text)
        self.result.setStyleSheet("font-weight: bold;" + ("" if good else f" color: {RED};"))

    def _fill_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}
        if not self.steps:
            return self.about.setText("")
        step = self.steps[self.row]
        _title, about, settings = BLOCKS[step["kind"]]
        self.about.setText(tr(about))
        for key, title, unit, value, *limits in settings:
            value = step.get(key, value)
            if isinstance(value, bool):
                field = QtWidgets.QCheckBox(tr(title))
                field.setChecked(value)
                field.toggled.connect(lambda on, k=key: self._set(k, on))
                self.form.addRow(field)
            elif isinstance(value, str):
                field = QtWidgets.QComboBox()
                for name, text in limits[0]:
                    field.addItem(tr(text), name)
                field.setCurrentIndex(field.findData(value))
                field.activated.connect(lambda _i, k=key, f=field: self._set(k, f.currentData()))
                self.form.addRow(tr(title), field)
            else:
                field = QtWidgets.QSpinBox() if isinstance(value, int) else (
                    QtWidgets.QDoubleSpinBox())
                field.setRange(*limits)
                if not isinstance(value, int):
                    field.setDecimals(1)
                field.setKeyboardTracking(False)
                field.setSuffix(f" {tr(unit)}" if unit else "")
                field.setValue(value)
                field.valueChanged.connect(lambda v, k=key: self._set(k, v))
                self.form.addRow(tr(title), field)
            self.fields[key] = field

    def _set(self, key, value):
        self.steps[self.row][key] = value
        self.states = work(self._start, self.steps) if self._start is not None else []
        for n in range(self.list.count()):  # the form stays, so that typing goes on
            state = self.states[n] if n < len(self.states) else None
            sign = "·" if state is None else "✗" if state[2] is not None else "✓"
            item = self.list.item(n)
            item.setText(sign + item.text()[1:])
            item.setForeground(QtGui.QBrush() if sign == "✓" else QtGui.QColor(
                RED if sign == "✗" else "#808a96"))
        self._show()
        self._save.start()

    def _menu(self):
        menu = QtWidgets.QMenu(self)
        for title, kinds in GROUPS:
            menu.addSection(tr(title))
            for kind in kinds:
                action = menu.addAction(tr(BLOCKS[kind][0]))
                action.setToolTip(tr(BLOCKS[kind][1]))
                action.triggered.connect(lambda _=False, k=kind: self.insert(k))
        menu.setToolTipsVisible(True)
        menu.popup(QtGui.QCursor.pos())
        return menu

    def insert(self, kind):
        """After the chosen step."""
        self.row = self.row + 1 if self.steps else 0
        self.steps.insert(self.row, block(kind))
        self._changed()

    def remove(self):
        del self.steps[self.row]
        self._changed()

    def shift(self, by):
        self.steps.insert(self.row + by, self.steps.pop(self.row))
        self.row += by
        self._changed()

    def _moved(self):
        order = [self.list.item(n).data(Qt.UserRole) for n in range(self.list.count())]
        if sorted(order) == list(range(len(self.steps))):
            self.steps, self.row = [self.steps[n] for n in order], self.list.currentRow()
            self._changed()

    def reset(self):
        self.steps = self.cell.usual_steps(self.owner)
        self.row = len(self.steps) - 1
        self._changed()

    def copy(self):
        self._keep()
        for n in range(self.cameras.count()):
            if self.cameras.itemData(n) != self.camera:
                self.cell.set_vision(self.owner, self.cameras.itemData(n), [
                    dict(s) for s in self.steps])

    def _changed(self):
        self.update_all()
        self._save.start()

    def _keep(self):
        """Into the document, as one step that can be undone."""
        self._save.stop()
        try:
            if self.steps and self.camera and (
                    self.steps != self.cell.vision(self.owner, self.camera)):
                self.panel._leave_run()
                self.cell.set_vision(self.owner, self.camera, [dict(s) for s in self.steps])
                self.panel.refresh()
        except Exception:  # the document is closed
            pass

    def closeEvent(self, event):
        self._keep()
        super().closeEvent(event)


def open_window(panel, camera=None, moment=None):
    for old in panel.window().findChildren(QtWidgets.QDialog, "FeatureFlow_Vision"):
        old.close()
    window = Window(panel)
    window.show()
    window.look(camera or window.cameras.itemData(0), moment)
    return window
