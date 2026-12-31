# SPDX-License-Identifier: LGPL-2.1-or-later
"""Draws a flow in the 3D view: moving streaks, a plane with its eddies, or the pressure."""
import numpy as np

from . import simulation

TAIL = 5  # places that a streak is long
APART = 34  # places between the streaks on one path
REST = (.62, .66, .71)  # color of the part


class Scene:
    """The content of a result of the wind tunnel below a node of the 3D view."""

    def __init__(self, root, target, data, scale):
        """scale: 256 colors for a speed or pressure from low to high."""
        from pivy import coin

        self.coin, self.data = coin, data
        self.scale = np.array(scale, np.uint8)
        self.inside = "loss" in data
        self.top = float(data["frame_top"])
        self.clock = 0.
        # Places that the streaks go on while the stored time passes; not too slow to be seen.
        self.pace = max(float(data["times"][-1]) / float(data["path_step"]), 120)
        self.field = None
        self.switches = {}
        for name in ("flow", "slice", "pressure", "part"):
            switch = coin.SoSwitch()
            root.addChild(switch)
            self.switches[name] = switch
            group = coin.SoSeparator()
            switch.addChild(group)
            getattr(self, "_" + name)(group, target)

    def show(self, field):
        self.field = field
        for name, switch in self.switches.items():
            on = name == field or (name == "part" and (self.inside or field != "pressure"))
            switch.whichChild.setValue(0 if on else -1)
        self.draw()

    def range(self, field):
        """(lowest, highest, unit) of the colors."""
        from . import flow

        if field == "pressure":
            low, high = self.span
            factor, unit = flow.pressure_scale(max(abs(low), abs(high)))
            return low * factor, high * factor, unit
        return 0., self.top, "m/s"

    # --- parts of the picture ----------------------------------------------------------
    def _plain(self, group):
        light = self.coin.SoLightModel()
        light.model = self.coin.SoLightModel.BASE_COLOR
        group.addChild(light)

    def _lines(self, group, width, pattern):
        coin = self.coin
        self._plain(group)
        style = coin.SoDrawStyle()
        style.lineWidth, style.linePattern = width, pattern
        group.addChild(style)
        # All of them opaque: with any transparency, Coin gives every point the first color.
        bind = coin.SoMaterialBinding()
        bind.value = coin.SoMaterialBinding.PER_VERTEX
        colors, points, lines = coin.SoPackedColor(), coin.SoCoordinate3(), coin.SoLineSet()
        for node in (bind, colors, points, lines):
            group.addChild(node)
        return colors, points, lines

    def _flow(self, group, _target):
        data = self.data
        self.paths, self.count = data["paths"], data["path_count"].astype(int)
        index = np.clip(data["path_speed"] / self.top * 255, 0, 255).astype(int)
        red, green, blue = self.scale.astype(np.int64).T
        self.tint = (red << 24 | green << 16 | blue << 8 | 255)[index]
        # The whole paths, dotted.
        still = self.coin.SoSeparator()
        group.addChild(still)
        colors, points, lines = self._lines(still, 1, 0x1111)
        there = np.arange(self.paths.shape[1]) < self.count[:, None]
        points.point.setValues(0, int(there.sum()), self.paths[there].tolist())
        colors.orderedRGBA.setValues(0, int(there.sum()), self.tint[there].tolist())
        lines.numVertices.setValues(0, len(self.count), self.count.tolist())
        # The streaks that move along them.
        colors, points, lines = self._lines(group, 3, 0xffff)
        self.streaks = colors, points
        chance = np.random.default_rng(5)
        each = np.maximum(np.ceil(self.count / APART).astype(int), 1)
        self.owner = np.repeat(np.arange(len(each)), each)
        first = np.repeat(np.cumsum(each) - each, each)
        self.offset = ((np.arange(len(self.owner)) - first) * APART
                       + np.repeat(chance.uniform(0, APART, len(each)), each))
        self.period = np.repeat(each * APART, each)
        lines.numVertices.setValues(0, len(self.owner), [TAIL] * len(self.owner))

    def _slice(self, group, _target):
        coin, corners = self.coin, self.data["corners"]
        self._plain(group)
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
        group.addChild(hints)
        white = coin.SoBaseColor()
        white.rgb.setValue(1, 1, 1)
        group.addChild(white)
        self.picture = coin.SoTexture2()
        self.picture.model = coin.SoTexture2.REPLACE
        self.picture.wrapS = self.picture.wrapT = coin.SoTexture2.CLAMP
        group.addChild(self.picture)
        where = coin.SoTextureCoordinate2()
        where.point.setValues(0, 4, [(0, 0), (1, 0), (1, 1), (0, 1)])
        group.addChild(where)
        points = coin.SoCoordinate3()
        points.point.setValues(0, 4, corners.tolist())
        group.addChild(points)
        face = coin.SoFaceSet()
        face.numVertices.setValue(4)
        group.addChild(face)

    def _surface(self, group, points, triangles):
        coin = self.coin
        hints = coin.SoShapeHints()
        hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
        hints.shapeType = coin.SoShapeHints.UNKNOWN_SHAPE_TYPE
        hints.creaseAngle = .6
        group.insertChild(hints, 0)
        place = coin.SoCoordinate3()
        place.point.setValues(0, len(points), np.asarray(points, float).tolist())
        group.addChild(place)
        mesh = coin.SoIndexedFaceSet()
        index = np.column_stack([triangles, np.full(len(triangles), -1)]).astype(np.int32).ravel()
        mesh.coordIndex.setValues(0, len(index), index.tolist())
        group.addChild(mesh)

    def _pressure(self, group, _target):
        coin, found = self.coin, self.data["pressure"]
        # A few places at sharp edges should not take up the whole scale.
        self.span = low, high = [float(x) for x in np.percentile(found, (.5, 99.5))]
        look = coin.SoMaterial()
        look.diffuseColor.setValue(1, 1, 1)
        look.ambientColor.setValue(.5, .5, .5)
        group.addChild(look)
        texture = coin.SoTexture2()
        texture.model = coin.SoTexture2.MODULATE
        texture.wrapS = texture.wrapT = coin.SoTexture2.CLAMP
        texture.image.setValue(coin.SbVec2s(256, 1), 3, self.scale.tobytes())
        group.addChild(texture)
        at = np.clip((found - low) / ((high - low) or 1), 0, 1)
        where = coin.SoTextureCoordinate2()
        both = np.column_stack([(at * 255 + .5) / 256, np.full(len(at), .5)])
        where.point.setValues(0, len(both), both.tolist())
        group.addChild(where)
        self._surface(group, self.data["points"], self.data["triangles"])

    def _part(self, group, target):
        """The part itself; like glass if the flow is inside of it."""
        coin = self.coin
        look = coin.SoMaterial()
        look.diffuseColor.setValue(*REST)
        look.ambientColor.setValue(.3, .3, .3)
        look.specularColor.setValue(.1, .1, .1)
        look.transparency.setValue(.82 if self.inside else 0)
        group.addChild(look)
        points, triangles = [], []
        for _obj, shape in simulation.members(target):
            own, corners = shape.tessellate(max(shape.BoundBox.DiagonalLength / 1500, 1e-3))
            triangles += [[k + len(points) for k in t] for t in corners]
            points += [tuple(p) for p in own]
        self._surface(group, points, np.array(triangles, int).reshape(-1, 3))

    # --- movement ------------------------------------------------------------------------
    def duration(self):
        """Seconds of the flow that the stored pictures last."""
        return float(self.data["times"][-1])

    def move(self, time):
        """Goes on by this share of the stored time. Returns the number of the picture."""
        self.clock += time * self.duration()
        self.draw()
        return self.moment()

    def moment(self):
        times = self.data["times"]
        return int(self.clock / self.duration() * len(times)) % len(times)

    def go_to(self, moment):
        self.clock = (moment + .5) / len(self.data["times"]) * self.duration()
        self.draw()

    def draw(self):
        if self.field == "flow":
            self._draw_streaks()
        elif self.field == "slice":
            shown = self.data["frames"][self.moment()].T
            pixels = np.empty((*shown.shape, 4), np.uint8)
            pixels[..., :3] = self.scale[shown]
            pixels[..., 3] = np.where(shown > 0, 255, 0)
            self.picture.image.setValue(
                self.coin.SbVec2s(shown.shape[1], shown.shape[0]), 4, pixels.tobytes())

    def _draw_streaks(self):
        head = (self.clock / self.duration() * self.pace + self.offset) % self.period
        last = self.count[self.owner] - 1
        at = head[:, None] - np.arange(TAIL)
        # Before the start and behind the end of its path, a streak shrinks to nothing.
        at = np.clip(at, 0, last[:, None])
        low = np.minimum(at.astype(int), np.maximum(last - 1, 0)[:, None])
        share = (at - low)[..., None]
        rows = self.owner[:, None]
        places = self.paths[rows, low] * (1 - share) + self.paths[rows, low + 1] * share
        colors, points = self.streaks
        points.point.setValues(0, places.shape[0] * TAIL, places.reshape(-1, 3).tolist())
        colors.orderedRGBA.setValues(0, low.size, self.tint[rows, low].ravel().tolist())
